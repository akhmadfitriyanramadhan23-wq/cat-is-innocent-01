#!/usr/bin/env python3
"""One Image: The Cat Is Innocent.

A single-frame visual gag, drawn from scratch with a tiny stdlib rasterizer:
a supremely composed orange cat sits primly under a golden halo, eyes closed
in saintly calm -- with one enormous yellow feather stuck on its head, an
empty birdcage standing open beside it, and a trail of matching yellow
feathers leading from the cage door straight to its paws.

Bold flat shapes and a high-contrast palette keep the one clue (the feather
plus the empty cage) readable at thumbnail size. No text anywhere.

Deterministic: fixed geometry, no randomness, no clock, no network.
Writes a 1024x1024 PNG to the path given as argv[1], else
$MAKEFUN_OUTPUT_DIR/entry.png, else /output/entry.png.
"""

import math
import os
import struct
import sys
import zlib

W = H = 1024
SS = 2  # supersampling factor; shapes are drawn at 2048 and box-downsampled


class Canvas:
    """Flat RGB canvas with scanline-span shape fills (fast in pure Python)."""

    def __init__(self, w, h, bg):
        self.w, self.h = w, h
        self.px = bytearray(bytes(bg) * (w * h))

    def _span(self, y, x0, x1, rgb):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(round(x0)))
        x1 = min(self.w - 1, int(round(x1)))
        if x1 < x0:
            return
        i = (y * self.w + x0) * 3
        self.px[i:i + (x1 - x0 + 1) * 3] = bytes(rgb) * (x1 - x0 + 1)

    def rect(self, x0, y0, x1, y1, rgb):
        for y in range(int(round(y0)), int(round(y1)) + 1):
            self._span(y, x0, x1, rgb)

    def ellipse(self, cx, cy, rx, ry, rgb):
        y0, y1 = int(math.floor(cy - ry)), int(math.ceil(cy + ry))
        for y in range(y0, y1 + 1):
            t = (y - cy) / ry
            if abs(t) >= 1.0:
                continue
            dx = rx * math.sqrt(1.0 - t * t)
            self._span(y, cx - dx, cx + dx, rgb)

    def circle(self, cx, cy, r, rgb):
        self.ellipse(cx, cy, r, r, rgb)

    def polygon(self, pts, rgb):
        ys = [p[1] for p in pts]
        y0, y1 = int(math.floor(min(ys))), int(math.ceil(max(ys)))
        n = len(pts)
        for y in range(y0, y1 + 1):
            xs = []
            for i in range(n):
                x1, yy1 = pts[i]
                x2, yy2 = pts[(i + 1) % n]
                if yy1 == yy2:
                    continue
                if (yy1 <= y < yy2) or (yy2 <= y < yy1):
                    xs.append(x1 + (y - yy1) * (x2 - x1) / (yy2 - yy1))
            xs.sort()
            for i in range(0, len(xs) - 1, 2):
                self._span(y, xs[i], xs[i + 1], rgb)

    def thick_line(self, x0, y0, x1, y1, width, rgb):
        """A capsule, stamped as circles along the segment."""
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(dist / max(2.0, width * 0.35)))
        for i in range(steps + 1):
            t = i / steps
            self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, width / 2.0, rgb)

    def arc(self, cx, cy, rx, ry, a0, a1, width, rgb):
        steps = max(8, int(abs(a1 - a0) * max(rx, ry) / max(2.0, width * 0.35)))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            self.circle(cx + rx * math.cos(a), cy + ry * math.sin(a), width / 2.0, rgb)

    def ring(self, cx, cy, rx, ry, width, rgb):
        self.arc(cx, cy, rx, ry, 0.0, math.tau, width, rgb)

    def rounded_rect(self, x0, y0, x1, y1, r, rgb):
        self.rect(x0 + r, y0, x1 - r, y1, rgb)
        self.rect(x0, y0 + r, x1, y1 - r, rgb)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                       (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.circle(cx, cy, r, rgb)

    def downsample(self, factor):
        w, h = self.w // factor, self.h // factor
        src, out = self.px, bytearray(w * h * 3)
        sw = self.w
        for y in range(h):
            for x in range(w):
                o = (y * w + x) * 3
                for c in range(3):
                    total = 0
                    for dy in range(factor):
                        base = ((y * factor + dy) * sw + x * factor) * 3 + c
                        for dx in range(factor):
                            total += src[base + dx * 3]
                    out[o + c] = total // (factor * factor)
        return w, h, bytes(out)


# Palette: deep teal wall so the orange cat and yellow feathers pop.
TEAL = (18, 102, 107)
TEAL_DARK = (12, 79, 84)
FLOOR = (240, 205, 140)
FLOOR_LINE = (214, 172, 104)
RUG = (176, 44, 74)
RUG_EDGE = (140, 32, 58)
NAVY = (26, 34, 64)
CAGE_GLOW = (255, 236, 170)
ORANGE = (243, 140, 44)
ORANGE_DARK = (205, 102, 26)
CREAM = (255, 240, 214)
PINK = (244, 140, 160)
INK = (38, 28, 34)
YELLOW = (255, 209, 26)
YELLOW_DARK = (232, 164, 10)
GOLD = (255, 196, 0)
WHITE = (255, 255, 255)


def feather(cv, cx, cy, length, width, angle_deg, rgb=YELLOW, shaft=YELLOW_DARK):
    """One big, unmistakable feather: pointed oval vane, barbs, thick shaft."""
    a = math.radians(angle_deg)
    ux, uy = math.cos(a), math.sin(a)          # along the feather
    vx, vy = -uy, ux                            # across the feather
    pts = []
    steps = 28
    for i in range(steps + 1):                  # one side, base -> tip
        t = i / steps
        half = width * math.sin(math.pi * (0.12 + 0.88 * t)) * (1.0 - 0.55 * t)
        pts.append((cx + ux * length * (t - 0.5) + vx * half,
                    cy + uy * length * (t - 0.5) + vy * half))
    for i in range(steps, -1, -1):              # other side, tip -> base
        t = i / steps
        half = width * math.sin(math.pi * (0.12 + 0.88 * t)) * (1.0 - 0.55 * t)
        pts.append((cx + ux * length * (t - 0.5) - vx * half,
                    cy + uy * length * (t - 0.5) - vy * half))
    cv.polygon(pts, rgb)
    # Fluffy scalloped edge so it reads as a feather, never a leaf.
    for i in range(1, 14):
        t = i / 14.0
        half = width * math.sin(math.pi * (0.12 + 0.88 * t)) * (1.0 - 0.55 * t)
        for s in (1, -1):
            cv.circle(cx + ux * length * (t - 0.5) + vx * half * s,
                      cy + uy * length * (t - 0.5) + vy * half * s,
                      width * 0.20, rgb)
    # Barbs: fine strokes angled toward the tip.
    for i in range(2, 12):
        t = i / 12.0
        bx = cx + ux * length * (t - 0.5)
        by = cy + uy * length * (t - 0.5)
        half = width * math.sin(math.pi * (0.12 + 0.88 * t)) * (1.0 - 0.55 * t) * 0.88
        for s in (1, -1):
            cv.thick_line(bx, by,
                          bx + vx * half * s + ux * length * 0.09,
                          by + vy * half * s + uy * length * 0.09,
                          max(2.5, width * 0.055), shaft)
    # Shaft, poking out past the base like a quill.
    cv.thick_line(cx - ux * length * 0.62, cy - uy * length * 0.62,
                  cx + ux * length * 0.5, cy + uy * length * 0.5,
                  max(4.0, width * 0.14), shaft)


def draw():
    s = SS
    cv = Canvas(W * s, H * s, TEAL)

    def X(v):
        return v * s

    # --- Room: teal wall, warm floor, red rug -------------------------------
    cv.rect(0, X(730), X(1024), X(1024), FLOOR)
    for fx in range(0, 1025, 128):              # floor boards
        cv.thick_line(X(fx), X(1024), X(fx + 90), X(730), X(5), FLOOR_LINE)
    cv.rect(0, X(722), X(1024), X(738), TEAL_DARK)
    cv.ellipse(X(512), X(905), X(470), X(105), RUG_EDGE)
    cv.ellipse(X(512), X(898), X(448), X(96), RUG)

    # --- The empty birdcage (left) ------------------------------------------
    # Pale glow disc behind the bars so the cage reads at thumbnail size.
    cv.ellipse(X(255), X(460), X(205), X(285), CAGE_GLOW)
    # Stand pole and foot.
    cv.rect(X(243), X(770), X(267), X(935), NAVY)
    cv.ellipse(X(255), X(945), X(105), X(20), NAVY)
    # Cage body: dome top, straight sides, tray base.
    cage_x0, cage_x1, cage_top, cage_bot = 95, 415, 205, 755
    for bx in range(cage_x0 + 18, cage_x1 - 8, 36):   # vertical bars
        # Bars follow the dome: start lower near the edges.
        t = (bx - 255) / 165.0
        top = cage_top + 120 * t * t
        cv.rect(X(bx - 6), X(top), X(bx + 6), X(cage_bot), NAVY)
    cv.arc(X(255), X(330), X(162), X(128), math.pi, math.tau, X(17), NAVY)
    cv.rect(X(cage_x0), X(330), X(cage_x0 + 15), X(cage_bot), NAVY)
    cv.rect(X(cage_x1 - 15), X(330), X(cage_x1), X(cage_bot), NAVY)
    cv.rect(X(cage_x0), X(470), X(cage_x1), X(486), NAVY)   # mid band
    cv.rounded_rect(X(78), X(748), X(432), X(798), X(18), NAVY)  # tray
    cv.circle(X(255), X(188), X(20), NAVY)                    # hanging knob
    cv.ring(X(255), X(150), X(30), X(30), X(11), NAVY)        # hanging ring
    # Inside, pointedly empty: a perch and a swing with nobody on them.
    cv.thick_line(X(150), X(560), X(360), X(520), X(15), (150, 96, 52))
    cv.thick_line(X(255), X(250), X(255), X(385), X(6), NAVY)
    cv.thick_line(X(205), X(425), X(255), X(385), X(6), NAVY)
    cv.thick_line(X(305), X(425), X(255), X(385), X(6), NAVY)
    cv.rounded_rect(X(195), X(418), X(315), X(440), X(10), (150, 96, 52))
    # The door, swung wide open toward the cat: a barred frame in perspective.
    door = [(415, 500), (545, 545), (545, 735), (415, 700)]
    cv.polygon(door, CAGE_GLOW)
    for i in range(5):
        t = i / 4.0
        top_x = 415 + (545 - 415) * t
        top_y = 500 + (545 - 500) * t
        bot_y = 700 + (735 - 700) * t
        cv.thick_line(X(top_x), X(top_y), X(top_x), X(bot_y), X(11), NAVY)
    cv.thick_line(X(415), X(500), X(545), X(545), X(15), NAVY)
    cv.thick_line(X(415), X(700), X(545), X(735), X(15), NAVY)
    cv.thick_line(X(545), X(545), X(545), X(735), X(15), NAVY)
    cv.circle(X(528), X(645), X(17), GOLD)                    # door knob
    cv.circle(X(522), X(639), X(6), (255, 226, 110))          # knob highlight

    # --- Feather trail: cage door -> cat's paws ------------------------------
    feather(cv, X(470), X(845), X(150), X(42), 18)
    feather(cv, X(565), X(895), X(165), X(46), -12)
    feather(cv, X(430), X(925), X(140), X(40), 42)

    # --- The cat (right): prim, composed, blameless --------------------------
    cx = 725
    # Tail curled neatly around the base, tip resting by the front paws.
    for i in range(41):
        a = math.radians(155 - i * 3.4)
        tx = cx + 215 * math.cos(a)
        ty = 835 + 62 * math.sin(a)
        cv.circle(X(tx), X(ty), X(34), ORANGE)
    for i in range(4):                                        # tail stripes
        a = math.radians(140 - i * 30)
        tx = cx + 215 * math.cos(a)
        ty = 835 + 62 * math.sin(a)
        cv.circle(X(tx), X(ty), X(20), ORANGE_DARK)
    # Haunches and upright pear body.
    cv.ellipse(X(cx - 150), X(790), X(105), X(120), ORANGE)
    cv.ellipse(X(cx + 150), X(790), X(105), X(120), ORANGE)
    cv.ellipse(X(cx), X(665), X(185), X(235), ORANGE)
    cv.ellipse(X(cx), X(705), X(105), X(165), CREAM)          # chest bib
    for sy in (560, 620, 680):                                # flank stripes
        cv.thick_line(X(cx - 168), X(sy), X(cx - 128), X(sy + 14), X(15), ORANGE_DARK)
        cv.thick_line(X(cx + 168), X(sy), X(cx + 128), X(sy + 14), X(15), ORANGE_DARK)
    # Front legs pressed together, paws side by side: a perfect little saint.
    cv.rounded_rect(X(cx - 58), X(690), X(cx - 6), X(880), X(26), ORANGE)
    cv.rounded_rect(X(cx + 6), X(690), X(cx + 58), X(880), X(26), ORANGE)
    cv.ellipse(X(cx - 34), X(888), X(46), X(27), CREAM)
    cv.ellipse(X(cx + 34), X(888), X(46), X(27), CREAM)
    for px in (cx - 48, cx - 20, cx + 20, cx + 48):           # toe lines
        cv.thick_line(X(px), X(872), X(px), X(898), X(6), ORANGE_DARK)
    # Tail tip peeking out on the right, striped, perfectly still.
    cv.thick_line(X(cx + 205), X(800), X(cx + 248), X(872), X(52), ORANGE)
    cv.thick_line(X(cx + 248), X(872), X(cx + 190), X(905), X(52), ORANGE)
    cv.thick_line(X(cx + 228), X(838), X(cx + 252), X(862), X(16), ORANGE_DARK)
    cv.thick_line(X(cx + 205), X(878), X(cx + 225), X(898), X(14), ORANGE_DARK)
    # Ears.
    cv.polygon([(X(cx - 150), X(330)), (X(cx - 165), X(150)), (X(cx - 35), X(245))], ORANGE)
    cv.polygon([(X(cx + 150), X(330)), (X(cx + 165), X(150)), (X(cx + 35), X(245))], ORANGE)
    cv.polygon([(X(cx - 128), X(305)), (X(cx - 138), X(195)), (X(cx - 58), X(255))], PINK)
    cv.polygon([(X(cx + 128), X(305)), (X(cx + 138), X(195)), (X(cx + 58), X(255))], PINK)
    # Head.
    cv.ellipse(X(cx), X(385), X(175), X(155), ORANGE)
    cv.ellipse(X(cx - 95), X(450), X(80), X(62), ORANGE)      # cheeks
    cv.ellipse(X(cx + 95), X(450), X(80), X(62), ORANGE)
    for sx in (-52, 0, 52):                                   # forehead stripes
        cv.thick_line(X(cx + sx), X(248), X(cx + sx), X(292), X(14), ORANGE_DARK)
    cv.ellipse(X(cx), X(470), X(88), X(58), CREAM)            # muzzle
    # Eyes closed in serene innocence: two calm downward arcs.
    cv.arc(X(cx - 72), X(385), X(42), X(30), 0.15 * math.pi, 0.85 * math.pi, X(15), INK)
    cv.arc(X(cx + 72), X(385), X(42), X(30), 0.15 * math.pi, 0.85 * math.pi, X(15), INK)
    # Raised saintly brows.
    cv.arc(X(cx - 72), X(345), X(40), X(24), 1.15 * math.pi, 1.85 * math.pi, X(9), ORANGE_DARK)
    cv.arc(X(cx + 72), X(345), X(40), X(24), 1.15 * math.pi, 1.85 * math.pi, X(9), ORANGE_DARK)
    # Nose and the smallest, smuggest smile.
    cv.polygon([(X(cx - 17), X(448)), (X(cx + 17), X(448)), (X(cx), X(468))], PINK)
    cv.arc(X(cx - 22), X(462), X(24), X(17), 0.1 * math.pi, 0.95 * math.pi, X(9), INK)
    cv.arc(X(cx + 22), X(462), X(24), X(17), 0.05 * math.pi, 0.9 * math.pi, X(9), INK)
    # Blush: butter wouldn't melt.
    cv.ellipse(X(cx - 118), X(452), X(30), X(17), PINK)
    cv.ellipse(X(cx + 118), X(452), X(30), X(17), PINK)
    # Whiskers, perfectly tidy.
    for side in (-1, 1):
        for j, dy in enumerate((-16, 4, 24)):
            cv.thick_line(X(cx + side * 70), X(458 + dy),
                          X(cx + side * 205), X(438 + dy * 2), X(7), WHITE)
    # Halo, floating at a virtuous tilt.
    cv.ring(X(cx), X(128), X(105), X(30), X(20), GOLD)
    cv.ring(X(cx), X(128), X(105), X(30), X(7), (255, 226, 110))
    for sx, sy, sr in ((cx - 185, 105, 13), (cx + 190, 150, 16),
                       (cx + 150, 60, 10), (cx - 150, 190, 9)):
        cv.polygon([(X(sx), X(sy - sr * 2)), (X(sx + sr * 0.55), X(sy - sr * 0.55)),
                    (X(sx + sr * 2), X(sy)), (X(sx + sr * 0.55), X(sy + sr * 0.55)),
                    (X(sx), X(sy + sr * 2)), (X(sx - sr * 0.55), X(sy + sr * 0.55)),
                    (X(sx - sr * 2), X(sy)), (X(sx - sr * 0.55), X(sy - sr * 0.55))], GOLD)
    # THE clue: one enormous yellow feather stuck on the saint's head,
    # worn like a plume. It matches the trail, and the empty cage.
    feather(cv, X(cx + 55), X(215), X(300), X(74), -38)
    for dx, dy, dr in ((-72, 82, 20), (-48, 98, 16), (-95, 62, 14)):
        cv.circle(X(cx + 55 + dx), X(215 + dy), X(dr), (255, 243, 190))  # downy base

    return cv.downsample(SS)


def png_bytes(w, h, rgb):
    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    raw = bytearray()
    stride = w * 3
    for y in range(h):
        raw.append(0)                       # filter: none
        raw += rgb[y * stride:(y + 1) * stride]
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)  # 8-bit truecolor
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
            + chunk(b"IEND", b""))


def main(argv):
    if len(argv) > 1:
        out = argv[1]
    elif os.environ.get("MAKEFUN_OUTPUT_DIR"):
        out = os.path.join(os.environ["MAKEFUN_OUTPUT_DIR"], "entry.png")
    else:
        out = "/output/entry.png"
    w, h, rgb = draw()
    data = png_bytes(w, h, rgb)
    parent = os.path.dirname(os.path.abspath(out))
    os.makedirs(parent, exist_ok=True)
    with open(out, "wb") as fh:
        fh.write(data)
    print(f"wrote {out}: {w}x{h} PNG, {len(data)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
