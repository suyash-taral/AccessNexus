"""Add appointments and record outcomes.

Both operations validate their input and append to the source CSV files, so the CSVs remain the single
source of truth and the whole pipeline (cleaning -> SQLite -> measures) can always be rebuilt from them.
The repeated-booking-ID rule makes appends safe: the latest row for a booking wins.
"""
import csv
import datetime as dt
import re
import threading
from pathlib import Path

from . import config
from .cleaning import parse_date

_LOCK = threading.Lock()
ADD_OUTCOMES = (config.SCHEDULED,) + config.KNOWN_OUTCOMES


class ValidationError(ValueError):
    """Raised with a user-readable message when input is rejected."""


def _rows(path: Path) -> list[dict]:
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def _append(path: Path, row: list) -> None:
    # make sure the file ends with a newline before appending
    with open(path, "rb+") as f:
        f.seek(0, 2)
        if f.tell():
            f.seek(-1, 2)
            if f.read(1) not in (b"\n", b"\r"):
                f.write(b"\r\n")
    with open(path, "a", newline="") as f:
        csv.writer(f).writerow(row)


def next_booking_id(requests_csv: Path) -> str:
    nums = [int(m.group(1)) for r in _rows(requests_csv) if (m := re.fullmatch(r"BK-(\d+)", r["booking_id"]))]
    return f"BK-{(max(nums) if nums else 0) + 1:05d}"


def _date(value, label: str) -> dt.date:
    d = parse_date(str(value or ""))
    if d is None:
        raise ValidationError(f"{label} must be a valid date (YYYY-MM-DD).")
    return d


def add_appointment(data_dir: Path, payload: dict) -> dict:
    """Validate and append one appointment. Returns {'booking_id', 'wait_days'}."""
    service = (payload.get("service") or "").strip()
    if service not in config.SERVICE_ALIASES:
        raise ValidationError("Choose one of the listed services.")
    client = (payload.get("client_ref") or "").strip()
    if not re.fullmatch(config.CLIENT_REF_PATTERN, client):
        raise ValidationError("Client reference must be 1-20 letters, digits, '-' or '_'.")
    req = _date(payload.get("request_date"), "Request date")
    appt = _date(payload.get("appointment_date"), "Appointment date")
    if appt < req:
        raise ValidationError("The appointment date cannot be before the request date.")
    if (appt - req).days > 365:
        raise ValidationError("The appointment is more than a year after the request; please check the dates.")
    outcome = (payload.get("outcome") or config.SCHEDULED).strip()
    if outcome not in ADD_OUTCOMES:
        raise ValidationError("Outcome must be Scheduled, Attended, No-show or Cancelled.")

    requests_csv, attendance_csv = data_dir / "requests.csv", data_dir / "attendance.csv"
    with _LOCK:
        bid = next_booking_id(requests_csv)
        status = config.PENDING_STATUS if outcome == config.SCHEDULED else "Confirmed"
        _append(requests_csv, [bid, client, service, req.isoformat(), appt.isoformat(), status,
                               dt.datetime.now().strftime("%Y-%m-%d %H:%M")])
        if outcome != config.SCHEDULED:
            _append(attendance_csv, [bid, outcome, appt.isoformat()])
    return dict(booking_id=bid, wait_days=(appt - req).days)


def record_outcome(data_dir: Path, booking_id: str, outcome: str) -> dict:
    """Record (or correct) the outcome of an existing booking."""
    if outcome not in config.KNOWN_OUTCOMES:
        raise ValidationError("Outcome must be Attended, No-show or Cancelled.")
    with _LOCK:
        if not any(r["booking_id"] == booking_id for r in _rows(data_dir / "requests.csv")):
            raise LookupError(f"Booking {booking_id} not found.")
        _append(data_dir / "attendance.csv", [booking_id, outcome, dt.date.today().isoformat()])
    return dict(booking_id=booking_id, outcome=outcome)
