"""Watch one camera and report table events to the DineFlow backend.

  python run.py --source 0 --zones zones/webcam.json            webcam
  python run.py --source rtsp://user:pass@ip/stream --zones ...  CCTV
  python run.py --source clip.mp4 --zones ... --show             video file

Frames stay in memory and are thrown away. Nothing is recorded unless you ask
for an annotated copy with --save.
"""
import argparse
import logging
import os
import time

import cv2
import numpy as np

from dineflow_vision.client import EventClient
from dineflow_vision.pipeline import PoseTracker, TableMonitor
from dineflow_vision.source import frames
from dineflow_vision.zones import CameraConfig

HEARTBEAT_S = 5
MINT, AMBER, RED = (176, 227, 95), (119, 193, 246), (80, 80, 240)  # BGR


def draw(frame, monitor, people, flash):
    h, w = frame.shape[:2]
    for label, polygon in monitor.zones.polygons.items():
        count = monitor.tables[label].count
        color = RED if label in flash else AMBER if count else MINT
        points = (polygon * [w, h]).astype(np.int32)
        cv2.polylines(frame, [points], True, color, 2)
        x, y = points.min(axis=0)
        text = f"{label}  {'...' if count is None else count}{'  HAND RAISED' if label in flash else ''}"
        cv2.putText(frame, text, (int(x) + 8, int(y) + 28), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2)
    for p in people:
        x1, y1, x2, y2 = p.box.astype(int)
        cv2.rectangle(frame, (x1, y1), (x2, y2), (220, 220, 220), 1)
        for x, y, c in p.keypoints[5:11]:
            if c > 0.4:
                cv2.circle(frame, (int(x), int(y)), 4, MINT, -1)
    return frame


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--source", required=True, help="webcam number, RTSP address or video file")
    a.add_argument("--zones", required=True, help="table zones made with calibrate.py")
    a.add_argument("--backend", default="http://127.0.0.1:8420")
    a.add_argument("--no-backend", action="store_true", help="only print events")
    a.add_argument("--weights", default="yolo11n-pose.pt")
    a.add_argument("--imgsz", type=int, default=960, help="lower is faster, higher sees farther")
    a.add_argument("--fps", type=float, default=8)
    a.add_argument("--show", action="store_true", help="open a preview window")
    a.add_argument("--save", help="write an annotated copy, for example out.mp4")
    a.add_argument("--fast", action="store_true", help="do not play a video file at normal speed")
    args = a.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    log = logging.getLogger("dineflow")

    config = CameraConfig.load(args.zones)
    monitor, tracker = TableMonitor(config), PoseTracker(args.weights, args.imgsz)
    client = None
    if not args.no_backend:
        client = EventClient(args.backend, os.getenv("VISION_KEY", "dev-vision-key"), config.camera)
    writer, flash, last_beat = None, {}, float("-inf")

    try:
        for t, frame in frames(args.source, args.fps, realtime=not args.fast):
            people = tracker(frame)
            events = monitor.update(t, people, frame.shape[1], frame.shape[0])
            for e in events:
                log.info("%6.1fs  %s", t, e)
                if e["type"] == "hand_raise":
                    flash[e["table"]] = t + 3
            if client and (events or time.monotonic() - last_beat > HEARTBEAT_S):
                hands = [e for e in events if e["type"] == "hand_raise"]
                client.send(monitor.occupancy() + hands)
                last_beat = time.monotonic()
            if args.show or args.save:
                flash = {k: v for k, v in flash.items() if v > t}
                draw(frame, monitor, people, flash)
            if args.save:
                if writer is None:
                    size = (frame.shape[1], frame.shape[0])
                    writer = cv2.VideoWriter(args.save, cv2.VideoWriter_fourcc(*"mp4v"), args.fps, size)
                writer.write(frame)
            if args.show:
                cv2.imshow("DineFlow vision (q to quit)", frame)
                if cv2.waitKey(1) & 0xFF == ord("q"):
                    break
    except KeyboardInterrupt:
        pass
    finally:
        if writer:
            writer.release()
        if client:
            client.close()


if __name__ == "__main__":
    main()
