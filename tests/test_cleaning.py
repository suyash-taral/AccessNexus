import csv
import datetime as dt

import pytest

from access import cleaning


@pytest.mark.parametrize("raw,expected", [
    ("Food Assistance", "Food Assistance"),
    ("FOOD ASSIST", "Food Assistance"),
    ("Food-Assistance", "Food Assistance"),
    ("Housing supp.", "Housing Support"),
    ("Legal aid ", "Legal Aid"),
    ("MH counselling", "Mental Health Counselling"),
    ("Mental Health Counseling", "Mental Health Counselling"),
    ("Job Support", "Employment Support"),
    ("Benefit enrolment", "Benefits Enrolment"),
])
def test_service_aliases_map_to_canonical(raw, expected):
    assert cleaning.normalise_label(raw, cleaning.SERVICE_LOOKUP) == (expected, "exact")


@pytest.mark.parametrize("typo,expected", [
    ("Lgal Aid", "Legal Aid"),
    ("Housng Support", "Housing Support"),
    ("foood assistance", "Food Assistance"),
])
def test_typos_are_repaired_by_fuzzy_match(typo, expected):
    assert cleaning.normalise_label(typo, cleaning.SERVICE_LOOKUP) == (expected, "fuzzy")


@pytest.mark.parametrize("raw,method", [("", "blank"), ("   ", "blank"), (None, "blank"), ("Misc", "unmapped"), ("N/A", "unmapped")])
def test_blank_and_junk_labels_are_not_forced_into_a_category(raw, method):
    assert cleaning.normalise_label(raw, cleaning.SERVICE_LOOKUP) == (None, method)


@pytest.mark.parametrize("raw,expected", [
    ("Attended", "Attended"), ("ATTD", "Attended"), ("no show", "No-show"), ("NS", "No-show"),
    ("Canceled", "Cancelled"), ("cxl", "Cancelled"),
])
def test_outcome_labels(raw, expected):
    assert cleaning.normalise_label(raw, cleaning.OUTCOME_LOOKUP)[0] == expected


def test_date_formats_and_day_first_rule():
    assert cleaning.parse_date("2026-03-05") == dt.date(2026, 3, 5)
    assert cleaning.parse_date("05/03/2026") == dt.date(2026, 3, 5)      # day first
    assert cleaning.parse_date("5 Mar 2026") == dt.date(2026, 3, 5)
    assert cleaning.parse_date("") is None
    assert cleaning.parse_date("not a date") is None


def test_wait_buckets_cover_boundaries():
    assert cleaning.wait_bucket(0) == "0-3 days"
    assert cleaning.wait_bucket(3) == "0-3 days"
    assert cleaning.wait_bucket(4) == "4-7 days"
    assert cleaning.wait_bucket(14) == "8-14 days"
    assert cleaning.wait_bucket(15) == "15-30 days"
    assert cleaning.wait_bucket(200) == "31+ days"


def _write(path, header, rows):
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


@pytest.fixture
def mini(tmp_path):
    hdr = ["booking_id", "client_ref", "service_label", "request_date", "appointment_date", "status", "last_updated"]
    _write(tmp_path / "r.csv", hdr, [
        # B1 rescheduled: earlier row must lose to the later one
        ["B1", "C1", "Legal aid", "2026-03-02", "2026-03-10", "Scheduled", "2026-03-02 09:00"],
        ["B1", "C1", "Legal aid", "2026-03-02", "2026-03-20", "Confirmed", "2026-03-03 09:00"],
        # B2 exact duplicate
        ["B2", "C2", "food", "2026-03-02", "2026-03-04", "Confirmed", "2026-03-02 09:00"],
        ["B2", "C2", "food", "2026-03-02", "2026-03-04", "Confirmed", "2026-03-02 09:00"],
        # B3 appointment before request, B4 unmapped service and missing request date
        ["B3", "C3", "Housing", "2026-03-10", "2026-03-08", "Confirmed", "2026-03-10 09:00"],
        ["B4", "C4", "Misc", "", "2026-03-12", "Confirmed", "2026-03-10 09:00"],
    ])
    _write(tmp_path / "a.csv", ["booking_id", "outcome", "outcome_date"], [
        ["B1", "Attended", "2026-03-20"], ["B2", "NS", "2026-03-04"], ["B3", "", "2026-03-08"],
    ])
    _write(tmp_path / "c.csv", ["week_start", "service_label", "slots_available"], [
        ["2026-03-16", "Legal Aid", "4"], ["2026-03-16", "legal", "5"],           # duplicate -> last wins
    ])
    return cleaning.clean(tmp_path / "r.csv", tmp_path / "a.csv", tmp_path / "c.csv")


def test_repeated_ids_keep_latest_row(mini):
    b1 = next(r for r in mini.records if r["id"] == "B1")
    assert b1["appt"] == "2026-03-20" and b1["wait"] == 18 and b1["raw_rows"] == 2
    assert len(mini.records) == 4
    assert mini.raw_counts["raw_requests"] == 6


def test_flags_and_outcomes(mini):
    by = {r["id"]: r for r in mini.records}
    assert by["B2"]["outcome"] == "No-show" and by["B2"]["wait"] == 2
    assert "appointment before request" in by["B3"]["flags"] and by["B3"]["wait"] is None
    assert by["B3"]["outcome"] == "Unknown"
    assert "service label unmapped" in by["B4"]["flags"] and "missing request date" in by["B4"]["flags"]
    assert by["B4"]["outcome"] == "No record"


def test_capacity_duplicate_keeps_last_and_joins(mini):
    assert mini.capacity[("Legal Aid", dt.date(2026, 3, 16))] == 5
    b1 = next(r for r in mini.records if r["id"] == "B1")
    assert b1["slots"] == 5                                                # appt week of 2026-03-20 starts 03-16
    assert any(i["issue"] == "Duplicate capacity rows" and i["records"] == 1 for i in mini.issues)
