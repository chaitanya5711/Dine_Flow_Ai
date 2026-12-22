"""Draw table zones on a camera picture.

  python calibrate.py --source 0 --camera main-hall --out zones/main-hall.json

Click the corners of the area where a table's guests sit, press Enter, then type
the table label (such as T01) in the terminal. Press u to undo a corner and s to
save and quit.
"""
import argparse
import json
from pathlib import Path

import cv2
import numpy as np

WINDOW = "Click corners | Enter: finish table | u: undo | s: save"


def main():
    a = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("--source", required=True)
    a.add_argument("--camera", required=True, help="a name for this camera")
    a.add_argument("--out", required=True)
    args = a.parse_args()

    cap = cv2.VideoCapture(int(args.source) if args.source.isdigit() else args.source)
    frame = None
    for _ in range(10):  # webcams need a few frames to adjust to the light
        ok, image = cap.read()
        frame = image if ok else frame
    cap.release()
    if frame is None:
        raise SystemExit("Could not read a picture from the camera.")
    h, w = frame.shape[:2]
    tables: dict[str, list] = {}
    points: list[tuple[int, int]] = []

    def click(event, x, y, *_):
        if event == cv2.EVENT_LBUTTONDOWN:
            points.append((x, y))

    cv2.namedWindow(WINDOW)
    cv2.setMouseCallback(WINDOW, click)
    while True:
        view = frame.copy()
        for label, polygon in tables.items():
            px = (np.array(polygon) * [w, h]).astype(np.int32)
            cv2.polylines(view, [px], True, (176, 227, 95), 2)
            cv2.putText(view, label, tuple(map(int, px[0])), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (176, 227, 95), 2)
        for i, p in enumerate(points):
            cv2.circle(view, p, 4, (119, 193, 246), -1)
            if i:
                cv2.line(view, points[i - 1], p, (119, 193, 246), 2)
        cv2.imshow(WINDOW, view)
        key = cv2.waitKey(30) & 0xFF
        if key == ord("u") and points:
            points.pop()
        elif key in (10, 13) and len(points) >= 3:
            if label := input("Table label: ").strip():
                tables[label] = [[round(x / w, 4), round(y / h, 4)] for x, y in points]
            points.clear()
        elif key == ord("s"):
            break
    cv2.destroyAllWindows()
    if not tables:
        raise SystemExit("No tables drawn, nothing saved.")
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"camera": args.camera, "tables": tables}, indent=2))
    print(f"Saved {len(tables)} tables to {out}")


if __name__ == "__main__":
    main()
