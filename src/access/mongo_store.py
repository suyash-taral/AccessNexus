"""MongoDB persistence helpers for AccessNexus."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

SOURCE_FIELDS = {
    "raw_requests": ["booking_id", "client_ref", "service_label", "request_date", "appointment_date", "status", "last_updated"],
    "raw_attendance": ["booking_id", "outcome", "outcome_date"],
    "capacity": ["service", "week_start", "slots"],
}


def get_database(uri: str, database_name: str = "accessnexus"):
    """Create a MongoDB Atlas client and return (client, database)."""
    from pymongo import MongoClient
    from pymongo.server_api import ServerApi

    client = MongoClient(
        uri,
        server_api=ServerApi("1"),
        serverSelectionTimeoutMS=12000,
        connectTimeoutMS=12000,
        socketTimeoutMS=20000,
    )
    client.admin.command("ping")
    db = client[database_name]
    db.raw_requests.create_index("booking_id")
    db.raw_attendance.create_index("booking_id")
    db.appointments.create_index("service")
    db.appointments.create_index("outcome")
    return client, db


def collection_counts(db) -> dict[str, int]:
    names = ["raw_requests", "raw_attendance", "capacity", "appointments", "data_issues"]
    return {name: db[name].count_documents({}) for name in names}


def export_sources_to_csv(db, data_dir: Path) -> None:
    """Write MongoDB source collections into the CSV format expected by the cleaning pipeline."""
    data_dir.mkdir(parents=True, exist_ok=True)
    for collection, fields in SOURCE_FIELDS.items():
        path = data_dir / {
            "raw_requests": "requests.csv",
            "raw_attendance": "attendance.csv",
            "capacity": "capacity.csv",
        }[collection]
        with path.open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            cursor = db[collection].find({}, {"_id": 0}).sort("_id", 1)
            for document in cursor:
                writer.writerow({field: document.get(field, "") for field in fields})


def next_source_index(db, collection: str) -> int:
    last = db[collection].find_one(sort=[("_id", -1)], projection={"_id": 1})
    return int(last["_id"]) + 1 if last and isinstance(last.get("_id"), int) else db[collection].count_documents({})


def insert_request(db, row: dict[str, Any]) -> None:
    db.raw_requests.insert_one({"_id": next_source_index(db, "raw_requests"), **row})


def insert_attendance(db, row: dict[str, Any]) -> None:
    db.raw_attendance.insert_one({"_id": next_source_index(db, "raw_attendance"), **row})
