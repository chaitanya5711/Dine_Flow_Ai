"""Sends events to the backend without ever blocking the camera loop."""
import logging
import queue
import threading

import requests

log = logging.getLogger("dineflow.client")


class EventClient:
    def __init__(self, url: str, key: str, camera: str):
        self.url, self.camera = f"{url.rstrip('/')}/api/vision/events", camera
        self.http = requests.Session()
        self.http.headers["X-Vision-Key"] = key
        self.pending: queue.Queue = queue.Queue(maxsize=100)
        self._ok = True
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def send(self, events: list[dict]) -> None:
        try:
            self.pending.put_nowait(events)
        except queue.Full:
            log.warning("Backend is too slow or offline: dropped %d events", len(events))

    def close(self) -> None:
        self.pending.put(None)
        self._thread.join(timeout=10)

    def _run(self) -> None:
        while (events := self.pending.get()) is not None:
            # Lost occupancy events heal themselves: the full state is resent
            # with every heartbeat.
            try:
                r = self.http.post(self.url, json={"camera": self.camera, "events": events}, timeout=5)
                r.raise_for_status()
                if unknown := r.json()["unknown_tables"]:
                    log.warning("The backend does not know these tables: %s", unknown)
                self._ok = True
            except requests.RequestException as e:
                if self._ok:
                    log.warning("Cannot reach the backend, will keep trying: %s", e)
                self._ok = False
