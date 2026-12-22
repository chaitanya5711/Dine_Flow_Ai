from datetime import timedelta

import pytest
from test_api import api, see, set_status, state, table  # noqa: F401  (api is a fixture)

from app import service
from app.config import settings
from app.db import SessionLocal
from app.models import Alert, OrderItem


@pytest.fixture
def guest(api):
    see(api, "T03", 3)
    code = table(api, "T03")["code"]
    menu = {m["name"]: m["id"] for m in api.get("/api/menu").json()}

    def order(*dishes, key="key-00001"):
        items = [{"menu_id": menu[n], "qty": q} for n, q in dishes]
        return api.post(f"/api/t/{code}/orders", json={"client_key": key, "items": items})

    order.code = code
    order.view = lambda: api.get(f"/api/t/{code}").json()
    return order


def confirmed(api, guest, *dishes, key="key-00001"):
    r = guest(*dishes, key=key)
    assert r.status_code == 201
    assert api.post(f"/api/orders/{r.json()['id']}/confirm").status_code == 200
    return [d for d in state(api)["dishes"] if d["order_id"] == r.json()["id"]]


def move(api, dish, status):
    return api.post(f"/api/dishes/{dish['id']}/{status}")


def pay(api, guest, total=None):
    bill = guest.view()["bill"]
    return api.post(f"/api/bills/{bill['session_id']}/pay",
                    json={"method": "upi", "total": bill["total"] if total is None else total})


def pass_time(minutes):
    """Move every deadline and alert into the past, then run the background check."""
    with SessionLocal() as db:
        for i in db.query(OrderItem).filter(OrderItem.due_at.is_not(None)):
            i.due_at -= timedelta(minutes=minutes)
        for a in db.query(Alert):
            a.created_at -= timedelta(minutes=minutes)
        service.watch_deadlines(db)
        service.escalate(db)
        db.commit()


def test_nothing_is_cooked_or_charged_before_a_waiter_confirms(api, guest):
    guest(("Chicken starter", 2))
    view = guest.view()
    assert view["items"][0]["status"] == "placed" and view["items"][0]["due_at"] is None
    assert view["bill"]["total"] == 0
    alert = state(api)["alerts"][0]
    assert (alert["kind"], alert["waiter_id"]) == ("new_order", 1)
    assert api.post(f"/api/alerts/{alert['id']}/resolve").status_code == 409


def test_repeated_tap_is_one_order(api, guest):
    assert guest(("Raita", 1)).json()["id"] == guest(("Raita", 1)).json()["id"]
    assert len(guest.view()["items"]) == 1


def test_rejected_order_is_not_billed(api, guest):
    oid = guest(("Raita", 1)).json()["id"]
    api.post(f"/api/orders/{oid}/reject")
    assert guest.view()["bill"]["total"] == 0
    assert api.post(f"/api/orders/{oid}/confirm").status_code == 409
    assert state(api)["alerts"] == []


def test_unavailable_dish_and_empty_table_are_refused(api, guest):
    raita = next(m for m in api.get("/api/menu").json() if m["name"] == "Raita")
    api.patch(f"/api/menu/{raita['id']}", json={"available": False})
    r = guest(("Raita", 1))
    assert r.status_code == 409 and "Raita" in r.json()["detail"]
    assert guest.view()["items"] == []
    code = table(api, "T05")["code"]
    body = {"client_key": "key-00009", "items": [{"menu_id": 1, "qty": 1}]}
    assert api.post(f"/api/t/{code}/orders", json=body).status_code == 409


def test_late_dish_goes_to_waiter_then_manager_until_delivered(api, guest):
    dish = confirmed(api, guest, ("Chicken starter", 1))[0]
    pass_time(9)
    assert state(api)["alerts"] == []
    pass_time(1.5)
    alert = state(api)["alerts"][0]
    assert (alert["kind"], alert["waiter_id"], alert["escalation"]) == ("order_delay", 1, 0)
    pass_time(2.5)
    alert = state(api)["alerts"][0]
    assert (alert["waiter_id"], alert["escalation"]) == (1, 1)  # reminded, not handed over
    api.post(f"/api/alerts/{alert['id']}/acknowledge")
    pass_time(3)
    assert state(api)["alerts"][0]["escalation"] == 2  # acknowledged is not delivered
    assert api.post(f"/api/alerts/{alert['id']}/resolve").status_code == 409
    assert move(api, dish, "delivered").status_code == 200
    s = state(api)
    assert s["alerts"] == [] and (s["metrics"]["dishes_late"], s["metrics"]["dishes_delivered"]) == (1, 1)


def test_dishes_are_tracked_one_by_one(api, guest):
    confirmed(api, guest, ("Bottled water", 1), ("Chicken biryani", 1))
    pass_time(4)
    assert len(state(api)["alerts"]) == 1


def test_revised_time_reaches_the_guest(api, guest):
    dish = confirmed(api, guest, ("Raita", 1))[0]
    api.post(f"/api/dishes/{dish['id']}/eta", json={"minutes": 5})
    assert guest.view()["items"][0]["revised_due_at"]


def test_dish_steps_cannot_go_backwards(api, guest):
    dish = confirmed(api, guest, ("Raita", 1))[0]
    move(api, dish, "ready")
    assert move(api, dish, "preparing").status_code == 409
    assert move(api, dish, "delivered").status_code == 200
    assert move(api, dish, "delivered").status_code == 409
    assert table(api, "T03")["status"] == "dining"


def test_bill_arithmetic(api, guest):
    for d in confirmed(api, guest, ("Butter naan", 3), ("Dal tadka", 1)):
        move(api, d, "delivered")
    bill = guest.view()["bill"]
    assert (bill["subtotal"], bill["tax"], bill["total"]) == (37500, 1875, 39375)
    bill = api.post(f"/api/bills/{bill['session_id']}/discount", json={"percent": 10}).json()
    assert (bill["discount"], bill["tax"], bill["total"]) == (3750, 1688, 35438)  # 1687.5 rounds up


def test_payment_rules(api, guest):
    dish = confirmed(api, guest, ("Raita", 1))[0]
    assert pay(api, guest).status_code == 409  # not served yet
    move(api, dish, "delivered")
    assert pay(api, guest, total=1).status_code == 409  # screen was out of date
    assert pay(api, guest).status_code == 200
    assert pay(api, guest).status_code == 409  # not twice
    assert move(api, dish, "cancelled").status_code == 409
    assert guest(("Raita", 1), key="key-00002").status_code == 409
    assert state(api)["metrics"]["revenue_today"] == 7350


def test_price_change_does_not_touch_an_open_bill(api, guest):
    confirmed(api, guest, ("Raita", 1))
    with SessionLocal() as db:
        db.execute(service.MenuItem.__table__.update().values(price=99900))
        db.commit()
    assert guest.view()["bill"]["subtotal"] == 7000


def test_leaving_without_paying_is_kept_for_the_manager(api, guest):
    served, waiting = confirmed(api, guest, ("Raita", 1), ("Salan", 1))
    move(api, served, "delivered")
    set_status(api, "T03", "cleaning")
    s = state(api)
    assert s["dishes"] == []
    assert [(u["table"], u["total"]) for u in s["unpaid"]] == [("T03", 7350)]
    set_status(api, "T03", "ready")
    see(api, "T03", 2)
    assert guest.view()["items"] == []  # the next guests never see the last order
    r = api.post(f"/api/bills/{s['unpaid'][0]['session_id']}/pay", json={"method": "cash", "total": 7350})
    assert r.status_code == 200 and state(api)["unpaid"] == []


def test_camera_never_closes_a_table_that_owes_money(api, guest):
    dish = confirmed(api, guest, ("Raita", 1))[0]
    see(api, "T03", 0)
    see(api, "T03", 0)
    assert table(api, "T03")["status"] == "ordering"
    assert [a["kind"] for a in state(api)["alerts"]] == ["check_table"]
    see(api, "T03", 3)  # they were only outside
    assert state(api)["alerts"] == []
    move(api, dish, "delivered")
    pay(api, guest)
    see(api, "T03", 0)
    assert table(api, "T03")["status"] == "cleaning"


def test_asking_for_the_bill_moves_the_table_and_ordering_moves_it_back(api, guest):
    api.post(f"/api/t/{guest.code}/assist", json={"kind": "bill"})
    assert table(api, "T03")["status"] == "billing"
    confirmed(api, guest, ("Gulab jamun", 1))
    assert table(api, "T03")["status"] == "dining"


def test_demo_speed_shortens_deadlines(api, guest, monkeypatch):
    monkeypatch.setattr(settings, "minute_s", 0.0)
    confirmed(api, guest, ("Chicken biryani", 1))
    pass_time(0)
    assert state(api)["alerts"][0]["kind"] == "order_delay"
