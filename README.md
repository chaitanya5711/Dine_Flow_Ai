# DineFlow AI

Phase 1 prototype: a camera watches the tables, and guests, waiters and managers
see the result live. Independent project, no Docker, everything stays in this folder.

![Manager screen with simulated data](docs/manager.png)

<img src="docs/waiter.png" alt="Waiter screen on a phone" width="300">

The screenshots show simulated guests.

## Start it

Needs Python 3.10 or newer.

```bash
./start.sh
```

Open http://localhost:8420. If that port is taken, the script says so and changes
nothing; use `PORT=8500 ./start.sh`.

In a second terminal, play a busy evening without a camera:

```bash
.venv/bin/python demo/simulate.py --staff
```

Leave out `--staff` to do the cleaning, seating and answering yourself.

## Connect a camera

```bash
python3 -m venv .venv-vision
.venv-vision/bin/pip install -r vision/requirements.txt
cd vision
```

**Webcam** (the whole picture is table T01; macOS asks for camera permission):

```bash
../.venv-vision/bin/python run.py --source 0 --zones zones/webcam.json --show
```

Sit in view for about 5 seconds, then hold a hand above your head for 2 seconds.

**Sample video** (four tables, one hand raise at 18 seconds, from Intel's sample videos):

```bash
curl -L -o classroom.mp4 https://raw.githubusercontent.com/intel-iot-devkit/sample-videos/master/classroom.mp4
../.venv-vision/bin/python run.py --source classroom.mp4 --zones zones/sample-classroom.json --show
```

**Your restaurant:** draw the table zones once per camera, then use that file.

```bash
../.venv-vision/bin/python calibrate.py --source rtsp://... --camera main-hall --out zones/main-hall.json
```

The model weights (6 MB) download on the first run.

## How it fits together

```
camera -> vision/  -> POST /api/vision/events -> backend/ -> WebSocket -> frontend/
          pose model                             rules,                   customer, waiter,
          + tracker                              SQLite                   manager screens
```

| Folder | Contents |
|---|---|
| `vision/` | YOLO11 Pose, ByteTrack, table zones, occupancy and hand-raise rules |
| `backend/` | FastAPI. `service.py` has the restaurant rules, `waits.py` the wait estimates, `config.py` every threshold |
| `frontend/` | React, TypeScript and Tailwind |
| `demo/` | Simulator that sends the same events as the camera |

Rules worth knowing:

- Only staff can mark a table ready. The camera can start and end a visit.
- An unanswered request goes to a backup waiter after 60 seconds and to the manager after 180.
- Wait times use typical stage lengths from `config.py`. These are guesses until real visits are recorded.
- No faces are recognised and no video is stored. The camera sends only counts and requests.

## Before using it in a real restaurant

- **There is no staff login yet.** By default only this computer can connect. `HOST=0.0.0.0 ./start.sh`
  opens it to everyone on the same network, including the staff screens.
- Set your own `VISION_KEY` for both the backend and the vision service.
- The `ultralytics` library is AGPL-3.0. A closed commercial product needs their Enterprise license.
- Accuracy has not been measured on restaurant footage.

## Development

```bash
.venv/bin/pip install -r backend/requirements-dev.txt
(cd backend && ../.venv/bin/python -m pytest)
(cd vision && ../.venv-vision/bin/pip install pytest && ../.venv-vision/bin/python -m pytest)
(cd frontend && npm install && npm run dev)     # http://localhost:5421, needs the backend running
```

To start again with an empty restaurant, stop the app and delete `backend/dineflow.db`.
After changing the screens, run `npm run build` in `frontend/`.
