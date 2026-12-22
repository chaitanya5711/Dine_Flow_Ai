"""Pose model + tracker -> table occupancy and hand-raise events.

YOLO11 Pose returns person boxes as well as keypoints, so one model covers both
jobs. Swap `PoseTracker` to use another model; nothing else depends on YOLO.
"""
from dataclasses import dataclass

import numpy as np

from .gestures import HandRaise
from .occupancy import TableOccupancy
from .zones import CameraConfig, ZoneMap, anchor


@dataclass
class Person:
    track_id: int
    box: np.ndarray  # x1, y1, x2, y2 in pixels
    keypoints: np.ndarray  # 17 x (x, y, confidence)


class PoseTracker:
    def __init__(self, weights: str = "yolo11n-pose.pt", imgsz: int = 960, confidence: float = 0.35):
        from ultralytics import YOLO  # slow import, and not needed by the tests

        self.model = YOLO(weights)
        self.options = dict(imgsz=imgsz, conf=confidence, tracker="bytetrack.yaml", persist=True, verbose=False)

    def __call__(self, frame: np.ndarray) -> list[Person]:
        result = self.model.track(frame, **self.options)[0]
        if result.boxes is None or result.boxes.id is None:
            return []
        ids = result.boxes.id.int().tolist()
        boxes = result.boxes.xyxy.cpu().numpy()
        return [Person(i, b, k) for i, b, k in zip(ids, boxes, result.keypoints.data.cpu().numpy())]


class TableMonitor:
    """The camera's rules, free of any model or network code."""

    def __init__(self, config: CameraConfig):
        self.zones = ZoneMap(config.tables)
        self.tables = {k: TableOccupancy(config.dwell_s, config.vacate_s) for k in config.tables}
        self.hands: dict[int, HandRaise] = {}

    def update(self, t: float, people: list[Person], width: int, height: int) -> list[dict]:
        at_table: dict[str, set[int]] = {label: set() for label in self.tables}
        where: dict[int, str] = {}
        for p in people:
            x, y = anchor(p.box, p.keypoints)
            if label := self.zones.table_at(x / width, y / height):
                at_table[label].add(p.track_id)
                where[p.track_id] = label

        events = []
        for label, table in self.tables.items():
            if table.update(t, at_table[label]):
                events.append({"type": "occupancy", "table": label, "people": table.count})

        for p in people:
            hand = self.hands.setdefault(p.track_id, HandRaise())
            confidence = hand.update(t, p.keypoints)
            label = where.get(p.track_id)
            # Someone walking past with an arm up is not asking for service.
            if confidence is not None and label and self.tables[label].is_settled(p.track_id, t):
                events.append({"type": "hand_raise", "table": label, "confidence": round(confidence, 2)})
        self.hands = {i: h for i, h in self.hands.items() if t - h.last_seen < 5}
        return events

    def occupancy(self) -> list[dict]:
        return [
            {"type": "occupancy", "table": label, "people": table.count}
            for label, table in self.tables.items()
            if table.count is not None
        ]
