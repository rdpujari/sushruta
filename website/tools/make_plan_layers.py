"""Derive the floor-plan layers from the public Hospital Controller collision meshes.

usage: python tools/make_plan_layers.py MESH_DIR OUT_JSON

MESH_DIR holds the STL files of github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER,
src/hospital_description/meshes/collision (GPL-3.0-or-later, (c) 2026 Siemens Healthineers AG).
Output (plan units, 1 unit = 1 cm, same frame as plan.json: x = (x_m - 0.40) * 100, y = (12.60 - y_m) * 100):
  walls      outline of room_static cut at 0.05..1.80 m (what the robot can hit)
  equipment  CT scanner and bed footprints, with their mesh heights, at the mesh home pose
  doors      door leaves, named as in hospital.urdf.xacro
  rooms      enclosed floor regions, found by flood fill with every door closed, named after the door on their edge
Nothing here is recorded telemetry: it is geometry derived from the meshes. The trolley is left out because it moves
in the scenarios and its motion was not recorded.
"""
import json
import os
import sys

import numpy as np
from contourpy import contour_generator

CELL = 0.05                      # m
X0, Y1 = 0.40, 12.60             # plan frame, as in plan.json
NX, NY = 320, 260                # 16 m x 13 m
Z_LO, Z_HI = 0.05, 1.80
SEAL = int(sys.argv[3]) if len(sys.argv) > 3 else 3   # cells

# door mesh -> public door name in hospital.urdf.xacro, and a plain room name for that door
DOORS = {
    "Hallway_3": ("clinical_corridor_3", None), "Hallway_2": ("clinical_corridor_2", None), "Hallway_1": ("clinical_corridor_1", None),
    "Examination_Room": ("phlebotomy_room", "Phlebotomy room"), "Changing_Room": ("changing_room", "Changing room"),
    "Operating_Room_2": ("intervention_or_2", "Operating room"), "Operating_Room_1": ("intervention_or_1", "Operating room"),
    "CT_2": ("scanning_room_2", "CT room"), "Ct_1": ("scanning_room_1", "CT room"),
    "Laboratory": ("laboratory", "Laboratory"), "Entry_L": ("entry_l", None), "Entry_R": ("entry_r", None),
}
# hinge (x, y) from hospital.urdf.xacro, and leaf length in m; Ct_1 and Operating_Room_1 slide and are sealed by their leaf
HINGES = {
    "Hallway_3": (7.65, 6.3142, 0.95), "Hallway_2": (10.45, 11.6583, 0.95), "Hallway_1": (10.45, 4.0202, 0.95),
    "Examination_Room": (14.5752, 8.85, 0.95), "Changing_Room": (10.8084, 8.85, 0.95), "Operating_Room_2": (1.3405, 5.7, 0.95),
    "CT_2": (1.3405, 7.85, 0.95), "Laboratory": (12.0201, 3.65, 0.95), "Entry_L": (15.0, 5.4577, 0.97), "Entry_R": (15.0, 7.3877, 0.97),
}
EQUIP = {
    "CT scanner": ["ct_gantry", "ct_base", "ct_carriage_base", "ct_cantilever_support", "ct_tabletop",
                   "ct_shroud_01", "ct_shroud_02", "ct_shroud_03", "ct_shroud_04", "ct_shroud_05"],
    "Hospital bed": ["hospital_bed"],
}


def load_stl(p):
    b = open(p, "rb").read()
    if b[:5] == b"solid" and b"facet" in b[:400]:
        v = [list(map(float, l.split()[1:4])) for l in b.decode().splitlines() if l.strip().startswith("vertex")]
        return np.array(v, dtype=float).reshape(-1, 3, 3)
    n = (len(b) - 84) // 50
    a = np.frombuffer(b[84:84 + n * 50], dtype=np.dtype([("n", "<f4", 3), ("v", "<f4", (3, 3)), ("a", "<u2")]))
    return a["v"].astype(float)


def sample(tris, step=0.02):
    """Points on every triangle, at most `step` apart."""
    out = []
    for t in tris:
        a, b, c = t
        n = int(max(np.linalg.norm(b - a), np.linalg.norm(c - a), np.linalg.norm(c - b)) / step) + 1
        n = min(n, 400)
        i, j = np.meshgrid(np.arange(n + 1), np.arange(n + 1))
        k = (i + j) <= n
        u, v = i[k] / n, j[k] / n
        out.append(a + np.outer(u, b - a) + np.outer(v, c - a))
    return np.vstack(out)


def raster(tris, z_lo=Z_LO, z_hi=Z_HI):
    g = np.zeros((NY, NX), bool)
    pts = sample(tris)
    pts = pts[(pts[:, 2] >= z_lo) & (pts[:, 2] <= z_hi)]
    ix = np.floor(pts[:, 0] / CELL).astype(int)
    iy = np.floor(pts[:, 1] / CELL).astype(int)
    ok = (ix >= 0) & (ix < NX) & (iy >= 0) & (iy < NY)
    g[iy[ok], ix[ok]] = True
    return g


def dilate(g, r=1):
    o = g.copy()
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            o |= np.roll(np.roll(g, dy, 0), dx, 1)
    return o


def components(free):
    lab = np.zeros(free.shape, int)
    n = 0
    for y0 in range(NY):
        for x0 in range(NX):
            if free[y0, x0] and not lab[y0, x0]:
                n += 1
                st = [(y0, x0)]
                lab[y0, x0] = n
                while st:
                    y, x = st.pop()
                    for yy, xx in ((y + 1, x), (y - 1, x), (y, x + 1), (y, x - 1)):
                        if 0 <= yy < NY and 0 <= xx < NX and free[yy, xx] and not lab[yy, xx]:
                            lab[yy, xx] = n
                            st.append((yy, xx))
    return lab, n


def rdp(pts, eps):
    if len(pts) < 3:
        return pts
    a, b = np.array(pts[0]), np.array(pts[-1])
    d = b - a
    nd = np.hypot(*d) or 1e-9
    dist = [abs(d[0] * (a[1] - p[1]) - d[1] * (a[0] - p[0])) / nd for p in pts]
    i = int(np.argmax(dist))
    if dist[i] > eps:
        return rdp(pts[:i + 1], eps)[:-1] + rdp(pts[i:], eps)
    return [pts[0], pts[-1]]


def outline(mask, eps=4.0, min_area=400.0):
    """Closed outlines of a boolean grid, as SVG path data in plan units."""
    z = np.pad(mask.astype(float), 1)
    gen = contour_generator(z=z)
    parts = []
    for line in gen.lines(0.5):
        pts = [((x - 1 + 0.5) * CELL, (y - 1 + 0.5) * CELL) for x, y in line]
        pts = [((xm - X0) * 100, (Y1 - ym) * 100) for xm, ym in pts]
        area = 0.5 * abs(sum(pts[i][0] * pts[i - 1][1] - pts[i - 1][0] * pts[i][1] for i in range(len(pts))))
        if area < min_area:
            continue
        # a closed ring starts and ends at the same point: split it at the point farthest from the start
        j = max(range(len(pts)), key=lambda i: (pts[i][0] - pts[0][0]) ** 2 + (pts[i][1] - pts[0][1]) ** 2)
        s = rdp(pts[:j + 1], eps)[:-1] + rdp(pts[j:], eps)
        parts.append("M" + "L".join("%d %d" % (round(x), round(y)) for x, y in s[:-1]) + "Z")
    return "".join(parts)


def centroid(mask):
    ys, xs = np.nonzero(mask)
    xm, ym = (xs.mean() + 0.5) * CELL, (ys.mean() + 0.5) * CELL
    return round((xm - X0) * 100), round((Y1 - ym) * 100)


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    md, out = sys.argv[1], sys.argv[2]
    walls = dilate(raster(load_stl(os.path.join(md, "room_static.stl"))))
    doors = {}
    for mesh, (name, _) in DOORS.items():
        doors[mesh] = dilate(raster(load_stl(os.path.join(md, mesh + ".stl"))))
    eq = {}
    for label, parts in EQUIP.items():
        tris = np.vstack([load_stl(os.path.join(md, p + ".stl")) for p in parts])
        eq[label] = (raster(tris, 0.0, 3.0), float(tris[:, :, 2].max()))

    # Seal every doorway, whatever pose its leaf has in the mesh: a hinged door's swing disc (hinge from
    # hospital.urdf.xacro, radius = leaf length) and a sliding door's own leaf.
    closed = walls.copy()
    yy, xx = np.mgrid[0:NY, 0:NX]
    cx, cy = (xx + 0.5) * CELL, (yy + 0.5) * CELL
    for mesh, m in doors.items():
        if mesh in HINGES:
            hx, hy, r = HINGES[mesh]
            closed |= (cx - hx) ** 2 + (cy - hy) ** 2 <= (r + 0.05) ** 2
        else:  # sliding door: close its whole wall line, 1 m past each end of the leaf
            ys, xs = np.nonzero(m)
            closed[max(ys.min() - 20, 0):ys.max() + 21, max(xs.min() - 1, 0):xs.max() + 2] = True
    lab, n = components(~closed)
    outside = lab[0, 0]
    sizes = {k: int((lab == k).sum()) for k in range(1, n + 1) if k != outside and (lab == k).sum() * CELL * CELL > 1.0}
    lab[~np.isin(lab, list(sizes))] = 0
    # grow the regions back into the sealed doorways (free cells only), one cell per step
    free = ~walls
    for _ in range(30):
        grown = lab.copy()
        for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            sh = np.roll(np.roll(lab, dy, 0), dx, 1)
            take = (grown == 0) & free & (sh > 0)
            grown[take] = sh[take]
        lab = grown
    sizes = {k: int((lab == k).sum()) for k in sizes}
    # a door joins the regions on its two sides; the corridor is the region next to the most doors
    touch = {}
    for mesh, m in doors.items():
        if mesh in HINGES:
            hx, hy, r = HINGES[mesh]
            ring = (cx - hx) ** 2 + (cy - hy) ** 2 <= (r + 0.15) ** 2
        else:
            ring = dilate(m, 4)
        ks, cnt = np.unique(lab[ring & (lab > 0)], return_counts=True)
        touch[mesh] = [int(k) for k, c in zip(ks, cnt) if c >= 20]
    # A door is named after the room it opens into. A region whose room-named doors all agree is that room;
    # a region bordered by doors of different rooms (or by none) is a corridor; the one with the entry doors is the entrance hall.
    names, entry = {}, set()
    for mesh, ks in touch.items():
        for k in ks:
            if DOORS[mesh][1]:
                names.setdefault(k, set()).add(DOORS[mesh][1])
            if mesh.startswith("Entry"):
                entry.add(k)
    rooms, corridors = {}, []
    for k in sizes:
        doors_k = sorted(DOORS[mesh][0] for mesh, ks in touch.items() if k in ks)
        nm = names.get(k, set())
        if len(nm) == 1 and k not in entry:
            rooms[k] = {"name": nm.pop(), "doors": doors_k}
        elif doors_k:
            corridors.append((k, "Entrance hall" if k in entry else "Corridor", doors_k))
    corridor = max(corridors, key=lambda c: sizes[c[0]])[0] if corridors else 0
    if os.environ.get("PLAN_DEBUG_PNG"):
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(11, 9))
        ax.imshow(np.where(walls, -1, lab), origin="lower", cmap="tab20", interpolation="nearest")
        for k in sizes:
            ys, xs = np.nonzero(lab == k)
            ax.text(xs.mean(), ys.mean(), "%d%s %.0fm2" % (k, (rooms[k]["name"][:8] if k in rooms else "*"), sizes[k] * CELL * CELL), fontsize=8, ha="center")
        for mesh, m in doors.items():
            ys, xs = np.nonzero(m)
            ax.plot(xs, ys, "r.", ms=1)
            ax.text(xs.mean(), ys.mean(), DOORS[mesh][0] + str(touch[mesh]), fontsize=6, color="red")
        fig.savefig(os.environ["PLAN_DEBUG_PNG"], dpi=80, bbox_inches="tight")
    res = {
        "source": "Derived from the collision meshes of github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER "
                  "(src/hospital_description/meshes/collision), GPL-3.0-or-later, (c) 2026 Siemens Healthineers AG. "
                  "Walls cut at 0.05-1.80 m; rooms found by flood fill with doors closed; equipment at its mesh home pose.",
        "walls": outline(walls, 3.0, 60.0),
        "corridors": [{"id": "room-%d" % k, "name": nm, "doors": ds, "path": outline(lab == k), "c": centroid(lab == k), "area_m2": round(sizes[k] * CELL * CELL, 1)} for k, nm, ds in corridors],
        "rooms": [], "doors": [], "equipment": [],
    }
    for k, r in sorted(rooms.items(), key=lambda kv: -sizes[kv[0]]):
        m = lab == k
        res["rooms"].append({"id": "room-%d" % k, "name": r["name"], "doors": sorted(set(r["doors"])), "path": outline(m), "c": centroid(m),
                             "area_m2": round(sizes[k] * CELL * CELL, 1)})
    for mesh, m in doors.items():
        res["doors"].append({"name": DOORS[mesh][0], "path": outline(m, 2.0, 20.0)})
    for label, (m, h) in eq.items():
        res["equipment"].append({"name": label, "h_m": round(h, 2), "path": outline(dilate(m), 3.0, 60.0), "c": centroid(m)})
    unnamed = [k for k in sizes if k not in rooms and k not in [c[0] for c in corridors] and sizes[k] * CELL * CELL > 2.0]
    res["unnamed_regions_m2"] = [round(sizes[k] * CELL * CELL, 1) for k in unnamed]
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    print("rooms:", [(r["name"], r["area_m2"], r["doors"]) for r in res["rooms"]])
    print("corridors:", [(c["name"], c["area_m2"], c["doors"]) for c in res["corridors"]], "unnamed regions m2:", res["unnamed_regions_m2"])
    print("equipment:", [(e["name"], e["h_m"]) for e in res["equipment"]])


if __name__ == "__main__":
    main()
