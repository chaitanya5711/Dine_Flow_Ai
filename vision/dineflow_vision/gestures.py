"""Finds a sustained raised hand or repeated waving from body keypoints.

Touching hair, drinking and phone calls also lift the wrist, so a request needs
the wrist above eye level, or clear side-to-side waving, for long enough.
"""
from collections import deque
from dataclasses import dataclass, field

import numpy as np

NOSE, L_SHOULDER, R_SHOULDER, L_ELBOW, R_ELBOW, L_WRIST, R_WRIST = 0, 5, 6, 7, 8, 9, 10
MIN_KEYPOINT = 0.4
HOLD_S = 1.2  # raised hand must last this long
WAVE_WINDOW_S = 2.5
WAVE_REVERSALS = 3
COOLDOWN_S = 20.0


@dataclass
class _Sample:
    t: float
    raised: bool
    wave_x: float | None  # wrist x in shoulder widths, when high enough to wave
    confidence: float


@dataclass
class HandRaise:
    """One tracked person's recent arm movement."""

    _samples: deque = field(default_factory=deque)
    _quiet_until: float = float("-inf")
    last_seen: float = 0.0

    def update(self, t: float, keypoints: np.ndarray) -> float | None:
        """Feed one 17x3 pose (x, y, confidence). Returns a confidence on a request."""
        self.last_seen = t
        self._samples.append(self._measure(t, keypoints))
        while t - self._samples[0].t > WAVE_WINDOW_S:
            self._samples.popleft()
        if t < self._quiet_until:
            return None
        confidence = self._sustained(t) or self._waving()
        if confidence is not None:
            self._quiet_until = t + COOLDOWN_S
        return confidence

    @staticmethod
    def _measure(t: float, k: np.ndarray) -> _Sample:
        nothing = _Sample(t, False, None, 0.0)
        if min(k[L_SHOULDER, 2], k[R_SHOULDER, 2]) < MIN_KEYPOINT:
            return nothing
        scale = float(np.linalg.norm(k[L_SHOULDER, :2] - k[R_SHOULDER, :2]))
        if scale < 1:
            return nothing
        shoulder_y = float((k[L_SHOULDER, 1] + k[R_SHOULDER, 1]) / 2)
        # Without a visible nose, assume the head is about half a shoulder width up.
        eye_y = float(k[NOSE, 1]) if k[NOSE, 2] >= MIN_KEYPOINT else shoulder_y - 0.5 * scale
        best = nothing
        for wrist, elbow in ((L_WRIST, L_ELBOW), (R_WRIST, R_ELBOW)):
            x, y, c = map(float, k[wrist])
            if c < MIN_KEYPOINT or y > shoulder_y or y > k[elbow, 1]:
                continue  # image y grows downwards
            raised = y < eye_y - 0.15 * scale
            if c > best.confidence:
                best = _Sample(t, raised, x / scale, c)
        return best

    def _sustained(self, t: float) -> float | None:
        recent = [s for s in self._samples if t - s.t <= HOLD_S]
        if len(recent) < 4 or self._samples[-1].t - self._samples[0].t < HOLD_S:
            return None
        raised = [s for s in recent if s.raised]
        share = len(raised) / len(recent)
        return share * float(np.mean([s.confidence for s in raised])) if share >= 0.8 else None

    def _waving(self) -> float | None:
        points = [(s.wave_x, s.confidence) for s in self._samples if s.wave_x is not None]
        if len(points) < 6:
            return None
        reversals, direction, extreme = 0, 0, points[0][0]
        for x, _ in points[1:]:
            step = x - extreme
            if direction == 0 or step * direction < 0:
                if abs(step) >= 0.3:  # ignore jitter
                    reversals += direction != 0
                    direction, extreme = (1 if step > 0 else -1), x
            else:
                extreme = x
        return float(np.mean([c for _, c in points])) if reversals >= WAVE_REVERSALS else None
