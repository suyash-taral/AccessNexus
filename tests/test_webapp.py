import pytest

pytest.importorskip("flask")

from access import generate  # noqa: E402
from access.webapp import create_app  # noqa: E402


@pytest.fixture
def client(tmp_path):
    generate.generate(tmp_path / "data", n_bookings=120, seed=3)
    app = create_app(tmp_path / "data", tmp_path / "out")
    return app.test_client(), tmp_path


def body(**over):
    b = dict(service="Housing Support", client_ref="C0500", request_date="2026-04-01", appointment_date="2026-04-15")
    b.update(over)
    return b


def test_index_is_live_and_has_form(client):
    c, _ = client
    html = c.get("/").get_data(as_text=True)
    assert '"live":true' in html and 'id="addForm"' in html


def test_post_adds_and_refreshes_everything(client):
    c, tmp = client
    before = c.get("/api/summary").get_json()["overall"]["bookings"]
    r = c.post("/api/appointments", json=body())
    assert r.status_code == 201
    created = r.get_json()
    assert created["booking_id"] == "BK-00121" and created["wait_days"] == 14
    assert c.get("/api/summary").get_json()["overall"]["bookings"] == before + 1
    assert '"id":"BK-00121"' in c.get("/").get_data(as_text=True)               # dashboard shows the new record
    assert '"id":"BK-00121"' in (tmp / "out" / "dashboard.html").read_text()      # static copy kept in sync


def test_post_validation_errors_return_400(client):
    c, _ = client
    r = c.post("/api/appointments", json=body(appointment_date="2026-03-01"))
    assert r.status_code == 400 and "before the request" in r.get_json()["error"]
    assert c.post("/api/appointments", data="not json", content_type="text/plain").status_code == 400


def test_far_future_week_warns_about_missing_capacity(client):
    c, _ = client
    r = c.post("/api/appointments", json=body(request_date="2026-12-01", appointment_date="2026-12-20"))
    assert r.status_code == 201 and r.get_json()["warnings"]


def test_record_outcome_endpoint(client):
    c, _ = client
    bid = c.post("/api/appointments", json=body()).get_json()["booking_id"]
    assert c.post(f"/api/appointments/{bid}/outcome", json={"outcome": "Attended"}).status_code == 200
    assert c.post("/api/appointments/BK-99999/outcome", json={"outcome": "Attended"}).status_code == 404
    assert c.post(f"/api/appointments/{bid}/outcome", json={"outcome": "Bogus"}).status_code == 400
