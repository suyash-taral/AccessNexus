"""One-time migration of AccessNexus SQLite tables into MongoDB Atlas.

Usage:
    export MONGODB_URI='mongodb+srv://...'
    python migrate_sqlite_to_mongo.py --replace
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "output" / "access.db"

TABLES = {
    "raw_requests": "raw_requests",
    "raw_attendance": "raw_attendance",
    "capacity": "capacity",
    "appointments": "appointments",
    "data_issues": "data_issues",
}


def main():
    parser = argparse.ArgumentParser(description="Migrate AccessNexus SQLite records to MongoDB.")
    parser.add_argument("--replace", action="store_true",
                        help="Replace the target collections before importing (use for the initial migration).")
    args = parser.parse_args()

    uri = os.getenv("MONGODB_URI", "")
    database_name = os.getenv("MONGODB_DATABASE", "accessnexus")
    if not uri:
        print("ERROR: Set MONGODB_URI to your MongoDB Atlas connection string.")
        sys.exit(2)
    if not DB_PATH.exists():
        print(f"ERROR: SQLite source database not found: {DB_PATH}")
        sys.exit(2)

    try:
        from pymongo import MongoClient
        from pymongo.server_api import ServerApi
    except ImportError:
        print("ERROR: Install dependencies first: python -m pip install pymongo")
        sys.exit(2)

    client = MongoClient(uri, server_api=ServerApi("1"), serverSelectionTimeoutMS=15000)
    client.admin.command("ping")
    db = client[database_name]

    with sqlite3.connect(DB_PATH) as con:
        for table, collection_name in TABLES.items():
            columns = [item[1] for item in con.execute(f'PRAGMA table_info("{table}")')]
            rows = con.execute(f'SELECT * FROM "{table}"').fetchall()
            documents = []
            for index, row in enumerate(rows):
                doc = dict(zip(columns, row))
                if table in ("raw_requests", "raw_attendance", "data_issues"):
                    doc["_id"] = index
                elif table == "capacity":
                    doc["_id"] = f"{doc['service']}|{doc['week_start']}"
                elif table == "appointments":
                    doc["_id"] = doc["booking_id"]
                documents.append(doc)

            collection = db[collection_name]
            if args.replace:
                collection.delete_many({})
            elif collection.count_documents({}) > 0:
                print(f"SKIP {collection_name}: already contains data (use --replace to replace it).")
                continue

            if documents:
                collection.insert_many(documents, ordered=True)
            print(f"Imported {len(documents):,} documents -> {database_name}.{collection_name}")

    db.raw_requests.create_index("booking_id")
    db.raw_attendance.create_index("booking_id")
    db.appointments.create_index("service")
    db.appointments.create_index("outcome")
    print("\\nMigration complete. Collection counts:")
    for name in TABLES.values():
        print(f"  {name}: {db[name].count_documents({}):,}")
    client.close()


if __name__ == "__main__":
    main()
