#!/usr/bin/env python3
"""Generate cute, anime-style "big eyes" animations for ELMO's face screen (looping GIFs).

  python tools/generate_eyes.py                    # size from config/robot.json (screen)
  python tools/generate_eyes.py --width 1280 --height 720 --mp4

Output (assets/eyes/): cg_eyes_idle.gif, cg_eyes_happy.gif, cg_eyes_sad.gif,
cg_eyes_look_left.gif, cg_eyes_look_right.gif (+ .mp4 with --mp4) and previews in
assets/eyes/previews/ (eyes_preview.png contact sheet, index.html to view the GIFs).
Same set is used in both conditions. Black background (ELMO's screen page is black).
"""
from __future__ import annotations

import argparse
import json
import math
import random
import shutil
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageChops, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "eyes"
SS = 2  # supersampling factor

BG = (0, 0, 0)
WHITE = (250, 251, 255)
IRIS_TOP = (24, 34, 110)
IRIS_BOTTOM = (70, 190, 255)
PUPIL = (10, 14, 46)
LASH = (235, 238, 255)
LID = (28, 36, 92)
PINK = (255, 120, 160)
BLUSH = (215, 95, 140)
GOLD = (255, 226, 120)
TEAR = (120, 200, 255)


# ----------------------------------------------------------------------------- primitives
def vgrad(size: Tuple[int, int], top, bottom) -> Image.Image:
    w, h = size
    g = Image.new("RGB", (1, h))
    for y in range(h):
        t = y / max(1, h - 1)
        g.putpixel((0, y), tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    return g.resize((w, h))


def ellipse_mask(size, box) -> Image.Image:
    m = Image.new("L", size, 0)
    ImageDraw.Draw(m).ellipse(box, fill=255)
    return m


def star(d: ImageDraw.ImageDraw, cx, cy, r, color, k=0.28):
    pts = []
    for i in range(8):
        ang = math.pi / 4 * i - math.pi / 2
        rr = r if i % 2 == 0 else r * k
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    d.polygon(pts, fill=color)


def heart(d: ImageDraw.ImageDraw, cx, cy, s, color):
    pts = []
    for i in range(60):
        t = 2 * math.pi * i / 60
        x = 16 * math.sin(t) ** 3
        y = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
        pts.append((cx + x * s / 16, cy + y * s / 16))
    d.polygon(pts, fill=color)


class Canvas:
    def __init__(self, W, H):
        self.W, self.H = W * SS, H * SS
        self.img = Image.new("RGB", (self.W, self.H), BG)
        self.d = ImageDraw.Draw(self.img, "RGBA")

    def final(self, W, H) -> Image.Image:
        return self.img.resize((W, H), Image.LANCZOS)


# ----------------------------------------------------------------------------- eye parts
def eye_geometry(c: Canvas, side: int):
    """side -1 = left eye on screen, +1 = right eye."""
    ew, eh = c.W * 0.215, c.H * 0.66
    cx = c.W / 2 + side * c.W * 0.20
    cy = c.H * 0.49
    return cx, cy, ew, eh


def draw_open_eye(c: Canvas, side: int, look=(0.0, 0.0), openness=1.0, shimmer=0.0,
                  sad=False, watery=0.0):
    cx, cy, ew, eh = eye_geometry(c, side)
    vis_h = eh * max(0.06, openness)
    vcy = cy + (eh - vis_h) * 0.30  # lid comes down from the top
    box = (cx - ew / 2, vcy - vis_h / 2, cx + ew / 2, vcy + vis_h / 2)
    layer = Image.new("RGB", (c.W, c.H), BG)
    ld = ImageDraw.Draw(layer, "RGBA")
    # white of the eye
    ld.ellipse((cx - ew / 2, cy - eh / 2, cx + ew / 2, cy + eh / 2), fill=WHITE)
    # iris with vertical gradient
    iw, ih = ew * 0.84, eh * 0.80
    ix = cx + look[0] * ew * 0.20
    iy = cy + eh * 0.06 + look[1] * eh * 0.10
    ibox = [int(ix - iw / 2), int(iy - ih / 2), int(ix + iw / 2), int(iy + ih / 2)]
    grad = vgrad((ibox[2] - ibox[0], ibox[3] - ibox[1]), IRIS_TOP, IRIS_BOTTOM)
    layer.paste(grad, (ibox[0], ibox[1]), ellipse_mask(grad.size, (0, 0, grad.size[0] - 1, grad.size[1] - 1)))
    # pupil + soft ring
    pw, ph = iw * 0.46, ih * 0.50
    ld.ellipse((ix - pw / 2, iy - ph / 2 - ih * 0.04, ix + pw / 2, iy + ph / 2 - ih * 0.04), fill=PUPIL)
    ld.ellipse((ix - iw * 0.36, iy + ih * 0.10, ix + iw * 0.36, iy + ih * 0.44), fill=(140, 230, 255, 70))
    # highlights (big glossy + small), shimmer changes their size slightly
    s = 1.0 + 0.08 * shimmer
    hx, hy = ix - iw * 0.20, iy - ih * 0.20
    ld.ellipse((hx - iw * 0.20 * s, hy - ih * 0.16 * s, hx + iw * 0.20 * s, hy + ih * 0.16 * s), fill=WHITE)
    ld.ellipse((ix + iw * 0.12, iy + ih * 0.14, ix + iw * 0.12 + iw * 0.15 * s, iy + ih * 0.14 + iw * 0.15 * s),
               fill=WHITE)
    star(ld, ix + iw * 0.22, iy - ih * 0.28, iw * 0.07 * (0.8 + 0.4 * shimmer), (255, 255, 255, 230))
    if watery > 0:  # glossy wet line + extra highlights
        ld.ellipse((ix - iw * 0.40, iy + ih * 0.18, ix + iw * 0.40, iy + ih * 0.42),
                   fill=(200, 240, 255, int(110 * watery)))
        ld.ellipse((ix - iw * 0.05, iy + ih * 0.05, ix + iw * 0.07, iy + ih * 0.15), fill=(255, 255, 255, 220))
    # clip to the visible (partly closed) eye shape
    mask = ellipse_mask((c.W, c.H), box)
    if sad:  # droopy outer upper lid
        md = ImageDraw.Draw(mask)
        outer = cx + side * ew * 0.6
        inner = cx - side * ew * 0.6
        md.polygon([(outer, vcy - vis_h * 0.62), (inner, vcy - vis_h * 0.62),
                    (inner, vcy - vis_h * 0.50), (outer, vcy - vis_h * 0.22)], fill=0)
    c.img.paste(layer, (0, 0), mask)
    # lash line along the top of the visible eye + two lash flicks at the outer corner
    lw = max(2, int(c.H * 0.016))
    if sad:
        outer = cx + side * ew * 0.48
        inner = cx - side * ew * 0.45
        c.d.line([(inner, vcy - vis_h * 0.47), (cx, vcy - vis_h * 0.43), (outer, vcy - vis_h * 0.25)],
                 fill=LASH, width=lw, joint="curve")
    else:
        # thick dark upper lid inside the white, light lash flicks attached at the outer corner
        inset = lw * 0.6
        c.d.arc((box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset),
                start=205, end=335, fill=LID, width=int(lw * 1.6))
        for k, ang in enumerate((28, 12)):
            a = math.radians(ang)
            bx = cx + side * (ew / 2) * math.cos(a)
            by = vcy - (vis_h / 2) * math.sin(a)
            ln = ew * (0.17 - 0.04 * k)
            tip = (bx + side * ln * math.cos(math.radians(35 - 15 * k)),
                   by - ln * math.sin(math.radians(35 - 15 * k)))
            c.d.line([(bx - side * lw * 0.3, by), tip], fill=LASH, width=lw)


def draw_closed_eye(c: Canvas, side: int):
    cx, cy, ew, eh = eye_geometry(c, side)
    lw = max(3, int(c.H * 0.02))
    box = (cx - ew / 2, cy - eh * 0.05, cx + ew / 2, cy + eh * 0.35)
    c.d.arc(box, start=15, end=165, fill=LASH, width=lw)
    ox = cx + side * ew * 0.47
    c.d.line([(ox, cy + eh * 0.14), (ox + side * ew * 0.14, cy + eh * 0.10)], fill=LASH, width=lw)


def draw_happy_eye(c: Canvas, side: int, bounce=0.0):
    cx, cy, ew, eh = eye_geometry(c, side)
    cy -= eh * 0.06 + bounce * c.H * 0.02
    lw = max(6, int(c.H * 0.06))
    box = (cx - ew * 0.52, cy - eh * 0.26, cx + ew * 0.52, cy + eh * 0.46)
    c.d.arc(box, start=195, end=345, fill=(120, 210, 255), width=lw)
    inner = (box[0] + lw * 0.35, box[1] + lw * 0.35, box[2] - lw * 0.35, box[3] - lw * 0.35)
    c.d.arc(inner, start=210, end=330, fill=(220, 245, 255), width=max(2, lw // 4))


def draw_blush(c: Canvas, alpha=110):
    for side in (-1, 1):
        cx, cy, ew, eh = eye_geometry(c, side)
        bx, by = cx + side * ew * 0.10, cy + eh * 0.48
        c.d.ellipse((bx - ew * 0.30, by - eh * 0.06, bx + ew * 0.30, by + eh * 0.06), fill=BLUSH)
        for k in (-1, 0, 1):  # little anime blush strokes
            x = bx + k * ew * 0.12
            c.d.line([(x - ew * 0.03, by + eh * 0.03), (x + ew * 0.03, by - eh * 0.03)],
                     fill=(255, 190, 210, 200), width=max(2, int(c.H * 0.006)))


def draw_brows_sad(c: Canvas):
    for side in (-1, 1):
        cx, cy, ew, eh = eye_geometry(c, side)
        y = cy - eh * 0.62
        inner = (cx - side * ew * 0.40, y - eh * 0.07)
        outer = (cx + side * ew * 0.42, y + eh * 0.05)
        c.d.line([inner, outer], fill=LASH, width=max(4, int(c.H * 0.022)))


def draw_tear(c: Canvas, side: int, phase: float):
    """phase 0..1: drop forms at lower outer rim, then falls."""
    cx, cy, ew, eh = eye_geometry(c, side)
    x0 = cx + side * ew * 0.30
    y0 = cy + eh * 0.40
    if phase < 0.35:
        r = ew * 0.05 + ew * 0.05 * (phase / 0.35)
        y = y0
    else:
        r = ew * 0.10
        y = y0 + (phase - 0.35) / 0.65 * c.H * 0.45
    pts = [(x0, y - r * 2.2)]
    for i in range(0, 181, 15):
        a = math.radians(i)
        pts.append((x0 + r * math.cos(a), y + r * math.sin(a)))
    c.d.polygon(pts, fill=TEAR + (235,))
    c.d.ellipse((x0 - r * 0.45, y - r * 0.2, x0 - r * 0.05, y + r * 0.3), fill=(255, 255, 255, 220))


# ----------------------------------------------------------------------------- animations
def anim_idle(W, H, look=(0.0, 0.0)):
    frames, durs = [], []
    blink = {0: 1.0, 1: 0.55, 2: 0.15, 3: 0.0, 4: 0.2, 5: 0.6}
    timeline = []  # (openness, shimmer, duration_ms)
    for t in range(26):
        timeline.append((1.0, math.sin(t / 26 * 2 * math.pi), 100))
    for k in range(1, 6):
        timeline.append((blink[k], 0.0, 40))
    for t in range(20):
        timeline.append((1.0, math.sin(t / 20 * 2 * math.pi), 100))
    for k in range(1, 6):  # double blink
        timeline.append((blink[k], 0.0, 40))
    for k in range(1, 6):
        timeline.append((blink[k], 0.0, 40))
    for t in range(10):
        timeline.append((1.0, math.sin(t / 10 * 2 * math.pi), 100))
    for openness, sh, ms in timeline:
        c = Canvas(W, H)
        for side in (-1, 1):
            if openness <= 0.02:
                draw_closed_eye(c, side)
            else:
                draw_open_eye(c, side, look=look, openness=openness, shimmer=sh)
        frames.append(c.final(W, H))
        durs.append(ms)
    return frames, durs


def anim_happy(W, H):
    rng = random.Random(7)
    sparkles = [(rng.uniform(0.05, 0.95), rng.uniform(0.08, 0.92), rng.uniform(0.6, 1.3), rng.uniform(0, 1))
                for _ in range(12)]
    hearts = [(rng.uniform(0.30, 0.70), rng.uniform(0, 1), rng.uniform(0.7, 1.2)) for _ in range(5)]
    frames, durs = [], []
    n = 24
    for f in range(n):
        t = f / n
        c = Canvas(W, H)
        draw_blush(c)
        bounce = abs(math.sin(t * 2 * math.pi * 2))
        for side in (-1, 1):
            draw_happy_eye(c, side, bounce)
        for (sx, sy, sz, ph) in sparkles:
            tw = 0.5 + 0.5 * math.sin(2 * math.pi * (t * 2 + ph))
            if tw > 0.15:
                star(c.d, sx * c.W, sy * c.H, c.H * 0.035 * sz * tw, GOLD + (int(255 * tw),))
        for (hx, ph, sz) in hearts:
            p = (t + ph) % 1.0
            y = c.H * (0.98 - 0.85 * p)
            x = hx * c.W + math.sin(p * 2 * math.pi) * c.W * 0.02
            fade = 1.0 if p < 0.7 else max(0.0, (1 - p) / 0.3)
            heart(c.d, x, y, c.H * 0.035 * sz, tuple(int(v * fade) for v in PINK))
        frames.append(c.final(W, H))
        durs.append(70)
    return frames, durs


def anim_sad(W, H):
    frames, durs = [], []
    n = 30
    for f in range(n):
        t = f / n
        c = Canvas(W, H)
        draw_brows_sad(c)
        for side in (-1, 1):
            draw_open_eye(c, side, look=(0.0, 0.45), openness=0.86, shimmer=math.sin(t * 2 * math.pi),
                          sad=True, watery=0.7 + 0.3 * math.sin(t * 4 * math.pi))
            draw_tear(c, side, (t + (0.0 if side < 0 else 0.5)) % 1.0)
        frames.append(c.final(W, H))
        durs.append(70)
    return frames, durs


# ----------------------------------------------------------------------------- output
def save_gif(frames: List[Image.Image], durs: List[int], path: Path):
    # merge identical consecutive frames
    mf, md = [frames[0]], [durs[0]]
    for im, d in zip(frames[1:], durs[1:]):
        if ImageChops.difference(im, mf[-1]).getbbox() is None:
            md[-1] += d
        else:
            mf.append(im)
            md.append(d)
    # one global palette (no dithering -> no frame-to-frame noise)
    sheet = Image.new("RGB", (mf[0].width, mf[0].height * min(len(mf), 6)))
    for i, im in enumerate(mf[:: max(1, len(mf) // 6)][:6]):
        sheet.paste(im, (0, i * im.height))
    pal = sheet.quantize(colors=255, method=Image.Quantize.MEDIANCUT)
    q = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in mf]
    q[0].save(path, save_all=True, append_images=q[1:], duration=md, loop=0, optimize=False, disposal=1)
    return len(mf)


def save_mp4(frames, durs, path: Path, ffmpeg: str):
    tmp = path.with_suffix(".frames")
    tmp.mkdir(exist_ok=True)
    try:
        lines = []
        for i, (im, d) in enumerate(zip(frames, durs)):
            p = tmp / f"f{i:04d}.png"
            im.save(p)
            lines += [f"file '{p.name}'", f"duration {d / 1000:.3f}"]
        lines.append(f"file 'f{len(frames) - 1:04d}.png'")
        (tmp / "list.txt").write_text("\n".join(lines))
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                        "-i", str(tmp / "list.txt"), "-vf", "fps=25,format=yuv420p", "-c:v", "libx264",
                        "-movflags", "+faststart", str(path)], check=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    try:
        screen = json.loads((ROOT / "config" / "robot.json").read_text())["screen"]
    except Exception:  # noqa: BLE001
        screen = {"width": 960, "height": 540}
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--width", type=int, default=int(screen.get("width", 960)))
    ap.add_argument("--height", type=int, default=int(screen.get("height", 540)))
    ap.add_argument("--mp4", action="store_true", help="also write MP4 versions (needs ffmpeg)")
    ap.add_argument("--out-dir", default=str(OUT))
    a = ap.parse_args()
    W, H = a.width, a.height
    out = Path(a.out_dir)
    (out / "previews").mkdir(parents=True, exist_ok=True)
    anims = {
        "cg_eyes_idle": anim_idle(W, H),
        "cg_eyes_happy": anim_happy(W, H),
        "cg_eyes_sad": anim_sad(W, H),
        "cg_eyes_look_left": anim_idle(W, H, look=(-1.0, 0.0)),
        "cg_eyes_look_right": anim_idle(W, H, look=(1.0, 0.0)),
    }
    ff = shutil.which("ffmpeg") if a.mp4 else None
    thumbs = []
    for name, (frames, durs) in anims.items():
        n = save_gif(frames, durs, out / f"{name}.gif")
        size = (out / f"{name}.gif").stat().st_size / 1024
        print(f"  {name}.gif  {W}x{H}  {n} frames  {size:.0f} KB")
        if ff:
            save_mp4(frames, durs, out / f"{name}.mp4", ff)
        picks = [frames[0], frames[len(frames) // 3], frames[(2 * len(frames)) // 3]]
        if name == "cg_eyes_idle":
            picks[1] = frames[28]  # mid-blink
        thumbs.append((name, picks))
    # contact sheet
    tw, th = 320, int(320 * H / W)
    sheet = Image.new("RGB", (tw * 3 + 40, (th + 30) * len(thumbs) + 10), (40, 40, 48))
    sd = ImageDraw.Draw(sheet)
    for r, (name, picks) in enumerate(thumbs):
        y = 10 + r * (th + 30)
        sd.text((10, y), name, fill=(230, 230, 240))
        for k, im in enumerate(picks):
            sheet.paste(im.resize((tw, th), Image.LANCZOS), (10 + k * (tw + 10), y + 16))
    sheet.save(out / "previews" / "eyes_preview.png")
    html = ["<!doctype html><meta charset='utf-8'><title>ELMO eyes preview</title>",
            "<style>body{background:#222;color:#eee;font-family:sans-serif}figure{display:inline-block;margin:10px}"
            "img{width:480px;aspect-ratio:16/9;background:#000;object-fit:contain;border:1px solid #555}</style>",
            f"<h1>ELMO eyes ({W}x{H})</h1>"]
    for name in anims:
        html.append(f"<figure><img src='../{name}.gif'><figcaption>{name}.gif</figcaption></figure>")
    (out / "previews" / "index.html").write_text("\n".join(html), encoding="utf-8")
    print(f"previews: {out / 'previews' / 'eyes_preview.png'} and {out / 'previews' / 'index.html'}")


if __name__ == "__main__":
    sys.exit(main())
