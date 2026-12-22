"""Wait prediction. Pure functions, so a trained model can replace them later."""
import math
from dataclasses import dataclass

STAGES = ["ordering", "dining", "finishing", "billing", "cleaning"]


@dataclass
class TableForecast:
    id: int
    capacity: int
    free_in: float  # minutes until ready for the next party


def minutes_until_ready(status: str, minutes_in_stage: float, stage_minutes: dict[str, float]) -> float:
    """Rest of the current stage plus every later stage, cleaning included."""
    if status == "ready":
        return 0.0
    i = STAGES.index(status)
    typical = stage_minutes[status]
    # A table past its typical time is not "free now": keep a small remainder.
    remaining = max(typical - minutes_in_stage, typical * 0.2)
    return remaining + sum(stage_minutes[s] for s in STAGES[i + 1:])


def predict_waits(
    tables: list[TableForecast], party_sizes: list[int], stage_minutes: dict[str, float]
) -> list[float | None]:
    """Seat the queue in order on paper and return each party's wait in minutes.

    Each party takes the compatible table that frees up first (smallest on a
    tie), which is then busy for a full visit. None means no table is big enough.
    """
    full_visit = sum(stage_minutes[s] for s in STAGES)
    free = {t.id: t.free_in for t in tables}
    waits: list[float | None] = []
    for size in party_sizes:
        fits = [t for t in tables if t.capacity >= size]
        if not fits:
            waits.append(None)
            continue
        best = min(fits, key=lambda t: (free[t.id], t.capacity, t.id))
        waits.append(free[best.id])
        free[best.id] += full_visit
    return waits


def as_range(minutes: float) -> tuple[int, int]:
    """Show an honest range, not false precision: about 25% either way, in 5s."""
    if minutes < 1:
        return 0, 5
    low = 5 * math.floor(minutes * 0.75 / 5)
    high = 5 * math.ceil(minutes * 1.25 / 5)
    return low, max(high, low + 5)
