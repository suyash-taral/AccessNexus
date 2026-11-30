#!/usr/bin/env python3
"""Command-line entry point.

    python3 run.py generate        create synthetic CSV data in ./data
    python3 run.py build           clean, store in SQLite, compute measures, render dashboard
    python3 run.py all             generate + build
    python3 run.py query "SQL"     query the processed database (read-only)
    python3 run.py serve [port]    live app at http://127.0.0.1:8501 with the add-appointment form (needs Flask)
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "src"))

from access import cleaning, config, dashboard, generate, metrics, store  # noqa: E402


def build() -> None:
    result = cleaning.clean()
    store.save(result)
    m = metrics.compute(result.records, result.capacity)
    notes = metrics.interpret(m, result.issues)
    out = dashboard.render(m, result, notes)

    o = m["overall"]
    print(f"Unique bookings: {result.raw_counts['unique_bookings']} (from {result.raw_counts['raw_requests']} raw request rows)")
    print(f"{'Service':<27}{'n':>5}{'wait med':>9}{'p90':>5}{'no-show%':>10}{'cancel%':>9}{'util%':>7}")
    for s in m["services"]:
        print(f"{s['service']:<27}{s['bookings']:>5}{s['wait_median']:>9g}{s['wait_p90']:>5}"
              f"{s['noshow_rate']:>10}{s['cancel_rate']:>9}{s['utilisation']:>7}")
    print(f"{'All services':<27}{o['bookings']:>5}{o['wait_median']:>9g}{o['wait_p90']:>5}"
          f"{o['noshow_rate']:>10}{o['cancel_rate']:>9}{o['utilisation']:>7}")
    print(f"\nDatabase : {config.DB_PATH}\nDashboard: {out}")


def main(argv: list[str]) -> int:
    cmd = argv[1] if len(argv) > 1 else "all"
    if cmd == "generate":
        print(generate.generate())
    elif cmd == "build":
        build()
    elif cmd == "all":
        print(generate.generate())
        build()
    elif cmd == "postgres-load":
        from access.postgres_etl import load_to_postgres
        count = load_to_postgres()
        print(f"Loaded {count} cleaned appointment records into PostgreSQL.")
    elif cmd == "query":
        if len(argv) < 3:
            print('usage: run.py query "SELECT * FROM service_summary"')
            return 2
        cols, rows = store.query(argv[2])
        print(" | ".join(cols))
        for r in rows:
            print(" | ".join("" if v is None else str(v) for v in r))
    elif cmd == "serve":
        try:
            from access.webapp import create_app
        except ImportError:
            print("The live app needs Flask:  pip install flask")
            return 1
        port = int(argv[2]) if len(argv) > 2 else 8501
        print(f"Live dashboard at http://127.0.0.1:{port}  (add appointments in the form; Ctrl+C to stop)")
        create_app().run(host="127.0.0.1", port=port, debug=False)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
