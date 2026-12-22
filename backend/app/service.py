"""Restaurant rules: table lifecycle, queue allocation, alert routing.

Every function takes a database session and leaves the commit to the caller.
"""
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session as Db

from .config import settings
from .models import Alert, Camera, DiningTable, QueueEntry, Session, StageEvent, Waiter, now
from .waits import STAGES, TableForecast, as_range, minutes_until_ready, predict_waits

OCCUPIED = {"ordering", "dining", "finishing", "billing"}
ACTIVE_ALERT = ("open", "acknowledged")
PRIORITY = {"hand_raise": "high", "assistance": "high", "bill": "normal", "water": "normal"}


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
            end_session(db, table, "camera")
    table.people = people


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
    else:
        alert.status = {"resolve": "resolved", "false_alarm": "false_alarm"}[action]
        alert.closed_at = now()


def escalate(db: Db) -> bool:
    """Move unanswered alerts to a backup waiter, then to the manager."""
    changed = False
    for alert in db.scalars(select(Alert).where(Alert.status == "open", Alert.escalation < 2)):
        age = (now() - alert.created_at).total_seconds()
        if age >= settings.escalate_manager_s:
            alert.escalation, alert.priority, changed = 2, "high", True
        elif age >= settings.escalate_backup_s and alert.escalation == 0:
            backup = pick_waiter(db, "", exclude=alert.waiter_id)
            if backup:
                alert.waiter_id = backup.id
            alert.escalation, alert.priority, changed = 1, "high", True
            db.flush()
    return changed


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
    judged = [a for a in alerts if a.source == "camera" and a.status in ("resolved", "false_alarm")]
    visits = list(db.scalars(select(Session).where(Session.started_at >= midnight)))
    done = [(s.ended_at - s.started_at).total_seconds() / 60 for s in visits if s.ended_at]
    return {
        "occupied": sum(t.status in OCCUPIED for t in tables),
        "tables": len(tables),
        "visits_today": len(visits),
        "avg_visit_min": round(sum(done) / len(done), 1) if done else None,
        "median_response_s": round(responses[len(responses) // 2]) if responses else None,
        "alerts_today": len(alerts),
        "camera_alerts_judged": len(judged),
        "camera_alerts_false": sum(a.status == "false_alarm" for a in judged),
    }


def snapshot(db: Db) -> dict:
    """Everything the staff screens show."""
    tables = list(db.scalars(select(DiningTable).order_by(DiningTable.id)))
    labels = {t.id: t.label for t in tables}
    waits = queue_waits(db)
    forecast = {f.id: f.free_in for f in forecasts(db)}
    held = {e.table_id: e for e in db.scalars(select(QueueEntry).where(QueueEntry.status == "called"))}
    queue = [*sorted(held.values(), key=lambda e: e.id), *waiting(db)]
    hold = timedelta(minutes=settings.hold_minutes)
    alerts = db.scalars(select(Alert).where(Alert.status.in_(ACTIVE_ALERT)).order_by(Alert.id))
    return {
        "server_time": _iso(now()),
        "tables": [
            table_view(t) | {
                "code": t.code,
                "free_in": round(forecast[t.id]),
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
