"""Frames from a video file, webcam or RTSP camera, with timestamps in seconds."""
import threading
import time
from collections.abc import Iterator

import cv2
import numpy as np


def frames(source: str, fps: float, realtime: bool) -> Iterator[tuple[float, np.ndarray]]:
    if source.isdigit() or "://" in source:
        yield from _live(int(source) if source.isdigit() else source, fps)
    else:
        yield from _file(source, fps, realtime)


def _file(path: str, fps: float, realtime: bool) -> Iterator[tuple[float, np.ndarray]]:
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise SystemExit(f"Cannot open video: {path}")
    video_fps = cap.get(cv2.CAP_PROP_FPS) or 25
    step = max(1, round(video_fps / fps))
    start, i = time.monotonic(), 0
    while cap.grab():
        if i % step == 0:
            ok, frame = cap.retrieve()
            if ok:
                t = i / video_fps
                if realtime:
                    time.sleep(max(0.0, start + t - time.monotonic()))
                yield t, frame
        i += 1
    cap.release()


def _live(source: int | str, fps: float) -> Iterator[tuple[float, np.ndarray]]:
    """Always hand out the newest frame, and reconnect if the camera drops."""
    latest: list = [None]
    stop = threading.Event()

    def read() -> None:
        while not stop.is_set():
            cap = cv2.VideoCapture(source)
            while not stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    break
                latest[0] = (time.monotonic(), frame)
            cap.release()
            stop.wait(2)

    threading.Thread(target=read, daemon=True).start()
    last = None
    try:
        while True:
            current = latest[0]
            if current is None or current[0] == last:
                time.sleep(0.01)
                continue
            last = current[0]
            yield current
            time.sleep(max(0.0, last + 1 / fps - time.monotonic()))
    finally:
        stop.set()
