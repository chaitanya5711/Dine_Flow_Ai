from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from .config import settings
from .models import Base, DiningTable, Waiter

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)

CAPACITIES = [2, 2, 4, 4, 4, 4, 6, 2, 4, 4, 6, 8]


def init_db() -> None:
    """Create the schema and, on first run, a 12-table sample restaurant."""
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if db.scalar(select(DiningTable.id).limit(1)):
            return
        db.add_all(Waiter(name=n, section=s) for n, s in (("Waiter 1", "A"), ("Waiter 2", "B"), ("Waiter 3", "C")))
        db.add_all(
            DiningTable(label=f"T{i + 1:02d}", capacity=c, section="ABC"[i // 4]) for i, c in enumerate(CAPACITIES)
        )
        db.commit()
