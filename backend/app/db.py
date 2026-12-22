from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from .config import settings
from .models import Base, DiningTable, MenuItem, Waiter

engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(engine, expire_on_commit=False)

CAPACITIES = [2, 2, 4, 4, 4, 4, 6, 2, 4, 4, 6, 8]


# name, category, rupees, vegetarian, minutes, pairs with
MENU = [
    ("Chicken starter", "Starters", 280, False, 10, []),
    ("Paneer tikka", "Starters", 260, True, 12, []),
    ("Chicken biryani", "Mains", 320, False, 18, ["Raita", "Salan"]),
    ("Veg biryani", "Mains", 260, True, 18, ["Raita", "Salan"]),
    ("Butter chicken", "Mains", 340, False, 15, ["Butter naan", "Steamed rice"]),
    ("Dal tadka", "Mains", 210, True, 12, ["Butter naan", "Steamed rice"]),
    ("Veg thali", "Mains", 290, True, 15, []),
    ("Butter naan", "Breads and rice", 55, True, 8, []),
    ("Steamed rice", "Breads and rice", 120, True, 8, []),
    ("Raita", "Sides", 70, True, 5, []),
    ("Salan", "Sides", 80, True, 5, []),
    ("Gulab jamun", "Desserts", 110, True, 6, []),
    ("Bottled water", "Drinks", 30, True, 3, []),
    ("Masala chai", "Drinks", 50, True, 6, []),
]


def init_db() -> None:
    """Create the schema and, on first run, a 12-table sample restaurant and menu."""
    Base.metadata.create_all(engine)
    with SessionLocal() as db:
        if not db.scalar(select(MenuItem.id).limit(1)):
            db.add_all(
                MenuItem(name=n, category=c, price=p * 100, veg=v, target_min=t, pairs_with=w)
                for n, c, p, v, t, w in MENU
            )
            db.commit()
        if db.scalar(select(DiningTable.id).limit(1)):
            return
        db.add_all(Waiter(name=n, section=s) for n, s in (("Waiter 1", "A"), ("Waiter 2", "B"), ("Waiter 3", "C")))
        db.add_all(
            DiningTable(label=f"T{i + 1:02d}", capacity=c, section="ABC"[i // 4]) for i, c in enumerate(CAPACITIES)
        )
        db.commit()
