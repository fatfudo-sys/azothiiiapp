"""Pre-render the 3D half body of the "sweetgf" app (build time only; needs numpy and Pillow, the app does not).

A small toon renderer of our own: the character is built from triangle meshes (lofted head and torso, tapered tubes
for hair, swept solids for sleeves and hands), rasterised into a G-buffer, shaded in two tones with rim light, hair
shine, cast shadows and outlines, then supersampled down to the 119x86 picture. Eyes, mouth and blush are vector
drawings projected onto the face from the front, so they turn with the head.

    python3 apps_src/sweetgf/render3d.py --sheet out.png [name ...]    # look at frames, enlarged
    python3 apps_src/sweetgf/render3d.py --write                        # render everything into body.py (PICS block)

Reusing her in another app (build time):

    import render3d as r                                            # with this folder on sys.path
    r.render_image(r.poses()["wave_1"])                             # PIL RGBA, transparent background, 119x86
    r.render_image(r.P(eyes="happy", mouth="big", yaw=8, arm=r.arms(right=r.PEACE)), size=(80, 86), scale=18,
                   centre=(40, 30))

P() takes eyes "open" "closed" "happy" "half" "up" "sparkle" "wink"; mouth "smile" "cat" "open" "big" "small" "kiss";
blush 0..1; brow "soft" "up" "worry"; look (x, y); yaw / pitch / roll in degrees; sway (hair); move (x, y, z).
arms(left, right) are screen sides, each an arm dict (see add_arm; None: hanging down).

Frames share one RGBA palette; each is stored as its XOR difference from a base frame, all of it LZMA + base85.
"""
import base64
import json
import lzma
import math
import os
import re
import sys

import numpy as np
from PIL import Image, ImageDraw

HERE = os.path.dirname(os.path.abspath(__file__))
FW, FH = 119, 86          # the picture: the whole safe area of the screen
SS = 6                    # supersampling
SCALE = 21.6              # final pixels per unit (the head is about 2 units tall)
DIST = 16.0               # camera distance: a long lens, so little distortion
CENTRE = (59.5, 30.0)     # where the head's centre lands: high, so a dialogue bubble stays below the chin


def unit(v):
    v = np.asarray(v, float)
    return v / np.maximum(np.linalg.norm(v, axis=-1, keepdims=True), 1e-9)


def rot(yaw=0.0, pitch=0.0, roll=0.0):
    """Yaw turns the face to screen right, pitch > 0 looks down, roll > 0 tips the top to screen left."""
    a, b, c = math.radians(yaw), math.radians(pitch), math.radians(roll)
    ry = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    rx = np.array([[1, 0, 0], [0, math.cos(b), -math.sin(b)], [0, math.sin(b), math.cos(b)]])
    rz = np.array([[math.cos(c), -math.sin(c), 0], [math.sin(c), math.cos(c), 0], [0, 0, 1]])
    return rz @ ry @ rx


# ---------------------------------------------------------------- materials: base, shade, line, shade threshold
SKIN, HAIR, SWEAT, APRON, CLIP, HAND2, SLEEVE2, INNER, CUFF = range(9)
MAT = {
    SKIN: ((255, 229, 209), (240, 176, 164), (150, 72, 66), -0.02),
    HAIR: ((176, 103, 66), (118, 58, 52), (66, 26, 30), 0.14),
    SWEAT: ((250, 238, 216), (218, 190, 180), (128, 88, 92), 0.04),
    APRON: ((62, 150, 134), (36, 100, 100), (18, 52, 58), 0.10),
    CLIP: ((255, 208, 64), (232, 142, 44), (128, 70, 20), 0.0),
    HAND2: ((244, 198, 168), (208, 140, 122), (118, 60, 52), 0.0),
    SLEEVE2: ((88, 128, 216), (56, 82, 160), (30, 42, 92), 0.05),
    INNER: ((150, 82, 58), (100, 48, 46), (66, 26, 30), 0.30),
    CUFF: ((244, 224, 201), (210, 176, 166), (128, 88, 92), 0.04),
}
# object numbers (outlines are drawn where objects meet): hands are HANDS + 10 * hand + part (0 palm, 1-4 fingers,
# 5 thumb); the torso is TORSO and the sleeves SLEEVES + arm, which merge with it at the shoulder
TORSO, HANDS, SLEEVES = 1002, 2000, 3000


class Scene:
    """Triangles with per-vertex normal and "local" coordinates, a material and an object number."""
    def __init__(self):
        self.v, self.n, self.l, self.f, self.m, self.o = [], [], [], [], [], []
        self.count, self.obj = 0, 0

    def add(self, v, n, faces, mat, local=None, obj=None, keep=None):
        v, n = np.asarray(v, float).reshape(-1, 3), np.asarray(n, float).reshape(-1, 3)
        faces = np.asarray(faces, int).reshape(-1, 3)
        if keep is not None:
            faces = faces[keep[faces].all(axis=1)]
        if obj is None:
            self.obj += 1
            obj = self.obj
        self.v.append(v)
        self.n.append(n)
        self.l.append(np.asarray(local, float).reshape(-1, 3) if local is not None else v)
        self.f.append(faces + self.count)
        self.m.append(np.full(len(faces), mat))
        self.o.append(np.full(len(faces), obj))
        self.count += len(v)
        return obj


def grid_faces(rows, cols, closed=True):
    f = []
    for i in range(rows - 1):
        for j in range(cols - (0 if closed else 1)):
            a, b = i * cols + j, i * cols + (j + 1) % cols
            c, d = a + cols, b + cols
            f += [(a, c, b), (b, c, d)]
    return f


def grid_normals(p):
    """Normals of a (rows, cols, 3) surface that is closed around the columns, pointing away from its axis."""
    du = np.gradient(p, axis=0)
    dv = np.roll(p, -1, axis=1) - np.roll(p, 1, axis=1)
    n = unit(np.cross(du, dv))
    axis = p.mean(axis=1, keepdims=True)
    s = np.sign(np.sum(n * (p - axis), axis=2).sum())
    return n * (s if s else 1.0)


def smooth_table(ys, table):
    """Interpolate a profile table [(y, value), ...] (y descending) with a smooth curve."""
    ty = np.array([t[0] for t in table], float)[::-1]
    tv = np.array([t[1] for t in table], float)[::-1]
    fine = np.linspace(ty[0], ty[-1], 600)
    val = np.interp(fine, ty, tv)
    k = np.ones(21) / 21.0
    val = np.convolve(np.pad(val, 10, mode="edge"), k, mode="valid")
    return np.interp(ys, fine, val)


def loft(ys, width, front, back, cols=96, power=2.25, z0=0.0):
    """A surface of horizontal super-ellipse slices: half width, depth to the front and to the back at each height."""
    th = np.linspace(0, 2 * math.pi, cols, endpoint=False)
    s, c = np.sin(th), np.cos(th)
    e = 2.0 / power
    sx = np.sign(s) * np.abs(s) ** e
    cz = np.sign(c) * np.abs(c) ** e
    x = np.outer(width, sx)
    z = np.where(cz[None, :] >= 0, np.outer(front, cz), np.outer(back, cz)) + z0
    y = np.repeat(np.asarray(ys)[:, None], cols, axis=1)
    return np.stack([x, y, z], axis=2)


def spline(points, n):
    """Catmull-Rom through the points, n samples."""
    p = np.asarray(points, float)
    p = np.vstack([2 * p[0] - p[1], p, 2 * p[-1] - p[-2]])
    segs = len(p) - 3
    out = []
    for u in np.linspace(0, segs, n):
        i = min(int(u), segs - 1)
        t = u - i
        a, b, c, d = p[i], p[i + 1], p[i + 2], p[i + 3]
        out.append(0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3))
    return np.array(out)


def tube(points, wide, thick=None, up=(0, 0, 1), samples=28, cols=18, caps=False, centre=None):
    """A tube along a curve. wide / thick: radius profiles [(t, r), ...]; `up` (or the direction away from `centre`)
    says which way the thin side faces. caps=True rounds both ends."""
    c = spline(points, samples)
    t = np.linspace(0, 1, samples)
    rw = np.interp(t, [a for a, _ in wide], [b for _, b in wide])
    rt = np.interp(t, [a for a, _ in thick], [b for _, b in thick]) if thick else rw.copy()
    tan = unit(np.gradient(c, axis=0))
    if caps:
        for end in (0, -1):
            sign = -1.0 if end == 0 else 1.0
            r0w, r0t, c0, t0 = rw[end], rt[end], c[end], tan[end]
            angs = np.linspace(0.18, 1.0, 6) * math.pi / 2
            if end == 0:
                angs = angs[::-1]
            cc = np.array([c0 + sign * t0 * r0w * math.sin(a) for a in angs])
            w = r0w * np.cos(angs) + 1e-4
            h = r0t * np.cos(angs) + 1e-4
            tt = np.repeat(t0[None], 6, axis=0)
            if end == 0:
                c, rw, rt, tan = np.vstack([cc, c]), np.r_[w, rw], np.r_[h, rt], np.vstack([tt, tan])
            else:
                c, rw, rt, tan = np.vstack([c, cc]), np.r_[rw, w], np.r_[rt, h], np.vstack([tan, tt])
    ref = unit(c - np.asarray(centre, float)) if centre is not None else np.repeat(unit(up)[None], len(c), axis=0)
    nrm = unit(ref - tan * np.sum(ref * tan, axis=1, keepdims=True))
    bi = unit(np.cross(tan, nrm))
    th = np.linspace(0, 2 * math.pi, cols, endpoint=False)
    co, si = np.cos(th)[None, :, None], np.sin(th)[None, :, None]
    w, h = rw[:, None, None], rt[:, None, None]
    p = c[:, None, :] + nrm[:, None, :] * co * h + bi[:, None, :] * si * w
    n = unit(nrm[:, None, :] * co / np.maximum(h, 1e-3) + bi[:, None, :] * si / np.maximum(w, 1e-3))
    return p, n, grid_faces(len(c), cols)


def ellipsoid(centre, radii, axes=None, rows=24, cols=36):
    ph = np.linspace(0.02, math.pi - 0.02, rows)
    th = np.linspace(0, 2 * math.pi, cols, endpoint=False)
    d = np.stack([np.outer(np.sin(ph), np.sin(th)), np.outer(np.cos(ph), np.ones(cols)), np.outer(np.sin(ph), np.cos(th))], axis=2)
    r = np.asarray(radii, float)
    a = np.eye(3) if axes is None else np.asarray(axes, float)       # rows: the ellipsoid's own x, y, z directions
    p = np.asarray(centre, float) + (d * r) @ a
    n = unit((d / r) @ a)
    return p, n, grid_faces(rows, cols)


# ---------------------------------------------------------------- the head
HEAD_W = [(1.0, 0.0), (0.93, 0.40), (0.8, 0.64), (0.6, 0.81), (0.35, 0.90), (0.1, 0.915), (-0.15, 0.89), (-0.35, 0.845),
          (-0.52, 0.755), (-0.66, 0.635), (-0.78, 0.50), (-0.88, 0.345), (-0.95, 0.215), (-1.0, 0.10), (-1.03, 0.0)]
HEAD_F = [(1.0, 0.0), (0.93, 0.36), (0.8, 0.60), (0.6, 0.78), (0.35, 0.88), (0.1, 0.90), (-0.15, 0.88), (-0.35, 0.88),
          (-0.52, 0.86), (-0.66, 0.83), (-0.8, 0.78), (-0.9, 0.73), (-0.97, 0.64), (-1.03, 0.45)]
HEAD_B = [(1.0, 0.0), (0.93, 0.45), (0.8, 0.70), (0.6, 0.88), (0.35, 0.97), (0.0, 0.98), (-0.3, 0.86), (-0.6, 0.55),
          (-0.85, 0.20), (-1.03, 0.02)]


class Rig:
    """Where the head and body are in this pose."""
    def __init__(self, pose):
        self.head_r = rot(pose.get("yaw", 0), pose.get("pitch", 0), pose.get("roll", 0))
        self.body_r = rot(pose.get("body", pose.get("yaw", 0) * 0.35), 0, pose.get("lean_roll", 0))
        self.neck = np.array((0.0, -0.85, -0.05))
        self.move = np.asarray(pose.get("move", (0, 0, 0)), float)

    def head(self, p):
        return (np.asarray(p) - self.neck) @ self.head_r.T + self.neck + self.move

    def headn(self, n):
        return np.asarray(n) @ self.head_r.T

    def body(self, p):
        piv = np.array((0.0, -2.2, 0.0))
        return (np.asarray(p) - piv) @ self.body_r.T + piv + self.move

    def bodyn(self, n):
        return np.asarray(n) @ self.body_r.T


def add_head(sc, rig):
    ys = np.r_[np.linspace(1.0, -0.6, 56), np.linspace(-0.62, -1.028, 30)]
    p = loft(ys, smooth_table(ys, HEAD_W), smooth_table(ys, HEAD_F), smooth_table(ys, HEAD_B))
    n = grid_normals(p)
    sc.add(rig.head(p), rig.headn(n), grid_faces(len(ys), 96), SKIN, local=p, obj=1)


def H(sc, rig, pts, wide, thick, mat=HAIR, obj=None, centre=(0, 0.05, -0.15), samples=36, cols=20, local_head=True):
    """A lock of hair in head space."""
    p, n, f = tube(pts, wide, thick, centre=centre, samples=samples, cols=cols)
    sc.add(rig.head(p), rig.headn(n), f, mat, local=p, obj=obj)


def lock(width, root=0.6, mid=1.0, tip=0.0):
    return [(0, width * root), (0.3, width * mid), (0.72, width * 0.74), (1, width * tip + 0.004)]


def add_hair(sc, rig, sway=0.0):
    # the cap: skull volume, open where the face is
    ys = np.linspace(1.13, -0.95, 70)
    w = smooth_table(ys, [(1.13, 0.0), (1.06, 0.46), (0.9, 0.79), (0.65, 0.98), (0.35, 1.06), (0.0, 1.06), (-0.4, 1.00),
                          (-0.7, 0.92), (-0.95, 0.86)])
    fr = smooth_table(ys, [(1.13, 0.0), (1.06, 0.40), (0.9, 0.70), (0.65, 0.90), (0.35, 0.98), (0.0, 0.98), (-0.95, 0.80)])
    bk = smooth_table(ys, [(1.13, 0.0), (1.06, 0.55), (0.9, 0.88), (0.65, 1.10), (0.35, 1.20), (-0.1, 1.20), (-0.5, 1.02),
                           (-0.95, 0.80)])
    p = loft(ys, w, fr, bk, cols=120, power=2.15, z0=-0.03)
    n = grid_normals(p)
    x, y, z = p[..., 0], p[..., 1], p[..., 2]
    hairline = 0.60 - 0.55 * np.abs(x) ** 2.6
    face = (z > -0.02) & (y < hairline) & (np.abs(x) < 0.99)
    face |= (z > 0.45) & (y < hairline)
    keep = (~face).reshape(-1)
    cap = sc.add(rig.head(p), rig.headn(n), grid_faces(len(ys), 120), HAIR, local=p, keep=keep)
    s = sway
    # the long hair behind: a darker base sheet and soft locks over it, waving at the ends
    for k, (xa, xb, xc, xd, z) in enumerate(((-0.55, -0.95, -1.10, -1.02, -0.55), (-0.2, -0.45, -0.55, -0.62, -0.80),
                                             (0.2, 0.45, 0.55, 0.62, -0.80), (0.55, 0.95, 1.10, 1.02, -0.55))):
        H(sc, rig, [(xa, 0.5, z), (xb, -0.3, z - 0.05), (xc + s, -1.4, z), (xd + s * 2, -2.6, z + 0.05)],
          [(0, 0.34), (0.3, 0.50), (0.8, 0.44), (1, 0.10)], [(0, 0.16), (0.5, 0.20), (1, 0.05)], mat=INNER)
    for sgn in (-1, 1):
        H(sc, rig, [(sgn * 0.70, 0.55, -0.35), (sgn * 1.02, -0.05, -0.30), (sgn * 1.06, -0.8, -0.30),
                    (sgn * 1.30 + s, -1.45, -0.20), (sgn * 1.12 + s, -2.05, -0.05), (sgn * 1.36 + s * 2, -2.6, 0.05)],
          lock(0.30, 0.6, 1.0, 0.05), lock(0.15), obj=cap)
        H(sc, rig, [(sgn * 0.62, 0.5, -0.65), (sgn * 0.90, -0.5, -0.72), (sgn * 0.82 + s, -1.3, -0.55),
                    (sgn * 1.00 + s, -2.1, -0.45), (sgn * 0.80 + s * 2, -2.8, -0.30)],
          lock(0.34, 0.6, 1.0, 0.1), lock(0.14))
    # side locks framing the face
    for sgn in (-1, 1):
        H(sc, rig, [(sgn * 0.62, 0.78, 0.55), (sgn * 0.90, 0.24, 0.55), (sgn * 0.915, -0.40, 0.55),
                    (sgn * 0.83, -0.95, 0.56), (sgn * 0.99 + s, -1.50, 0.62), (sgn * 0.82 + s, -2.02, 0.78)],
          [(0, 0.13), (0.25, 0.165), (0.6, 0.13), (0.8, 0.145), (1, 0.004)], lock(0.085))
        H(sc, rig, [(sgn * 0.68, 0.70, 0.34), (sgn * 0.99, 0.05, 0.22), (sgn * 1.00, -0.70, 0.22),
                    (sgn * 0.93 + s, -1.25, 0.30), (sgn * 1.12 + s, -1.68, 0.40)],
          lock(0.19, 0.7, 1.0, 0.0), lock(0.10), obj=cap)
    # bangs: swept from a parting on the screen's left of centre
    root = (-0.22, 1.00, 0.52)

    def bang(mid, low, tip, width, r=root):
        H(sc, rig, [r, mid, low, tip], [(0, width * 0.55), (0.35, width), (0.7, width * 0.78), (1, 0.003)],
          [(0, 0.06), (0.4, 0.075), (1, 0.006)], centre=(0, 0.0, -0.3))

    bang((-0.56, 0.76, 0.82), (-0.76, 0.38, 0.82), (-0.80, -0.14, 0.77), 0.19)
    bang((-0.34, 0.74, 0.90), (-0.50, 0.44, 0.92), (-0.66, 0.16, 0.86), 0.17)
    bang((-0.02, 0.80, 0.92), (0.00, 0.50, 0.98), (-0.20, 0.17, 0.96), 0.215)
    bang((0.14, 0.86, 0.90), (0.34, 0.55, 0.97), (0.22, 0.20, 0.97), 0.21)
    bang((0.30, 0.96, 0.78), (0.64, 0.62, 0.90), (0.62, 0.22, 0.91), 0.215)
    bang((0.40, 1.02, 0.60), (0.82, 0.60, 0.74), (0.86, -0.02, 0.76), 0.18)
    bang((-0.60, 0.92, 0.55), (-0.90, 0.45, 0.60), (-0.93, -0.20, 0.64), 0.15)
    # a little cowlick
    H(sc, rig, [(-0.12, 1.05, 0.1), (0.04, 1.32, 0.15), (0.30, 1.36, 0.18), (0.44, 1.22, 0.2)],
      [(0, 0.06), (0.4, 0.055), (1, 0.003)], [(0, 0.03), (1, 0.003)], cols=10)
    # the sun hair clip (her name means a clear day)
    c = np.array((0.74, 0.50, 0.90))
    nz = unit((0.52, 0.22, 0.83))
    ax = unit(np.cross((0, 1, 0), nz))
    ay = np.cross(nz, ax)
    clip = None
    for k in range(8):
        a = k * math.pi / 4
        d = ax * math.cos(a) + ay * math.sin(a)
        p2, n2, f2 = tube([c + d * 0.07, c + d * 0.25], [(0, 0.055), (1, 0.012)], None, up=nz, samples=5, cols=8, caps=True)
        clip = sc.add(rig.head(p2), rig.headn(n2), f2, CLIP, local=p2, obj=clip)
    p2, n2, f2 = ellipsoid(c + nz * 0.04, (0.13, 0.13, 0.07), np.stack([ax, ay, nz]))
    sc.add(rig.head(p2), rig.headn(n2), f2, CLIP, local=p2, obj=clip)


# ---------------------------------------------------------------- body, arms and hands
def add_body(sc, rig):
    p, n, f = tube([(0, -0.62, -0.10), (0, -1.55, -0.08)], [(0, 0.30), (0.6, 0.30), (1, 0.40)], None, samples=16, cols=32)
    sc.add(rig.body(p), rig.bodyn(n), f, SKIN, local=p * 0 + (0, 9, -9), obj=1001)
    ys = np.linspace(-1.27, -4.0, 80)
    w = smooth_table(ys, [(-1.27, 0.30), (-1.37, 0.60), (-1.50, 0.98), (-1.70, 1.16), (-2.0, 1.13), (-2.4, 0.96),
                          (-2.9, 0.80), (-3.4, 0.90), (-4.0, 0.98)])
    d = smooth_table(ys, [(-1.27, 0.28), (-1.45, 0.42), (-1.8, 0.55), (-2.2, 0.66), (-2.6, 0.54), (-3.2, 0.52), (-4.0, 0.6)])
    p = loft(ys, w, d, d * 0.8, cols=120, power=2.4, z0=-0.10)
    n = grid_normals(p)
    sc.add(rig.body(p), rig.bodyn(n), grid_faces(len(ys), 120), SWEAT, local=p, obj=TORSO)
    # the rolled collar
    th = np.linspace(-math.pi, math.pi, 25)
    ring = [(0.37 * math.sin(a), -1.28 - 0.085 * math.cos(a), -0.09 + 0.36 * math.cos(a)) for a in th]
    p, n, f = tube(ring, [(0, 0.115), (1, 0.115)], None, up=(0, 1, 0), samples=60, cols=14)
    sc.add(rig.body(p), rig.bodyn(n), f, SWEAT, local=p, obj=1003)


def fillet(points, radius, n):
    """The polyline with its corners rounded, resampled to n points evenly spaced along it -> (points, distances)."""
    p = [np.asarray(q, float) for q in points]
    dense = [p[0]]
    for a, b, c in zip(p, p[1:], p[2:]):
        start = b + unit(a - b) * min(radius, np.linalg.norm(a - b) * 0.5)
        stop = b + unit(c - b) * min(radius, np.linalg.norm(c - b) * 0.5)
        dense += [(1 - t) ** 2 * start + 2 * (1 - t) * t * b + t * t * stop for t in np.linspace(0, 1, 16)]
    dense = np.array(dense + [p[-1]])
    run = np.r_[0.0, np.cumsum(np.linalg.norm(np.diff(dense, axis=0), axis=1))]
    at = np.linspace(0, run[-1], n)
    return np.stack([np.interp(at, run, dense[:, k]) for k in range(3)], axis=1), at


def sweep(c, wide, thick, side, cols=24):
    """A closed, smooth solid along the points c: half sizes `wide` and `thick` per point, the thin axis starting toward
    `side`. The frame is carried along the curve (no twist, whichever way it turns) and both ends are rounded."""
    c, wide, thick = np.asarray(c, float), np.asarray(wide, float), np.asarray(thick, float)
    tan = unit(np.gradient(c, axis=0))
    angle = np.linspace(1.0, 0.2, 5) * math.pi / 2                    # the rounded ends: a quarter circle of rings
    c = np.vstack([c[0] - tan[0] * thick[0] * 0.8 * np.sin(angle)[:, None], c,
                   c[-1] + tan[-1] * thick[-1] * 0.8 * np.sin(angle[::-1])[:, None]])
    wide = np.r_[wide[0] * np.cos(angle) + 1e-3, wide, wide[-1] * np.cos(angle[::-1]) + 1e-3]
    thick = np.r_[thick[0] * np.cos(angle) + 1e-3, thick, thick[-1] * np.cos(angle[::-1]) + 1e-3]
    tan = np.vstack([np.repeat(tan[:1], 5, axis=0), tan, np.repeat(tan[-1:], 5, axis=0)])
    frame = unit(side)
    nrm = []
    for t in tan:
        frame = unit(frame - t * np.dot(frame, t))
        nrm.append(frame)
    nrm = np.array(nrm)
    bi = unit(np.cross(tan, nrm))
    th = np.linspace(0, 2 * math.pi, cols, endpoint=False)
    co, si = np.cos(th)[None, :, None], np.sin(th)[None, :, None]
    w, h = wide[:, None, None], thick[:, None, None]
    p = c[:, None, :] + nrm[:, None, :] * co * h + bi[:, None, :] * si * w
    return p, grid_normals(p), grid_faces(len(c), cols)


def hand(sc, tf, tfn, wrist, fingers, palm, kind, size, mat, side, ident=0):
    """A hand: `fingers` points from the wrist to the middle finger's tip, `palm` out of the palm; kind is "open",
    "soft" (relaxed), "v" or "fist". side +1: the thumb is toward fingers x palm, -1: the other way. ident: 0, 1, ...
    for each hand in a scene."""
    f = unit(fingers)
    n = unit(np.asarray(palm, float) - f * np.dot(palm, f))
    a = unit(np.cross(f, n)) * side
    w = np.asarray(wrist, float)

    def at(along, across=0.0, out=0.0):
        return w + (f * along + a * across + n * out) * size

    def put(part, points, wide, thick, samples=14):
        c, run = fillet(points, 0.09 * size, samples)
        u = run / run[-1]
        p, nn, faces = sweep(c, np.interp(u, *zip(*wide)) * size, np.interp(u, *zip(*thick)) * size, n, cols=14)
        sc.add(tf(p), tfn(nn), faces, mat, local=p * 0 + (0, 9, -9), obj=HANDS + 10 * ident + part)

    # the palm: narrow at the wrist, widest just under the knuckles, thinning toward the fingers
    fist = kind == "fist"
    put(0, [at(-0.02), at(0.29 if not fist else 0.26)], [(0, 0.098), (0.55, 0.165), (1, 0.155)],
        [(0, 0.092), (0.6, 0.085 if not fist else 0.11), (1, 0.055 if not fist else 0.10)])
    spread = {"open": 0.085, "soft": 0.02, "v": 0.02, "fist": 0.0}[kind]
    for i, length in enumerate((0.25, 0.29, 0.27, 0.21)):
        off = (1.5 - i) * 0.088                                    # index first (nearest the thumb)
        base = at(0.27, off)
        d = unit(f + a * (1.5 - i) * spread)
        thin = [(0, 0.052), (0.5, 0.047), (1, 0.036)]
        if fist or (kind == "v" and i >= 2):                       # rolled into the palm
            pts = [at(0.24, off), at(0.37, off, 0.035), at(0.33, off * 0.95, 0.14), at(0.23, off * 0.9, 0.12)]
            thin = [(0, 0.056), (1, 0.046)]
        elif kind == "v":
            d = unit(f + a * (0.5 - i) * 0.46)
            pts = [base, base + d * length * 1.22 * size]
        else:
            curl = 0.085 if kind == "soft" else 0.02
            pts = [base, base + (d * length * 0.58 + n * curl * 0.2) * size, base + (d * length + n * curl) * size]
        put(i + 1, pts, thin, thin)
    if kind == "open":
        pts = [at(0.07, 0.09), at(0.16, 0.205, 0.02), at(0.28, 0.272, 0.03)]
    elif kind == "soft":
        pts = [at(0.07, 0.09), at(0.18, 0.175, 0.04), at(0.30, 0.165, 0.075)]
    else:
        pts = [at(0.08, 0.10, 0.02), at(0.22, 0.15, 0.11), at(0.29, 0.03, 0.17)]
    thin = [(0, 0.075), (0.45, 0.062), (1, 0.040)]
    put(5, pts, thin, thin)


def add_arm(sc, rig, side, arm):
    """arm: dict(elbow, wrist, fingers, palm, kind[, size]); points are for the screen-right arm and mirrored for the
    other. One knit sleeve runs from the shoulder over a rounded elbow to a short cuff, then the hand."""
    m = np.array((side, 1.0, 1.0))
    root = np.array((0.58, -1.66, -0.16)) * m                      # inside the torso
    shoulder = np.array((0.95, -1.80, -0.12)) * m
    elbow = np.asarray(arm["elbow"], float) * m
    wrist = np.asarray(arm["wrist"], float) * m
    d = unit(wrist - elbow)
    end = wrist - d * 0.10
    ident = 0 if side < 0 else 1
    c, run = fillet([root, shoulder, elbow, end], 0.36, 64)
    bend = np.linalg.norm(shoulder - root) + np.linalg.norm(elbow - shoulder)
    total = run[-1]
    fore = total - bend
    # tapering: full at the shoulder, slimmer at the elbow, a little soft cloth over the forearm, gathered at the cuff
    knots = [0.0, bend * 0.45, bend, bend + fore * 0.35, bend + fore * 0.72, total - 0.09, total]
    radii = np.interp(run, knots, [0.20, 0.265, 0.205, 0.195, 0.175, 0.185, 0.150])
    p, n, f = sweep(c, radii, radii, (0, 0, 1))
    sc.add(rig.body(p), rig.bodyn(n), f, SWEAT, local=p, obj=SLEEVES + ident)
    p, n, f = sweep([end - d * 0.04, end + d * 0.04, wrist + d * 0.015], [0.148, 0.134, 0.126], [0.148, 0.132, 0.122],
                    (0, 0, 1))
    around = np.broadcast_to(np.arange(p.shape[1])[None, :, None] / p.shape[1], p.shape[:2] + (1,))
    ribs = np.concatenate([around, np.zeros(p.shape[:2] + (2,))], axis=2)             # for the knit ribbing
    sc.add(rig.body(p), rig.bodyn(n), f, CUFF, local=ribs, obj=SLEEVES + 10 + ident)
    hand(sc, rig.body, rig.bodyn, wrist + d * 0.01, np.asarray(arm["fingers"], float) * m,
         np.asarray(arm["palm"], float) * m, arm.get("kind", "open"), arm.get("size", 1.1), SKIN, -side, ident)


DOWN = dict(elbow=(1.30, -2.55, -0.10), wrist=(1.28, -3.50, 0.20), fingers=(0, -1, 0.1), palm=(-1, 0, 0), kind="soft")


# ---------------------------------------------------------------- the face, drawn flat and projected from the front
TEX = 320                                          # texture pixels per unit
TX0, TY1 = -1.0, 0.6                               # the texture's left edge and top, in head units
TW, TH = 640, 560
EYE_X, EYE_Y = 0.405, -0.20
MOUTH_Y = -0.695


def to_tex(x, y):
    return ((x - TX0) * TEX, (TY1 - y) * TEX)


class Face:
    def __init__(self):
        self.im = Image.new("RGBA", (TW, TH), (0, 0, 0, 0))

    def layer(self, draw, clip=None, blur=0, hue=(0, 0, 0)):
        over = Image.new("RGBA", (TW, TH), tuple(hue[:3]) + (0,))       # hue: what a blurred edge fades to
        draw(ImageDraw.Draw(over))
        if blur:
            from PIL import ImageFilter
            over = over.filter(ImageFilter.GaussianBlur(blur))
        if clip is not None:
            a = np.array(over)
            a[..., 3] = (a[..., 3].astype(int) * np.array(clip) // 255).astype(np.uint8)
            over = Image.fromarray(a)
        self.im.alpha_composite(over)

    def poly(self, pts, colour, clip=None):
        self.layer(lambda d: d.polygon([to_tex(*p) for p in pts], fill=colour), clip)

    def ellipse(self, x, y, rx, ry, colour, clip=None, blur=0):
        self.layer(lambda d: d.ellipse([to_tex(x - rx, y + ry), to_tex(x + rx, y - ry)], fill=colour), clip, blur, colour)

    def stroke(self, pts, widths, colour):
        """A smooth line with a changing width (in units)."""
        c = spline([(px, py, 0) for px, py in pts], 80)
        w = np.interp(np.linspace(0, 1, 80), np.linspace(0, 1, len(widths)), widths)

        def draw(d):
            for (px, py, _), r in zip(c, w):
                x, y = to_tex(px, py)
                rr = r * TEX / 2
                d.ellipse([x - rr, y - rr, x + rr, y + rr], fill=colour)
        self.layer(draw)


LASH = (70, 30, 34, 255)
BROW = (150, 82, 66, 235)


def open_eye(face, side, lid=0.0, look=(0.0, 0.0), sparkle=False):
    """One open eye; side -1 is on the screen's left. lid > 0 lowers the upper lid (sleepy, tender)."""
    cx, cy = side * EYE_X, EYE_Y
    o = side                                                    # outward direction
    hw, hh = 0.232, 0.250

    def pt(u, v):
        return (cx + o * u * hw, cy + v * hh)

    top = [pt(-1.02, 0.30), pt(-0.72, 0.80 - lid), pt(-0.10, 1.02 - lid), pt(0.55, 0.92 - lid), pt(1.00, 0.52 - lid * 0.7)]
    top_c = [tuple(p[:2]) for p in spline([(a, b, 0) for a, b in top], 40)]
    low = [pt(1.00, 0.52 - lid * 0.7), pt(0.88, -0.45), pt(0.48, -0.93), pt(-0.20, -1.00), pt(-0.74, -0.70), pt(-1.02, 0.30)]
    low_c = [tuple(p[:2]) for p in spline([(a, b, 0) for a, b in low], 50)]
    outline = top_c + low_c
    mask = Image.new("L", (TW, TH), 0)
    ImageDraw.Draw(mask).polygon([to_tex(*p) for p in outline], fill=255)
    face.poly(outline, (255, 252, 250, 255))
    ix, iy = cx - o * 0.008 + look[0] * 0.05, cy - 0.030 + look[1] * 0.05
    irx, iry = 0.178, 0.232
    face.ellipse(ix, iy, irx, iry, (26, 66, 82, 255), mask)
    for k, col in enumerate(((28, 96, 110, 255), (30, 130, 136, 255), (44, 168, 154, 255), (96, 208, 170, 255),
                             (178, 240, 188, 255))):
        s = 1.0 - k * 0.14
        face.ellipse(ix, iy - (1 - s) * iry * 0.80 - 0.012, irx * s * 0.86, iry * s * 0.74, col, mask)
    face.ellipse(ix, iy + 0.028, 0.078, 0.108, (14, 36, 50, 255), mask)
    face.ellipse(cx, cy + hh * (1.04 - lid), 0.34, 0.14, (40, 30, 60, 120), mask, blur=6)        # the lid's shadow
    hx = ix - 0.078
    face.ellipse(hx, iy + 0.100 - lid * 0.1, 0.064, 0.072, (255, 255, 255, 255), mask)
    face.ellipse(ix + 0.082, iy - 0.108, 0.036, 0.034, (255, 255, 255, 245), mask)
    if sparkle:
        face.ellipse(ix + 0.075, iy + 0.085, 0.030, 0.036, (255, 255, 255, 255), mask)
    face.stroke(top, [0.050, 0.098, 0.112, 0.102, 0.070], LASH)
    face.stroke([pt(0.78, 0.82 - lid), pt(1.10, 0.66 - lid * 0.7), pt(1.30, 0.70 - lid * 0.7)], [0.082, 0.050, 0.010], LASH)
    face.stroke([pt(0.80, -0.55), pt(0.46, -0.95), pt(0.02, -1.07)], [0.018, 0.030, 0.012], (120, 60, 56, 210))
    face.stroke([pt(-0.55, 1.34 - lid * 0.4), pt(0.10, 1.46 - lid * 0.4), pt(0.62, 1.30 - lid * 0.4)],
                [0.008, 0.022, 0.008], (176, 96, 84, 190))


def arc_eye(face, side, up=True):
    """A closed eye: up=True the happy arch, else the soft downward curve with lashes."""
    cx, cy = side * EYE_X, EYE_Y
    o = side
    if up:
        face.stroke([(cx - o * 0.215, cy - 0.10), (cx - o * 0.11, cy + 0.035), (cx, cy + 0.075), (cx + o * 0.11, cy + 0.04),
                     (cx + o * 0.215, cy - 0.095)], [0.045, 0.085, 0.095, 0.085, 0.045], LASH)
    else:
        face.stroke([(cx - o * 0.215, cy - 0.015), (cx - o * 0.11, cy - 0.105), (cx, cy - 0.13), (cx + o * 0.12, cy - 0.10),
                     (cx + o * 0.225, cy - 0.01)], [0.040, 0.075, 0.090, 0.085, 0.055], LASH)
        face.stroke([(cx + o * 0.18, cy - 0.06), (cx + o * 0.30, cy - 0.09)], [0.050, 0.010], LASH)


def make_face(eyes="open", mouth="smile", blush=0.45, brow="soft", look=(0.0, 0.0)):
    face = Face()
    # cheeks
    for s in (-1, 1):
        face.ellipse(s * 0.555, -0.515, 0.20, 0.098, (255, 108, 118, int(80 + 100 * min(1.0, blush))), blur=12)
        if blush > 0.7:
            for k in range(3):
                x = s * 0.555 + (k - 1) * 0.085
                face.stroke([(x + 0.025, -0.465), (x - 0.025, -0.565)], [0.024, 0.024], (232, 78, 98, 235))
    for s in (-1, 1):
        if eyes in ("open", "half", "up", "sparkle") or (eyes == "wink" and s == -1):
            open_eye(face, s, lid=0.34 if eyes == "half" else 0.0 if eyes == "up" else 0.07,
                     look=(look[0], look[1] + (0.7 if eyes == "up" else 0.0)), sparkle=eyes in ("sparkle", "up"))
        else:
            arc_eye(face, s, up=eyes in ("happy", "wink"))
        lift = {"soft": 0.0, "up": 0.035, "worry": 0.0}[brow]
        inner, outer = 0.245 + lift, 0.24 + lift
        if brow == "worry":
            inner, outer = 0.30, 0.215
        face.stroke([(s * 0.23, EYE_Y + inner + 0.085), (s * 0.40, EYE_Y + 0.40 + lift), (s * 0.57, EYE_Y + outer + 0.11)],
                    [0.030, 0.038, 0.016], BROW)
    # nose: just a small warm tick
    face.stroke([(0.018, -0.475), (0.040, -0.502)], [0.030, 0.042], (228, 138, 122, 225))
    my = MOUTH_Y
    lip = (148, 52, 62, 255)
    if mouth == "smile":
        face.stroke([(-0.145, my + 0.030), (-0.075, my - 0.022), (0.0, my - 0.040), (0.075, my - 0.022), (0.145, my + 0.030)],
                    [0.026, 0.050, 0.058, 0.050, 0.026], lip)
    elif mouth == "cat":
        for s in (-1, 1):
            face.stroke([(0, my + 0.012), (s * 0.05, my - 0.040), (s * 0.115, my - 0.028), (s * 0.145, my + 0.028)],
                        [0.030, 0.046, 0.042, 0.022], lip)
    elif mouth in ("open", "big", "small"):
        w, h = {"small": (0.085, 0.095), "open": (0.145, 0.150), "big": (0.185, 0.195)}[mouth]
        pts = [(-w, my + 0.030), (-w * 0.5, my + 0.045), (0, my + 0.040), (w * 0.5, my + 0.045), (w, my + 0.030),
               (w * 0.80, my - h * 0.50), (w * 0.42, my - h * 0.88), (0, my - h), (-w * 0.42, my - h * 0.88),
               (-w * 0.80, my - h * 0.50)]
        face.poly(pts, (132, 40, 56, 255))
        mask = Image.new("L", (TW, TH), 0)
        ImageDraw.Draw(mask).polygon([to_tex(*p) for p in pts], fill=255)
        face.ellipse(0, my - h * 1.02, w * 0.72, h * 0.48, (248, 120, 124, 255), mask)
        face.stroke(pts + [pts[0]], [0.022] * 2, lip)
    elif mouth == "kiss":
        face.ellipse(0, my - 0.015, 0.098, 0.082, (240, 96, 122, 255))
        face.ellipse(0, my - 0.012, 0.036, 0.024, (150, 46, 66, 255))
        face.stroke([(-0.075, my + 0.030), (-0.02, my + 0.058), (0.0, my + 0.040), (0.02, my + 0.058), (0.075, my + 0.030)],
                    [0.020, 0.032, 0.026, 0.032, 0.020], lip)
        face.ellipse(-0.022, my + 0.008, 0.018, 0.013, (255, 200, 205, 255))
    size = (TW // 2, TH // 2)
    a = np.asarray(face.im.convert("RGBa").resize(size, Image.LANCZOS).convert("RGBA"), float)
    return a


def sample_face(tex, x, y):
    """Bilinear sample of the face texture (half resolution) at head units x, y -> (n, 4)."""
    h, w = tex.shape[:2]
    u = np.clip((x - TX0) * TEX / 2 - 0.5, 0, w - 1.001)
    v = np.clip((TY1 - y) * TEX / 2 - 0.5, 0, h - 1.001)
    iu, iv = u.astype(int), v.astype(int)
    fu, fv = (u - iu)[:, None], (v - iv)[:, None]
    top = tex[iv, iu] * (1 - fu) + tex[iv, iu + 1] * fu
    bot = tex[iv + 1, iu] * (1 - fu) + tex[iv + 1, iu + 1] * fu
    return top * (1 - fv) + bot * fv


# ---------------------------------------------------------------- rasteriser
def rasterise(sc, w, h, scale, centre):
    v = np.vstack(sc.v)
    n = np.vstack(sc.n)
    loc = np.vstack(sc.l)
    f = np.vstack(sc.f)
    mats = np.concatenate(sc.m)
    objs = np.concatenate(sc.o)
    k = DIST / (DIST - v[:, 2])
    sx = centre[0] + v[:, 0] * scale * k
    sy = centre[1] - v[:, 1] * scale * k
    iz = k                                                            # larger = nearer
    ax, ay = sx[f[:, 0]], sy[f[:, 0]]
    bx, by = sx[f[:, 1]], sy[f[:, 1]]
    cx, cy = sx[f[:, 2]], sy[f[:, 2]]
    den = (by - cy) * (ax - cx) + (cx - bx) * (ay - cy)
    x0 = np.clip(np.floor(np.minimum(np.minimum(ax, bx), cx)), 0, w).astype(int)
    x1 = np.clip(np.ceil(np.maximum(np.maximum(ax, bx), cx)), 0, w).astype(int)
    y0 = np.clip(np.floor(np.minimum(np.minimum(ay, by), cy)), 0, h).astype(int)
    y1 = np.clip(np.ceil(np.maximum(np.maximum(ay, by), cy)), 0, h).astype(int)
    size = np.maximum(x1 - x0, y1 - y0)
    ok = (np.abs(den) > 1e-9) & (x1 > x0) & (y1 > y0)
    frags = []
    lo = 0
    for hi in (2, 4, 8, 16, 32, 64, 128, 256, 512, 2048):
        sel = np.nonzero(ok & (size > lo) & (size <= hi))[0]
        lo = hi
        if not len(sel):
            continue
        chunk = max(1, 2000000 // (hi * hi))
        oy, ox = np.mgrid[0:hi, 0:hi]
        ox, oy = ox.ravel(), oy.ravel()
        for s in range(0, len(sel), chunk):
            t = sel[s:s + chunk]
            px = x0[t][:, None] + ox[None, :]
            py = y0[t][:, None] + oy[None, :]
            qx, qy = px + 0.5 - cx[t][:, None], py + 0.5 - cy[t][:, None]
            wa = ((by[t] - cy[t])[:, None] * qx + (cx[t] - bx[t])[:, None] * qy) / den[t][:, None]
            wb = ((cy[t] - ay[t])[:, None] * qx + (ax[t] - cx[t])[:, None] * qy) / den[t][:, None]
            wc = 1 - wa - wb
            m = (wa >= -1e-6) & (wb >= -1e-6) & (wc >= -1e-6) & (px < x1[t][:, None]) & (py < y1[t][:, None])
            ti, pi = np.nonzero(m)
            tri = t[ti]
            a, b, c = wa[ti, pi], wb[ti, pi], wc[ti, pi]
            d = a * iz[f[tri, 0]] + b * iz[f[tri, 1]] + c * iz[f[tri, 2]]
            frags.append((py[ti, pi] * w + px[ti, pi], d, tri, a, b, c))
    idx = np.concatenate([q[0] for q in frags])
    depth = np.concatenate([q[1] for q in frags])
    order = np.lexsort((-depth, idx))                                 # per pixel, the nearest first
    first = order[np.r_[True, idx[order][1:] != idx[order][:-1]]]
    pix = idx[first]
    tri = np.concatenate([q[2] for q in frags])[first]
    bary = np.stack([np.concatenate([q[i] for q in frags])[first] for i in (3, 4, 5)], axis=1)
    g = {"mat": np.full(w * h, -1), "obj": np.zeros(w * h, int), "z": np.full(w * h, -1e9),
         "n": np.zeros((w * h, 3)), "l": np.zeros((w * h, 3))}
    g["mat"][pix] = mats[tri]
    g["obj"][pix] = objs[tri]
    zz = np.sum(v[f[tri], 2] * bary, axis=1)
    g["z"][pix] = zz
    g["n"][pix] = unit(np.sum(n[f[tri]] * bary[:, :, None], axis=1))
    g["l"][pix] = np.sum(loc[f[tri]] * bary[:, :, None], axis=1)
    return {key: val.reshape((h, w) + val.shape[1:]) for key, val in g.items()}


def shifted(a, dx, dy, fill):
    """a moved so that out[y, x] = a[y + dy, x + dx]."""
    out = np.full_like(a, fill)
    h, w = a.shape[:2]
    ys, ye = max(0, -dy), min(h, h - dy)
    xs, xe = max(0, -dx), min(w, w - dx)
    out[ys:ye, xs:xe] = a[ys + dy:ye + dy, xs + dx:xe + dx]
    return out


LIGHT = unit((-0.42, 0.55, 0.72))
RIM = unit((0.85, 0.25, -0.35))


def shoulder_seam(loc, obj, other, step):
    """Where a sleeve leaves the sweater at the shoulder: one piece of knit, so no line and no cast shadow there."""
    pair = ((obj == TORSO) & (other // 10 == SLEEVES // 10)) | ((other == TORSO) & (obj // 10 == SLEEVES // 10))
    return pair & (loc[..., 1] > -2.15) & (np.abs(step) < 0.20)


def shade(g, tex, px_unit):
    mat, obj, z, n, loc = g["mat"], g["obj"], g["z"], g["n"], g["l"]
    h, w = mat.shape
    hit = mat >= 0
    col = np.zeros((h, w, 3))
    base = np.zeros((h, w, 3))
    dark = np.zeros((h, w, 3))
    line = np.zeros((h, w, 3))
    thr = np.zeros((h, w))
    for m, (b, s, ln, t) in MAT.items():
        q = mat == m
        base[q], dark[q], line[q], thr[q] = b, s, ln, t
    # the apron is painted on the torso
    torso = obj == TORSO
    x, y = loc[..., 0], loc[..., 1]
    front = loc[..., 2] > -0.1
    strap_x = np.interp(y, [-4, -1.98, -1.30], [0.56, 0.56, 0.40])
    bib = torso & front & (y < -1.98) & (np.abs(x) < np.interp(y, [-2.7, -1.98], [0.74, 0.62]))
    strap = torso & front & (y >= -1.98) & (np.abs(np.abs(x) - strap_x) < 0.085)
    hem = torso & front & (np.abs(y + 2.03) < 0.055) & (np.abs(x) < 0.66)
    for q in (bib, strap):
        base[q], dark[q], line[q] = MAT[APRON][0], MAT[APRON][1], MAT[APRON][2]
    base[hem], dark[hem] = (116, 200, 180), (70, 140, 136)
    buttons = torso & front & (((np.abs(x) - 0.55) ** 2 + (y + 2.08) ** 2) < 0.08 ** 2)
    base[buttons], dark[buttons] = MAT[CLIP][0], MAT[CLIP][1]
    sun = torso & front & ((x ** 2 + (y + 2.36) ** 2) < 0.17 ** 2)
    base[sun], dark[sun] = (255, 222, 120), (230, 170, 90)
    lam = n @ LIGHT
    lit = np.clip((lam - thr) / 0.07 + 0.5, 0, 1)
    # the face itself is nearly flat in tone: an anime face only takes shadow at the far cheek and under the jaw
    face_front = (obj == 1) & (loc[..., 2] > 0.25)
    soft = np.clip((n @ unit((-0.25, 0.45, 0.86)) - 0.22) / 0.10 + 0.5, 0, 1)
    lit = np.where(face_front, soft, lit)
    # cast shadows: something nearer toward the light (hair over the face, chin over the neck, arms over the body)
    cast = np.zeros((h, w), bool)
    for dist, dx in ((0.10, -0.04), (0.055, -0.022)):
        ox, oy = int(round(dx * px_unit)), -int(round(dist * px_unit))
        om, oz, oo = shifted(mat, ox, oy, -1), shifted(z, ox, oy, -1e9), shifted(obj, ox, oy, 0)
        near = (om >= 0) & (oz > z + 0.05) & (oo != obj)
        cast |= near & (mat == SKIN) & ((om == HAIR) | (om == CLIP))
        cast |= near & (mat == SKIN) & (obj == 1001)
        cast |= near & (mat == SWEAT) & (oz > z + 0.18) & ~shoulder_seam(loc, obj, oo, oz - z)
    neck = (obj == 1001) & (y > -1.0)
    lit = np.where(cast, 0.0, lit)
    col = dark + (base - dark) * lit[..., None]
    col[neck] = np.array(MAT[SKIN][1])
    rib = (mat == CUFF) & ((loc[..., 0] * 8) % 1.0 < 0.34)
    col[rib] = col[rib] * 0.45 + np.array(MAT[CUFF][1]) * 0.55
    # soft top light and a warmer lower half of the hair
    hair = (mat == HAIR) | (mat == INNER)
    grad = np.clip((-y - 0.4) / 2.0, 0, 1)
    col = np.where(hair[..., None], col + grad[..., None] * np.array((34.0, 12.0, 8.0)), col)
    top = np.clip((y - 0.1) / 1.0, 0, 1)
    col = np.where((hair & (lit > 0.5))[..., None], col + top[..., None] * np.array((16.0, 10.0, 6.0)), col)
    # the "angel ring" on the crown: a broken band with a saw edge
    wave = 0.60 - 0.13 * x ** 2 + 0.045 * np.abs(((x * 4.6) % 1.0) - 0.5) * 2
    ring = (mat == HAIR) & (np.abs(y - wave) < 0.062 * np.clip(1.15 - np.abs(x + 0.15), 0.25, 1)) & (np.abs(x) < 0.90)
    ring &= (loc[..., 2] > 0.0) & (((x * 2.3 + 0.35) % 1.0) > 0.16) & (lam > 0.0)
    col[ring] = (255, 200, 142)
    # the face drawing
    q = (obj == 1) & (loc[..., 2] > 0.2)
    if q.any():
        t = sample_face(tex, loc[..., 0][q], loc[..., 1][q])
        a = t[:, 3:4] / 255.0
        col[q] = col[q] * (1 - a) + t[:, :3] * a
    # the inside of the hair seen from the front is plain dark hair (rim light there read as a grey patch)
    inside = ((mat == HAIR) | (mat == INNER)) & (n[..., 2] < -0.15)
    col[inside] = np.array(MAT[INNER][1])
    # rim light from behind on the right, a cool one from the left
    nz = np.clip(n[..., 2], 0, 1)
    rim = np.clip(((1 - nz) - 0.42) / 0.18, 0, 1) * np.clip((n @ RIM) * 2.2, 0, 1)
    rim *= np.where(mat == SKIN, 0.35, np.where(mat == SWEAT, 0.3, 0.85)) * ~inside
    col += (np.array((255.0, 190, 170)) - col) * (rim * hit)[..., None] * 0.75
    cool = np.clip(((1 - nz) - 0.50) / 0.18, 0, 1) * np.clip(-n[..., 0] * 1.6 - 0.6, 0, 1)
    col += (np.array((150.0, 170, 255)) - col) * (cool * ((mat == HAIR) & ~inside))[..., None] * 0.35
    # lines: on the farther side of an edge between two things, or of a step in depth
    r = max(1, int(round(SS * 0.62)))
    inner = np.zeros((h, w), bool)
    crease = np.zeros((h, w), bool)
    lcol = np.zeros((h, w, 3))
    dirs = [(r, 0), (-r, 0), (0, r), (0, -r), (r - 1, r - 1), (1 - r, r - 1), (r - 1, 1 - r), (1 - r, 1 - r)]
    halo = np.zeros((h, w), bool)
    for dx, dy in dirs:
        om, oz, oo = shifted(mat, dx, dy, -1), shifted(z, dx, dy, -1e9), shifted(obj, dx, dy, 0)
        ol = shifted(line, dx, dy, 0)
        step = oz - z
        limit = np.where(om == HAIR, 0.075, 0.085)
        other = (oo != obj) & (step > 0.012)
        other &= ~(((om == HAIR) & (mat == HAIR)) & (step < 0.055))
        other &= ~(((om == INNER) | (mat == INNER)) & (om >= 0) & (mat >= 0) & (step < 0.16))
        same = (oo == obj) & (step > limit * 2.4)
        q = hit & (om >= 0) & (other | same) & ~shoulder_seam(loc, obj, oo, step)
        # parts of one hand: only a light crease between fingers, so the hand reads as one shape
        hand_pair = (obj >= HANDS) & (obj < SLEEVES) & (obj // 10 == oo // 10)
        q &= ~(hand_pair & (step < 0.09))
        soft = hit & hand_pair & (oo > obj) & (obj % 10 > 0) & (step > -0.02) & (step < 0.09)
        inner |= q
        crease |= soft
        lcol[q | soft] = ol[q | soft]
        q = (~hit) & (om >= 0)
        halo |= q
        lcol[q] = ol[q]
    # the edge of the chin against the neck is a soft line, not a black one
    crease &= ~inner
    col[crease] = col[crease] * 0.55 + lcol[crease] * 0.45
    col[inner] = col[inner] * 0.12 + lcol[inner] * 0.88
    col[halo] = lcol[halo] * 0.55
    alpha = (hit | halo).astype(float)
    col = np.clip(col, 0, 255)
    return np.dstack([col * alpha[..., None], alpha * 255])


def downsample(a, k):
    h, w = a.shape[0] // k, a.shape[1] // k
    return a.reshape(h, k, w, k, 4).mean(axis=(1, 3))


def sharpen(a, amount=0.35):
    """A mild unsharp mask on the premultiplied picture: small eyes and lines stay crisp."""
    pad = np.pad(a, ((1, 1), (1, 1), (0, 0)), mode="edge")
    blur = (pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:] + 4 * pad[1:-1, 1:-1]) / 8.0
    out = a + (a - blur) * amount
    out[..., 3] = a[..., 3]
    out[..., :3] = np.clip(out[..., :3], 0, out[..., 3:4])
    return out


# ---------------------------------------------------------------- the poses
def arms(left=None, right=None):
    return (left or DOWN, right or DOWN)


WAVE_A = dict(elbow=(1.62, -2.00, 0.30), wrist=(1.78, -0.72, 0.70), fingers=(0.10, 1, 0), palm=(0, 0, 1), kind="open")
WAVE_B = dict(elbow=(1.62, -2.00, 0.30), wrist=(2.02, -0.80, 0.70), fingers=(0.55, 1, 0), palm=(0, 0, 1), kind="open")
HUG_A = dict(elbow=(1.48, -2.24, 0.55), wrist=(1.62, -1.30, 1.45), fingers=(0.45, 0.88, 0.15), palm=(-0.35, 0, 1),
             kind="open", size=1.08)
HUG_B = dict(elbow=(1.52, -2.20, 0.60), wrist=(1.68, -1.24, 1.55), fingers=(0.62, 0.78, 0.15), palm=(-0.45, 0, 1),
             kind="open", size=1.08)
WRAP = dict(elbow=(1.62, -2.05, 0.70), wrist=(1.56, -1.22, 2.20), fingers=(-0.65, 0.55, 0.55), palm=(-0.55, 0, -0.8),
            kind="soft", size=1.0)
WRAP_B = dict(WRAP, wrist=(1.40, -1.14, 2.34), fingers=(-0.85, 0.40, 0.40))
CLASP = dict(elbow=(1.12, -2.60, 0.70), wrist=(0.22, -1.78, 1.12), fingers=(-0.30, 1, 0.05), palm=(-1, 0, 0.25),
             kind="soft", size=1.05)
CLASP_B = dict(CLASP, wrist=(0.21, -1.72, 1.14))
CHEEK = dict(elbow=(1.20, -2.36, 0.75), wrist=(0.83, -1.21, 1.05), fingers=(-0.05, 1, -0.05), palm=(-0.6, 0, -0.8),
             kind="soft", size=1.02)
FIST = dict(elbow=(1.52, -2.12, 0.50), wrist=(1.52, -0.90, 1.05), fingers=(-0.05, 1, 0), palm=(-0.5, 0, 0.87),
            kind="fist", size=1.1)
FIST_B = dict(FIST, elbow=(1.68, -1.76, 0.45), wrist=(1.66, -0.60, 0.95))
NOTE = dict(elbow=(1.40, -2.16, 0.55), wrist=(1.42, -0.90, 1.00), fingers=(-0.10, 1, 0), palm=(-0.25, 0, 1), kind="soft",
            size=1.1)
PEACE = dict(elbow=(1.36, -2.30, 0.65), wrist=(1.29, -0.98, 1.15), fingers=(0.12, 1, 0), palm=(0, 0, 1), kind="v", size=1.1)


def P(eyes="open", mouth="smile", blush=0.45, brow="soft", arm=None, sway=0.0, look=(0.0, 0.0), **kw):
    """One frame: the face, the arms and the head / body angles."""
    return dict(face=dict(eyes=eyes, mouth=mouth, blush=blush, brow=brow, look=look), arm=arm or arms(), sway=sway, **kw)


def poses():
    out = {}
    # idle: five head angles, each with open eyes, a blink and an open mouth
    for key, yaw, roll, sway in (("a", -15, -2.0, -0.04), ("b", -7, -1.0, -0.02), ("c", 0, 0.0, 0.0), ("d", 8, 1.5, 0.02),
                                 ("e", 15, 3.0, 0.04)):
        look = (-yaw / 22.0, 0.0)
        kw = dict(yaw=yaw, roll=roll, sway=sway)
        out["idle_" + key] = P(look=look, **kw)
        out["blink_" + key] = P(eyes="closed", **kw)
        out["talk_" + key] = P(mouth="open", look=look, **kw)
    for key, yaw, roll in (("b", -8, -6), ("c", 0, 5), ("d", 9, 6)):
        out["happy_" + key] = P(eyes="happy", mouth="big", blush=0.6, yaw=yaw, roll=roll)
    out["smile_c"] = P(eyes="happy", mouth="cat", blush=0.6, yaw=0, roll=-6)
    out["wink"] = P(eyes="wink", mouth="open", blush=0.6, yaw=8, roll=9, arm=arms(right=PEACE))
    out["wave_1"] = P(mouth="open", yaw=4, roll=6, arm=arms(right=WAVE_A))
    out["wave_2"] = P(eyes="happy", mouth="big", yaw=-3, roll=8, arm=arms(right=WAVE_B))
    out["hugask_1"] = P(eyes="up", mouth="open", blush=0.8, yaw=0, roll=6, pitch=4, arm=arms(HUG_A, HUG_A))
    out["hugask_2"] = P(eyes="sparkle", mouth="smile", blush=0.8, yaw=0, roll=-4, arm=arms(HUG_B, HUG_B),
                        move=(0, 0, 0.35))
    out["hug_1"] = P(eyes="happy", mouth="cat", blush=0.9, roll=11, yaw=-6, arm=arms(WRAP, WRAP), move=(0.05, 0.02, 1.8))
    out["hug_2"] = P(eyes="closed", mouth="cat", blush=1.0, roll=15, yaw=-9, arm=arms(WRAP_B, WRAP_B), move=(0.10, 0.0, 2.05))
    out["kissask_1"] = P(eyes="closed", mouth="kiss", blush=1.0, yaw=9, pitch=-7, roll=8, move=(0, -0.08, 1.4))
    out["kissask_2"] = P(eyes="closed", mouth="kiss", blush=1.0, yaw=11, pitch=-8, roll=11, move=(0, -0.09, 2.1))
    out["kiss_shy"] = P(eyes="half", mouth="small", blush=1.0, brow="worry", yaw=-12, roll=-8, look=(0.6, -0.2),
                        arm=arms(CHEEK, CHEEK))
    out["kiss_happy"] = P(eyes="happy", mouth="big", blush=1.0, yaw=0, roll=9, arm=arms(CHEEK, CHEEK))
    out["patask_1"] = P(eyes="up", mouth="smile", blush=0.8, brow="worry", pitch=13, roll=-5, arm=arms(CLASP, CLASP))
    out["patask_2"] = P(eyes="up", mouth="small", blush=0.8, brow="worry", pitch=15, roll=6, arm=arms(CLASP_B, CLASP_B))
    out["pat_1"] = P(eyes="happy", mouth="cat", blush=0.85, pitch=9, roll=-7, yaw=-3, move=(0, -0.08, 0))
    out["pat_2"] = P(eyes="happy", mouth="small", blush=0.95, pitch=10, roll=7, yaw=3, move=(0, -0.08, 0))
    out["cheer_1"] = P(eyes="sparkle", mouth="big", blush=0.6, brow="up", roll=4, arm=arms(FIST, FIST))
    out["cheer_2"] = P(eyes="happy", mouth="big", blush=0.6, brow="up", roll=-4, arm=arms(FIST_B, FIST_B), move=(0, 0.07, 0))
    # a raised hand, beside the face: a two-line bubble would hide anything held at the chest
    out["care_1"] = P(eyes="half", mouth="smile", blush=0.6, brow="worry", yaw=-6, roll=-9, arm=arms(right=NOTE))
    out["care_2"] = P(eyes="half", mouth="small", blush=0.6, brow="worry", yaw=-6, roll=-9, arm=arms(right=NOTE))
    out["shy_1"] = P(eyes="open", mouth="cat", blush=1.0, yaw=-8, roll=-7, look=(0.3, 0.0), arm=arms(CHEEK, CHEEK))
    out["shy_2"] = P(eyes="happy", mouth="cat", blush=1.0, yaw=-8, roll=-9, arm=arms(CHEEK, CHEEK))
    out["sleep"] = P(eyes="closed", mouth="smile", blush=0.5, roll=-14, yaw=-5, pitch=6)
    return out


def render(pose, size=(FW, FH), scale=SCALE, centre=CENTRE):
    """One pose as premultiplied RGBA floats (h, w, 4), 0..255, on nothing."""
    w, h = size
    rig = Rig(pose)
    sc = Scene()
    add_head(sc, rig)
    add_hair(sc, rig, pose.get("sway", 0.0))
    add_body(sc, rig)
    for side, arm in zip((-1, 1), pose["arm"]):
        add_arm(sc, rig, side, arm)
    g = rasterise(sc, w * SS, h * SS, scale * SS, (centre[0] * SS, centre[1] * SS))
    tex = make_face(**pose["face"])
    return sharpen(downsample(shade(g, tex, scale * SS), SS))


def render_image(pose, size=(FW, FH), scale=SCALE, centre=CENTRE):
    """One pose as a PIL RGBA image with a transparent background (straight alpha), for other apps and tools.
    pose: poses()[name], or P(eyes=..., mouth=..., arm=arms(left, right), yaw=..., ...). size in pixels, scale in pixels
    per model unit, centre: where the middle of her head lands."""
    a = render(pose, size, scale, centre)
    rgb = np.clip(a[..., :3] * 255.0 / np.maximum(a[..., 3:4], 1e-6), 0, 255)
    return Image.fromarray(np.round(np.dstack([rgb, a[..., 3]])).astype(np.uint8), "RGBA")


def render_hand():
    """Your hand reaching in from the upper right, to pat her head: a sprite of its own."""
    sc = Scene()

    def same(p):
        return p
    wrist = np.array((0.50, 0.34, 0.0))
    d = unit((-0.86, -0.46, 0.0))
    p, n, f = tube([wrist - d * 1.5, wrist + d * 0.02], [(0, 0.30), (0.85, 0.24), (1, 0.23)], None, samples=20, cols=24,
                   caps=True)
    sc.add(p, n, f, SLEEVE2, local=p * 0 + (0, 9, -9))
    p, n, f = tube([wrist - d * 0.16, wrist + d * 0.06], [(0, 0.255), (1, 0.245)], None, samples=8, cols=24, caps=True)
    sc.add(p, n, f, SWEAT, local=p * 0 + (0, 9, -9))
    hand(sc, same, same, wrist, d, (-0.2, -0.45, 0.87), "soft", 1.85, HAND2, -1)
    w, h = 58, 40
    g = rasterise(sc, w * SS, h * SS, SCALE * SS, (w * SS * 0.50, h * SS * 0.54))
    return sharpen(downsample(shade(g, make_face(), SCALE * SS), SS))


# ---------------------------------------------------------------- packing
def kmeans(pixels, k=255, rounds=14):
    """A palette for premultiplied RGBA pixels (entry 0 stays fully transparent)."""
    rng = np.random.default_rng(7)
    keys = pixels.astype(int) // 6
    uniq, inv, counts = np.unique(keys, axis=0, return_inverse=True, return_counts=True)
    sums = np.zeros((len(uniq), 4))
    np.add.at(sums, inv.ravel(), pixels)
    pts = sums / counts[:, None]
    weight = counts.astype(float) ** 0.5                                 # rare colours (eyes, lips) count too
    centres = pts[rng.choice(len(pts), 1, p=weight / weight.sum())]
    d = ((pts - centres[0]) ** 2).sum(axis=1)
    while len(centres) < k:
        p = d * weight
        c = pts[rng.choice(len(pts), p=p / p.sum())]
        centres = np.vstack([centres, c])
        d = np.minimum(d, ((pts - c) ** 2).sum(axis=1))
    for _ in range(rounds):
        lab = nearest(pts, centres)
        s = np.zeros((k, 4))
        c = np.zeros(k)
        np.add.at(s, lab, pts * weight[:, None])
        np.add.at(c, lab, weight)
        centres = np.where(c[:, None] > 0, s / np.maximum(c, 1e-9)[:, None], centres)
    return np.vstack([(0, 0, 0, 0), np.clip(np.round(centres), 0, 255)])


def nearest(pts, centres):
    out = np.empty(len(pts), int)
    c2 = (centres ** 2).sum(axis=1)
    for s in range(0, len(pts), 8192):
        p = pts[s:s + 8192]
        out[s:s + 8192] = np.argmin(c2 - 2 * p @ centres.T, axis=1)
    return out


def index_frame(rgba, palette):
    flat = rgba.reshape(-1, 4)
    lab = nearest(flat, palette)
    lab[flat[:, 3] < 8] = 0
    return lab.astype(np.uint8).reshape(rgba.shape[:2])


def build(progress=True):
    names = list(poses())
    ps = poses()
    pics = []
    for i, name in enumerate(names):
        pics.append(render(ps[name]))
        if progress:
            print("%2d/%d %s" % (i + 1, len(names), name), flush=True)
    hand_pic = render_hand()
    everything = np.vstack([p.reshape(-1, 4) for p in pics] + [hand_pic.reshape(-1, 4)])
    palette = kmeans(everything[everything[:, 3] >= 8])
    idx = [index_frame(p, palette) for p in pics]
    hidx = index_frame(hand_pic, palette)
    # every frame is XORed with the idle frame or the previous frame, whichever differs less
    base = idx[names.index("idle_c")].tobytes()
    frames, blob, prev = [], [], None
    for name, a in zip(names, idx):
        raw = a.tobytes()
        ref = -1                                        # -1: stored as it is
        best = raw
        for j in range(max(0, len(frames) - 6), len(frames)):
            other = idx[j].tobytes()
            d = bytes(x ^ y for x, y in zip(raw, other))
            if d.count(0) > best.count(0):
                best, ref = d, j
        if frames:
            d = bytes(x ^ y for x, y in zip(raw, base))
            j = names.index("idle_c")
            if j < len(frames) and d.count(0) > best.count(0):
                best, ref = d, j
        frames.append([name, ref])
        blob.append(best)
    head = dict(w=FW, h=FH, frames=frames, hand=[hidx.shape[1], hidx.shape[0]])
    pal = palette.astype(np.uint8).tobytes()
    data = (json.dumps(head, separators=(",", ":")).encode() + b"\n" + bytes([len(palette) - 1]) + pal + b"".join(blob)
            + hidx.tobytes())
    return base64.b85encode(lzma.compress(data, preset=9 | lzma.PRESET_EXTREME)).decode()


def write():
    packed = build()
    block = "PICS = (\n" + "".join('    "%s"\n' % packed[i:i + 120] for i in range(0, len(packed), 120)) + ")\n"
    path = os.path.join(HERE, "body.py")
    with open(path, encoding="utf-8") as f:
        body = f.read()
    body, n = re.subn(r"^PICS = \(\n.*?^\)\n", lambda m: block, body, flags=re.M | re.S)
    if n != 1:
        raise SystemExit("body.py needs one `PICS = (` ... `)` block")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(body)
    print("pictures: %d bytes of text" % len(packed))


def sheet(out, names, zoom=5, cols=4, bg=(34, 30, 52)):
    ps = poses()
    names = names or ["idle_c"]
    cells = []
    for name in names:
        a = render_hand() if name == "hand" else render(ps[name])
        rgb = a[..., :3] + np.array(bg) * (1 - a[..., 3:4] / 255.0)
        im = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8))
        cells.append(im.resize((im.width * zoom, im.height * zoom), Image.NEAREST))
    cols = min(cols, len(cells))
    rows = (len(cells) + cols - 1) // cols
    cw, ch = FW * zoom + 6, FH * zoom + 6
    canvas = Image.new("RGB", (cols * cw, rows * ch), (90, 90, 90))
    for i, im in enumerate(cells):
        canvas.paste(im, ((i % cols) * cw, (i // cols) * ch))
    canvas.save(out)


if __name__ == "__main__":
    a = sys.argv[1:]
    if a[:1] == ["--sheet"]:
        sheet(a[1], a[2:])
    elif a[:1] == ["--write"]:
        write()
    else:
        print(__doc__)
