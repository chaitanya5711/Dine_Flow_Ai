"""Plays a busy evening against a running backend, with no camera needed.

It sends the same events the vision service sends, plus guests joining the
queue and ordering. Staff work (kitchen, cleaning, answering requests) is left to you, with --staff
it is played too. Uses only the Python standard library.
"""
import argparse
import json
import os
import random
import time
import urllib.error
import urllib.request

NAMES = ["Asha", "Rohan", "Meera", "Kabir", "Isha", "Dev", "Tara", "Neel", "Zoya", "Arjun"]
STAGES = ["ordering", "dining", "finishing", "billing"]


def call(base, method, path, body=None):
    request = urllib.request.Request(
        f"{base}/api{path}",
        method=method,
        data=None if body is None else json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "X-Vision-Key": os.getenv("VISION_KEY", "dev-vision-key")},
    )
    try:
        with urllib.request.urlopen(request, timeout=5) as r:
            return json.loads(r.read() or "null")
    except urllib.error.HTTPError as e:
        if e.code != 409:  # 409: someone else changed the table first, which is normal
            raise


def pay(base, session_id, rng):
    """Records the payment for a finished visit. False when nothing is owed."""
    bill = call(base, "GET", f"/bills/{session_id}")
    if bill["paid"] or not bill["lines"]:
        return False
    call(base, "POST", f"/bills/{session_id}/pay", {"method": rng.choice(["upi", "card", "cash"]), "total": bill["total"]})
    return True


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--backend", default="http://127.0.0.1:8420")
    a.add_argument("--every", type=float, default=2, help="seconds between steps")
    a.add_argument("--steps", type=int, default=0, help="stop after this many steps, 0 runs until Ctrl+C")
    a.add_argument("--staff", action="store_true", help="also play the staff")
    a.add_argument("--seed", type=int)
    args = a.parse_args()
    rng = random.Random(args.seed)
    step = 0
    menu = [m for m in call(args.backend, "GET", "/menu") if m["available"]]
    ordered = set()  # visits that already have an order

    def see(*events):
        call(args.backend, "POST", "/vision/events", {"camera": "simulated-camera", "events": list(events)})

    while not args.steps or step < args.steps:
        step += 1
        state = call(args.backend, "GET", "/state")
        see()  # heartbeat
        tables = state["tables"]
        ready = [t for t in tables if t["status"] == "ready" and not t["held_for"]]
        busy = [t for t in tables if t["status"] in STAGES]
        waiting = [q for q in state["queue"] if q["status"] == "waiting"]

        if ready:
            t = rng.choice(ready)
            see({"type": "occupancy", "table": t["label"], "people": rng.randint(1, t["capacity"])})
        elif len(waiting) < 4 and rng.random() < 0.5:
            call(args.backend, "POST", "/queue", {"name": rng.choice(NAMES), "party_size": rng.randint(2, 6)})
        if busy:
            t = rng.choice(busy)
            i = STAGES.index(t["status"])
            open_dishes = [d for d in state["dishes"] if d["table"] == t["label"]]
            if t["session_id"] not in ordered:
                ordered.add(t["session_id"])
                picks = rng.sample(menu, rng.randint(1, 3))
                call(args.backend, "POST", f"/t/{t['code']}/orders", {
                    "client_key": f"sim-{rng.getrandbits(64):x}",
                    "items": [{"menu_id": m["id"], "qty": rng.randint(1, 2)} for m in picks],
                })
            elif open_dishes or t["status"] == "ordering":
                pass  # still waiting for food
            elif i < 3:
                call(args.backend, "POST", f"/tables/{t['id']}/status", {"status": STAGES[i + 1]})
            elif args.staff and pay(args.backend, t["session_id"], rng):
                pass
            elif t["people"]:
                see({"type": "occupancy", "table": t["label"], "people": 0})
            else:
                call(args.backend, "POST", f"/tables/{t['id']}/status", {"status": "cleaning"})
            if rng.random() < 0.3 and len(state["alerts"]) < 4:
                t = rng.choice(busy)
                see({"type": "hand_raise", "table": t["label"], "confidence": round(rng.uniform(0.6, 0.95), 2)})
        if args.staff:
            for d in state["dishes"]:
                if d["status"] == "placed":
                    call(args.backend, "POST", f"/orders/{d['order_id']}/confirm")
                elif rng.random() < 0.25:
                    following = {"queued": "preparing", "preparing": "ready", "ready": "delivered"}[d["status"]]
                    call(args.backend, "POST", f"/dishes/{d['id']}/{following}")
            for alert in [a for a in state["alerts"] if a["kind"] not in ("new_order", "order_delay")][:1]:
                action = "acknowledge" if alert["status"] == "open" else rng.choice(["resolve"] * 5 + ["false_alarm"])
                call(args.backend, "POST", f"/alerts/{alert['id']}/{action}")
            for t in tables:
                if t["status"] == "cleaning" and rng.random() < 0.4:
                    call(args.backend, "POST", f"/tables/{t['id']}/status", {"status": "ready"})
            for q in state["queue"]:
                if q["status"] == "called":
                    call(args.backend, "POST", f"/queue/{q['token']}/seat")
        time.sleep(args.every)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except urllib.error.URLError as e:
        raise SystemExit(f"Cannot reach the backend. Is ./start.sh running? ({e.reason})")
