"""Restaurant rules: table lifecycle, queue allocation, alert routing.

Every function takes a database session and leaves the commit to the caller.
"""
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from .config import settings
from .models import (
    Alert, Bill, Camera, DiningTable, MenuItem, Order, OrderItem, QueueEntry, Session, StageEvent, Waiter, now,
)
from .waits import STAGES, TableForecast, as_range, minutes_until_ready, predict_waits

OCCUPIED = {"ordering", "dining", "finishing", "billing"}
ACTIVE_ALERT = ("open", "acknowledged")
PRIORITY = {"hand_raise": "high", "assistance": "high", "bill": "normal", "water": "normal",
            "new_order": "normal", "order_delay": "high", "check_table": "high"}
# These close when the order itself is dealt with, never by a tap on the alert.
ORDER_ALERTS = ("new_order", "order_delay")
IN_KITCHEN = ("queued", "preparing", "ready")


class RuleError(Exception):
    """The request breaks a restaurant rule. The message is shown to the user."""


# ---------------------------------------------------------------- tables


def current_session(db: Db, table_id: int) -> Session | None:
    return db.scalar(select(Session).where(Session.table_id == table_id, Session.ended_at.is_(None)))


def held_entry(db: Db, table_id: int) -> QueueEntry | None:
    return db.scalar(select(QueueEntry).where(QueueEntry.table_id == table_id, QueueEntry.status == "called"))


def _set_status(db: Db, table: DiningTable, status: str, source: str, session: Session | None) -> None:
    table.status, table.status_since = status, now()
    db.flush()
    db.add(StageEvent(table_id=table.id, session_id=session.id if session else None, status=status, source=source))


def start_session(db: Db, table: DiningTable, party_size: int, source: str) -> Session:
    if table.status != "ready":
        raise RuleError(f"{table.label} is not ready for guests.")
    entry = held_entry(db, table.id)
    if entry:
        entry.status, entry.seated_at = "seated", now()
        party_size = entry.party_size
    session = Session(table_id=table.id, party_size=max(1, party_size), source=source)
    db.add(session)
    _set_status(db, table, "ordering", source, session)
    return session


def end_session(db: Db, table: DiningTable, source: str) -> None:
    session = current_session(db, table.id)
    if session:
        session.ended_at = now()
    table.people = 0
    # The guests have gone, so nobody is waiting on their requests any more.
    for alert in db.scalars(select(Alert).where(Alert.table_id == table.id, Alert.status.in_(ACTIVE_ALERT))):
        alert.status, alert.closed_at = "resolved", now()
    if session:
        for order, item in session_items(db, session.id):
            if order.status == "placed":
                order.status = "rejected"
            if item.status != "delivered":
                item.status = "cancelled"
    _set_status(db, table, "cleaning", source, session)


def set_table_status(db: Db, table: DiningTable, status: str, party_size: int = 1) -> None:
    """A staff action. Only staff can mark a table ready again."""
    if status == table.status:
        return
    if status == "ready":
        if table.status != "cleaning":
            raise RuleError("A table must be cleaned before it is marked ready.")
        _set_status(db, table, "ready", "staff", None)
        allocate(db)
    elif status == "cleaning":
        if table.status not in OCCUPIED:
            raise RuleError(f"{table.label} has no guests to clear.")
        end_session(db, table, "staff")
    elif table.status == "ready":
        start_session(db, table, party_size, "staff")
        if status != "ordering":
            _set_status(db, table, status, "staff", current_session(db, table.id))
    elif table.status in OCCUPIED:
        _set_status(db, table, status, "staff", current_session(db, table.id))
    else:
        raise RuleError(f"{table.label} is still being cleaned.")


def on_occupancy(db: Db, table: DiningTable, people: int) -> None:
    """A debounced head count from the vision service."""
    if people > 0 and table.status == "ready":
        start_session(db, table, people, "camera")
    elif people == 0 and table.status in OCCUPIED:
        # Only end visits the camera has actually seen, so a blind camera
        # cannot clear a table that staff seated by hand.
        if table.people > 0:
            session = current_session(db, table.id)
            if session and has_open_order(db, session.id):
                # Too costly to get wrong: a person decides whether they left.
                raise_check(db, table)
            else:
                end_session(db, table, "camera")
    elif people > 0:
        for alert in db.scalars(
            select(Alert).where(
                Alert.table_id == table.id, Alert.kind == "check_table", Alert.status.in_(ACTIVE_ALERT)
            )
        ):
            _close_alert(db, alert.id)
    table.people = people


def raise_check(db: Db, table: DiningTable) -> None:
    active = select(Alert.id).where(
        Alert.table_id == table.id, Alert.kind == "check_table", Alert.status.in_(ACTIVE_ALERT)
    )
    if not db.scalar(active):
        _new_alert(db, table, "check_table", "camera", None)


# ----------------------------------------------------------------- queue


def forecasts(db: Db) -> list[TableForecast]:
    t0 = now()
    held = set(db.scalars(select(QueueEntry.table_id).where(QueueEntry.status == "called")))
    full_visit = sum(settings.stage_minutes.values())
    return [
        TableForecast(
            t.id,
            t.capacity,
            full_visit
            if t.id in held
            else minutes_until_ready(t.status, (t0 - t.status_since).total_seconds() / 60, settings.stage_minutes),
        )
        for t in db.scalars(select(DiningTable).order_by(DiningTable.id))
    ]


def waiting(db: Db) -> list[QueueEntry]:
    return list(db.scalars(select(QueueEntry).where(QueueEntry.status == "waiting").order_by(QueueEntry.id)))


def queue_waits(db: Db) -> dict[int, float | None]:
    entries = waiting(db)
    waits = predict_waits(forecasts(db), [e.party_size for e in entries], settings.stage_minutes)
    return {e.id: w for e, w in zip(entries, waits)}


def join_queue(db: Db, name: str, party_size: int) -> QueueEntry:
    largest = db.scalar(select(func.max(DiningTable.capacity))) or 0
    if party_size > largest:
        raise RuleError(f"Our largest table seats {largest}. Please ask the staff about joining tables.")
    entry = QueueEntry(name=name, party_size=party_size)
    db.add(entry)
    db.flush()
    entry.quoted_low, entry.quoted_high = as_range(queue_waits(db)[entry.id] or 0)
    allocate(db)
    return entry


def allocate(db: Db) -> None:
    """Call waiting parties, in order, to the smallest ready table that fits."""
    db.flush()
    held = set(db.scalars(select(QueueEntry.table_id).where(QueueEntry.status == "called")))
    ready = [t for t in db.scalars(select(DiningTable).where(DiningTable.status == "ready")) if t.id not in held]
    for entry in waiting(db):
        fits = [t for t in ready if t.capacity >= entry.party_size]
        if fits:
            table = min(fits, key=lambda t: (t.capacity, t.id))
            ready.remove(table)
            entry.status, entry.table_id, entry.called_at = "called", table.id, now()
    db.flush()


def close_entry(db: Db, entry: QueueEntry, status: str) -> None:
    if entry.status not in ("waiting", "called"):
        raise RuleError("This party has already left the queue.")
    entry.status, entry.table_id = status, None
    allocate(db)


def seat_entry(db: Db, entry: QueueEntry) -> None:
    if entry.status != "called":
        raise RuleError("This party's table is not ready yet.")
    start_session(db, db.get(DiningTable, entry.table_id), entry.party_size, "staff")


# ---------------------------------------------------------------- alerts


def pick_waiter(db: Db, section: str, exclude: int | None = None) -> Waiter | None:
    """The section's own waiter if available, otherwise the least busy one."""
    staff = [w for w in db.scalars(select(Waiter).where(Waiter.available)) if w.id != exclude]
    load = dict(
        db.execute(
            select(Alert.waiter_id, func.count()).where(Alert.status.in_(ACTIVE_ALERT)).group_by(Alert.waiter_id)
        ).all()
    )
    return min(staff, key=lambda w: (w.section != section, load.get(w.id, 0), w.id), default=None)


def raise_alert(
    db: Db, table: DiningTable, kind: str, source: str, confidence: float | None = None
) -> Alert | None:
    """Create an alert, or return the one already active for the same need."""
    active = db.scalar(
        select(Alert).where(Alert.table_id == table.id, Alert.kind == kind, Alert.status.in_(ACTIVE_ALERT))
    )
    if active:
        return active
    if source == "camera":
        if table.status not in OCCUPIED or (confidence or 0) < settings.gesture_min_confidence:
            return None
        recent = db.scalar(
            select(Alert.id).where(
                Alert.table_id == table.id,
                Alert.kind == kind,
                Alert.closed_at > now() - timedelta(seconds=settings.gesture_cooldown_s),
            )
        )
        if recent:
            return None
    return _new_alert(db, table, kind, source, confidence)


def _new_alert(db: Db, table: DiningTable, kind: str, source: str, confidence: float | None = None) -> Alert:
    waiter = pick_waiter(db, table.section)
    alert = Alert(
        table_id=table.id,
        kind=kind,
        source=source,
        priority=PRIORITY[kind],
        confidence=confidence,
        waiter_id=waiter.id if waiter else None,
        escalation=0 if waiter else 2,  # nobody on the floor: straight to the manager
    )
    db.add(alert)
    db.flush()
    return alert


def update_alert(db: Db, alert: Alert, action: str) -> None:
    if alert.status not in ACTIVE_ALERT:
        raise RuleError("This request is already closed.")
    if action == "acknowledge":
        if alert.status == "open":
            alert.status, alert.acknowledged_at = "acknowledged", now()
    elif alert.kind in ORDER_ALERTS:
        raise RuleError("This closes by itself once the order is confirmed or the dish is delivered.")
    else:
        alert.status = {"resolve": "resolved", "false_alarm": "false_alarm"}[action]
        alert.closed_at = now()


def escalate(db: Db) -> bool:
    """Move unanswered alerts to a backup waiter, then to the manager."""
    changed = False
    for alert in db.scalars(select(Alert).where(Alert.status.in_(ACTIVE_ALERT), Alert.escalation < 2)):
        late_dish = alert.kind == "order_delay"
        if alert.status == "acknowledged" and not late_dish:
            continue  # a late dish still goes to the manager until it is delivered
        backup_s, manager_s = settings.escalate_backup_s, settings.escalate_manager_s
        if late_dish:
            backup_s = settings.delay_repeat_min * settings.minute_s
            manager_s = settings.delay_manager_min * settings.minute_s
        age = (now() - alert.created_at).total_seconds()
        if age >= manager_s:
            alert.escalation, alert.priority, changed = 2, "high", True
        elif age >= backup_s and alert.escalation == 0 and alert.status == "open":
            # A late dish stays with its waiter and is only repeated.
            backup = None if late_dish else pick_waiter(db, "", exclude=alert.waiter_id)
            if backup:
                alert.waiter_id = backup.id
            alert.escalation, alert.priority, changed = 1, "high", True
            db.flush()
    return changed


# ---------------------------------------------------------------- orders


def session_items(db: Db, session_id: int) -> list[tuple[Order, OrderItem]]:
    rows = db.execute(
        select(Order, OrderItem)
        .join(OrderItem, OrderItem.order_id == Order.id)
        .where(Order.session_id == session_id)
        .order_by(OrderItem.id)
    )
    return [(order, item) for order, item in rows]


def _close_alert(db: Db, alert_id: int | None) -> None:
    alert = db.get(Alert, alert_id) if alert_id else None
    if alert and alert.status in ACTIVE_ALERT:
        alert.acknowledged_at = alert.acknowledged_at or now()
        alert.status, alert.closed_at = "resolved", now()


def is_paid(db: Db, session_id: int) -> bool:
    bill = db.get(Bill, session_id)
    return bill is not None and bill.paid_at is not None


def has_open_order(db: Db, session_id: int) -> bool:
    """Anything ordered and not yet both served and paid for."""
    live = any(i.status != "cancelled" and o.status != "rejected" for o, i in session_items(db, session_id))
    return live and not is_paid(db, session_id)


def place_order(db: Db, table: DiningTable, client_key: str, lines: list[tuple[int, int, str]]) -> Order:
    """A guest's request. Nothing is cooked or charged until a waiter confirms it."""
    session = current_session(db, table.id)
    if session is None:
        raise RuleError("This table is not in use yet. Please ask a member of staff.")
    existing = db.scalar(select(Order).where(Order.client_key == client_key))
    if existing:
        if existing.session_id != session.id:
            raise RuleError("Please refresh the page and order again.")
        return existing
    if is_paid(db, session.id):
        raise RuleError("The bill is already paid. Please ask a member of staff to order more.")
    order = Order(client_key=client_key, session_id=session.id)
    db.add(order)
    db.flush()
    for menu_id, qty, note in lines:
        dish = db.get(MenuItem, menu_id)
        if dish is None or not dish.available:
            raise RuleError(f"{dish.name if dish else 'A dish'} is not available right now.")
        db.add(
            OrderItem(
                order_id=order.id, menu_id=dish.id, name=dish.name, price=dish.price,
                qty=qty, note=note, target_min=dish.target_min,
            )
        )
    order.alert_id = _new_alert(db, table, "new_order", "customer").id
    return order


def _order_table(db: Db, order: Order) -> DiningTable:
    return db.get(DiningTable, db.get(Session, order.session_id).table_id)


def decide_order(db: Db, order: Order, accept: bool) -> None:
    if order.status != "placed":
        raise RuleError("This order has already been handled.")
    t0 = now()
    order.status = "confirmed" if accept else "rejected"
    order.confirmed_at = t0 if accept else None
    for item in db.scalars(select(OrderItem).where(OrderItem.order_id == order.id)):
        item.status = "queued" if accept else "cancelled"
        if accept:
            item.due_at = t0 + timedelta(seconds=item.target_min * settings.minute_s)
    _close_alert(db, order.alert_id)
    table = _order_table(db, order)
    if accept and table.status in ("finishing", "billing"):
        _set_status(db, table, "dining", "staff", current_session(db, table.id))


def move_item(db: Db, item: OrderItem, status: str) -> None:
    order = db.get(Order, item.order_id)
    if is_paid(db, order.session_id):
        raise RuleError("The bill is already paid.")
    # Staff may take a delivered dish off the bill, but not undo other steps.
    allowed = IN_KITCHEN + (("delivered",) if status == "cancelled" else ())
    steps = [*IN_KITCHEN, "delivered", "cancelled"]
    if item.status not in allowed or steps.index(status) <= steps.index(item.status):
        raise RuleError(f"{item.name} is already {item.status}.")
    item.status = status
    if status in ("delivered", "cancelled"):
        _close_alert(db, item.alert_id)
    if status == "delivered":
        item.delivered_at = now()
        table = _order_table(db, order)
        if table.status == "ordering":
            _set_status(db, table, "dining", "staff", current_session(db, table.id))


def revise_eta(item: OrderItem, minutes: int) -> None:
    if item.status not in IN_KITCHEN:
        raise RuleError(f"{item.name} is already {item.status}.")
    item.revised_due_at = now() + timedelta(seconds=minutes * settings.minute_s)


def watch_deadlines(db: Db) -> None:
    """Every late dish gets one alert, which stays until it is delivered."""
    late = db.scalars(
        select(OrderItem).where(
            OrderItem.status.in_(IN_KITCHEN), OrderItem.due_at <= now(), OrderItem.alert_id.is_(None)
        )
    )
    for item in list(late):
        table = _order_table(db, db.get(Order, item.order_id))
        item.alert_id = _new_alert(db, table, "order_delay", "system").id


# ----------------------------------------------------------------- bills


def bill_view(db: Db, session_id: int) -> dict:
    """The order ledger is the only source for a bill. The camera never adds a charge."""
    bill = db.get(Bill, session_id)
    items = [i for o, i in session_items(db, session_id) if o.status == "confirmed" and i.status != "cancelled"]
    subtotal = sum(i.price * i.qty for i in items)
    percent = bill.discount_percent if bill else 0
    discount = _percent(subtotal, percent)
    tax = _percent(subtotal - discount, settings.tax_percent)
    return {
        "session_id": session_id,
        "lines": [{"id": i.id, "name": i.name, "qty": i.qty, "price": i.price, "status": i.status} for i in items],
        "subtotal": subtotal, "discount_percent": percent, "discount": discount,
        "tax_percent": settings.tax_percent, "tax": tax,
        "total": bill.total if bill and bill.paid_at else subtotal - discount + tax,
        "paid": bill is not None and bill.paid_at is not None,
        "method": bill.method if bill else None,
        "unserved": sum(i.status != "delivered" for i in items),
    }


def _percent(amount: int, percent: float) -> int:
    """Paise, rounded half up."""
    return int((Decimal(amount) * Decimal(str(percent)) / 100).quantize(Decimal(1), ROUND_HALF_UP))


def _open_bill(db: Db, session_id: int) -> Bill:
    bill = db.get(Bill, session_id)
    if bill is None:
        bill = Bill(session_id=session_id, discount_percent=0)
        db.add(bill)
    if bill.paid_at:
        raise RuleError("This bill is already paid.")
    return bill


def set_discount(db: Db, session_id: int, percent: int) -> None:
    _open_bill(db, session_id).discount_percent = percent


def pay_bill(db: Db, session_id: int, method: str, expected_total: int) -> None:
    """Records a payment the staff have taken. No money moves through DineFlow."""
    bill = _open_bill(db, session_id)
    view = bill_view(db, session_id)
    if any(o.status == "placed" for o, _ in session_items(db, session_id)):
        raise RuleError("An order is still waiting to be confirmed.")
    if view["unserved"]:
        raise RuleError("Some dishes are not served yet. Deliver or cancel them first.")
    if not view["lines"]:
        raise RuleError("There is nothing on this bill.")
    if view["total"] != expected_total:
        raise RuleError("The bill has changed. Check the new total and try again.")
    bill.total, bill.method, bill.paid_at = view["total"], method, now()


# ----------------------------------------------------------------- views


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def table_view(t: DiningTable) -> dict:
    return {
        "id": t.id, "label": t.label, "capacity": t.capacity, "section": t.section,
        "status": t.status, "status_since": _iso(t.status_since), "people": t.people,
    }


def entry_view(db: Db, e: QueueEntry, waits: dict[int, float | None]) -> dict:
    low, high = as_range(waits.get(e.id) or 0)
    ahead = list(waits).index(e.id) if e.id in waits else 0
    table = db.get(DiningTable, e.table_id) if e.table_id else None
    return {
        "name": e.name, "party_size": e.party_size, "status": e.status, "ahead": ahead,
        "wait_low": low, "wait_high": high, "table": table.label if table else None,
        "joined_at": _iso(e.joined_at), "called_at": _iso(e.called_at),
    }


def metrics(db: Db, tables: list[DiningTable]) -> dict:
    midnight = datetime.now().astimezone().replace(hour=0, minute=0, second=0, microsecond=0)
    alerts = list(db.scalars(select(Alert).where(Alert.created_at >= midnight)))
    responses = sorted((a.acknowledged_at - a.created_at).total_seconds() for a in alerts if a.acknowledged_at)
    judged = [a for a in alerts if a.kind == "hand_raise" and a.status in ("resolved", "false_alarm")]
    visits = list(db.scalars(select(Session).where(Session.started_at >= midnight)))
    done = [(s.ended_at - s.started_at).total_seconds() / 60 for s in visits if s.ended_at]
    served = list(db.scalars(select(OrderItem).where(OrderItem.delivered_at >= midnight)))
    return {
        "occupied": sum(t.status in OCCUPIED for t in tables),
        "tables": len(tables),
        "visits_today": len(visits),
        "avg_visit_min": round(sum(done) / len(done), 1) if done else None,
        "median_response_s": round(responses[len(responses) // 2]) if responses else None,
        "alerts_today": len(alerts),
        "revenue_today": db.scalar(select(func.sum(Bill.total)).where(Bill.paid_at >= midnight)) or 0,
        "dishes_delivered": len(served),
        "dishes_late": sum(i.delivered_at > i.due_at for i in served),
        "camera_alerts_judged": len(judged),
        "camera_alerts_false": sum(a.status == "false_alarm" for a in judged),
    }


def item_view(i: OrderItem) -> dict:
    return {
        "id": i.id, "name": i.name, "qty": i.qty, "note": i.note, "status": i.status, "target_min": i.target_min,
        "due_at": _iso(i.due_at), "revised_due_at": _iso(i.revised_due_at),
    }


def kitchen_view(db: Db, labels: dict[int, str]) -> list[dict]:
    rows = db.execute(
        select(OrderItem, Order, Session.table_id)
        .join(Order, OrderItem.order_id == Order.id)
        .join(Session, Order.session_id == Session.id)
        .where(OrderItem.status.in_((*IN_KITCHEN, "placed")), Session.ended_at.is_(None))
        .order_by(OrderItem.due_at, OrderItem.id)
    )
    return [
        item_view(i) | {"table": labels[table_id], "order_id": o.id, "alert_id": i.alert_id or o.alert_id}
        for i, o, table_id in rows
    ]


def unpaid_view(db: Db, labels: dict[int, str]) -> list[dict]:
    """Visits that ended with money owed, for example when guests just left."""
    ended = db.scalars(
        select(Session)
        .join(Order, Order.session_id == Session.id)
        .outerjoin(Bill, Bill.session_id == Session.id)
        .where(Session.ended_at.is_not(None), Order.status == "confirmed", Bill.paid_at.is_(None))
        .distinct()
    )
    bills = [(s, bill_view(db, s.id)) for s in ended]
    return [
        {"session_id": s.id, "table": labels[s.table_id], "ended_at": _iso(s.ended_at), "total": b["total"]}
        for s, b in bills
        if b["total"]
    ]


def guest_view(db: Db, table: DiningTable) -> dict:
    session = current_session(db, table.id)
    active = db.scalars(
        select(Alert).where(
            Alert.table_id == table.id,
            Alert.kind.in_(("assistance", "water", "bill")),
            Alert.status.in_(ACTIVE_ALERT),
        )
    )
    return {
        "label": table.label,
        "status": table.status,
        "server_time": _iso(now()),
        "requests": {a.kind: a.status for a in active},
        "items": [item_view(i) for _, i in session_items(db, session.id)] if session else [],
        "bill": bill_view(db, session.id) if session else None,
    }


def snapshot(db: Db) -> dict:
    """Everything the staff screens show."""
    tables = list(db.scalars(select(DiningTable).order_by(DiningTable.id)))
    labels = {t.id: t.label for t in tables}
    waits = queue_waits(db)
    forecast = {f.id: f.free_in for f in forecasts(db)}
    held = {e.table_id: e for e in db.scalars(select(QueueEntry).where(QueueEntry.status == "called"))}
    queue = [*sorted(held.values(), key=lambda e: e.id), *waiting(db)]
    sessions = dict(
        db.execute(select(Session.table_id, Session.id).where(Session.ended_at.is_(None))).all()
    )
    hold = timedelta(minutes=settings.hold_minutes)
    alerts = db.scalars(select(Alert).where(Alert.status.in_(ACTIVE_ALERT)).order_by(Alert.id))
    return {
        "server_time": _iso(now()),
        "tables": [
            table_view(t) | {
                "code": t.code,
                "free_in": round(forecast[t.id]),
                "session_id": sessions.get(t.id),
                "held_for": held[t.id].name if t.id in held else None,
            }
            for t in tables
        ],
        "queue": [
            entry_view(db, e, waits) | {
                "token": e.token,
                "hold_expired": e.called_at is not None and now() - e.called_at > hold,
            }
            for e in queue
        ],
        "alerts": [
            {
                "id": a.id, "table": labels[a.table_id], "kind": a.kind, "source": a.source,
                "priority": a.priority, "status": a.status, "waiter_id": a.waiter_id,
                "escalation": a.escalation, "confidence": a.confidence, "created_at": _iso(a.created_at),
            }
            for a in alerts
        ],
        "dishes": kitchen_view(db, labels),
        "unpaid": unpaid_view(db, labels),
        "due_soon_s": settings.due_soon_min * settings.minute_s,
        "waiters": [
            {"id": w.id, "name": w.name, "section": w.section, "available": w.available}
            for w in db.scalars(select(Waiter).order_by(Waiter.id))
        ],
        "cameras": [
            {"id": c.id, "online": (now() - c.last_seen).total_seconds() < settings.camera_timeout_s}
            for c in db.scalars(
                # A camera silent for half a day was removed, not broken.
                select(Camera).where(Camera.last_seen > now() - timedelta(hours=12)).order_by(Camera.id)
            )
        ],
        "metrics": metrics(db, tables),
    }
