"""Turns flickering per-frame detections into steady head counts per table."""
from dataclasses import dataclass, field

GAP_S = 2.0  # a track may vanish this long (occlusion) and keep its dwell time
HOLD_S = 2.0  # a new count must hold this long before it is reported


@dataclass
class TableOccupancy:
    dwell_s: float
    vacate_s: float
    # None until known, so restarting the camera never clears a busy table
    count: int | None = None
    _first: dict[int, float] = field(default_factory=dict)
    _last: dict[int, float] = field(default_factory=dict)
    _empty_since: float | None = None
    _candidate: int | None = None
    _candidate_since: float = 0.0

    def update(self, t: float, track_ids: set[int]) -> bool:
        """Feed one frame. Returns True when the reported count changes."""
        for i in track_ids:
            self._first.setdefault(i, t)
            self._last[i] = t
        for i in [i for i, seen in self._last.items() if t - seen > GAP_S]:
            del self._first[i], self._last[i]

        if self._last:
            self._empty_since = None
        elif self._empty_since is None:
            self._empty_since = t

        if self._empty_since is not None:
            self._candidate = None
            if t - self._empty_since >= self.vacate_s and self.count != 0:
                self.count = 0
                return True
            return False

        settled = sum(self.is_settled(i, t) for i in self._first)
        if settled == 0 or settled == self.count:
            self._candidate = None
        elif settled != self._candidate:
            self._candidate, self._candidate_since = settled, t
        elif t - self._candidate_since >= HOLD_S:
            self.count, self._candidate = settled, None
            return True
        return False

    def is_settled(self, track_id: int, t: float) -> bool:
        return track_id in self._first and t - self._first[track_id] >= self.dwell_s
