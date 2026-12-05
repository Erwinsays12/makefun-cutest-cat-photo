#!/usr/bin/env python3
"""Cutest Cat Photo Contest entry.

Draws an original cute-kitten illustration with a pure-stdlib software
rasterizer (no third-party libraries, no network, no clock input) and writes
it to /output/entry.png (1024x1024, under 1 MiB).

Run locally:  python3 main.py [scene] [out.png]
  scene: box | teacup | butterfly | basket | yarn | portrait
  default (no args, as the grader runs it): the champion scene.
"""
import math
import os
import struct
import sys
import zlib

W = 1024            # output size in pixels
S = 2               # supersampling factor
CW = W * S          # canvas size


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def mix(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


class Canvas:
    def __init__(self):
        self.w = CW
        self.h = CW
        self.buf = bytearray(CW * CW * 3)

    # ---- low level -------------------------------------------------
    def span(self, y, x0, x1, color):
        """Fill a horizontal run on canvas row y (design units, floats ok)."""
        yi = int(round(y * S))
        if yi < 0 or yi >= self.h:
            return
        a = int(math.floor(x0 * S))
        b = int(math.ceil(x1 * S))
        a = clamp(a, 0, self.w)
        b = clamp(b, 0, self.w)
        if b <= a:
            return
        row = yi * self.w * 3
        self.buf[row + a * 3: row + b * 3] = bytes(color) * (b - a)

    def vgrad(self, top, bottom):
        for yi in range(self.h):
            t = yi / max(1, self.h - 1)
            c = mix(top, bottom, t)
            row = yi * self.w * 3
            self.buf[row: row + self.w * 3] = bytes(c) * self.w

    def hgrad(self, left, right):
        for yi in range(self.h):
            row = yi * self.w * 3
            for xi in range(self.w):
                t = xi / max(1, self.w - 1)
                c = mix(left, right, t)
                self.buf[row + xi * 3: row + xi * 3 + 3] = bytes(c)

    # ---- shapes ----------------------------------------------------
    def ellipse(self, cx, cy, rx, ry, color, rot=0.0):
        if rot == 0.0:
            y0 = int(math.ceil((cy - ry) * S))
            y1 = int(math.floor((cy + ry) * S))
            for yi in range(max(0, y0), min(self.h, y1 + 1)):
                dy = (yi / S - cy) / ry
                d = 1.0 - dy * dy
                if d <= 0:
                    continue
                dx = rx * math.sqrt(d)
                self.span(yi / S, cx - dx, cx + dx, color)
        else:
            pts = []
            n = 48
            for i in range(n):
                a = 2 * math.pi * i / n
                x = cx + rx * math.cos(a)
                y = cy + ry * math.sin(a)
                pts.append(rot_pt(x, y, cx, cy, rot))
            self.poly(pts, color)

    def circle(self, cx, cy, r, color):
        self.ellipse(cx, cy, r, r, color)

    def poly(self, pts, color):
        """Scanline fill of a polygon (design units)."""
        if len(pts) < 3:
            return
        ys = [p[1] for p in pts]
        y0 = int(math.ceil(min(ys) * S))
        y1 = int(math.floor(max(ys) * S))
        n = len(pts)
        for yi in range(max(0, y0), min(self.h, y1 + 1)):
            y = yi / S
            xs = []
            for i in range(n):
                x1, y1p = pts[i]
                x2, y2p = pts[(i + 1) % n]
                if (y1p <= y < y2p) or (y2p <= y < y1p):
                    t = (y - y1p) / (y2p - y1p)
                    xs.append(x1 + t * (x2 - x1))
            xs.sort()
            for k in range(0, len(xs) - 1, 2):
                self.span(y, xs[k], xs[k + 1], color)

    def rrect(self, x0, y0, x1, y1, r, color):
        r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
        self.poly([(x0 + r, y0), (x1 - r, y0), (x1, y0 + r), (x1, y1 - r),
                   (x1 - r, y1), (x0 + r, y1), (x0, y1 - r), (x0, y0 + r)],
                  color)
        self.ellipse(x0 + r, y0 + r, r, r, color)
        self.ellipse(x1 - r, y0 + r, r, r, color)
        self.ellipse(x0 + r, y1 - r, r, r, color)
        self.ellipse(x1 - r, y1 - r, r, r, color)

    def line(self, x0, y0, x1, y1, width, color):
        dx = x1 - x0
        dy = y1 - y0
        L = math.hypot(dx, dy)
        if L < 1e-6:
            self.circle(x0, y0, width / 2, color)
            return
        nx = -dy / L * width / 2
        ny = dx / L * width / 2
        self.poly([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                   (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], color)
        self.circle(x0, y0, width / 2, color)
        self.circle(x1, y1, width / 2, color)

    def arc_band(self, cx, cy, r, a0, a1, width, color, steps=40):
        """A stroked arc: band between two arcs (angles in radians)."""
        outer = []
        inner = []
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            outer.append((cx + (r + width / 2) * math.cos(a),
                          cy + (r + width / 2) * math.sin(a)))
            inner.append((cx + (r - width / 2) * math.cos(a),
                          cy + (r - width / 2) * math.sin(a)))
        self.poly(outer + inner[::-1], color)

    # ---- output ----------------------------------------------------
    def downsample_png(self):
        """2x2 box downsample to W x W, encode as PNG bytes."""
        out = bytearray()
        cw = self.w
        buf = self.buf
        for oy in range(W):
            row = bytearray()
            row.append(0)  # filter: none
            y0 = oy * 2
            for ox in range(W):
                x0 = ox * 2
                r = g = b = 0
                for dy in (0, 1):
                    base = (y0 + dy) * cw * 3 + x0 * 3
                    r += buf[base] + buf[base + 3]
                    g += buf[base + 1] + buf[base + 4]
                    b += buf[base + 2] + buf[base + 5]
                row.append((r + 2) // 4)
                row.append((g + 2) // 4)
                row.append((b + 2) // 4)
            out += row
        raw = bytes(out)
        comp = zlib.compress(raw, 6)
        png = bytearray()
        png += b"\x89PNG\r\n\x1a\n"
        png += png_chunk(b"IHDR", struct.pack(">IIBBBBB", W, W, 8, 2, 0, 0, 0))
        png += png_chunk(b"IDAT", comp)
        png += png_chunk(b"IEND", b"")
        return bytes(png)


def png_chunk(tag, data):
    return (struct.pack(">I", len(data)) + tag + data +
            struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))


def rot_pt(x, y, cx, cy, ang):
    c = math.cos(ang)
    s = math.sin(ang)
    dx = x - cx
    dy = y - cy
    return (cx + dx * c - dy * s, cy + dx * s + dy * c)


# ----------------------------------------------------------------------
# Shared kitten-face painter. All measurements are in design units and
# relative to the face centre (cx, cy) with size s (head half-width).
# tilt: radians, positive = head tips to the cat's left.
# ----------------------------------------------------------------------
def kitten_face(c, cx, cy, s, fur, dark, pink, tilt=0.0,
                eye="open", mouth="w", ear_l=True, ear_r=True):
    # ears (behind head)
    for side in (-1, 1):
        if side < 0 and not ear_l:
            continue
        if side > 0 and not ear_r:
            continue
        ex = cx + side * 0.62 * s
        ey = cy - 0.78 * s
        tip = rot_pt(ex + side * 0.28 * s, ey - 0.55 * s, cx, cy, tilt)
        b1 = rot_pt(ex - 0.30 * s, ey + 0.28 * s, cx, cy, tilt)
        b2 = rot_pt(ex + 0.34 * s, ey + 0.22 * s, cx, cy, tilt)
        c.poly([tip, b1, b2], fur)
        # inner ear
        tip2 = rot_pt(ex + side * 0.20 * s, ey - 0.34 * s, cx, cy, tilt)
        i1 = rot_pt(ex - 0.16 * s, ey + 0.16 * s, cx, cy, tilt)
        i2 = rot_pt(ex + 0.20 * s, ey + 0.14 * s, cx, cy, tilt)
        c.poly([tip2, i1, i2], pink)
    # head
    c.ellipse(cx, cy, 1.00 * s, 0.92 * s, fur, rot=tilt)
    # cheek fluff tufts
    for side in (-1, 1):
        tx = cx + side * 0.98 * s
        ty = cy + 0.28 * s
        c.poly([rot_pt(tx, ty - 0.10 * s, cx, cy, tilt),
                rot_pt(tx + side * 0.10 * s, ty + 0.02 * s, cx, cy, tilt),
                rot_pt(tx, ty + 0.12 * s, cx, cy, tilt)], fur)
    # forehead stripes
    for dx, ln in ((-0.34, 0.30), (0.0, 0.38), (0.34, 0.30)):
        x = cx + dx * s
        y = cy - 0.86 * s
        p1 = rot_pt(x - 0.055 * s, y, cx, cy, tilt)
        p2 = rot_pt(x + 0.055 * s, y, cx, cy, tilt)
        p3 = rot_pt(x + 0.035 * s, y + ln * s, cx, cy, tilt)
        p4 = rot_pt(x - 0.035 * s, y + ln * s, cx, cy, tilt)
        c.poly([p1, p2, p3, p4], dark)
    # eyes
    for side in (-1, 1):
        ex = cx + side * 0.38 * s
        ey = cy - 0.10 * s
        if eye == "open":
            c.ellipse(ex, ey, 0.155 * s, 0.21 * s, (58, 42, 32), rot=tilt)
            c.ellipse(ex, ey, 0.155 * s, 0.21 * s, (58, 42, 32))
            c.circle(ex - 0.045 * s, ey - 0.07 * s, 0.055 * s, (255, 255, 255))
            c.circle(ex + 0.05 * s, ey + 0.06 * s, 0.028 * s, (255, 255, 255))
        elif eye == "happy":  # closed, upward-curving happy eyes
            c.arc_band(ex, ey + 0.05 * s, 0.13 * s, math.pi * 1.08,
                       math.pi * 1.92, 0.045 * s, (58, 42, 32))
        elif eye == "sleepy":
            c.arc_band(ex, ey + 0.02 * s, 0.13 * s, math.pi * 1.15,
                       math.pi * 1.85, 0.04 * s, (58, 42, 32))
    # blush
    blush = (244, 164, 164)
    for side in (-1, 1):
        bx = cx + side * 0.60 * s
        by = cy + 0.28 * s
        c.ellipse(bx, by, 0.13 * s, 0.085 * s, blush, rot=tilt)
    # nose
    nx, ny = cx, cy + 0.22 * s
    c.poly([rot_pt(nx - 0.09 * s, ny - 0.02 * s, cx, cy, tilt),
            rot_pt(nx + 0.09 * s, ny - 0.02 * s, cx, cy, tilt),
            rot_pt(nx, ny + 0.10 * s, cx, cy, tilt)], (232, 120, 130))
    # mouth
    if mouth == "w":
        c.arc_band(cx - 0.055 * s, cy + 0.30 * s, 0.06 * s, math.pi * 0.08,
                   math.pi * 0.95, 0.028 * s, (120, 80, 70))
        c.arc_band(cx + 0.055 * s, cy + 0.30 * s, 0.06 * s, math.pi * 0.05,
                   math.pi * 0.92, 0.028 * s, (120, 80, 70))
    elif mouth == "o":  # tiny open "o" of wonder
        c.ellipse(cx, cy + 0.38 * s, 0.05 * s, 0.065 * s, (120, 70, 66))
    elif mouth == "smile":
        c.arc_band(cx, cy + 0.26 * s, 0.14 * s, math.pi * 0.15,
                   math.pi * 0.85, 0.03 * s, (120, 80, 70))
    # whiskers (kept short so they stay on the face, not the background)
    wk = (110, 95, 85)
    for side in (-1, 1):
        for k, (dy, fan) in enumerate(((0.10, 0.12), (0.20, 0.02),
                                       (0.30, -0.10))):
            x0 = cx + side * 0.55 * s
            y0 = cy + dy * s
            x1 = cx + side * 1.12 * s
            y1 = cy + (dy + fan) * s
            c.line(x0, y0, x1, y1, 0.016 * s, wk)


def soft_shadow(c, cx, cy, rx, ry, color=(0, 0, 0)):
    # a soft ground shadow: three nested ellipses, darkest in the middle
    c.ellipse(cx, cy, rx, ry, mix(color, (255, 255, 255), 0.55))
    c.ellipse(cx, cy, rx * 0.72, ry * 0.72, mix(color, (255, 255, 255), 0.30))
    c.ellipse(cx, cy, rx * 0.45, ry * 0.45, color)


def paw(c, cx, cy, r, fur, dark):
    c.ellipse(cx, cy, r, r * 0.72, fur)
    for dx in (-0.42, 0.0, 0.42):
        c.ellipse(cx + dx * r, cy - 0.28 * r, 0.16 * r, 0.20 * r, dark)


# ----------------------------------------------------------------------
# Scenes (candidate pool). Each paints one 1024x1024 moment.
# ----------------------------------------------------------------------
ORANGE = (238, 164, 92)
ORANGE_D = (198, 120, 58)
CREAM = (250, 232, 205)
PINK = (244, 178, 178)


def scene_box(c):
    """Kitten peeking out of a cardboard box, paws on the rim."""
    c.vgrad((253, 238, 214), (244, 205, 164))
    # soft wall dots
    for (x, y, r) in ((120, 150, 14), (880, 110, 10), (930, 300, 13),
                      (80, 420, 9), (700, 90, 8), (330, 80, 7)):
        c.circle(x, y, r, (250, 226, 196))
    # floor
    c.poly([(0, 760), (1024, 760), (1024, 1024), (0, 1024)], (232, 190, 148))
    soft_shadow(c, 512, 950, 330, 34, (120, 80, 50))
    # box body
    c.poly([(212, 620), (812, 620), (770, 980), (254, 980)], (196, 142, 84))
    c.poly([(212, 620), (812, 620), (800, 690), (224, 690)], (214, 162, 100))
    # box flaps (open, to the sides)
    c.poly([(212, 620), (120, 560), (150, 700), (224, 690)], (176, 126, 72))
    c.poly([(812, 620), (904, 560), (874, 700), (800, 690)], (176, 126, 72))
    # tape + label
    c.poly([(492, 620), (532, 620), (528, 690), (496, 690)], (232, 210, 170))
    c.poly([(330, 780), (420, 780), (420, 840), (330, 840)], (250, 240, 214))
    c.line(348, 810, 402, 810, 5, (150, 110, 70))
    # kitten head peeking over the rim, tilted, big curious eyes
    kitten_face(c, 512, 520, 175, ORANGE, ORANGE_D, PINK, tilt=0.13,
                eye="open", mouth="o")
    # front paws gripping the rim
    paw(c, 330, 640, 52, ORANGE, ORANGE_D)
    paw(c, 694, 640, 52, ORANGE, ORANGE_D)


def scene_teacup(c):
    """Tiny kitten curled inside a big teacup, steam curling into a heart."""
    c.vgrad((214, 238, 226), (168, 208, 196))
    for (x, y, r) in ((140, 140, 12), (880, 150, 10), (940, 420, 12),
                      (90, 480, 9), (760, 80, 8), (420, 90, 7),
                      (180, 700, 8), (860, 700, 9)):
        c.circle(x, y, r, (232, 244, 236))
    # table
    c.poly([(0, 800), (1024, 800), (1024, 1024), (0, 1024)], (196, 168, 138))
    soft_shadow(c, 512, 940, 330, 30, (90, 80, 60))
    # saucer
    c.ellipse(512, 900, 330, 52, (244, 244, 240))
    c.ellipse(512, 892, 330, 48, (255, 255, 252))
    # cup body
    c.poly([(240, 560), (784, 560), (730, 880), (294, 880)], (250, 246, 238))
    c.ellipse(512, 560, 272, 46, (255, 255, 252))
    # cup pattern: mint band + dots
    c.poly([(252, 660), (772, 660), (758, 740), (266, 740)], (150, 200, 182))
    for x in (330, 430, 530, 630, 720):
        c.circle(x, 700, 12, (250, 246, 238))
    # handle
    c.arc_band(812, 720, 92, -math.pi * 0.42, math.pi * 0.42, 34,
               (250, 246, 238))
    # kitten curled in the cup, head resting on the rim, happy closed eyes
    c.ellipse(512, 560, 200, 78, CREAM)  # curled body peeking over rim
    kitten_face(c, 512, 470, 150, CREAM, (214, 178, 140), PINK, tilt=-0.06,
                eye="happy", mouth="smile")
    # steam curling up into a small heart
    c.arc_band(430, 300, 46, math.pi * 0.9, math.pi * 1.9, 10,
               (255, 255, 255))
    c.arc_band(600, 290, 40, math.pi * 1.1, math.pi * 2.0, 10,
               (255, 255, 255))
    hx, hy = 512, 180
    c.poly([(hx - 34, hy - 6), (hx, hy + 34), (hx + 34, hy - 6),
            (hx + 17, hy - 26), (hx, hy - 12), (hx - 17, hy - 26)],
           (255, 255, 255))


def scene_butterfly(c):
    """Kitten mid-pounce reaching for a butterfly in a sunny garden."""
    c.vgrad((168, 214, 250), (214, 238, 250))
    c.circle(150, 150, 62, (255, 226, 130))  # sun
    c.circle(150, 150, 48, (255, 240, 170))
    for (x, y, r) in ((700, 120, 26), (760, 130, 20), (830, 120, 24),
                      (300, 200, 18), (350, 210, 14)):
        c.circle(x, y, r, (255, 255, 255))
    # grass
    c.poly([(0, 820), (1024, 820), (1024, 1024), (0, 1024)], (140, 196, 110))
    c.poly([(0, 820), (1024, 820), (1024, 860), (0, 860)], (160, 212, 126))
    # flowers
    for (x, y, col) in ((120, 900, (244, 140, 160)), (900, 920, (250, 200, 90)),
                        (820, 870, (244, 140, 160)), (200, 950, (250, 200, 90))):
        for a in range(5):
            ang = 2 * math.pi * a / 5
            c.circle(x + 14 * math.cos(ang), y + 14 * math.sin(ang), 10, col)
        c.circle(x, y, 9, (255, 255, 255))
    soft_shadow(c, 480, 930, 300, 28, (70, 110, 60))
    # butterfly (upper right)
    bx, by = 730, 330
    c.ellipse(bx - 26, by - 8, 34, 22, (250, 170, 210), rot=-0.5)
    c.ellipse(bx + 26, by - 8, 34, 22, (250, 170, 210), rot=0.5)
    c.ellipse(bx - 20, by + 16, 22, 14, (240, 140, 190), rot=-0.4)
    c.ellipse(bx + 20, by + 16, 22, 14, (240, 140, 190), rot=0.4)
    c.line(bx, by - 24, bx, by + 22, 6, (90, 60, 60))
    # kitten rearing up, reaching with both paws toward the butterfly
    c.ellipse(470, 760, 150, 190, ORANGE, rot=0.12)  # body
    c.ellipse(430, 900, 90, 70, ORANGE)              # haunch
    # tail up, curved
    c.arc_band(600, 820, 110, math.pi * 1.15, math.pi * 1.95, 34, ORANGE)
    # raised front legs reaching up-right
    c.line(520, 640, 640, 500, 44, ORANGE)
    c.line(470, 660, 590, 540, 44, ORANGE)
    paw(c, 648, 492, 34, ORANGE, ORANGE_D)
    paw(c, 598, 532, 34, ORANGE, ORANGE_D)
    # head looking up at the butterfly, mouth in a tiny "o" of wonder
    kitten_face(c, 500, 480, 150, ORANGE, ORANGE_D, PINK, tilt=0.28,
                eye="open", mouth="o")


def scene_basket(c):
    """Kitten asleep curled in a woven basket, warm lamplight."""
    c.vgrad((250, 226, 196), (232, 196, 158))
    # wall + floor
    c.poly([(0, 700), (1024, 700), (1024, 1024), (0, 1024)], (214, 172, 128))
    # window with moon
    c.rrect(90, 110, 300, 330, 18, (250, 244, 226))
    c.rrect(104, 124, 286, 316, 12, (70, 96, 140))
    c.circle(240, 190, 34, (250, 240, 200))
    c.line(195, 124, 195, 316, 8, (250, 244, 226))
    c.line(104, 220, 286, 220, 8, (250, 244, 226))
    soft_shadow(c, 560, 930, 330, 30, (110, 80, 50))
    # basket
    c.poly([(280, 640), (840, 640), (790, 940), (330, 940)], (168, 120, 66))
    for y in (700, 770, 840, 905):
        c.line(300, y, 820, y, 10, (140, 98, 52))
    c.ellipse(560, 640, 282, 44, (188, 138, 80))
    # blanket draped over the rim
    c.poly([(300, 620), (560, 600), (820, 620), (800, 700), (320, 700)],
           (232, 150, 150))
    # sleeping kitten curled on the blanket
    c.ellipse(560, 600, 210, 110, ORANGE)
    kitten_face(c, 560, 520, 150, ORANGE, ORANGE_D, PINK, tilt=0.08,
                eye="sleepy", mouth="smile")
    # "Z z z" drifting up
    for (x, y, s) in ((760, 330, 34), (800, 260, 26), (830, 200, 20)):
        c.poly([(x, y), (x + s, y), (x, y + s), (x + s, y + s)], (120, 90, 70))
        c.line(x, y, x + s, y, 6, (120, 90, 70))
        c.line(x + s, y, x, y + s, 6, (120, 90, 70))
        c.line(x, y + s, x + s, y + s, 6, (120, 90, 70))


def scene_yarn(c):
    """Kitten sitting tangled in red yarn, one paw raised, caught red-pawed."""
    c.vgrad((250, 238, 220), (238, 210, 180))
    # rug
    c.ellipse(512, 830, 430, 150, (214, 120, 110))
    c.ellipse(512, 830, 380, 124, (232, 150, 140))
    c.ellipse(512, 830, 320, 96, (244, 190, 180))
    soft_shadow(c, 512, 900, 260, 26, (120, 80, 50))
    # yarn ball + trailing strands
    c.circle(800, 820, 96, (198, 60, 66))
    for a in range(7):
        ang = math.pi * a / 7
        c.arc_band(800, 820, 78, ang, ang + 0.5, 8, (168, 44, 50))
    c.line(800, 820, 560, 780, 12, (198, 60, 66))
    c.line(560, 780, 420, 860, 12, (198, 60, 66))
    # kitten sitting, tangled: yarn loops over body and one ear
    c.ellipse(480, 700, 170, 200, ORANGE)  # body
    c.arc_band(480, 700, 150, math.pi * 1.1, math.pi * 1.9, 14, (198, 60, 66))
    c.arc_band(480, 760, 130, math.pi * 0.15, math.pi * 0.85, 14, (198, 60, 66))
    # raised front paw with a yarn loop around it
    c.line(560, 620, 660, 520, 46, ORANGE)
    paw(c, 668, 512, 36, ORANGE, ORANGE_D)
    c.arc_band(668, 512, 40, 0, math.pi * 2, 10, (198, 60, 66))
    # head, slightly guilty, one ear flopped by yarn
    kitten_face(c, 480, 440, 165, ORANGE, ORANGE_D, PINK, tilt=-0.12,
                eye="open", mouth="smile", ear_r=False)
    c.ellipse(480 + 0.62 * 165, 440 - 0.78 * 165, 46, 30, ORANGE, rot=0.5)
    c.line(560, 330, 700, 300, 10, (198, 60, 66))


def scene_portrait(c):
    """Giant kitten face filling the frame, warm sunset light."""
    c.vgrad((255, 214, 170), (250, 170, 130))
    # sun glow behind the head
    c.circle(512, 512, 430, (255, 228, 180))
    c.circle(512, 512, 380, (255, 236, 200))
    # soft bokeh dots
    for (x, y, r) in ((120, 180, 22), (900, 150, 18), (920, 830, 24),
                      (110, 820, 16), (820, 920, 14), (180, 940, 18)):
        c.circle(x, y, r, (255, 240, 210))
    kitten_face(c, 512, 540, 330, ORANGE, ORANGE_D, PINK, tilt=0.07,
                eye="open", mouth="w")


SCENES = {
    "box": scene_box,
    "teacup": scene_teacup,
    "butterfly": scene_butterfly,
    "basket": scene_basket,
    "yarn": scene_yarn,
    "portrait": scene_portrait,
}

CHAMPION = "box"


def render(scene_name):
    c = Canvas()
    SCENES[scene_name](c)
    return c.downsample_png()


def main():
    scene = sys.argv[1] if len(sys.argv) > 1 else CHAMPION
    if scene not in SCENES:
        raise SystemExit("unknown scene: %s" % scene)
    out = sys.argv[2] if len(sys.argv) > 2 else "/output/entry.png"
    data = render(scene)
    os.makedirs(os.path.dirname(out) or ".", exist_ok=True)
    with open(out, "wb") as f:
        f.write(data)
    print("%s -> %s (%d bytes)" % (scene, out, len(data)))


if __name__ == "__main__":
    main()
