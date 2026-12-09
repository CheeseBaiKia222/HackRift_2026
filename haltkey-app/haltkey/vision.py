"""YOLO11 car park vision: detect and track people and cars, flag anyone approaching a watched car.

    pip install -r requirements-vision.txt
    python -m haltkey.vision                 # processes static/CCTV/Carpark_CCTV.mp4

Runs once, before the demo (offline), so the pitch never depends on live inference:

1. Track people and cars in every frame with YOLO11s + ByteTrack (pre-trained COCO
   weights, no training needed). Uses the Apple GPU (mps) or CUDA when available, else CPU.
2. Pick the "watched car": a parked car that stays in view, barely moves and has the most
   people near it. Bays are the tracked car boxes themselves, not hand-drawn outlines,
   so this still works when the camera view shifts.
3. An approach = a tracked person's feet inside the watched car's (slightly enlarged) box
   for at least APPROACH_MIN_FRAMES frames in a row.
4. Writes an annotated video and an events file that the CCTV tab plays back in sync:
   static/CCTV/Carpark_CCTV_ai.mp4 and static/CCTV/carpark_events.json

The app decides what an approach means: it raises a security alert only if the car linked
to the watched bay is held (locked, voided or kept for a ride home).
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

STATIC = Path(__file__).resolve().parent.parent / "static" / "CCTV"
SOURCE = STATIC / "Carpark_CCTV.mp4"
OUT_VIDEO = STATIC / "Carpark_CCTV_ai.mp4"
OUT_EVENTS = STATIC / "carpark_events.json"

PERSON, CAR = 0, 2
APPROACH_MIN_FRAMES = 8           # a third of a second at 24 fps
ZONE_MARGIN = (0.15, 0.25)        # enlarge the car box by 15% each side, 25% below
OUT_WIDTH = 1280

# Colours (BGR)
WHITE, BLUE, RED, AMBER, INK = (235, 235, 235), (224, 125, 37), (71, 70, 236), (0, 166, 242), (25, 25, 25)


def _device() -> str:
    import torch

    if torch.cuda.is_available():
        return "cuda"
    return "mps" if torch.backends.mps.is_available() else "cpu"


def track(source: Path, model_name: str, conf: float, classes=(PERSON, CAR), imgsz: int = 640):
    """Return per-frame tracked boxes: [{track_id: (cls, x1, y1, x2, y2, conf)}]."""
    from ultralytics import YOLO

    model = YOLO(model_name)
    frames = []
    for r in model.track(str(source), stream=True, persist=True, tracker="bytetrack.yaml",
                         classes=list(classes), conf=conf, imgsz=imgsz, device=_device(), verbose=False):
        boxes = {}
        if r.boxes.id is not None:
            for c, i, xyxy, cf in zip(r.boxes.cls.tolist(), r.boxes.id.tolist(),
                                      r.boxes.xyxy.tolist(), r.boxes.conf.tolist()):
                boxes[int(i)] = (int(c), *xyxy, cf)
        frames.append(boxes)
    return frames


def zone(box):
    _, x1, y1, x2, y2, _ = box
    mx, my = (x2 - x1) * ZONE_MARGIN[0], (y2 - y1) * ZONE_MARGIN[1]
    return x1 - mx, y1, x2 + mx, y2 + my


def feet_in(person, z) -> bool:
    _, x1, _, x2, y2, _ = person
    fx = (x1 + x2) / 2
    return z[0] <= fx <= z[2] and z[1] <= y2 <= z[3]


def pick_watched_car(frames, size) -> int:
    """Parked car with the most people near it, among cars that stay in view, barely move
    and are not cut off by the edge of the frame."""
    seen, centres, near, edge = defaultdict(int), defaultdict(list), defaultdict(int), defaultdict(int)
    W, H = size
    for boxes in frames:
        people = [b for b in boxes.values() if b[0] == PERSON]
        for tid, b in boxes.items():
            if b[0] != CAR:
                continue
            seen[tid] += 1
            edge[tid] += b[1] < 0.01 * W or b[3] > 0.99 * W or b[4] > 0.99 * H
            centres[tid].append(((b[1] + b[3]) / 2, (b[2] + b[4]) / 2, b[3] - b[1]))
            z = zone(b)
            near[tid] += sum(feet_in(p, z) for p in people)
    n = len(frames)

    def parked(tid):
        cs = centres[tid]
        drift = max(abs(cs[-1][0] - cs[0][0]), abs(cs[-1][1] - cs[0][1]))
        width = sum(c[2] for c in cs) / len(cs)
        return seen[tid] >= 0.5 * n and drift < 0.8 * width and edge[tid] < 0.2 * seen[tid]

    candidates = [tid for tid in seen if parked(tid)] or list(seen)
    for tid in sorted(candidates, key=lambda t: -near[t]):
        print(f"  candidate car #{tid}: in view {seen[tid]}/{n} frames, person-frames near it {near[tid]}")
    return max(candidates, key=lambda tid: (near[tid], seen[tid]))


def approaches(frames, car_id: int, fps: float):
    """First time each tracked person stays at the watched car for APPROACH_MIN_FRAMES frames."""
    run, events, done = defaultdict(int), [], set()
    inside = []                                   # per frame: person ids currently at the car
    for f, boxes in enumerate(frames):
        car = boxes.get(car_id)
        here = set()
        if car:
            z = zone(car)
            here = {tid for tid, b in boxes.items() if b[0] == PERSON and feet_in(b, z)}
        for tid in list(run):
            if tid not in here:
                run[tid] = 0
        for tid in here:
            run[tid] += 1
            if run[tid] == APPROACH_MIN_FRAMES and tid not in done:
                done.add(tid)
                start = f - APPROACH_MIN_FRAMES + 1
                events.append({"t": round(start / fps, 2), "frame": start, "person_track": tid})
        inside.append(here)
    return events, inside


def render(source: Path, frames, car_id: int, inside, events, model_label: str, fps: float) -> str:
    import cv2

    cap = cv2.VideoCapture(str(source))
    w, h = int(cap.get(3)), int(cap.get(4))
    s = OUT_WIDTH / w
    size = (OUT_WIDTH, int(h * s))
    codec = "avc1"                                # H.264 plays in browsers; mp4v is a fallback
    out = cv2.VideoWriter(str(OUT_VIDEO), cv2.VideoWriter_fourcc(*codec), fps, size)
    if not out.isOpened():
        codec = "mp4v"
        out = cv2.VideoWriter(str(OUT_VIDEO), cv2.VideoWriter_fourcc(*codec), fps, size)
    banner_until, banner_text = -1, ""
    by_frame = {e["frame"]: e for e in events}
    font = cv2.FONT_HERSHEY_SIMPLEX

    def label(img, text, x, y, bg, fg=INK):
        (tw, th), _ = cv2.getTextSize(text, font, 0.45, 1)
        y = max(th + 6, y)
        cv2.rectangle(img, (x, y - th - 6), (x + tw + 8, y), bg, -1)
        cv2.putText(img, text, (x + 4, y - 4), font, 0.45, fg, 1, cv2.LINE_AA)

    for f, boxes in enumerate(frames):
        ok, img = cap.read()
        if not ok:
            break
        img = cv2.resize(img, size)
        for tid, (c, x1, y1, x2, y2, cf) in boxes.items():
            p1, p2 = (int(x1 * s), int(y1 * s)), (int(x2 * s), int(y2 * s))
            if c == CAR and tid == car_id:
                z = [int(v * s) for v in zone(boxes[tid])]
                cv2.rectangle(img, (z[0], z[1]), (z[2], z[3]), AMBER, 1, cv2.LINE_AA)
                cv2.rectangle(img, p1, p2, AMBER, 3, cv2.LINE_AA)
                label(img, f"WATCHED CAR #{tid}", p1[0], p1[1], AMBER)
            elif c == CAR:
                cv2.rectangle(img, p1, p2, WHITE, 1, cv2.LINE_AA)
                label(img, f"car #{tid} {cf:.2f}", p1[0], p1[1], WHITE)
            else:
                at_car = tid in inside[f]
                col = RED if at_car else BLUE
                cv2.rectangle(img, p1, p2, col, 2, cv2.LINE_AA)
                label(img, f"person #{tid}" + (" AT CAR" if at_car else ""), p1[0], p1[1], col, (255, 255, 255))
        if f in by_frame:
            banner_until, banner_text = f + int(2.5 * fps), f"APPROACH DETECTED: person #{by_frame[f]['person_track']} at watched car #{car_id}"
        cv2.rectangle(img, (0, 0), (size[0], 30), INK, -1)
        cv2.putText(img, f"{model_label} + ByteTrack  |  people & vehicle tracking  |  Haltkey car park watch",
                    (10, 20), font, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        if f <= banner_until:
            cv2.rectangle(img, (0, size[1] - 44), (size[0], size[1]), RED, -1)
            cv2.putText(img, banner_text, (14, size[1] - 15), font, 0.7, (255, 255, 255), 2, cv2.LINE_AA)
        out.write(img)
    out.release()
    cap.release()
    return codec


def main() -> None:
    import cv2

    ap = argparse.ArgumentParser(description="Run YOLO11 on the car park clip")
    ap.add_argument("--source", type=Path, default=SOURCE)
    ap.add_argument("--model", default="yolo11s.pt")
    ap.add_argument("--conf", type=float, default=0.3)
    a = ap.parse_args()

    cap = cv2.VideoCapture(str(a.source))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    size = (int(cap.get(3)), int(cap.get(4)))
    cap.release()
    model_label = Path(a.model).stem.upper()
    print(f"Tracking {a.source.name} with {a.model} on {_device()}…")
    frames = track(a.source, a.model, a.conf)
    car_id = pick_watched_car(frames, size)
    events, inside = approaches(frames, car_id, fps)
    codec = render(a.source, frames, car_id, inside, events, model_label, fps)
    n = len(frames)
    count = lambda cls: round(sum(sum(b[0] == cls for b in fr.values()) for fr in frames) / max(1, n), 1)  # noqa: E731
    info = {
        "model": Path(a.model).stem, "tracker": "bytetrack", "source": a.source.name,
        "video": OUT_VIDEO.name, "codec": codec, "fps": fps, "frames": n,
        "duration_s": round(n / fps, 2), "watched_car_track": car_id,
        "avg_people_per_frame": count(PERSON), "avg_cars_per_frame": count(CAR),
        "approach_rule": f"feet inside enlarged car box for {APPROACH_MIN_FRAMES}+ frames",
        "events": events,
    }
    OUT_EVENTS.write_text(json.dumps(info, indent=2) + "\n")
    print(f"Watched car #{car_id}; {len(events)} approach events:", [(e['t'], e['person_track']) for e in events])
    print("Wrote", OUT_VIDEO, f"({codec}) and", OUT_EVENTS)


if __name__ == "__main__":
    main()
