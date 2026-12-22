import os
import tempfile
from datetime import timedelta

os.environ["DATABASE_URL"] = f"sqlite:///{tempfile.mkdtemp()}/test.db"

import pytest
from fastapi.testclient import TestClient

from app import service
from app.db import SessionLocal, engine, init_db
from app.main import app
from app.models import Alert, Base
from app.waits import TableForecast, as_range, minutes_until_ready, predict_waits

KEY = {"X-Vision-Key": "dev-vision-key"}
STAGE = {"ordering": 10, "dining": 25, "finishing": 5, "billing": 5, "cleaning": 4}


@pytest.fixture
def api():
    Base.metadata.drop_all(engine)
    init_db()
    # No context manager: the background ticker stays off, tests call it directly.
    return TestClient(app)


def see(api, table, people=0, type="occupancy", confidence=0.9):
    r = api.post(
        "/api/vision/events",
        headers=KEY,
        json={"camera": "cam", "events": [{"type": type, "table": table, "people": people, "confidence": confidence}]},
    )
    assert r.status_code == 200
    return r.json()


def state(api):
    return api.get("/api/state").json()


def table(api, label):
    return next(t for t in state(api)["tables"] if t["label"] == label)


def set_status(api, label, status):
    return api.post(f"/api/tables/{table(api, label)['id']}/status", json={"status": status})


def fill(api):
    for t in state(api)["tables"]:
        see(api, t["label"], 2)


# --- wait prediction


def test_billing_table_frees_before_ordering_table():
    assert minutes_until_ready("billing", 3, STAGE) == 6
    assert minutes_until_ready("ordering", 0, STAGE) == 49
    assert minutes_until_ready("ready", 99, STAGE) == 0


def test_overrunning_stage_is_never_free_now():
    assert minutes_until_ready("cleaning", 60, STAGE) > 0


def test_waits_respect_capacity_and_queue_order():
    tables = [TableForecast(1, 2, 5), TableForecast(2, 6, 20)]
    assert predict_waits(tables, [4, 2, 2, 9], STAGE) == [20, 5, 5 + 49, None]


def test_range_contains_estimate():
    for m in range(1, 120):
        low, high = as_range(m)
        assert low <= m <= high and low < high


# --- table lifecycle


def test_camera_runs_a_visit_but_only_staff_mark_ready(api):
    see(api, "T03", 3)
    assert table(api, "T03")["status"] == "ordering"
    assert set_status(api, "T03", "ready").status_code == 409
    see(api, "T03", 0)
    assert table(api, "T03")["status"] == "cleaning"
    see(api, "T03", 1)  # the person wiping the table is not a new party
    assert table(api, "T03")["status"] == "cleaning"
    assert set_status(api, "T03", "ready").status_code == 200
    assert table(api, "T03")["status"] == "ready"


def test_blind_camera_does_not_clear_staff_seated_table(api):
    set_status(api, "T01", "ordering")
    see(api, "T01", 0)
    assert table(api, "T01")["status"] == "ordering"


# --- queue


def test_queue_calls_next_fitting_party_when_table_ready(api):
    fill(api)
    big = api.post("/api/queue", json={"name": "Big", "party_size": 6}).json()
    small = api.post("/api/queue", json={"name": "Small", "party_size": 2}).json()
    assert big["status"] == small["status"] == "waiting"
    assert small["wait_high"] > 0
    see(api, "T01", 0)
    set_status(api, "T01", "ready")  # seats 2
    status = lambda q: api.get(f"/api/queue/{q['token']}").json()
    assert status(big)["status"] == "waiting"
    assert (status(small)["status"], status(small)["table"]) == ("called", "T01")
    assert table(api, "T01")["held_for"] == "Small"
    assert api.post(f"/api/queue/{small['token']}/seat").status_code == 200
    assert status(small)["status"] == "seated"
    assert table(api, "T01")["status"] == "ordering"


def test_two_parties_never_get_the_same_table(api):
    called = [api.post("/api/queue", json={"name": str(i), "party_size": 2}).json() for i in range(14)]
    tables = [c["table"] for c in called if c["table"]]
    assert len(tables) == len(set(tables)) == 12
    assert [c["status"] for c in called[12:]] == ["waiting", "waiting"]


def test_leaving_releases_the_held_table(api):
    first = api.post("/api/queue", json={"name": "A", "party_size": 8}).json()
    second = api.post("/api/queue", json={"name": "B", "party_size": 8}).json()
    assert (first["table"], second["table"]) == ("T12", None)
    assert api.delete(f"/api/queue/{first['token']}").status_code == 204
    assert api.get(f"/api/queue/{second['token']}").json()["table"] == "T12"
    assert api.delete(f"/api/queue/{first['token']}").status_code == 409


def test_party_too_large_is_told_why(api):
    r = api.post("/api/queue", json={"name": "Wedding", "party_size": 20})
    assert r.status_code == 409 and "largest table seats 8" in r.json()["detail"]


# --- alerts


def test_hand_raise_goes_once_to_section_waiter(api):
    see(api, "T06", 2)
    for _ in range(3):
        see(api, "T06", type="hand_raise")
    alerts = state(api)["alerts"]
    assert len(alerts) == 1
    assert (alerts[0]["table"], alerts[0]["waiter_id"]) == ("T06", 2)


def test_weak_or_empty_table_gestures_are_ignored(api):
    see(api, "T06", type="hand_raise")
    see(api, "T05", 2)
    see(api, "T05", type="hand_raise", confidence=0.3)
    assert state(api)["alerts"] == []


def test_false_alarm_is_counted_and_cools_down(api):
    see(api, "T06", 2)
    see(api, "T06", type="hand_raise")
    api.post(f"/api/alerts/{state(api)['alerts'][0]['id']}/false_alarm")
    see(api, "T06", type="hand_raise")
    s = state(api)
    assert s["alerts"] == [] and s["metrics"]["camera_alerts_false"] == 1


def test_unanswered_alert_escalates_to_backup_then_manager(api):
    see(api, "T01", 2)
    see(api, "T01", type="hand_raise")

    def age(seconds):
        with SessionLocal() as db:
            a = db.query(Alert).one()
            a.created_at -= timedelta(seconds=seconds)
            db.commit()
            service.escalate(db)
            db.commit()
        return state(api)["alerts"][0]

    assert age(0)["escalation"] == 0
    backup = age(61)
    assert backup["escalation"] == 1 and backup["waiter_id"] != 1
    assert age(120)["escalation"] == 2


def test_unavailable_waiter_is_skipped(api):
    api.patch("/api/waiters/1", json={"available": False})
    see(api, "T01", 2)
    see(api, "T01", type="hand_raise")
    assert state(api)["alerts"][0]["waiter_id"] in (2, 3)


def test_customer_can_ask_for_bill_from_table_code(api):
    code = table(api, "T02")["code"]
    assert api.post(f"/api/t/{code}/assist", json={"kind": "bill"}).status_code == 409
    see(api, "T02", 2)
    assert api.post(f"/api/t/{code}/assist", json={"kind": "bill"}).status_code == 201
    assert api.get(f"/api/t/{code}").json()["requests"] == {"bill": "open"}


# --- access


def test_vision_needs_key_and_reports_unknown_tables(api):
    assert api.post("/api/vision/events", json={"camera": "x", "events": []}).status_code == 401
    assert see(api, "T99", 1)["unknown_tables"] == ["T99"]


def test_websocket_pushes_changes(api):
    with api.websocket_connect("/ws") as ws:
        assert ws.receive_json()["metrics"]["occupied"] == 0
        see(api, "T01", 2)
        assert ws.receive_json()["metrics"]["occupied"] == 1
