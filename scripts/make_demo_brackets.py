"""Render synthetic bracketed interiors for trying Folio locally.

    python scripts/make_demo_brackets.py demo-brackets/

Writes DEMO_<room>_<ev>.jpg files: three exposures (-2, 0, +2 EV) of each of
three computer-generated rooms. A bright window and dim corners make the scene
exceed a single exposure's range, which is what HDR fusion is for. The images
are obviously synthetic and contain no real property or person.
"""
import sys
from pathlib import Path

from datetime import datetime, timedelta

import cv2
import numpy as np
from PIL import Image

W, H = 1800, 1200
RNG = np.random.default_rng(7)


def _poly(img, pts, color):
    cv2.fillPoly(img, [np.array(pts, np.int32)], color)


def _gradient(h, w, top, bottom):
    t = np.linspace(0, 1, h)[:, None, None]
    return (np.array(top) * (1 - t) + np.array(bottom) * t) * np.ones((h, w, 3))


def _wood(h, w, base):
    rows = np.arange(h)[:, None]
    cols = np.arange(w)[None, :]
    grain = 0.08 * np.sin(cols / 7.0 + 3 * np.sin(rows / 40.0)) + 0.04 * RNG.standard_normal((h, w))
    planks = ((rows // 46) % 2) * 0.06
    tex = (1 + grain - planks)[..., None]
    return np.clip(tex * np.array(base), 0, None)


def render_room(kind: str) -> np.ndarray:
    """Return linear scene radiance (float32, BGR); 1.0 is mid-grey at 0 EV."""
    img = np.zeros((H, W, 3), np.float32)
    vx0, vy0, vx1, vy1 = 430, 260, 1370, 840  # back wall rectangle
    wall = {"living": (0.55, 0.62, 0.70), "kitchen": (0.62, 0.66, 0.68), "bedroom": (0.50, 0.56, 0.68)}[kind]

    img[:] = np.array(wall) * 0.55  # side walls in shade
    _poly(img, [(0, 0), (W, 0), (vx1, vy0), (vx0, vy0)], tuple(c * 0.75 for c in wall))  # ceiling
    floor = np.zeros_like(img)
    floor[:] = 0
    wood = _wood(H, W, (0.20, 0.33, 0.48))
    mask = np.zeros((H, W), np.uint8)
    _poly(mask, [(vx0, vy1), (vx1, vy1), (W, H), (0, H)], 1)
    img[mask == 1] = wood[mask == 1]
    img[vy0:vy1, vx0:vx1] = wall  # back wall, lit

    # Window with a very bright exterior: the reason this needs HDR.
    wx0, wy0, wx1, wy1 = 640, 320, 1160, 700
    sky = _gradient(wy1 - wy0, wx1 - wx0, (9.0, 6.5, 4.0), (5.0, 5.5, 5.0))
    hills = np.zeros_like(sky)
    xs = np.arange(wx1 - wx0)
    ridge = (220 + 30 * np.sin(xs / 60.0) + 15 * np.sin(xs / 17.0)).astype(int)
    for x, r in enumerate(ridge):
        hills[r:, x] = (1.6, 3.2, 2.2)
    sky = np.where(hills.sum(-1, keepdims=True) > 0, hills, sky)
    img[wy0:wy1, wx0:wx1] = sky
    cv2.rectangle(img, (wx0, wy0), (wx1, wy1), (0.9, 0.9, 0.9), 14)
    cv2.line(img, ((wx0 + wx1) // 2, wy0), ((wx0 + wx1) // 2, wy1), (0.9, 0.9, 0.9), 10)
    cv2.line(img, (wx0, (wy0 + wy1) // 2), (wx1, (wy0 + wy1) // 2), (0.9, 0.9, 0.9), 8)

    # Light pool on the floor under the window.
    pool = np.zeros((H, W), np.float32)
    cv2.ellipse(pool, (900, 1000), (520, 160), 0, 0, 360, 1.0, -1)
    pool = cv2.GaussianBlur(pool, (0, 0), 70)
    img *= (1 + 1.4 * pool)[..., None]

    if kind == "living":
        _poly(img, [(300, 1150), (1500, 1150), (1650, 1020), (450, 1020)], (0.25, 0.30, 0.55))  # rug
        cv2.rectangle(img, (180, 760), (640, 1000), (0.22, 0.25, 0.30), -1)  # sofa
        cv2.rectangle(img, (180, 690), (640, 790), (0.26, 0.29, 0.34), -1)
        for x in (250, 400, 530):
            cv2.rectangle(img, (x, 720), (x + 80, 800), (0.18, 0.40, 0.75), -1)  # cushions
        cv2.rectangle(img, (1250, 880), (1520, 940), (0.12, 0.20, 0.32), -1)  # coffee table
        cv2.rectangle(img, (1240, 760), (1300, 880), (0.20, 0.25, 0.35), -1)  # plant pot
        cv2.circle(img, (1270, 700), 70, (0.10, 0.38, 0.12), -1)
        cv2.rectangle(img, (470, 360), (600, 520), (0.30, 0.30, 0.32), 6)  # frame
        cv2.rectangle(img, (480, 370), (590, 510), (0.55, 0.40, 0.25), -1)
    elif kind == "kitchen":
        cv2.rectangle(img, (430, 600), (1370, 840), (0.70, 0.72, 0.74), -1)  # cabinets
        for x in range(450, 1360, 150):
            cv2.rectangle(img, (x, 620), (x + 130, 820), (0.60, 0.62, 0.64), 4)
            cv2.line(img, (x + 110, 680), (x + 110, 760), (0.25, 0.25, 0.25), 6)
        cv2.rectangle(img, (420, 580), (1380, 605), (0.85, 0.86, 0.86), -1)  # worktop
        cv2.rectangle(img, (250, 880), (1150, 960), (0.85, 0.86, 0.87), -1)  # island
        cv2.rectangle(img, (270, 960), (1130, 1150), (0.18, 0.22, 0.28), -1)
        for x in (420, 700, 980):
            cv2.line(img, (x, 0), (x, 240), (0.2, 0.2, 0.2), 4)  # pendants
            cv2.ellipse(img, (x, 260), (60, 30), 0, 180, 360, (3.5, 3.8, 4.2), -1)
    else:  # bedroom
        cv2.rectangle(img, (520, 760), (1280, 1080), (0.80, 0.82, 0.86), -1)  # duvet
        cv2.rectangle(img, (500, 560), (1300, 780), (0.20, 0.25, 0.38), -1)  # headboard
        for x in (580, 950):
            cv2.rectangle(img, (x, 700), (x + 270, 800), (0.92, 0.93, 0.95), -1)  # pillows
        cv2.rectangle(img, (520, 900), (1280, 960), (0.35, 0.30, 0.55), -1)  # throw
        for x in (330, 1340):
            cv2.rectangle(img, (x, 820), (x + 130, 960), (0.18, 0.28, 0.40), -1)  # nightstands
            cv2.circle(img, (x + 65, 760), 45, (3.0, 3.4, 4.0), -1)  # lamps

    _artwork(img, kind)
    _bookshelf(img) if kind != "kitchen" else _backsplash(img)

    # Plaster/fabric texture shared by every exposure: gives the alignment and
    # same-scene checks real features to match, as a real room would.
    grain = cv2.GaussianBlur(RNG.standard_normal((H, W)).astype(np.float32), (0, 0), 1.8)
    texture = 1 + 0.12 * grain[..., None] + 0.01 * RNG.standard_normal((H, W, 1))
    return (img * texture).astype(np.float32)


def _artwork(img, kind):
    """An abstract framed print: lots of edges and corners, like real wall art."""
    x0, y0 = (1180, 330) if kind != "living" else (440, 340)
    w, h = 170, 220
    cv2.rectangle(img, (x0 - 10, y0 - 10), (x0 + w + 10, y0 + h + 10), (0.12, 0.12, 0.12), -1)
    cv2.rectangle(img, (x0, y0), (x0 + w, y0 + h), (0.85, 0.85, 0.82), -1)
    rng = np.random.default_rng(len(kind))
    for _ in range(18):
        cx, cy = int(rng.integers(x0 + 10, x0 + w - 10)), int(rng.integers(y0 + 10, y0 + h - 10))
        color = tuple(float(c) for c in rng.uniform(0.05, 0.8, 3))
        if rng.random() < 0.5:
            cv2.circle(img, (cx, cy), int(rng.integers(6, 26)), color, -1)
        else:
            cv2.rectangle(img, (cx - 12, cy - 9), (cx + int(rng.integers(8, 30)), cy + int(rng.integers(6, 24))), color, -1)


def _bookshelf(img):
    rng = np.random.default_rng(11)
    x0, y0, x1 = 1700, 300, 1800
    cv2.rectangle(img, (x0 - 260, y0), (x1, 820), (0.16, 0.22, 0.30), -1)
    for shelf in range(4):
        y = y0 + 20 + shelf * 125
        x = x0 - 245
        while x < x1 - 20:
            bw = int(rng.integers(12, 30))
            bh = int(rng.integers(70, 105))
            color = tuple(float(c) for c in rng.uniform(0.08, 0.75, 3))
            cv2.rectangle(img, (x, y + 105 - bh), (x + bw, y + 105), color, -1)
            x += bw + 3
        cv2.rectangle(img, (x0 - 260, y + 105), (x1, y + 115), (0.30, 0.36, 0.45), -1)


def _backsplash(img):
    for y in range(430, 580, 24):
        for x in range(430 + (12 if (y // 24) % 2 else 0), 1370, 48):
            tone = 0.80 + 0.12 * ((x * 7 + y * 13) % 5) / 5
            cv2.rectangle(img, (x, y), (x + 44, y + 20), (tone, tone * 0.98, tone * 0.95), -1)


def expose(radiance: np.ndarray, ev: float) -> np.ndarray:
    """Simulate a camera exposure: scale, clip, gamma, 8-bit."""
    scaled = radiance * (2.0 ** ev) * 0.55
    return (np.clip(scaled, 0, 1) ** (1 / 2.2) * 255).astype(np.uint8)


def _exif(shot_time: datetime, ev: int) -> bytes:
    """Capture time and exposure tags, so Folio groups brackets the way it does for camera files."""
    exif = Image.Exif()
    exif[0x010F] = "DEMO"  # Make
    exif[0x0110] = "Synthetic bracket"  # Model
    ifd = exif.get_ifd(0x8769)
    ifd[0x9003] = shot_time.strftime("%Y:%m:%d %H:%M:%S")  # DateTimeOriginal
    ifd[0x9204] = float(ev)  # ExposureBiasValue
    ifd[0x829A] = (1 / 60) * (2.0 ** ev)  # ExposureTime
    ifd[0x829D] = 8.0  # FNumber
    ifd[0x8827] = 100  # ISO
    return exif.tobytes()


def main(out_dir: str) -> None:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    start = datetime(2026, 1, 15, 10, 0, 0)
    for room_idx, kind in enumerate(("living", "kitchen", "bedroom")):
        radiance = render_room(kind)
        for shot_idx, (ev, tag) in enumerate(((-2, "m2"), (0, "0"), (2, "p2"))):
            path = out / f"DEMO_{kind}_{tag}ev.jpg"
            rgb = cv2.cvtColor(expose(radiance, ev), cv2.COLOR_BGR2RGB)
            shot_time = start + timedelta(minutes=5 * room_idx, seconds=shot_idx)
            Image.fromarray(rgb).save(path, quality=90, exif=_exif(shot_time, ev))
            print(path)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "demo-brackets")
