"""Cleaning and merging: normalise labels and dates, de-duplicate bookings, join the three sources.

Every correction is counted so the dashboard can report data gaps transparently.
"""
import csv
import datetime as dt
import difflib
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from . import config

SERVICE_LOOKUP = {a: c for c, al in config.SERVICE_ALIASES.items() for a in al}
OUTCOME_LOOKUP = {a: c for c, al in config.OUTCOME_ALIASES.items() for a in al}


# ------------------------------------------------------------------ primitives
def label_key(text: Optional[str]) -> str:
    """Lower-case, strip punctuation and collapse whitespace: 'Housing supp.' -> 'housing supp'."""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", (text or "").lower())).strip()


def normalise_label(raw: Optional[str], lookup: dict) -> tuple[Optional[str], str]:
    """Map a raw label to its canonical value.

    Returns (canonical or None, method) where method is 'exact', 'fuzzy', 'blank' or 'unmapped'.
    Fuzzy matching (difflib similarity >= FUZZY_CUTOFF) repairs typos such as 'Lgal Aid'.
    """
    k = label_key(raw)
    if not k:
        return None, "blank"
    if k in lookup:
        return lookup[k], "exact"
    close = difflib.get_close_matches(k, list(lookup), n=1, cutoff=config.FUZZY_CUTOFF)
    if close:
        return lookup[close[0]], "fuzzy"
    return None, "unmapped"


def parse_date(text: Optional[str]) -> Optional[dt.date]:
    """Parse one of the supported date formats; return None for blank or unparseable values."""
    text = (text or "").strip()
    for fmt in config.DATE_FORMATS:
        try:
            return dt.datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def monday_of(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def wait_bucket(days: int) -> Optional[str]:
    for name, lo, hi in config.WAIT_BUCKETS:
        if lo <= days <= hi:
            return name
    return None


def _read(path: Path) -> list[dict]:
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


# ------------------------------------------------------------------ pipeline
@dataclass
class CleanResult:
    records: list[dict]                       # one cleaned dict per unique booking
    capacity: dict                            # (service, week_monday) -> slots
    issues: list[dict]                        # data-quality log
    raw_counts: dict
    raw_requests: list[dict] = field(default_factory=list)
    raw_attendance: list[dict] = field(default_factory=list)


def clean(requests_csv=config.REQUESTS_CSV, attendance_csv=config.ATTENDANCE_CSV,
          capacity_csv=config.CAPACITY_CSV) -> CleanResult:
    raw_req, raw_att, raw_cap = _read(requests_csv), _read(attendance_csv), _read(capacity_csv)
    issues: list[dict] = []

    def log(issue: str, n: int, handling: str) -> None:
        issues.append(dict(issue=issue, records=n, handling=handling))

    # ---- requests: parse + group by booking id
    groups: dict[str, list[dict]] = defaultdict(list)
    fuzzy_rows = 0
    for r in raw_req:
        r["_service"], how = normalise_label(r["service_label"], SERVICE_LOOKUP)
        fuzzy_rows += how == "fuzzy"
        r["_req"], r["_appt"] = parse_date(r["request_date"]), parse_date(r["appointment_date"])
        r["_upd"] = dt.datetime.strptime(r["last_updated"], "%Y-%m-%d %H:%M")
        groups[r["booking_id"]].append(r)

    sig = ("service_label", "request_date", "appointment_date", "status", "last_updated")
    exact_dups = sum(len(g) - len({tuple(x[k] for k in sig) for x in g}) for g in groups.values())
    repeated = sum(1 for g in groups.values() if len(g) > 1)
    n_labels = len({r["service_label"] for r in raw_req})
    log("Inconsistent service labels", n_labels,
        f"{n_labels} distinct raw labels mapped to {len(config.SERVICE_ALIASES)} categories "
        f"(alias table; fuzzy matching repaired {fuzzy_rows} typo rows)")
    log("Repeated booking IDs", repeated,
        f"{repeated} IDs appear on more than one row ({exact_dups} exact duplicates); kept the row with the latest 'last_updated'")

    # ---- attendance
    attendance: dict[str, Optional[str]] = {}
    for a in raw_att:
        attendance[a["booking_id"]] = normalise_label(a["outcome"], OUTCOME_LOOKUP)[0]

    # ---- capacity
    capacity: dict = {}
    cap_dups = 0
    for c in raw_cap:
        svc = normalise_label(c["service_label"], SERVICE_LOOKUP)[0]
        week = parse_date(c["week_start"])
        if not svc or not week:
            continue
        key = (svc, monday_of(week))
        cap_dups += key in capacity
        capacity[key] = int(c["slots_available"])
    if cap_dups:
        log("Duplicate capacity rows", cap_dups, "Same service-week listed twice; kept the last value")

    # ---- one record per booking
    records = []
    for bid, rows in groups.items():
        rows.sort(key=lambda x: x["_upd"])
        r = rows[-1]
        flags = []
        service = r["_service"] or config.UNMAPPED
        if r["_service"] is None:
            flags.append("service label unmapped")
        req, appt, wait = r["_req"], r["_appt"], None
        if req is None:
            flags.append("missing request date")
        elif appt is None:
            flags.append("missing appointment date")
        elif appt < req:
            flags.append("appointment before request")
        else:
            wait = (appt - req).days
        if bid in attendance and attendance[bid] is not None:
            outcome = attendance[bid]
        elif bid in attendance:
            outcome = "Unknown"
            flags.append("blank outcome")
        elif r["status"] == config.PENDING_STATUS:      # added via the web app, not yet attended
            outcome = config.SCHEDULED
        else:
            outcome = "No record"
            flags.append("no attendance record")
        if len(rows) > 1:
            flags.append("repeated booking id")
        week = monday_of(appt) if appt else None
        slots = capacity.get((service, week)) if week else None
        if week and service != config.UNMAPPED and slots is None:
            flags.append("no capacity row for week")
        records.append(dict(
            id=bid, client=r["client_ref"], service=service,
            req=req.isoformat() if req else None, appt=appt.isoformat() if appt else None,
            week=week.isoformat() if week else None, wait=wait,
            bucket=wait_bucket(wait) if wait is not None else None,
            outcome=outcome, slots=slots, raw_rows=len(rows), flags=flags,
            raw=[[h["service_label"], h["request_date"], h["appointment_date"], h["status"], h["last_updated"]] for h in rows],
        ))

    def n_flag(flag: str) -> int:
        return sum(flag in x["flags"] for x in records)

    log("Missing request date", n_flag("missing request date"), "Wait not calculated; record kept for outcome and capacity measures")
    log("Appointment dated before request", n_flag("appointment before request"), "Treated as a data-entry error; excluded from wait statistics")
    log("Unmapped / blank service label", n_flag("service label unmapped"), "Reported as 'Unmapped / missing'; excluded from service comparison and capacity")
    log("Bookings with no attendance record", n_flag("no attendance record"), "Excluded from no-show and cancellation denominators")
    log("Blank or unrecognised outcome", n_flag("blank outcome"), "Excluded from no-show and cancellation denominators")
    log("Bookings in weeks with no capacity row", n_flag("no capacity row for week"), "Excluded from utilisation numerator and denominator")

    return CleanResult(records=records, capacity=capacity, issues=issues,
                       raw_counts=dict(raw_requests=len(raw_req), unique_bookings=len(records),
                                       raw_attendance=len(raw_att), raw_capacity=len(raw_cap)),
                       raw_requests=raw_req, raw_attendance=raw_att)
