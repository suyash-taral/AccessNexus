"""Generate deliberately messy synthetic data for the study.

Outputs requests.csv, attendance.csv and capacity.csv in the data directory.

Injected problems: inconsistent service labels and typos, repeated booking IDs (reschedules and
exact duplicates), mixed date formats, missing dates, appointments dated before the request,
blank outcomes, bookings with no attendance record, and missing/duplicate capacity rows.
The generator is seeded, so results are reproducible.
"""
import csv
import datetime as dt
import random
from pathlib import Path

from . import config

# canonical service -> demand share, wait ~ N(mean, sd) days, base no-show, base cancel, weekly slots, label variants
PROFILES = {
    "Food Assistance": dict(share=.24, wait=(4, 3), ns=.08, cx=.10, cap=10,
        labels=["Food Assistance", "food assistance", "FOOD ASSIST", "Food-Assistance", "Food Pantry", "foood assistance"]),
    "Housing Support": dict(share=.20, wait=(14, 7), ns=.12, cx=.12, cap=7,
        labels=["Housing Support", "housing", "Housing supp.", "HOUSING SUPPORT", "Housng Support"]),
    "Legal Aid": dict(share=.15, wait=(22, 9), ns=.14, cx=.14, cap=5,
        labels=["Legal Aid", "legal", "Legal aid ", "LEGAL AID", "Lgal Aid"]),
    "Mental Health Counselling": dict(share=.20, wait=(12, 6), ns=.15, cx=.13, cap=7,
        labels=["Mental Health Counselling", "Mental Health Counseling", "MH counselling", "counselling", "Mental health"]),
    "Employment Support": dict(share=.11, wait=(8, 5), ns=.10, cx=.10, cap=5,
        labels=["Employment Support", "employment", "Job Support", "EMPLOYMENT SUPPORT"]),
    "Benefits Enrolment": dict(share=.10, wait=(6, 4), ns=.07, cx=.09, cap=5,
        labels=["Benefits Enrolment", "Benefits Enrollment", "benefits", "Benefit enrolment", "BENEFITS ENROLMENT"]),
}
JUNK_LABELS = ["Misc", "", "N/A"]
OUTCOME_LABELS = {
    "Attended": ["Attended", "attended", "ATTD", "Attended "],
    "No-show": ["No-Show", "no show", "NS", "No Show"],
    "Cancelled": ["Cancelled", "Canceled", "cxl", "CANCELLED"],
}
WAIT_NO_SHOW_SLOPE = 0.006     # extra no-show probability per day waited
WAIT_CANCEL_SLOPE = 0.004      # extra cancellation probability per day waited


def _fmt(rng: random.Random, d: dt.date) -> str:
    style = rng.choices(["iso", "dmy", "long"], [.7, .2, .1])[0]
    if style == "iso":
        return d.isoformat()
    return d.strftime("%d/%m/%Y") if style == "dmy" else d.strftime("%d %b %Y")


def _monday(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=d.weekday())


def generate(out_dir: Path = config.DATA_DIR, n_bookings: int = 1400, seed: int = 7) -> dict:
    """Write the three CSV files and return the row counts."""
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    start, end = dt.date(2026, 1, 5), dt.date(2026, 9, 15)
    names = list(PROFILES)
    shares = [PROFILES[n]["share"] for n in names]
    requests, attendance = [], []

    for i in range(1, n_bookings + 1):
        bid = f"BK-{i:05d}"
        svc = rng.choices(names, shares)[0]
        p = PROFILES[svc]
        req = start + dt.timedelta(days=rng.randint(0, (end - start).days))
        wait = max(0, min(70, int(rng.gauss(*p["wait"]))))
        appt = req + dt.timedelta(days=wait)

        p_ns = p["ns"] + WAIT_NO_SHOW_SLOPE * wait
        p_cx = p["cx"] + WAIT_CANCEL_SLOPE * wait
        r = rng.random()
        outcome = "No-show" if r < p_ns else "Cancelled" if r < p_ns + p_cx else "Attended"

        label = rng.choice(p["labels"]) if rng.random() > .02 else rng.choice(JUNK_LABELS)
        req_s, appt_s = _fmt(rng, req), _fmt(rng, appt)
        if rng.random() < .02:                       # appointment before request
            appt_s = _fmt(rng, req - dt.timedelta(days=rng.randint(1, 5)))
        if rng.random() < .02:                       # missing request date
            req_s = ""
        updated = dt.datetime.combine(req, dt.time(9, 0)) + dt.timedelta(hours=rng.randint(0, 48))
        client = f"C{rng.randint(1, 900):04d}"

        final = [bid, client, label, req_s, appt_s, "Confirmed", updated.strftime("%Y-%m-%d %H:%M")]
        rows = [final]
        if rng.random() < .07:                       # rescheduled: earlier row, different appointment date
            earlier = list(final)
            earlier[4] = _fmt(rng, appt - dt.timedelta(days=rng.randint(3, 10)))
            earlier[5] = "Scheduled"
            earlier[6] = (updated - dt.timedelta(hours=rng.randint(2, 30))).strftime("%Y-%m-%d %H:%M")
            rows.insert(0, earlier)
        if rng.random() < .03:                       # exact duplicate
            rows.append(list(final))
        requests.extend(rows)

        if rng.random() < .04:
            continue                                  # no attendance record at all
        o_label = "" if rng.random() < .02 else rng.choice(OUTCOME_LABELS[outcome])
        o_date = appt - dt.timedelta(days=rng.randint(1, 4)) if outcome == "Cancelled" else appt
        attendance.append([bid, o_label, _fmt(rng, o_date)])

    rng.shuffle(requests)
    _write(out_dir / "requests.csv",
           ["booking_id", "client_ref", "service_label", "request_date", "appointment_date", "status", "last_updated"], requests)
    _write(out_dir / "attendance.csv", ["booking_id", "outcome", "outcome_date"], attendance)

    cap_rows, wk = [], _monday(start)
    last = _monday(dt.date(2026, 11, 23))
    while wk <= last:
        for svc, p in PROFILES.items():
            if rng.random() < .03:
                continue                              # missing capacity row
            row = [_fmt(rng, wk), rng.choice(p["labels"]).strip(), max(1, p["cap"] + rng.choice([-1, 0, 0, 0, 1]))]
            cap_rows.append(row)
            if rng.random() < .02:
                cap_rows.append(list(row))            # duplicate capacity row
        wk += dt.timedelta(days=7)
    _write(out_dir / "capacity.csv", ["week_start", "service_label", "slots_available"], cap_rows)
    return dict(requests=len(requests), attendance=len(attendance), capacity=len(cap_rows))


def _write(path: Path, header: list, rows: list) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


if __name__ == "__main__":
    print(generate())
