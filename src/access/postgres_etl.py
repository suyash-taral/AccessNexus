"""Optional ETL loader from the existing cleaned pipeline into PostgreSQL."""
import os
from . import cleaning, config


def load_to_postgres(data_dir=None):
    try:
        import psycopg2
        from psycopg2.extras import execute_values
    except ImportError as exc:
        raise RuntimeError("Install optional PostgreSQL driver: pip install psycopg2-binary") from exc

    data_dir = data_dir or config.DATA_DIR
    result = cleaning.clean(
        data_dir / "requests.csv",
        data_dir / "attendance.csv",
        data_dir / "capacity.csv",
    )
    connection = psycopg2.connect(
        host=os.getenv("ACCESSNEXUS_PG_HOST", "localhost"),
        port=os.getenv("ACCESSNEXUS_PG_PORT", "5432"),
        dbname=os.getenv("ACCESSNEXUS_PG_DB", "accessnexus"),
        user=os.getenv("ACCESSNEXUS_PG_USER", "postgres"),
        password=os.getenv("ACCESSNEXUS_PG_PASSWORD", ""),
    )
    try:
        with connection:
            with connection.cursor() as cursor:
                cursor.execute("""
                    CREATE TABLE IF NOT EXISTS accessnexus_appointments (
                        booking_id TEXT PRIMARY KEY,
                        client_ref TEXT,
                        service TEXT NOT NULL,
                        request_date DATE,
                        appointment_date DATE,
                        wait_days INTEGER,
                        outcome TEXT NOT NULL,
                        wait_bucket TEXT,
                        quality_flags TEXT
                    )
                """)
                rows = [
                    (row["id"], row["client"], row["service"], row["req"], row["appt"],
                     row["wait"], row["outcome"], row["bucket"], "; ".join(row["flags"]))
                    for row in result.records
                ]
                if rows:
                    execute_values(cursor, """
                        INSERT INTO accessnexus_appointments
                        (booking_id, client_ref, service, request_date, appointment_date,
                         wait_days, outcome, wait_bucket, quality_flags)
                        VALUES %s
                        ON CONFLICT (booking_id) DO UPDATE SET
                            client_ref=EXCLUDED.client_ref,
                            service=EXCLUDED.service,
                            request_date=EXCLUDED.request_date,
                            appointment_date=EXCLUDED.appointment_date,
                            wait_days=EXCLUDED.wait_days,
                            outcome=EXCLUDED.outcome,
                            wait_bucket=EXCLUDED.wait_bucket,
                            quality_flags=EXCLUDED.quality_flags
                    """, rows)
        return len(rows)
    finally:
        connection.close()
