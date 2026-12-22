"""DineFlow API: REST for actions, one WebSocket for live staff screens.

Handlers are `async def` and never await in the middle of a change, so requests
run one at a time and two of them cannot grab the same table. That holds for a
single worker process; use row locks before running several.
"""
import asyncio
import secrets
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.orm import Session as Db

from . import service
from .config import settings
from .db import SessionLocal, init_db
from .models import Alert, Camera, DiningTable, MenuItem, Order, OrderItem, QueueEntry, Session, Waiter, now

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


class Hub:
    """Sends the current snapshot to every connected staff screen."""

    def __init__(self) -> None:
        self.clients: set[WebSocket] = set()

    async def publish(self) -> None:
        if not self.clients:
            return
        with SessionLocal() as db:
            data = service.snapshot(db)
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_json(data), timeout=2)
            except Exception:  # a dead or stuck screen must not block the others
                self.clients.discard(ws)


hub = Hub()


async def ticker() -> None:
    """Escalate unanswered alerts and refresh wait estimates."""
    while True:
        await asyncio.sleep(2)
        with SessionLocal() as db:
            service.watch_deadlines(db)
            service.escalate(db)
            db.commit()
        await hub.publish()


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    task = asyncio.create_task(ticker())
    yield
    task.cancel()
    with suppress(asyncio.CancelledError):
        await task


app = FastAPI(title="DineFlow AI", lifespan=lifespan)


@app.exception_handler(service.RuleError)
async def rule_error(_: Request, exc: service.RuleError):
    return JSONResponse({"detail": str(exc)}, status_code=409)


async def get_db():
    with SessionLocal() as db:
        yield db


DbDep = Annotated[Db, Depends(get_db)]


def found(row):
    if row is None:
        raise HTTPException(404, "Not found")
    return row


async def save(db: Db) -> None:
    db.commit()
    await hub.publish()


# ------------------------------------------------------------- customers


class JoinQueue(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
    party_size: int = Field(ge=1, le=50)


def by_token(db: Db, token: str) -> QueueEntry:
    return found(db.scalar(select(QueueEntry).where(QueueEntry.token == token)))


def by_code(db: Db, code: str) -> DiningTable:
    return found(db.scalar(select(DiningTable).where(DiningTable.code == code)))


@app.post("/api/queue", status_code=201)
async def join(body: JoinQueue, db: DbDep):
    entry = service.join_queue(db, body.name, body.party_size)
    await save(db)
    return {"token": entry.token} | service.entry_view(db, entry, service.queue_waits(db))


@app.get("/api/queue/{token}")
async def queue_status(token: str, db: DbDep):
    return service.entry_view(db, by_token(db, token), service.queue_waits(db))


@app.delete("/api/queue/{token}", status_code=204)
async def leave(token: str, db: DbDep):
    service.close_entry(db, by_token(db, token), "cancelled")
    await save(db)


@app.get("/api/t/{code}")
async def table_page(code: str, db: DbDep):
    return service.guest_view(db, by_code(db, code))


@app.get("/api/menu")
async def menu(db: DbDep):
    return [
        {
            "id": m.id, "name": m.name, "category": m.category, "price": m.price, "veg": m.veg,
            "target_min": m.target_min, "available": m.available, "pairs_with": m.pairs_with,
        }
        for m in db.scalars(select(MenuItem).order_by(MenuItem.id))
    ]


class OrderLine(BaseModel):
    menu_id: int
    qty: int = Field(ge=1, le=20)
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] = ""


class NewOrder(BaseModel):
    client_key: str = Field(min_length=8, max_length=64)
    items: list[OrderLine] = Field(min_length=1, max_length=30)


@app.post("/api/t/{code}/orders", status_code=201)
async def order(code: str, body: NewOrder, db: DbDep):
    placed = service.place_order(
        db, by_code(db, code), body.client_key, [(i.menu_id, i.qty, i.note) for i in body.items]
    )
    await save(db)
    return {"id": placed.id, "status": placed.status}


class Assist(BaseModel):
    kind: Literal["assistance", "water", "bill"]


@app.post("/api/t/{code}/assist", status_code=201)
async def assist(code: str, body: Assist, db: DbDep):
    table = by_code(db, code)
    if table.status not in service.OCCUPIED:
        raise service.RuleError("This table is not in use yet. Please ask a member of staff.")
    service.raise_alert(db, table, body.kind, "customer")
    if body.kind == "bill" and table.status != "billing":
        service.set_table_status(db, table, "billing")
    await save(db)
    return {"ok": True}


# ----------------------------------------------------------------- staff


@app.get("/api/state")
async def state(db: DbDep):
    return service.snapshot(db)


class StatusChange(BaseModel):
    status: Literal["ready", "ordering", "dining", "finishing", "billing", "cleaning"]
    party_size: int = Field(1, ge=1, le=50)


@app.post("/api/tables/{table_id}/status")
async def table_status(table_id: int, body: StatusChange, db: DbDep):
    service.set_table_status(db, found(db.get(DiningTable, table_id)), body.status, body.party_size)
    await save(db)
    return {"ok": True}


@app.post("/api/queue/{token}/{action}")
async def queue_action(token: str, action: Literal["seat", "no_show"], db: DbDep):
    entry = by_token(db, token)
    if action == "seat":
        service.seat_entry(db, entry)
    else:
        service.close_entry(db, entry, "no_show")
    await save(db)
    return {"ok": True}


@app.post("/api/alerts/{alert_id}/{action}")
async def alert_action(alert_id: int, action: Literal["acknowledge", "resolve", "false_alarm"], db: DbDep):
    service.update_alert(db, found(db.get(Alert, alert_id)), action)
    await save(db)
    return {"ok": True}


@app.post("/api/orders/{order_id}/{action}")
async def order_action(order_id: int, action: Literal["confirm", "reject"], db: DbDep):
    service.decide_order(db, found(db.get(Order, order_id)), action == "confirm")
    await save(db)
    return {"ok": True}


class Eta(BaseModel):
    minutes: int = Field(ge=1, le=60)


@app.post("/api/dishes/{item_id}/eta")
async def dish_eta(item_id: int, body: Eta, db: DbDep):
    service.revise_eta(found(db.get(OrderItem, item_id)), body.minutes)
    await save(db)
    return {"ok": True}


@app.post("/api/dishes/{item_id}/{status}")
async def dish_status(item_id: int, status: Literal["preparing", "ready", "delivered", "cancelled"], db: DbDep):
    service.move_item(db, found(db.get(OrderItem, item_id)), status)
    await save(db)
    return {"ok": True}


class MenuChange(BaseModel):
    available: bool | None = None
    target_min: int | None = Field(None, ge=1, le=120)


@app.patch("/api/menu/{menu_id}")
async def menu_change(menu_id: int, body: MenuChange, db: DbDep):
    dish = found(db.get(MenuItem, menu_id))
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(dish, key, value)
    await save(db)
    return {"ok": True}


@app.get("/api/bills/{session_id}")
async def bill(session_id: int, db: DbDep):
    found(db.get(Session, session_id))
    return service.bill_view(db, session_id)


class Discount(BaseModel):
    percent: int = Field(ge=0, le=100)


@app.post("/api/bills/{session_id}/discount")
async def discount(session_id: int, body: Discount, db: DbDep):
    found(db.get(Session, session_id))
    service.set_discount(db, session_id, body.percent)
    await save(db)
    return service.bill_view(db, session_id)


class Payment(BaseModel):
    method: Literal["cash", "card", "upi"]
    total: int = Field(ge=0)  # what the screen showed, so a changed bill is caught


@app.post("/api/bills/{session_id}/pay")
async def pay(session_id: int, body: Payment, db: DbDep):
    found(db.get(Session, session_id))
    service.pay_bill(db, session_id, body.method, body.total)
    await save(db)
    return service.bill_view(db, session_id)


class Availability(BaseModel):
    available: bool


@app.patch("/api/waiters/{waiter_id}")
async def waiter(waiter_id: int, body: Availability, db: DbDep):
    found(db.get(Waiter, waiter_id)).available = body.available
    await save(db)
    return {"ok": True}


@app.websocket("/ws")
async def live(ws: WebSocket):
    await ws.accept()
    with SessionLocal() as db:
        await ws.send_json(service.snapshot(db))
    hub.clients.add(ws)
    try:
        while True:
            await ws.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.clients.discard(ws)


# ---------------------------------------------------------------- vision


class VisionEvent(BaseModel):
    type: Literal["occupancy", "hand_raise"]
    table: str
    people: int = Field(0, ge=0, le=100)
    confidence: float = Field(0, ge=0, le=1)


class VisionBatch(BaseModel):
    """An empty `events` list is a heartbeat."""

    camera: str = Field(min_length=1, max_length=40)
    events: list[VisionEvent] = Field(default_factory=list, max_length=200)


@app.post("/api/vision/events")
async def vision_events(batch: VisionBatch, db: DbDep, x_vision_key: Annotated[str, Header()] = ""):
    if not secrets.compare_digest(x_vision_key.encode(), settings.vision_key.encode()):
        raise HTTPException(401, "Wrong vision key")
    camera = db.get(Camera, batch.camera)
    if camera:
        camera.last_seen = now()
    else:
        db.add(Camera(id=batch.camera))
    unknown = []
    for event in batch.events:
        table = db.scalar(select(DiningTable).where(DiningTable.label == event.table))
        if table is None:
            unknown.append(event.table)
        elif event.type == "occupancy":
            service.on_occupancy(db, table, event.people)
        else:
            service.raise_alert(db, table, "hand_raise", "camera", event.confidence)
    await save(db)
    return {"ok": True, "unknown_tables": unknown}


# -------------------------------------------------------------- frontend

if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            raise HTTPException(404, "Not found")
        return FileResponse(DIST / "index.html")
