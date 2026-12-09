"""Axonometric model of the hospital floor, as SVG markup, from plan-layers.json (see make_plan_layers.py).

model(layers, prefix) -> (markup, viewBox)
  * floors: corridors and rooms, in plan units under the floor transform, with data-room ids (the stage lights the room
    the robot is in with isPointInFill)
  * <g id="{prefix}-rot">: the stage draws the recorded route here, under the walls
  * walls and equipment: extruded faces, projected, sorted far to near and shaded by facing; heights from the meshes,
    cut at CUT_M and drawn at VF of their real height (stated on the page)
  * <g class="stage-top">: the stage draws the robot, stops and milestones here, above the walls
  * upright room names at the room centres
Nothing in the model is recorded telemetry; only the route and the robot come from the recording.
"""
import json
import math
import re

TH, SY = -30, 0.6           # rotate the plan by -30 degrees, squash depth to 0.6
CUT_M, VF = 1.5, 0.4        # walls cut at 1.5 m; heights drawn at 40 % so the rooms stay visible
WALL_H = CUT_M * 100 * VF   # 60 units
LIGHT = (-0.55, -0.83)      # light from the back left, in screen-aligned plan directions
_t = math.radians(TH)
_c, _s = math.cos(_t), math.sin(_t)
FLOOR = "scale(1 %s) rotate(%s)" % (SY, TH)


def proj(x, y, h=0.0):
    return x * _c - y * _s, (x * _s + y * _c) * SY - h


def rings(path):
    out = []
    for sub in re.findall(r"M[^Z]+Z", path):
        out.append([tuple(map(float, q.split())) for q in sub[1:-1].split("L")])
    return out


def inside(rl, x, y):
    """Even-odd point in polygon over all rings of one solid (outer rings and holes)."""
    c = False
    for ring in rl:
        n = len(ring)
        for k in range(n):
            (x1, y1), (x2, y2) = ring[k], ring[(k + 1) % n]
            if (y1 > y) != (y2 > y) and x < x1 + (y - y1) * (x2 - x1) / (y2 - y1):
                c = not c
    return c


def faces(ring_list, h):
    """Side faces of a prism that face the viewer: (depth key, shade 0..1, screen polygon). A face whose outward
    normal points away from the viewer is behind the solid and is not drawn."""
    out = []
    for ring in ring_list:
        n = len(ring)
        for i in range(n):
            a, b = ring[i], ring[(i + 1) % n]
            ex, ey = b[0] - a[0], b[1] - a[1]
            ln = math.hypot(ex, ey)
            if ln < 1e-6:
                continue
            nx, ny = -ey / ln, ex / ln
            mx, my = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
            if inside(ring_list, mx + nx * 2, my + ny * 2):  # make it the outward normal
                nx, ny = -nx, -ny
            sx, sy = nx * _c - ny * _s, nx * _s + ny * _c
            if sy <= 0:  # faces away from the viewer
                continue
            shade = max(0.0, min(1.0, 0.5 + 0.5 * (sx * -LIGHT[0] + sy * -LIGHT[1]) * -1))
            pa, pb = proj(*a), proj(*b)
            poly = [pa, pb, proj(b[0], b[1], h), proj(a[0], a[1], h)]
            out.append((max(pa[1], pb[1]), shade, poly))
    return out


def rel(poly):
    """One closed subpath in relative steps on a whole-unit grid: the same shape in fewer characters."""
    pts = [(round(x), round(y)) for x, y in poly]
    out = "M%d %d" % pts[0]
    steps = ["%d %d" % (b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]) if b != a]
    return out + ("l" + " ".join(steps) if steps else "") + "z"


def d_of(polys):
    return "".join(rel(poly) for poly in polys)


def top(ring_list, h):
    return "".join(rel([proj(x, y, h) for x, y in r]) for r in ring_list)


LAB_FS, LAB_W = 30, 0.54   # reference label size in plan units and average glyph width (em) for placement
LAB_MIN = 28               # never fit a name smaller than the page draws it (12 px at the 1440 px hero, about 2.35 units per px)
LAB_LH = 1.15              # line height of a name set on two lines, in em


def place_labels(named, corr_ids, wall_r, eq, side_faces):
    """Put each name where most of its box lands on the room's own visible floor (not on walls, equipment or another
    name), close to the room centre. Placement is done once, in screen space, at the reference label size."""
    from PIL import Image, ImageDraw
    import numpy as np
    X0, Y0, W, H = -100, -700, 2200, 1500
    def scr(pts):
        return [(x - X0, y - Y0) for x, y in pts]
    img = Image.new("I", (W, H), 0); dr = ImageDraw.Draw(img)
    for i, r in enumerate(named, 1):
        for ring in rings(r["path"]):
            dr.polygon(scr([proj(x, y) for x, y in ring]), fill=i)
    for k, sh, poly, mat in side_faces:
        dr.polygon(scr(poly), fill=0)
    for ring in wall_r:
        dr.polygon(scr([proj(x, y, WALL_H) for x, y in ring]), fill=0)
    for e, rr, h in eq:
        for ring in rr:
            dr.polygon(scr([proj(x, y, h) for x, y in ring]), fill=0)
    a = np.array(img)
    out = {}
    for i, r in sorted(enumerate(named, 1), key=lambda q: q[1]["area_m2"]):  # small rooms choose first
        cx, cy = proj(*r["c"])
        ys, xs = np.nonzero(a == i)
        words = r["name"].split(" ")
        two = None
        if len(words) > 1:  # split at the space nearest the middle
            k = min(range(1, len(words)), key=lambda j: abs(len(" ".join(words[:j])) - len(" ".join(words[j:]))))
            two = [" ".join(words[:k]), " ".join(words[k:])]
        # one line at the reference size, then smaller (never below the drawn size), then two lines
        tries = [(sc, [r["name"]]) for sc in (1.0, 0.85)] + ([(sc, two) for sc in (1.0, 0.85)] if two else [])
        chosen = None
        for sc, lines in tries:
            fs = max(LAB_MIN, LAB_FS * sc * (0.85 if r["id"] in corr_ids else 1))
            w, h = LAB_W * fs * max(len(t) for t in lines), fs * (1 + LAB_LH * (len(lines) - 1))
            best = None
            for sx, sy in zip(xs[::5], ys[::5]):
                x0, y0 = int(sx - w / 2), int(sy - h / 2)
                if x0 < 0 or y0 < 0 or x0 + w >= W or y0 + h >= H:
                    continue
                fit = (a[y0:int(y0 + h), x0:int(x0 + w)] == i).mean()
                score = fit - 0.0006 * math.hypot(sx + X0 - cx, sy + Y0 - cy)
                if best is None or score > best[0]:
                    best = (score, fit, sx, sy, x0, y0)
            if best and (chosen is None or best[1] > chosen[0][1] + 0.05):
                chosen = (best, sc, fs, lines, w, h)
            if best and best[1] >= 0.85:
                chosen = (best, sc, fs, lines, w, h)
                break
        (_, fit, sx, sy, x0, y0), sc, fs, lines, w, h = chosen
        a[y0:int(y0 + h), x0:int(x0 + w)] = -1  # taken: no other name lands here
        y = sy + Y0 + fs * 0.35 - fs * LAB_LH * (len(lines) - 1) / 2  # first baseline, block centred on the spot
        out[r["id"]] = (sx + X0, y, sc, fs, lines)
        print("label %-16s %s line%s at %.1f, fits %.0f %%" % (r["name"], len(lines), "s" if len(lines) > 1 else "", fs, fit * 100))
    return out


def model(layers, prefix, levels=5):
    wall_r = rings(layers["walls"])
    eq = [(e, rings(e["path"]), min(e["h_m"], CUT_M) * 100 * VF) for e in layers["equipment"]]
    fs = [(k, sh, p, "w") for k, sh, p in faces(wall_r, WALL_H)]
    for e, r, h in eq:
        fs += [(k, sh, p, "e") for k, sh, p in faces(r, h)]
    fs.sort(key=lambda f: f[0])
    # merge consecutive faces of the same material and shade level into one path (keeps paint order)
    parts, cur, buf = [], None, []
    for k, sh, p, mat in fs:
        key = (mat, min(levels - 1, int(sh * levels)))
        if key != cur and buf:
            parts.append((cur, buf)); buf = []
        cur = key
        buf.append(p)
    if buf:
        parts.append((cur, buf))
    sides = "".join('<path class="m-side m-%s s%d" d="%s"/>' % (mat, lv, d_of(b)) for (mat, lv), b in parts)
    tops = '<path class="m-top m-w" fill-rule="evenodd" d="%s"/>' % top(wall_r, WALL_H)
    tops += "".join('<path class="m-top m-e" d="%s"/>' % top(r, h) for e, r, h in sorted(eq, key=lambda q: -q[2]))

    floors = "".join('<path class="m-floor m-corr" data-room="%s" data-name="%s" d="%s"/>' % (c["id"], c["name"], d_of(rings(c["path"]))) for c in layers["corridors"])
    floors += "".join('<path class="m-floor m-room" data-room="%s" data-name="%s" d="%s"/>' % (r["id"], r["name"], d_of(rings(r["path"]))) for r in layers["rooms"])
    corr = [c for c in layers["corridors"] if c["area_m2"] > 15]
    named = layers["rooms"] + corr
    spots = place_labels(named, set(c["id"] for c in corr), wall_r, eq, fs)
    def lab_text(x, lines):  # a second line is a tspan under the first, one line height down
        return lines[0] + "".join('<tspan x="%.0f" dy="%.2fem">%s</tspan>' % (x, LAB_LH, t) for t in lines[1:])
    labels = "".join('<text class="m-lab%s" data-room="%s" x="%.0f" y="%.0f" font-size="%.1f">%s</text>' % (
        " m-lab-c" if r in corr else "", r["id"], spots[r["id"]][0], spots[r["id"]][1], spots[r["id"]][3],
        lab_text(spots[r["id"]][0], spots[r["id"]][4])) for r in named)
    eqlab = "".join('<text class="m-elab" x="%.0f" y="%.0f" font-size="17">%s</text>' % (proj(*e["c"], h)[0], proj(*e["c"], h)[1] + 5, e["name"]) for e, r, h in eq)

    xs, ys = [], []
    for r in wall_r:
        for x, y in r:
            for h in (0, WALL_H):
                px, py = proj(x, y, h); xs.append(px); ys.append(py)
    pad = 24
    vb = "%d %d %d %d" % (min(xs) - pad, min(ys) - pad, max(xs) - min(xs) + 2 * pad, max(ys) - min(ys) + 2 * pad)
    markup = ('<g class="m-floors" transform="%s">%s</g>'
              '<g id="%s-rot" transform="%s"></g>'
              '<g class="m-body" aria-hidden="true">%s%s</g>'
              '<g class="stage-top" transform="%s" data-inv="rotate(%s) scale(1 %.4f)"></g>'
              '<g class="m-labels" aria-hidden="true">%s%s</g>') % (FLOOR, floors, prefix, FLOOR, sides, tops, FLOOR, -TH, 1 / SY, labels, eqlab)
    return markup, vb


if __name__ == "__main__":
    import sys
    m, vb = model(json.load(open(sys.argv[1], encoding="utf-8")), "h")
    print("viewBox", vb, "bytes", len(m))
