# SPDX-License-Identifier: GPL-3.0-or-later
"""ROS-free geometry: occupancy map from the official arena meshes, door
leaves, zones, inflation and A* path planning.

World frame = the `world` frame of hospital_description (x east, y north, metres).
"""
from __future__ import annotations

import heapq
import math
import os
import struct
from dataclasses import dataclass, field

import numpy as np

RES = 0.05            # grid resolution [m]
WIDTH, HEIGHT = 16.0, 13.0
NX, NY = int(round(WIDTH / RES)), int(round(HEIGHT / RES))
Z_LO, Z_HI = 0.05, 1.80   # obstacle slice: anything the base or body can hit

STATIC_MESHES = ['room_static', 'ct_base', 'ct_gantry', 'ct_tabletop',
                 'ct_carriage_base', 'ct_cantilever_support', 'hospital_bed']


# --------------------------------------------------------------------------- io
def load_stl(path: str) -> np.ndarray:
    """Return triangles as (N, 3, 3) float32. Handles ASCII and binary STL."""
    with open(path, 'rb') as fh:
        data = fh.read()
    if data[:5] == b'solid' and b'facet' in data[:400]:
        verts = [list(map(float, ln.split()[1:4]))
                 for ln in data.decode(errors='ignore').splitlines()
                 if ln.strip().startswith('vertex')]
        return np.asarray(verts, dtype=np.float32).reshape(-1, 3, 3)
    n = struct.unpack('<I', data[80:84])[0]
    rec = np.frombuffer(data[84:84 + n * 50], dtype=np.dtype(
        [('n', '<3f4'), ('v', '<9f4'), ('a', '<u2')]))
    return rec['v'].reshape(-1, 3, 3).astype(np.float32)


# ----------------------------------------------------------------- grid helpers
def w2g(x: float, y: float) -> tuple[int, int]:
    return int(math.floor(x / RES)), int(math.floor(y / RES))


def g2w(ix: int, iy: int) -> tuple[float, float]:
    return (ix + 0.5) * RES, (iy + 0.5) * RES


def in_grid(ix: int, iy: int) -> bool:
    return 0 <= ix < NX and 0 <= iy < NY


def rasterize_triangles(grid: np.ndarray, tris: np.ndarray,
                        offset=(0.0, 0.0, 0.0)) -> None:
    tris = tris + np.asarray(offset, dtype=np.float32)
    zmin, zmax = tris[:, :, 2].min(1), tris[:, :, 2].max(1)
    tris = tris[(zmax >= Z_LO) & (zmin <= Z_HI)]
    for tri in tris:
        a, b, c = tri
        ln = max(np.linalg.norm(b - a), np.linalg.norm(c - a), np.linalg.norm(c - b))
        k = max(2, int(ln / (RES * 0.5)) + 2)
        u, v = np.meshgrid(np.linspace(0, 1, k), np.linspace(0, 1, k))
        m = (u + v) <= 1.0
        u, v = u[m], v[m]
        p = a + np.outer(u, b - a) + np.outer(v, c - a)
        p = p[(p[:, 2] >= Z_LO) & (p[:, 2] <= Z_HI)]
        ix = np.floor(p[:, 0] / RES).astype(int)
        iy = np.floor(p[:, 1] / RES).astype(int)
        ok = (ix >= 0) & (ix < NX) & (iy >= 0) & (iy < NY)
        grid[iy[ok], ix[ok]] = 1


def rasterize_segment(grid: np.ndarray, p0, p1, half_width: float = 0.06) -> None:
    p0, p1 = np.asarray(p0, float), np.asarray(p1, float)
    ln = np.linalg.norm(p1 - p0)
    n = max(2, int(ln / (RES * 0.5)) + 2)
    for t in np.linspace(0.0, 1.0, n):
        q = p0 + t * (p1 - p0)
        fill_disc(grid, q[0], q[1], half_width)


def fill_disc(grid: np.ndarray, x: float, y: float, r: float, value=1) -> None:
    rc = int(math.ceil(r / RES))
    cx, cy = w2g(x, y)
    for dy in range(-rc, rc + 1):
        for dx in range(-rc, rc + 1):
            ix, iy = cx + dx, cy + dy
            if in_grid(ix, iy):
                wx, wy = g2w(ix, iy)
                if (wx - x) ** 2 + (wy - y) ** 2 <= r * r + 1e-9:
                    grid[iy, ix] = value


def disc_offsets(r: float) -> list[tuple[int, int]]:
    rc = int(math.ceil(r / RES))
    return [(dx, dy) for dy in range(-rc, rc + 1) for dx in range(-rc, rc + 1)
            if (dx * RES) ** 2 + (dy * RES) ** 2 <= r * r + 1e-9]


def dilate(grid: np.ndarray, r: float) -> np.ndarray:
    """Binary dilation of `grid` by a disc of radius r (pure numpy)."""
    out = grid.astype(bool).copy()
    src = grid.astype(bool)
    for dx, dy in disc_offsets(r):
        if dx == 0 and dy == 0:
            continue
        sh = np.zeros_like(src)
        ys = slice(max(dy, 0), NY + min(dy, 0))
        yd = slice(max(-dy, 0), NY + min(-dy, 0))
        xs = slice(max(dx, 0), NX + min(dx, 0))
        xd = slice(max(-dx, 0), NX + min(-dx, 0))
        sh[ys, xs] = src[yd, xd]
        out |= sh
    return out


def polygon_mask(poly) -> np.ndarray:
    """Boolean grid mask of cells whose centre lies inside `poly` [[x,y],...]."""
    xs = (np.arange(NX) + 0.5) * RES
    ys = (np.arange(NY) + 0.5) * RES
    X, Y = np.meshgrid(xs, ys)
    inside = np.zeros((NY, NX), bool)
    pts = np.asarray(poly, float)
    j = len(pts) - 1
    for i in range(len(pts)):
        xi, yi = pts[i]
        xj, yj = pts[j]
        cond = ((yi > Y) != (yj > Y)) & (
            X < (xj - xi) * (Y - yi) / ((yj - yi) + 1e-12) + xi)
        inside ^= cond
        j = i
    return inside


def point_in_polygon(x: float, y: float, poly) -> bool:
    inside = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / ((yj - yi) + 1e-12) + xi:
            inside = not inside
        j = i
    return inside


def rect(x0, y0, x1, y1):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def seg_point_dist(p, a, b) -> float:
    p, a, b = (np.asarray(v, float) for v in (p, a, b))
    ab = b - a
    t = float(np.clip(np.dot(p - a, ab) / (np.dot(ab, ab) + 1e-12), 0.0, 1.0))
    return float(np.linalg.norm(p - (a + t * ab)))


def segments_intersect(p1, p2, q1, q2) -> bool:
    def orient(a, b, c):
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    d1, d2 = orient(q1, q2, p1), orient(q1, q2, p2)
    d3, d4 = orient(p1, p2, q1), orient(p1, p2, q2)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


# ------------------------------------------------------------------------ doors
@dataclass
class Door:
    door_id: str
    kind: str                      # 'swing' | 'slide'
    closed: tuple                  # ((x0,y0),(x1,y1)) leaf in CLOSED pose
    opened: tuple                  # leaf in fully OPEN pose
    hinge: tuple | None = None
    leaf_len: float = 0.0

    @property
    def centre(self):
        (x0, y0), (x1, y1) = self.closed
        return ((x0 + x1) / 2.0, (y0 + y1) / 2.0)

    def normal(self):
        (x0, y0), (x1, y1) = self.closed
        dx, dy = x1 - x0, y1 - y0
        n = math.hypot(dx, dy)
        return (-dy / n, dx / n)


def _rot(v, ang):
    c, s = math.cos(ang), math.sin(ang)
    return (v[0] * c - v[1] * s, v[0] * s + v[1] * c)


def build_doors(door_cfg: dict, mesh_dir: str) -> dict[str, Door]:
    doors = {}
    for did, d in door_cfg.items():
        tris = load_stl(os.path.join(mesh_dir, d['mesh'] + '.stl')).reshape(-1, 3)
        mn, mx = tris.min(0), tris.max(0)
        if d['type'] == 'swing':
            hx, hy = d['hinge']
            if (mx[0] - mn[0]) >= (mx[1] - mn[1]):      # leaf along x
                far_x = mn[0] if abs(mn[0] - hx) > abs(mx[0] - hx) else mx[0]
                far = (float(far_x), float(hy))
            else:                                       # leaf along y
                far_y = mn[1] if abs(mn[1] - hy) > abs(mx[1] - hy) else mx[1]
                far = (float(hx), float(far_y))
            v = (far[0] - hx, far[1] - hy)
            vc = _rot(v, d['closed_angle'])
            doors[did] = Door(did, 'swing',
                              closed=((hx, hy), (hx + vc[0], hy + vc[1])),
                              opened=((hx, hy), far), hinge=(hx, hy),
                              leaf_len=math.hypot(*v))
        else:
            ox, oy = d['closed_offset']
            ax, ay = d['axis']
            tr = d['open_travel']
            if (mx[0] - mn[0]) >= (mx[1] - mn[1]):
                yc = (mn[1] + mx[1]) / 2 + oy
                c0, c1 = (mn[0] + ox, yc), (mx[0] + ox, yc)
            else:
                xc = (mn[0] + mx[0]) / 2 + ox
                c0, c1 = (xc, mn[1] + oy), (xc, mx[1] + oy)
            o0 = (c0[0] + ax * tr, c0[1] + ay * tr)
            o1 = (c1[0] + ax * tr, c1[1] + ay * tr)
            doors[did] = Door(did, 'slide', closed=(c0, c1), opened=(o0, o1),
                              leaf_len=math.dist(c0, c1))
    return doors


# ---------------------------------------------------------------------- the map
@dataclass
class World:
    static: np.ndarray                       # 1 = occupied (raw, not inflated)
    doors: dict
    door_open: dict = field(default_factory=dict)   # door_id -> percentage
    extra: np.ndarray | None = None          # movable obstacles (trolley, ...)

    @staticmethod
    def from_meshes(mesh_dir: str, door_cfg: dict,
                    trolley_xy=(13.4, 9.5)) -> 'World':
        g = np.zeros((NY, NX), np.uint8)
        for name in STATIC_MESHES:
            p = os.path.join(mesh_dir, name + '.stl')
            if os.path.exists(p):
                rasterize_triangles(g, load_stl(p))
        # The trolley is NOT static: it is a movable object owned by the
        # simulation (Task 2 moves it). It is drawn into `extra` at runtime.
        doors = build_doors(door_cfg, mesh_dir)
        return World(g, doors, {d: 0.0 for d in doors})

    def door_layer(self, assume_open: set | None = None) -> np.ndarray:
        """Door leaves as obstacles. A door counts as passable only when its
        controller state is fully OPEN (100 %) or it is in `assume_open`
        (used for route *planning*; execution still waits for OPEN)."""
        g = np.zeros((NY, NX), np.uint8)
        assume_open = assume_open or set()
        for did, d in self.doors.items():
            pct = self.door_open.get(did, 0.0)
            if did in assume_open or pct >= 99.5:
                rasterize_segment(g, *d.opened)
            else:
                rasterize_segment(g, *d.closed)
                if pct > 0.5:   # moving / stopped part-way: block both
                    rasterize_segment(g, *d.opened)
        return g

    def occupancy(self, assume_open=None) -> np.ndarray:
        occ = self.static | self.door_layer(assume_open)
        if self.extra is not None:
            occ = occ | self.extra
        return occ


# ---------------------------------------------------------------------- planner
@dataclass
class PlanRequest:
    start: tuple
    goal: tuple
    radius: float                 # robot (or robot+load) radius for inflation
    forbidden: np.ndarray | None = None   # bool mask of cells the centre may not enter
    penalty: np.ndarray | None = None     # float extra cost per cell
    goal_tolerance: float = 0.10


def plan(occ: np.ndarray, req: PlanRequest, clearance_bonus: float = 0.25):
    """A* on an 8-connected grid. Returns list of (x, y) or None."""
    blocked = dilate(occ, req.radius)
    # soft clearance cost: prefer the centre of corridors / doorways
    soft = np.zeros((NY, NX), float)
    for k, extra in enumerate((0.10, 0.20, 0.30)):
        ring = dilate(occ, req.radius + extra) & ~blocked
        soft += ring * (3 - k) * 0.6
    if req.forbidden is not None:
        blocked = blocked | req.forbidden
    if req.penalty is not None:
        soft = soft + req.penalty

    sx, sy = w2g(*req.start)
    gx, gy = w2g(*req.goal)
    if not (in_grid(sx, sy) and in_grid(gx, gy)):
        return None
    start_blocked = bool(blocked[sy, sx])
    if blocked[gy, gx]:
        return None
    tol = max(1, int(req.goal_tolerance / RES))

    def h(ix, iy):
        return math.hypot(ix - gx, iy - gy)

    nbrs = [(1, 0, 1.0), (-1, 0, 1.0), (0, 1, 1.0), (0, -1, 1.0),
            (1, 1, math.sqrt(2)), (1, -1, math.sqrt(2)),
            (-1, 1, math.sqrt(2)), (-1, -1, math.sqrt(2))]
    g = {(sx, sy): 0.0}
    parent = {}
    openq = [(h(sx, sy), 0.0, sx, sy)]
    closed = set()
    found = None
    while openq:
        _, gc, x, y = heapq.heappop(openq)
        if (x, y) in closed:
            continue
        closed.add((x, y))
        if abs(x - gx) <= tol and abs(y - gy) <= tol:
            found = (x, y)
            break
        for dx, dy, c in nbrs:
            nx_, ny_ = x + dx, y + dy
            if not in_grid(nx_, ny_) or (nx_, ny_) in closed:
                continue
            if blocked[ny_, nx_] and not (start_blocked and
                                          math.hypot(nx_ - sx, ny_ - sy) * RES < req.radius):
                continue
            ng = gc + c * (1.0 + soft[ny_, nx_])
            if ng < g.get((nx_, ny_), 1e18):
                g[(nx_, ny_)] = ng
                parent[(nx_, ny_)] = (x, y)
                heapq.heappush(openq, (ng + h(nx_, ny_), ng, nx_, ny_))
    if found is None:
        return None
    cells = [found]
    while cells[-1] in parent:
        cells.append(parent[cells[-1]])
    cells.reverse()
    pts = [g2w(*c) for c in cells]
    pts[0] = tuple(req.start)
    pts[-1] = tuple(req.goal)
    return simplify(pts, blocked, soft)


def _line_ok(a, b, blocked, soft, max_soft=0.0):
    n = max(2, int(math.dist(a, b) / (RES * 0.5)))
    for t in np.linspace(0, 1, n):
        ix, iy = w2g(a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1]))
        if not in_grid(ix, iy) or blocked[iy, ix] or soft[iy, ix] > max_soft + 1e-9:
            return False
    return True


def simplify(pts, blocked, soft):
    """Shortcut the A* staircase only through cells with no extra cost, so the
    clearance / pathway preferences found by A* are kept."""
    if len(pts) <= 2:
        return pts
    out = [pts[0]]
    i = 0
    while i < len(pts) - 1:
        j = len(pts) - 1
        while j > i + 1:
            ix, iy = w2g(*pts[i])
            base = soft[iy, ix] if in_grid(ix, iy) else 0.0
            if _line_ok(pts[i], pts[j], blocked, soft, max_soft=base):
                break
            j -= 1
        out.append(pts[j])
        i = j
    # densify to <= 0.25 m spacing for smooth following
    dense = [out[0]]
    for a, b in zip(out, out[1:]):
        n = max(1, int(math.ceil(math.dist(a, b) / 0.25)))
        for k in range(1, n + 1):
            dense.append((a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n))
    return dense


def path_length(pts) -> float:
    return sum(math.dist(a, b) for a, b in zip(pts, pts[1:]))


def doors_on_path(pts, doors: dict, radius: float) -> list[tuple[int, str]]:
    """Doors whose CLOSED leaf the path crosses, as (path index, door_id) in order."""
    hits = []
    for did, d in doors.items():
        a, b = d.closed
        for i, (p, q) in enumerate(zip(pts, pts[1:])):
            if segments_intersect(p, q, a, b) or seg_point_dist(q, a, b) < 0.05:
                hits.append((i, did))
                break
    hits.sort()
    return hits
