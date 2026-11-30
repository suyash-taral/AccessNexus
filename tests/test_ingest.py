import csv

import pytest

from access import cleaning, config, generate, ingest, metrics


@pytest.fixture
def data(tmp_path):
    generate.generate(tmp_path, n_bookings=120, seed=3)
    return tmp_path


def good(**over):
    p = dict(service="Legal Aid", client_ref="C0999", request_date="2026-03-02", appointment_date="2026-03-20")
    p.update(over)
    return p


def clean(data):
    return cleaning.clean(data / "requests.csv", data / "attendance.csv", data / "capacity.csv")


def test_add_assigns_next_id_and_wait(data):
    before = len(clean(data).records)
    out = ingest.add_appointment(data, good())
    assert out["booking_id"] == "BK-00121" and out["wait_days"] == 18
    res = clean(data)
    assert len(res.records) == before + 1
    rec = next(r for r in res.records if r["id"] == "BK-00121")
    assert rec["service"] == "Legal Aid" and rec["wait"] == 18 and rec["outcome"] == "Scheduled"
    assert "no attendance record" not in rec["flags"]          # scheduled is not a data gap


def test_ids_keep_increasing(data):
    a = ingest.add_appointment(data, good())["booking_id"]
    b = ingest.add_appointment(data, good(client_ref="C1000"))["booking_id"]
    assert (a, b) == ("BK-00121", "BK-00122")


@pytest.mark.parametrize("override,fragment", [
    (dict(service="Plumbing"), "listed services"),
    (dict(service=""), "listed services"),
    (dict(client_ref=""), "Client reference"),
    (dict(client_ref="bad ref!"), "Client reference"),
    (dict(request_date="not a date"), "Request date"),
    (dict(appointment_date=""), "Appointment date"),
    (dict(appointment_date="2026-03-01"), "before the request"),
    (dict(appointment_date="2028-03-20"), "more than a year"),
    (dict(outcome="Maybe"), "Outcome"),
])
def test_validation_rejects_bad_input_and_writes_nothing(data, override, fragment):
    size = (data / "requests.csv").stat().st_size
    with pytest.raises(ingest.ValidationError, match=fragment):
        ingest.add_appointment(data, good(**override))
    assert (data / "requests.csv").stat().st_size == size


def test_recorded_outcome_on_creation_counts_in_rates(data):
    before = metrics.compute(clean(data).records, clean(data).capacity)["overall"]["no_show"]
    ingest.add_appointment(data, good(outcome="No-show"))
    res = clean(data)
    assert next(r for r in res.records if r["id"] == "BK-00121")["outcome"] == "No-show"
    assert metrics.compute(res.records, res.capacity)["overall"]["no_show"] == before + 1


def test_scheduled_holds_a_slot_but_is_not_in_rate_denominators(data):
    base = clean(data)
    m0 = metrics.compute(base.records, base.capacity)["overall"]
    ingest.add_appointment(data, good(request_date="2026-03-02", appointment_date="2026-03-10"))
    res = clean(data)
    m1 = metrics.compute(res.records, res.capacity)["overall"]
    assert m1["known_outcomes"] == m0["known_outcomes"]
    assert m1["slots_used"] == m0["slots_used"] + 1


def test_record_outcome_updates_scheduled_booking(data):
    bid = ingest.add_appointment(data, good())["booking_id"]
    ingest.record_outcome(data, bid, "Attended")
    assert next(r for r in clean(data).records if r["id"] == bid)["outcome"] == "Attended"
    ingest.record_outcome(data, bid, "No-show")                      # correction: latest row wins
    assert next(r for r in clean(data).records if r["id"] == bid)["outcome"] == "No-show"


def test_record_outcome_errors(data):
    with pytest.raises(LookupError):
        ingest.record_outcome(data, "BK-99999", "Attended")
    with pytest.raises(ingest.ValidationError):
        ingest.record_outcome(data, "BK-00001", "Scheduled")


def test_append_survives_a_file_without_trailing_newline(tmp_path):
    p = tmp_path / "x.csv"
    p.write_bytes(b"a,b\r\n1,2")                                   # no final newline
    ingest._append(p, ["3", "4"])
    rows = list(csv.reader(open(p, newline="")))
    assert rows == [["a", "b"], ["1", "2"], ["3", "4"]]
