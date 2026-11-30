
"""MongoDB persistence helpers for AccessNexus."""
from __future__ import annotations

import csv
from pathlib import Path
from typing import Any

# Fields expected by the AccessNexus CSV cleaning pipeline.
SOURCE_FIELDS = {
    "raw_requests": [
        "booking_id",
        "client_ref",
        "service_label",
        "request_date",
        "appointment_date",
        "status",
        "last_updated",
    ],
    "raw_attendance": [
        "booking_id",
        "outcome",
        "outcome_date",
    ],
    "capacity": [
        "week_start",
        "service_label",
        "slots_available",
    ],
}


# Map CSV field names to possible MongoDB document field names.
FIELD_ALIASES = {
    "raw_requests": {},
    "raw_attendance": {},
    "capacity": {
        "service_label": ("service_label", "service"),
        "slots_available": ("slots_available", "slots"),
    },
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

    try:
        client.admin.command("ping")
        db = client[database_name]

        db.raw_requests.create_index("booking_id")
        db.raw_attendance.create_index("booking_id")
        db.appointments.create_index("service")
        db.appointments.create_index("outcome")

        return client, db

    except Exception:
        client.close()
        raise


def collection_counts(db) -> dict[str, int]:
    """Return document counts for all AccessNexus collections."""
    names = [
        "raw_requests",
        "raw_attendance",
        "capacity",
        "appointments",
        "data_issues",
    ]

    return {
        name: db[name].count_documents({})
        for name in names
    }


def _get_document_value(
    document: dict[str, Any],
    collection: str,
    field: str,
) -> Any:
    """Read a field using its primary name or configured aliases."""

    aliases = FIELD_ALIASES.get(collection, {}).get(field, (field,))

    for alias in aliases:
        if alias in document and document[alias] is not None:
            return document[alias]

    return ""


def export_sources_to_csv(db, data_dir: Path) -> None:
    """
    Export MongoDB source collections into the CSV format
    expected by the AccessNexus cleaning pipeline.
    """
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)

    filenames = {
        "raw_requests": "requests.csv",
        "raw_attendance": "attendance.csv",
        "capacity": "capacity.csv",
    }

    for collection_name, fields in SOURCE_FIELDS.items():
        path = data_dir / filenames[collection_name]

        with path.open(
            "w",
            newline="",
            encoding="utf-8",
        ) as handle:

            writer = csv.DictWriter(
                handle,
                fieldnames=fields,
                extrasaction="ignore",
            )
            writer.writeheader()

            cursor = db[collection_name].find(
                {},
                {"_id": 0},
            ).sort("_id", 1)

            for document in cursor:
                row = {
                    field: _get_document_value(
                        document,
                        collection_name,
                        field,
                    )
                    for field in fields
                }

                writer.writerow(row)


def next_source_index(db, collection: str) -> int:
    """Generate the next integer ID for source collections."""

    last = db[collection].find_one(
        sort=[("_id", -1)],
        projection={"_id": 1},
    )

    if last and isinstance(last.get("_id"), int):
        return last["_id"] + 1

    return db[collection].count_documents({})


def insert_request(db, row: dict[str, Any]) -> None:
    """Insert a new appointment request into MongoDB."""

    document = {
        **row,
        "_id": next_source_index(db, "raw_requests"),
    }

    db.raw_requests.insert_one(document)


def insert_attendance(db, row: dict[str, Any]) -> None:
    """Insert an attendance outcome into MongoDB."""

    document = {
        **row,
        "_id": next_source_index(db, "raw_attendance"),
    }

    db.raw_attendance.insert_one(document)
