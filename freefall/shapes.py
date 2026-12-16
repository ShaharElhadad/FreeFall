"""Shapes for drawing: SVG to strokes, and image outlines traced to strokes.

A `Shape` is a set of strokes (polylines) in its own units plus a bounding
box. `fit()` places it into a target box on screen. Two sources:

* `from_svg`: paths, circles, ellipses, rects, lines, polylines and polygons,
  with transforms. Models write SVG for well-known logos and icons far more
  accurately than they place hundreds of coordinates by hand.
* `trace_image`: the outline of whatever stands out from the background of a
  picture (a logo on screen, an attached file), via marching squares and
  Douglas-Peucker simplification. No OpenCV needed.
"""

from __future__ import annotations

import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Optional

import numpy as np

Point = tuple[float, float]
Stroke = list[Point]


@dataclass
class Shape:
    strokes: list[Stroke]
    closed: list[bool] = field(default_factory=list)
    source: str = ""

    def __post_init__(self):
        if len(self.closed) != len(self.strokes):
            self.closed = [False] * len(self.strokes)

    @property
    def points(self) -> int:
        return sum(len(s) for s in self.strokes)

    def bbox(self) -> tuple[float, float, float, float]:
        xs = [p[0] for s in self.strokes for p in s]
        ys = [p[1] for s in self.strokes for p in s]
        if not xs:
            return 0.0, 0.0, 0.0, 0.0
        return min(xs), min(ys), max(xs), max(ys)

    def describe(self) -> str:
        x0, y0, x1, y1 = self.bbox()
        w, h = x1 - x0, y1 - y0
        aspect = w / h if h > 0 else 0.0
        return (f"{len(self.strokes)} strokes, {self.points} points, "
                f"width/height {aspect:.2f}")


def fit(shape: Shape, box: tuple[float, float, float, float], keep_aspect: bool = True) -> list[Stroke]:
    """Scale and move the shape into box (x0, y0, x1, y1), centred."""
    sx0, sy0, sx1, sy1 = shape.bbox()
    sw, sh = max(sx1 - sx0, 1e-9), max(sy1 - sy0, 1e-9)
    bx0, by0, bx1, by1 = box
    bw, bh = abs(bx1 - bx0), abs(by1 - by0)
    bx0, by0 = min(bx0, bx1), min(by0, by1)
    kx, ky = bw / sw, bh / sh
    if keep_aspect:
        kx = ky = min(kx, ky)
    ox = bx0 + (bw - sw * kx) / 2
    oy = by0 + (bh - sh * ky) / 2
    out = []
    for st, closed in zip(shape.strokes, shape.closed):
        pts = [(float(ox + (x - sx0) * kx), float(oy + (y - sy0) * ky)) for x, y in st]
        if closed and pts and pts[0] != pts[-1]:
            pts.append(pts[0])
        out.append(pts)
    return out


def simplify(points: Stroke, tolerance: float) -> Stroke:
    """Douglas-Peucker, iterative."""
    if len(points) < 3 or tolerance <= 0:
        return list(points)
    pts = np.asarray(points, dtype=float)
    keep = np.zeros(len(pts), dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        if b <= a + 1:
            continue
        seg = pts[b] - pts[a]
        rel = pts[a + 1:b] - pts[a]
        n = math.hypot(*seg)
        if n < 1e-12:
            d = np.hypot(rel[:, 0], rel[:, 1])
        else:
            d = np.abs(seg[0] * rel[:, 1] - seg[1] * rel[:, 0]) / n
        i = int(np.argmax(d))
        if d[i] > tolerance:
            k = a + 1 + i
            keep[k] = True
            stack.append((a, k))
            stack.append((k, b))
    return [tuple(p) for p in pts[keep]]  # type: ignore[misc]


# --------------------------------------------------------------------- SVG

_NUM = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")
_CMD = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)")

Matrix = tuple[float, float, float, float, float, float]  # a b c d e f
IDENTITY: Matrix = (1, 0, 0, 1, 0, 0)


def _mul(m: Matrix, n: Matrix) -> Matrix:
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D, a * E + c * F + e, b * E + d * F + f)


def _apply(m: Matrix, p: Point) -> Point:
    a, b, c, d, e, f = m
    return a * p[0] + c * p[1] + e, b * p[0] + d * p[1] + f


def parse_transform(text: str) -> Matrix:
    m = IDENTITY
    for name, args in re.findall(r"(\w+)\s*\(([^)]*)\)", text or ""):
        v = [float(x) for x in _NUM.findall(args)]
        if name == "matrix" and len(v) == 6:
            t = tuple(v)
        elif name == "translate":
            t = (1, 0, 0, 1, v[0] if v else 0, v[1] if len(v) > 1 else 0)
        elif name == "scale":
            sx = v[0] if v else 1
            t = (sx, 0, 0, v[1] if len(v) > 1 else sx, 0, 0)
        elif name == "rotate" and v:
            r = math.radians(v[0])
            rot = (math.cos(r), math.sin(r), -math.sin(r), math.cos(r), 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), rot), (1, 0, 0, 1, -v[1], -v[2]))
            else:
                t = rot
        elif name == "skewX" and v:
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif name == "skewY" and v:
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            continue
        m = _mul(m, t)  # type: ignore[arg-type]
    return m


def _cubic(p0, p1, p2, p3, n):
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0],
                    u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]))
    return out


def _quad(p0, p1, p2, n):
    out = []
    for i in range(1, n + 1):
        t = i / n
        u = 1 - t
        out.append((u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0], u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]))
    return out


def _arc(p0, rx, ry, phi, large, sweep, p1, step):
    """SVG elliptical arc (endpoint parameterization) -> points after p0."""
    if rx == 0 or ry == 0:
        return [p1]
    rx, ry = abs(rx), abs(ry)
    cp, sp = math.cos(math.radians(phi)), math.sin(math.radians(phi))
    dx, dy = (p0[0] - p1[0]) / 2, (p0[1] - p1[1]) / 2
    x1p, y1p = cp * dx + sp * dy, -sp * dx + cp * dy
    lam = (x1p * x1p) / (rx * rx) + (y1p * y1p) / (ry * ry)
    if lam > 1:
        s = math.sqrt(lam)
        rx, ry = rx * s, ry * s
    num = rx * rx * ry * ry - rx * rx * y1p * y1p - ry * ry * x1p * x1p
    den = rx * rx * y1p * y1p + ry * ry * x1p * x1p
    co = math.sqrt(max(num / den, 0)) if den else 0
    if large == sweep:
        co = -co
    cxp, cyp = co * rx * y1p / ry, -co * ry * x1p / rx
    cx = cp * cxp - sp * cyp + (p0[0] + p1[0]) / 2
    cy = sp * cxp + cp * cyp + (p0[1] + p1[1]) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a

    t1 = ang(1, 0, (x1p - cxp) / rx, (y1p - cyp) / ry)
    dt = ang((x1p - cxp) / rx, (y1p - cyp) / ry, (-x1p - cxp) / rx, (-y1p - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(2, int(abs(dt) * max(rx, ry) / step) + 1)
    out = []
    for i in range(1, n + 1):
        t = t1 + dt * i / n
        x, y = rx * math.cos(t), ry * math.sin(t)
        out.append((cp * x - sp * y + cx, sp * x + cp * y + cy))
    return out


def path_to_strokes(d: str, step: float = 1.0) -> list[tuple[Stroke, bool]]:
    """Parse an SVG path `d` into (points, closed) sub-paths."""
    tokens = [(c, n) for c, n in _CMD.findall(d or "")]
    i = 0
    out: list[tuple[Stroke, bool]] = []
    cur: Stroke = []
    pos = (0.0, 0.0)
    start = (0.0, 0.0)
    last_ctrl: Optional[Point] = None
    last_cmd = ""
    cmd = ""

    def nums(k):
        nonlocal i
        vals = []
        while len(vals) < k:
            if i >= len(tokens) or tokens[i][0]:
                raise ValueError("SVG path: missing numbers")
            vals.append(float(tokens[i][1]))
            i += 1
        return vals

    def seg_n(a, b):
        return max(4, min(64, int(math.dist(a, b) / max(step, 1e-9)) + 4))

    def flush(closed=False):
        nonlocal cur
        if len(cur) >= 2:
            out.append((cur, closed))
        cur = []

    while i < len(tokens):
        if tokens[i][0]:
            cmd = tokens[i][0]
            i += 1
            if cmd in "Zz":
                if cur:
                    flush(True)
                pos = start
                last_ctrl, last_cmd = None, cmd
                continue
        elif not cmd:
            raise ValueError("SVG path must start with a command")
        rel = cmd.islower()
        c = cmd.upper()
        ox, oy = pos if rel else (0.0, 0.0)
        if c == "M":
            x, y = nums(2)
            flush()
            pos = start = (ox + x, oy + y)
            cur = [pos]
            cmd = "l" if rel else "L"  # following pairs are line-tos
            last_ctrl = None
        elif c in "LHV":
            if c == "L":
                x, y = nums(2)
                pos = (ox + x, oy + y)
            elif c == "H":
                (x,) = nums(1)
                pos = ((pos[0] if rel else 0) + x, pos[1])
            else:
                (y,) = nums(1)
                pos = (pos[0], (pos[1] if rel else 0) + y)
            if not cur:
                cur = [start]
            cur.append(pos)
            last_ctrl = None
        elif c in "CS":
            if c == "C":
                x1, y1, x2, y2, x, y = nums(6)
                c1 = (ox + x1, oy + y1)
            else:
                x2, y2, x, y = nums(4)
                c1 = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_ctrl and last_cmd in "CcSs" else pos
            c2, end = (ox + x2, oy + y2), (ox + x, oy + y)
            if not cur:
                cur = [pos]
            cur.extend(_cubic(pos, c1, c2, end, seg_n(pos, end)))
            last_ctrl, pos = c2, end
        elif c in "QT":
            if c == "Q":
                x1, y1, x, y = nums(4)
                q = (ox + x1, oy + y1)
            else:
                x, y = nums(2)
                q = (2 * pos[0] - last_ctrl[0], 2 * pos[1] - last_ctrl[1]) if last_ctrl and last_cmd in "QqTt" else pos
            end = (ox + x, oy + y)
            if not cur:
                cur = [pos]
            cur.extend(_quad(pos, q, end, seg_n(pos, end)))
            last_ctrl, pos = q, end
        elif c == "A":
            rx, ry, phi, large, sweep, x, y = nums(7)
            end = (ox + x, oy + y)
            if not cur:
                cur = [pos]
            cur.extend(_arc(pos, rx, ry, phi, int(large), int(sweep), end, step * 2))
            pos = end
            last_ctrl = None
        else:
            raise ValueError(f"SVG path: unsupported command {cmd}")
        last_cmd = cmd
    flush()
    return out


def _ellipse(cx, cy, rx, ry, step) -> Stroke:
    n = max(24, min(180, int(2 * math.pi * max(rx, ry) / max(step, 1e-9))))
    return [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n)) for k in range(n)]


def _f(el, name, default=0.0) -> float:
    v = el.get(name)
    if v is None:
        return default
    m = _NUM.match(v.strip())
    return float(m.group()) if m else default


def from_svg(svg: str) -> Shape:
    """Strokes from an SVG document (or a bare path `d` string)."""
    text = svg.strip()
    if not text.startswith("<"):
        text = f'<svg xmlns="http://www.w3.org/2000/svg"><path d="{text}"/></svg>'
    try:
        root = ET.fromstring(text)
    except ET.ParseError as e:
        raise ValueError(f"invalid SVG: {e}") from None
    vb = root.get("viewBox")
    size = 100.0
    if vb:
        nums = [float(v) for v in _NUM.findall(vb)]
        if len(nums) == 4:
            size = max(nums[2], nums[3])
    step = size / 300  # sample curves at ~1/300 of the drawing

    strokes: list[Stroke] = []
    closed: list[bool] = []

    def add(points: Stroke, is_closed: bool, m: Matrix):
        if len(points) >= 2:
            strokes.append([_apply(m, p) for p in points])
            closed.append(is_closed)

    def walk(el, m: Matrix):
        tag = el.tag.split("}")[-1]
        if tag in ("defs", "clipPath", "mask", "style", "title", "desc", "metadata", "symbol", "pattern"):
            return
        m = _mul(m, parse_transform(el.get("transform", "")))
        if tag == "path":
            for pts, c in path_to_strokes(el.get("d", ""), step):
                add(pts, c, m)
        elif tag in ("circle", "ellipse"):
            r = _f(el, "r")
            rx, ry = (_f(el, "rx", r), _f(el, "ry", r)) if tag == "ellipse" else (r, r)
            if rx > 0 and ry > 0:
                add(_ellipse(_f(el, "cx"), _f(el, "cy"), rx, ry, step), True, m)
        elif tag == "rect":
            x, y, w, h = _f(el, "x"), _f(el, "y"), _f(el, "width"), _f(el, "height")
            if w > 0 and h > 0:
                add([(x, y), (x + w, y), (x + w, y + h), (x, y + h)], True, m)
        elif tag == "line":
            add([(_f(el, "x1"), _f(el, "y1")), (_f(el, "x2"), _f(el, "y2"))], False, m)
        elif tag in ("polyline", "polygon"):
            v = [float(n) for n in _NUM.findall(el.get("points", ""))]
            add(list(zip(v[0::2], v[1::2])), tag == "polygon", m)
        for child in el:
            walk(child, m)

    walk(root, IDENTITY)
    if not strokes:
        raise ValueError("the SVG has no drawable shapes (path, circle, ellipse, rect, line, polyline, polygon)")
    tol = size / 1500
    simplified = [simplify(s, tol) for s in strokes]
    return Shape(simplified, closed, source="svg")


# ----------------------------------------------------------------- tracing

DETAIL_TOLERANCE = {"low": 0.012, "medium": 0.005, "high": 0.002}  # fraction of the image's long edge


def foreground_mask(img, threshold: float = 0.0) -> np.ndarray:
    """True where the picture differs from its background.

    Transparent images: the alpha channel. Otherwise the background is the
    typical colour of the border, and foreground is anything clearly unlike it
    (Otsu's threshold on the colour distance)."""
    from PIL import Image

    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = np.asarray(img.convert("RGBA"), dtype=np.float32)
        alpha = rgba[..., 3]
        if alpha.min() < 128 <= alpha.max():
            return alpha >= 128
        img = Image.fromarray(rgba[..., :3].astype(np.uint8))
    rgb = np.asarray(img.convert("RGB"), dtype=np.float32)
    border = np.concatenate([rgb[0], rgb[-1], rgb[:, 0], rgb[:, -1]])
    bg = np.median(border, axis=0)
    dist = np.sqrt(((rgb - bg) ** 2).sum(axis=2))
    if threshold <= 0:
        threshold = max(_otsu(dist), 30.0)
    return dist > threshold


def _otsu(values: np.ndarray) -> float:
    hist, edges = np.histogram(values, bins=256)
    hist = hist.astype(float)
    total = hist.sum()
    if total == 0:
        return 0.0
    centers = (edges[:-1] + edges[1:]) / 2
    w0 = np.cumsum(hist)
    w1 = total - w0
    m0 = np.cumsum(hist * centers)
    mt = m0[-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        between = (mt * w0 / total - m0) ** 2 / (w0 * w1)
    between = np.nan_to_num(between)
    return float(centers[int(np.argmax(between))])


# Marching squares: for each cell case, the edges joined by a segment.
# Edges: 0 top, 1 right, 2 bottom, 3 left. Corners: tl=8, tr=4, br=2, bl=1.
_CASES = {
    1: [(3, 2)], 2: [(2, 1)], 3: [(3, 1)], 4: [(1, 0)], 5: [(3, 0), (1, 2)], 6: [(2, 0)], 7: [(3, 0)],
    8: [(0, 3)], 9: [(0, 2)], 10: [(0, 1), (2, 3)], 11: [(0, 1)], 12: [(1, 3)], 13: [(1, 2)], 14: [(2, 3)],
}


def _edge_point(r: int, c: int, e: int) -> tuple[float, float]:
    # (x, y) of the midpoint of edge e of the cell whose top-left pixel is (r, c)
    return {0: (c + 0.5, r), 1: (c + 1, r + 0.5), 2: (c + 0.5, r + 1), 3: (c, r + 0.5)}[e]


def trace_mask(mask: np.ndarray, min_length: float = 8.0) -> list[Stroke]:
    """Closed outlines (in pixel units) of the True regions of a boolean mask."""
    m = np.pad(mask.astype(np.uint8), 1)
    tl, tr = m[:-1, :-1], m[:-1, 1:]
    bl, br = m[1:, :-1], m[1:, 1:]
    case = tl * 8 + tr * 4 + br * 2 + bl
    nxt: dict[tuple[float, float], tuple[float, float]] = {}
    rows, cols = np.nonzero((case > 0) & (case < 15))
    for r, c in zip(rows.tolist(), cols.tolist()):
        for a, b in _CASES[int(case[r, c])]:
            nxt[_edge_point(r, c, a)] = _edge_point(r, c, b)
    loops: list[Stroke] = []
    while nxt:
        start, p = nxt.popitem()
        loop = [start, p]
        while p in nxt and p != start:
            p = nxt.pop(p)
            loop.append(p)
        # undo the padding offset (one pixel), and move to pixel centres
        loop = [(x - 1.0, y - 1.0) for x, y in loop]
        length = sum(math.dist(loop[k], loop[k + 1]) for k in range(len(loop) - 1))
        if length >= min_length:
            loops.append(loop)
    return loops


def trace_image(img, detail: str = "medium", max_side: int = 600) -> Shape:
    """Outline strokes of what stands out from the background of a picture."""
    from PIL import Image

    if max(img.size) > max_side:
        k = max_side / max(img.size)
        img = img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)
    mask = foreground_mask(img)
    if not mask.any():
        raise ValueError("nothing stands out from the background in that picture")
    if mask.all():
        raise ValueError("the whole picture is foreground; choose a region with some background around the shape")
    long_edge = max(mask.shape)
    loops = trace_mask(mask, min_length=long_edge * 0.03)
    if not loops:
        raise ValueError("no outline found; try a larger region or detail='high'")
    tol = DETAIL_TOLERANCE.get(detail, DETAIL_TOLERANCE["medium"]) * long_edge
    strokes = [simplify(lp, tol) for lp in loops]
    strokes = [s for s in strokes if len(s) >= 3]
    strokes.sort(key=lambda s: (min(p[1] for p in s), min(p[0] for p in s)))  # top to bottom
    shape = Shape(strokes, [True] * len(strokes), source="image")
    return shape
