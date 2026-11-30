"""Flask application serving the original AccessNexus HTML dashboard.

MongoDB Atlas is the persistent source of truth. The existing cleaning,
metrics and HTML-rendering pipeline is reused without changing the dashboard
template or its visual design.
"""
from __future__ import annotations

import datetime as dt
import os
import re
import tempfile
import threading
from pathlib import Path

from flask import Flask, jsonify, render_template_string, request

from . import analytics, cleaning, config, dashboard, metrics, mongo_store
from .ingest import ValidationError, _date


def create_app() -> Flask:
    app = Flask(__name__, template_folder="templates")
    lock = threading.RLock()

    uri = os.getenv("MONGODB_URI", "").strip()
    database_name = os.getenv("MONGODB_DATABASE", "accessnexus").strip() or "accessnexus"
    if not uri:
        raise RuntimeError("MONGODB_URI is not configured. Add it to the hosting service environment variables.")

    client, db = mongo_store.get_database(uri, database_name)
    app.extensions["mongo_client"] = client
    app.extensions["mongo_db"] = db

    # The existing CSV cleaning pipeline is retained. CSVs are regenerated
    # from Atlas before each calculation; they are only temporary working files.
    work_dir = Path(tempfile.mkdtemp(prefix="accessnexus-") )
    state: dict = {}

    def refresh() -> None:
        mongo_store.export_sources_to_csv(db, work_dir)
        result = cleaning.clean(
            work_dir / "requests.csv",
            work_dir / "attendance.csv",
            work_dir / "capacity.csv",
        )
        calculated = metrics.compute(result.records, result.capacity)
        notes = metrics.interpret(calculated, result.issues)
        profile = analytics.profile_sources(work_dir)
        state.update(
            result=result,
            metrics=calculated,
            payload=dashboard.build_payload(calculated, result, notes),
            pandas_profile=profile,
        )

    refresh()

    def booking_exists(booking_id: str) -> bool:
        return db.raw_requests.count_documents({"booking_id": booking_id}) > 0

    def next_booking_id() -> str:
        ids = db.raw_requests.distinct("booking_id")
        numbers = [int(match.group(1)) for value in ids
                   if (match := re.fullmatch(r"BK-(\d+)", str(value)))]
        return f"BK-{max(numbers, default=0) + 1:05d}"

    def next_integer_id(collection_name: str) -> int:
        last = db[collection_name].find_one(
            {"_id": {"$type": "int"}}, sort=[("_id", -1)], projection={"_id": 1}
        )
        return int(last["_id"]) + 1 if last else db[collection_name].count_documents({})

    @app.get("/")
    def index():
        return render_template_string(
            dashboard.render_html(state["payload"], live=True),
            username="Guest",
            account_created="Cloud workspace",
        )

    @app.get("/health")
    def health():
        db.command("ping")
        return jsonify(status="ok", database=database_name)

    @app.get("/api/summary")
    def summary():
        data = state["metrics"]
        return jsonify(overall=data["overall"], services=data["services"], wait_effect=data["wait_effect"])

    @app.get("/api/pandas-summary")
    def pandas_summary():
        return jsonify(analytics.pandas_summary(state["result"].records))

    @app.get("/api/data-profile")
    def data_profile():
        return jsonify(state.get("pandas_profile", {}))

    @app.post("/api/appointments")
    def add_appointment():
        payload = request.get_json(silent=True) or {}
        try:
            service = str(payload.get("service") or "").strip()
            if service not in config.SERVICE_ALIASES:
                raise ValidationError("Choose one of the listed services.")
            client_ref = str(payload.get("client_ref") or "").strip()
            if not re.fullmatch(config.CLIENT_REF_PATTERN, client_ref):
                raise ValidationError("Client reference must be 1-20 letters, digits, '-' or '_'.")
            req_date = _date(payload.get("request_date"), "Request date")
            appt_date = _date(payload.get("appointment_date"), "Appointment date")
            if appt_date < req_date:
                raise ValidationError("The appointment date cannot be before the request date.")
            if (appt_date - req_date).days > 365:
                raise ValidationError("The appointment is more than a year after the request; please check the dates.")
            outcome = str(payload.get("outcome") or config.SCHEDULED).strip()
            allowed = (config.SCHEDULED,) + config.KNOWN_OUTCOMES
            if outcome not in allowed:
                raise ValidationError("Outcome must be Scheduled, Attended, No-show or Cancelled.")

            with lock:
                booking_id = next_booking_id()
                request_doc = {
                    "_id": next_integer_id("raw_requests"),
                    "booking_id": booking_id,
                    "client_ref": client_ref,
                    "service_label": service,
                    "request_date": req_date.isoformat(),
                    "appointment_date": appt_date.isoformat(),
                    "status": config.PENDING_STATUS if outcome == config.SCHEDULED else "Confirmed",
                    "last_updated": dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
                }
                db.raw_requests.insert_one(request_doc)
                if outcome != config.SCHEDULED:
                    db.raw_attendance.insert_one({
                        "_id": next_integer_id("raw_attendance"),
                        "booking_id": booking_id,
                        "outcome": outcome,
                        "outcome_date": appt_date.isoformat(),
                    })
                refresh()
                record = next((item for item in state["result"].records if item["id"] == booking_id), None)
                warnings = []
                if record and "no capacity row for week" in record["flags"]:
                    warnings.append(
                        f"No capacity is recorded for the week starting {record['week']}, "
                        "so this booking is left out of utilisation figures."
                    )
            return jsonify(booking_id=booking_id, wait_days=(appt_date - req_date).days, warnings=warnings), 201
        except ValidationError as exc:
            return jsonify(error=str(exc)), 400
        except Exception as exc:
            app.logger.exception("Could not save appointment to MongoDB")
            return jsonify(error="Could not save the appointment. Please try again."), 500

    @app.post("/api/appointments/<booking_id>/outcome")
    def record_outcome(booking_id: str):
        payload = request.get_json(silent=True) or {}
        outcome = str(payload.get("outcome") or "").strip()
        if outcome not in config.KNOWN_OUTCOMES:
            return jsonify(error="Outcome must be Attended, No-show or Cancelled."), 400
        with lock:
            if not booking_exists(booking_id):
                return jsonify(error=f"Booking {booking_id} not found."), 404
            db.raw_attendance.insert_one({
                "_id": next_integer_id("raw_attendance"),
                "booking_id": booking_id,
                "outcome": outcome,
                "outcome_date": dt.date.today().isoformat(),
            })
            refresh()
        return jsonify(booking_id=booking_id, outcome=outcome)

    return app
