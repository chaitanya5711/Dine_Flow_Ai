"""Table zones: which part of the picture belongs to which table."""
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np


@dataclass
class CameraConfig:
    camera: str
    tables: dict[str, list[list[float]]]  # label -> polygon, coordinates 0..1
    dwell_s: float = 8.0  # stay this long to count as a diner, not a passerby
    vacate_s: float = 30.0  # table must look empty this long before it is cleared

    @classmethod
    def load(cls, path: str | Path) -> "CameraConfig":
        config = cls(**json.loads(Path(path).read_text()))
        for label, polygon in config.tables.items():
            if len(polygon) < 3 or not all(0 <= v <= 1 for point in polygon for v in point):
                raise ValueError(f"{label}: a zone needs 3 or more points, each between 0 and 1")
        return config


class ZoneMap:
    def __init__(self, tables: dict[str, list[list[float]]]):
        self.polygons = {k: np.array(v, dtype=np.float32) for k, v in tables.items()}

    def table_at(self, x: float, y: float) -> str | None:
        for label, polygon in self.polygons.items():
            if cv2.pointPolygonTest(polygon, (float(x), float(y)), False) >= 0:
                return label
        return None


def anchor(box, keypoints) -> tuple[float, float]:
    """The point that places a person at a table, whether seated or standing.

    Feet are usually hidden by the table. Hips stay close to the chair when
    someone stands up, so use them when visible, otherwise a low point in the box.
    """
    hips = keypoints[11:13]
    if hips[:, 2].min() >= 0.6:
        return float(hips[:, 0].mean()), float(hips[:, 1].mean())
    x1, y1, x2, y2 = box
    return (x1 + x2) / 2, y1 + 0.75 * (y2 - y1)
