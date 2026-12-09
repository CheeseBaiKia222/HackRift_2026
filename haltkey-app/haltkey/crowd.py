"""YOLO11 crowd monitoring for the club cameras: anonymous people counts, no identities.

    pip install -r requirements-vision.txt
    python -m haltkey.crowd                  # processes ClubLvl1.mp4 and ClubLvl2.mp4

Runs once, before the demo (offline), like haltkey.vision:

1. Track people in every frame with YOLO11s + ByteTrack. Each person gets a tracking
   number only. There is no face recognition and no link to guest names. Runs at 1280 px
   because people are small in these wide shots.
2. Headcount = people in view, smoothed with a 1-second rolling median so a missed or
   doubled detection for a frame or two does not make the number jump.
3. Each camera view has a venue-set limit (CAMERAS below). Busy from 75% of it,
   over limit at or above it.
4. Writes annotated videos plus a counts file that the CCTV tab plays back in sync:
   static/CCTV/ClubLvl1_ai.mp4, ClubLvl2_ai.mp4 and crowd_counts.json
"""

from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from .vision import INK, OUT_WIDTH, PERSON, STATIC, _device, track

# Camera id -> source clip, label and the venue-set limit for people in that camera's view.
CAMERAS = {
    "lvl1": {"source": "ClubLvl1.mp4", "label": "Level 1", "limit": 30},
    "lvl2": {"source": "ClubLvl2.mp4", "label": "Level 2", "limit": 30},
}
OUT_COUNTS = STATIC / "crowd_counts.json"
BUSY_FRACTION = 0.75
SAMPLE_S = 0.5                     # resolution of the count series in the JSON
IMGSZ = 1280                       # people are small in these wide shots; 640 finds about half of them

# Colours (BGR)
TEAL, YELLOW, RED, BOX = (100, 179, 22), (117, 204, 237), (71, 70, 236), (224, 160, 60)


def smooth(counts: list[int], window: int) -> list[int]:
    """Centred rolling median, so short detection glitches don't change the headcount."""
    half = window // 2
    return [int(statistics.median(counts[max(0, i - half): i + half + 1])) for i in range(len(counts))]


def level(count: int, limit: int) -> str:
    if count >= limit:
        return "over"
    return "busy" if count >= BUSY_FRACTION * limit else "normal"


def series(smoothed: list[int], fps: float) -> list[list[float]]:
    """[[t_seconds, count], ...] every SAMPLE_S seconds."""
    step = max(1, round(SAMPLE_S * fps))
    return [[round(f / fps, 2), smoothed[f]] for f in range(0, len(smoothed), step)]


def render(source: Path, out_path: Path, frames, smoothed, limit: int, label: str,
           model_label: str, fps: float) -> str:
    import cv2

    cap = cv2.VideoCapture(str(source))
    w, h = int(cap.get(3)), int(cap.get(4))
    s = OUT_WIDTH / w
    size = (OUT_WIDTH, int(h * s))
    codec = "avc1"                                # H.264 plays in browsers; mp4v is a fallback
    out = cv2.VideoWriter(str(out_path), cv2.VideoWriter_fourcc(*codec), fps, size)
    if not out.isOpened():
        codec = "mp4v"
        out = cv2.VideoWriter(str(out_path), cv2.VideoWriter_fourcc(*codec), fps, size)
    font = cv2.FONT_HERSHEY_SIMPLEX
    colour = {"normal": TEAL, "busy": YELLOW, "over": RED}
    text = {"normal": "NORMAL", "busy": "BUSY", "over": "OVER LIMIT"}

    for f, boxes in enumerate(frames):
        ok, img = cap.read()
        if not ok:
            break
        img = cv2.resize(img, size)
        for tid, (_, x1, y1, x2, y2, _) in boxes.items():
            p1, p2 = (int(x1 * s), int(y1 * s)), (int(x2 * s), int(y2 * s))
            cv2.rectangle(img, p1, p2, BOX, 2, cv2.LINE_AA)
            (tw, th), _ = cv2.getTextSize(f"#{tid}", font, 0.42, 1)
            y = max(th + 6, p1[1])
            cv2.rectangle(img, (p1[0], y - th - 6), (p1[0] + tw + 8, y), BOX, -1)
            cv2.putText(img, f"#{tid}", (p1[0] + 4, y - 4), font, 0.42, INK, 1, cv2.LINE_AA)
        cv2.rectangle(img, (0, 0), (size[0], 30), INK, -1)
        cv2.putText(img, f"{model_label} + ByteTrack  |  anonymous people count, no face recognition  |  {label}",
                    (10, 20), font, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        n, lv = smoothed[f], level(smoothed[f], limit)
        msg = f"PEOPLE IN VIEW: {n}/{limit}  {text[lv]}"
        (tw, _), _ = cv2.getTextSize(msg, font, 0.75, 2)
        cv2.rectangle(img, (0, size[1] - 52), (tw + 28, size[1]), colour[lv], -1)
        cv2.putText(img, msg, (14, size[1] - 18), font, 0.75, INK, 2, cv2.LINE_AA)
        out.write(img)
    out.release()
    cap.release()
    return codec


def process(cam_id: str, cam: dict, model: str, conf: float) -> dict:
    import cv2

    source = STATIC / cam["source"]
    out_video = STATIC / cam["source"].replace(".mp4", "_ai.mp4")
    cap = cv2.VideoCapture(str(source))
    fps = cap.get(cv2.CAP_PROP_FPS) or 24.0
    cap.release()
    print(f"Tracking {source.name} with {model} on {_device()}…")
    frames = track(source, model, conf, classes=(PERSON,), imgsz=IMGSZ)
    raw = [len(b) for b in frames]
    smoothed = smooth(raw, max(1, round(fps)))
    model_label = Path(model).stem.upper()
    codec = render(source, out_video, frames, smoothed, cam["limit"], cam["label"], model_label, fps)
    ids = {tid for b in frames for tid in b}
    info = {
        "label": cam["label"], "source": source.name, "video": out_video.name, "codec": codec,
        "fps": fps, "frames": len(frames), "duration_s": round(len(frames) / fps, 2),
        "limit": cam["limit"], "busy_from": round(BUSY_FRACTION * cam["limit"], 1),
        "peak": max(smoothed), "average": round(sum(smoothed) / len(smoothed), 1),
        "tracks_seen": len(ids), "counts": series(smoothed, fps),
    }
    print(f"  {cam['label']}: average {info['average']}, peak {info['peak']} (limit {cam['limit']}), "
          f"{len(ids)} tracks. Wrote {out_video.name} ({codec})")
    return info


def main() -> None:
    ap = argparse.ArgumentParser(description="Run YOLO11 crowd counting on the club cameras")
    ap.add_argument("--model", default="yolo11s.pt")
    ap.add_argument("--conf", type=float, default=0.35)
    a = ap.parse_args()
    cams = {cid: process(cid, cam, a.model, a.conf) for cid, cam in CAMERAS.items()}
    OUT_COUNTS.write_text(json.dumps({
        "model": Path(a.model).stem, "tracker": "bytetrack", "conf": a.conf, "imgsz": IMGSZ,
        "identity": "none: tracking numbers only, no face recognition",
        "smoothing": "1 s rolling median of people in view", "cameras": cams,
    }, indent=2) + "\n")
    print("Wrote", OUT_COUNTS)


if __name__ == "__main__":
    main()
