"""Live web application (Flask).

    GET  /                                  dashboard with the add-appointment form
    GET  /api/summary                       overall and per-service measures as JSON
    POST /api/appointments                  add an appointment  {service, client_ref, request_date, appointment_date, outcome?}
    POST /api/appointments/<id>/outcome     record an outcome   {outcome}

Every change is appended to the source CSVs; the cleaning pipeline, SQLite database and measures are then rebuilt,
so all figures on the dashboard stay consistent with the data.
"""
import os
import threading
from pathlib import Path

from flask import Flask, jsonify, request, render_template_string

from . import analytics, cleaning, config, dashboard, ingest, metrics, store


def create_app(data_dir: Path = config.DATA_DIR, output_dir: Path = config.OUTPUT_DIR) -> Flask:
    app = Flask(__name__, template_folder="templates")
    state: dict = {}
    lock = threading.Lock()
    db_path, static_path = output_dir / "access.db", output_dir / "dashboard.html"

    def refresh() -> None:
        """Rebuild everything from the CSVs (about a third of a second for ~1,500 bookings)."""
        result = cleaning.clean(data_dir / "requests.csv", data_dir / "attendance.csv", data_dir / "capacity.csv")
        store.save(result, db_path)
        m = metrics.compute(result.records, result.capacity)
        notes = metrics.interpret(m, result.issues)
        # DEVL practicals: Pandas source profiling and Matplotlib report charts.
        pandas_profile = analytics.profile_sources(data_dir)
        chart_paths = analytics.export_charts(m, output_dir / "charts")
        state.update(result=result, metrics=m,
                     payload=dashboard.build_payload(m, result, notes),
                     pandas_profile=pandas_profile, chart_paths=chart_paths)
        dashboard.render(m, result, notes, static_path)           # keep the exported static copy in sync

    refresh()

    def booking(bid: str):
        return next((r for r in state["result"].records if r["id"] == bid), None)

    @app.get("/")
    def index():
        rendered = dashboard.render_html(state["payload"], live=True)
        return render_template_string(
            rendered,
            username="Guest",
            account_created="Local workspace"
        )

    @app.get("/api/summary")
    def summary():
        m = state["metrics"]
        return jsonify(overall=m["overall"], services=m["services"], wait_effect=m["wait_effect"])

    @app.get("/api/pandas-summary")
    def pandas_summary():
        return jsonify(analytics.pandas_summary(state["result"].records))

    @app.get("/api/data-profile")
    def data_profile():
        return jsonify(state.get("pandas_profile", {}))

    @app.post("/api/appointments")
    def add():
        try:
            with lock:
                created = ingest.add_appointment(data_dir, request.get_json(silent=True) or {})
                refresh()
        except ingest.ValidationError as e:
            return jsonify(error=str(e)), 400
        rec = booking(created["booking_id"])
        warnings = []
        if rec and "no capacity row for week" in rec["flags"]:
            warnings.append(f"No capacity is recorded for the week starting {rec['week']}, "
                            "so this booking is left out of utilisation figures.")
        return jsonify(**created, warnings=warnings), 201

    @app.post("/api/appointments/<bid>/outcome")
    def outcome(bid: str):
        try:
            with lock:
                done = ingest.record_outcome(data_dir, bid, (request.get_json(silent=True) or {}).get("outcome", ""))
                refresh()
        except ingest.ValidationError as e:
            return jsonify(error=str(e)), 400
        except LookupError as e:
            return jsonify(error=str(e)), 404
        return jsonify(done)

    return app
