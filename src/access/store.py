"""SQLite storage for raw and processed data, plus a small query helper."""
import sqlite3
from pathlib import Path

from . import config
from .cleaning import CleanResult

SCHEMA = """
DROP VIEW  IF EXISTS service_summary;
DROP TABLE IF EXISTS appointments; DROP TABLE IF EXISTS capacity; DROP TABLE IF EXISTS data_issues;
DROP TABLE IF EXISTS raw_requests; DROP TABLE IF EXISTS raw_attendance;

CREATE TABLE raw_requests(booking_id TEXT, client_ref TEXT, service_label TEXT, request_date TEXT,
                          appointment_date TEXT, status TEXT, last_updated TEXT);
CREATE TABLE raw_attendance(booking_id TEXT, outcome TEXT, outcome_date TEXT);
CREATE TABLE capacity(service TEXT NOT NULL, week_start TEXT NOT NULL, slots INTEGER NOT NULL,
                      PRIMARY KEY(service, week_start));
CREATE TABLE appointments(
    booking_id TEXT PRIMARY KEY, client_ref TEXT, service TEXT NOT NULL,
    request_date TEXT, appointment_date TEXT, week_start TEXT, wait_days INTEGER, wait_bucket TEXT,
    outcome TEXT NOT NULL, week_capacity INTEGER, raw_row_count INTEGER, flags TEXT);
CREATE TABLE data_issues(issue TEXT, records INTEGER, handling TEXT);
CREATE INDEX idx_appt_service ON appointments(service);
CREATE INDEX idx_appt_week ON appointments(service, week_start);

CREATE VIEW service_summary AS
SELECT service,
       COUNT(*)                                            AS bookings,
       ROUND(AVG(wait_days), 1)                            AS mean_wait_days,
       SUM(outcome = 'Attended')                           AS attended,
       SUM(outcome = 'No-show')                            AS no_show,
       SUM(outcome = 'Cancelled')                          AS cancelled,
       ROUND(100.0 * SUM(outcome = 'No-show')   / NULLIF(SUM(outcome IN ('Attended','No-show','Cancelled')), 0), 1) AS noshow_pct,
       ROUND(100.0 * SUM(outcome = 'Cancelled') / NULLIF(SUM(outcome IN ('Attended','No-show','Cancelled')), 0), 1) AS cancel_pct
FROM appointments GROUP BY service;
"""


def save(result: CleanResult, db_path: Path = config.DB_PATH) -> Path:
    """(Re)build the database from a CleanResult."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as con:
        con.executescript(SCHEMA)
        con.executemany("INSERT INTO raw_requests VALUES (?,?,?,?,?,?,?)",
                        [tuple(r[k] for k in ("booking_id", "client_ref", "service_label", "request_date",
                                              "appointment_date", "status", "last_updated")) for r in result.raw_requests])
        con.executemany("INSERT INTO raw_attendance VALUES (?,?,?)",
                        [(a["booking_id"], a["outcome"], a["outcome_date"]) for a in result.raw_attendance])
        con.executemany("INSERT INTO capacity VALUES (?,?,?)",
                        [(s, w.isoformat(), v) for (s, w), v in result.capacity.items()])
        con.executemany("INSERT INTO appointments VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        [(r["id"], r["client"], r["service"], r["req"], r["appt"], r["week"], r["wait"], r["bucket"],
                          r["outcome"], r["slots"], r["raw_rows"], "; ".join(r["flags"])) for r in result.records])
        con.executemany("INSERT INTO data_issues VALUES (?,?,?)",
                        [(i["issue"], i["records"], i["handling"]) for i in result.issues])
    return db_path


def query(sql: str, params: tuple = (), db_path: Path = config.DB_PATH) -> tuple[list[str], list[tuple]]:
    """Run a read-only query and return (column names, rows)."""
    with sqlite3.connect(f"file:{db_path}?mode=ro", uri=True) as con:
        cur = con.execute(sql, params)
        return [d[0] for d in cur.description or []], cur.fetchall()
