import numpy as np

from dineflow_vision.gestures import HandRaise
from dineflow_vision.occupancy import TableOccupancy
from dineflow_vision.pipeline import Person, TableMonitor
from dineflow_vision.zones import CameraConfig

FPS = 8


def pose(right_wrist=(70, 220), right_elbow=(75, 180)):
    """A seated person: nose at y=60, shoulders at y=100, 60 px apart."""
    k = np.zeros((17, 3), dtype=np.float32)
    for i, (x, y) in {0: (100, 60), 5: (130, 100), 6: (70, 100), 7: (135, 180), 8: right_elbow,
                      9: (130, 220), 10: right_wrist}.items():
        k[i] = x, y, 0.9
    return k


def feed(poses):
    hand = HandRaise()
    return [c for i, k in enumerate(poses) if (c := hand.update(i / FPS, k)) is not None]


RAISED = pose(right_wrist=(65, 10), right_elbow=(60, 60))


def test_sustained_raise_fires_once():
    assert len(feed([RAISED] * FPS * 5)) == 1


def test_brief_raise_is_ignored():
    assert feed([pose()] * 8 + [RAISED] * 5 + [pose()] * 16) == []


def test_drinking_and_resting_are_ignored():
    drinking = pose(right_wrist=(95, 75), right_elbow=(60, 130))
    assert feed([drinking] * 40) == []
    assert feed([pose()] * 40) == []


def test_waving_below_head_height_fires():
    wave = [pose(right_wrist=(40 + 40 * (i // 3 % 2), 80), right_elbow=(60, 120)) for i in range(24)]
    assert len(feed(wave)) == 1


def run_table(seq, dwell=3, vacate=5):
    table, changes = TableOccupancy(dwell, vacate), []
    for i, ids in enumerate(seq):
        if table.update(i / FPS, set(ids)):
            changes.append(table.count)
    return changes


def test_passerby_is_not_a_diner():
    assert run_table([[1]] * FPS * 2 + [[]] * FPS * 3) == []


def test_flicker_and_short_absence_do_not_clear_table():
    seq = [[1, 2] if i % 5 else [1] for i in range(FPS * 10)] + [[]] * FPS * 4 + [[1, 2]] * FPS * 6
    assert run_table(seq) == [2]


def test_table_clears_after_guests_leave():
    assert run_table([[1, 2]] * FPS * 8 + [[]] * FPS * 9) == [2, 0]


def test_unknown_state_is_not_reported():
    monitor = TableMonitor(CameraConfig("c", {"T01": [[0, 0], [1, 0], [1, 1]]}))
    monitor.update(0, [], 640, 480)
    assert monitor.occupancy() == []


def test_hand_raise_maps_to_the_right_table():
    left, right = [[0, 0], [0.5, 0], [0.5, 1], [0, 1]], [[0.5, 0], [1, 0], [1, 1], [0.5, 1]]
    monitor = TableMonitor(CameraConfig("c", {"T01": left, "T02": right}, dwell_s=1, vacate_s=5))
    shifted = RAISED + np.array([400, 0, 0], dtype=np.float32)
    events = []
    for i in range(FPS * 5):
        people = [Person(1, np.array([50, 0, 150, 300]), pose()), Person(2, np.array([450, 0, 550, 300]), shifted)]
        events += monitor.update(i / FPS, people, 640, 480)
    assert [e["table"] for e in events if e["type"] == "hand_raise"] == ["T02"]
