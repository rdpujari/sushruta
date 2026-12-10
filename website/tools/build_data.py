#!/usr/bin/env python3
"""Build the recorded-route data for the site from the phase_b recordings.

Usage: python tools/build_data.py <phase_b_data_dir> <gz_report_dir> [doors.yaml]

Writes data/<ORDER>.json (explorer data, loaded on demand) and the geometry
blocks in index.html between  <!-- DATA:BEGIN name --> ... <!-- DATA:END name -->.
Result numbers are NOT written here. tools/fill.py owns every result number.
Running it twice changes nothing.

Geometry comes from the recording (Gazebo ground truth, robot only).
Milestone ids, status, notes and times come from the referee report so the
reader finds the same values at the public report link.
"""
from redact import redact
import glob
import json
import math
import os
import re
import sys

ORDERS = ["GUIDE_CT", "COLLECT_LAB", "CLEAN_OR", "SURGICAL_ASSIST", "HEART_ATTACK"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DT = 0.5  # 2 Hz


def svg_xy(x, y):
    return round((x - 0.40) * 100), round((12.60 - y) * 100)


def report_for(gz_dir, order):
    hits = glob.glob(os.path.join(gz_dir, "*_" + order + ".json"))
    if len(hits) != 1:
        sys.exit("expected one report for %s in %s" % (order, gz_dir))
    with open(hits[0], encoding="utf-8") as f:
        return json.load(f)


def resample(route, dur):
    """route = [[t,x,y,yaw],...] at 5 Hz. Return flat [x0,y0,x1,y1,...] in plan units at 2 Hz."""
    out = []
    n = int(math.floor(dur / DT + 1e-9))
    times = [i * DT for i in range(n + 1)]
    if times[-1] < dur - 1e-9:
        times.append(dur)
    j = 0
    for t in times:
        while j + 1 < len(route) and route[j + 1][0] <= t:
            j += 1
        a = route[j]
        if t <= a[0] or j + 1 >= len(route):
            x, y = a[1], a[2]
        else:
            b = route[j + 1]
            f = (t - a[0]) / (b[0] - a[0])
            x, y = a[1] + f * (b[1] - a[1]), a[2] + f * (b[2] - a[2])
        px, py = svg_xy(x, y)
        out += [px, py]
    return out, times


def yaw_series(route, times):
    """Unwrapped heading in radians for the svg (y is flipped, so angle = -yaw), at the given times."""
    ang, prev = [], None
    for t, x, y, yaw in route:
        a = -yaw
        if prev is not None:
            while a - prev > math.pi:
                a -= 2 * math.pi
            while a - prev < -math.pi:
                a += 2 * math.pi
        prev = a
        ang.append((t, a))
    out, j = [], 0
    for t in times:
        while j + 1 < len(ang) and ang[j + 1][0] <= t:
            j += 1
        a = ang[j]
        if t <= a[0] or j + 1 >= len(ang):
            out.append(round(a[1], 2))
        else:
            b = ang[j + 1]
            out.append(round(a[1] + (t - a[0]) / (b[0] - a[0]) * (b[1] - a[1]), 2))
    return out


def stops_from(route):
    """Stops: speed under 3 cm/s over 1 s, lasting at least 2 s. Derived from the recorded route."""
    stops, cur = [], None
    for i in range(len(route) - 5):
        t, x, y = route[i][:3]
        t2, x2, y2 = route[i + 5][:3]
        if math.hypot(x2 - x, y2 - y) / (t2 - t) < 0.03:
            cur = [t, t2] if cur is None else [cur[0], t2]
        else:
            if cur and cur[1] - cur[0] >= 2:
                stops.append([round(cur[0], 1), round(cur[1], 1)])
            cur = None
    if cur and cur[1] - cur[0] >= 2:
        stops.append([round(cur[0], 1), round(cur[1], 1)])
    return stops


def door_positions(pb, doors_yaml):
    """Hinge from the public config/doors.yaml for swing doors. Sliding doors: mean robot position
    while the intent says 'passing door <id>'. Doors are marked, never animated."""
    pos = {}
    if doors_yaml and os.path.exists(doors_yaml):
        for line in open(doors_yaml, encoding="utf-8"):
            m = re.match(r"\s+(\w+):\s*\{.*?hinge: \[([\d.]+),\s*([\d.]+)\]", line)
            if m:
                pos[m.group(1)] = list(svg_xy(float(m.group(2)), float(m.group(3))))
    for t, s in pb["intents"]:
        m = re.search(r"passing door (\w+)", s)
        if m and m.group(1) not in pos:
            pts = [p for p in pb["route"] if t - 0.2 <= p[0] <= t + 2.0]
            if pts:
                pos[m.group(1)] = list(svg_xy(sum(p[1] for p in pts) / len(pts), sum(p[2] for p in pts) / len(pts)))
    return pos


def strip_prefix(s, order):
    for pre in (order + ": ", "Final: ", "T1 Scan: "):
        if s.startswith(pre):
            return s[len(pre):]
    return s


STATUS = {"achieved": "a", "simulated": "s", "failed": "f", "skipped": "k"}


def build_order(pb_dir, gz_dir, order, doors_yaml=None):
    with open(os.path.join(pb_dir, order + ".json"), encoding="utf-8") as f:
        pb = json.load(f)
    rep = report_for(gz_dir, order)
    dur = rep["duration_s"]
    flat, times = resample(pb["route"], dur)
    ms = []
    rm = rep["milestones"]
    for m in pb["milestones"]:
        r = rm[m["id"]]
        assert r["status"] == m["status"], (order, m["id"])
        assert r["note"] == m["note"], (order, m["id"])
        assert abs(r["t"] - m["t"]) <= 0.11, (order, m["id"], r["t"], m["t"])
        x, y = svg_xy(m["x"], m["y"])
        ms.append([m["id"], STATUS[r["status"]], r["cap"], r["t"], x, y, r["note"]])
    assert [m[0] for m in ms] == list(rm.keys()), order
    data = {
        "order": order,
        "dur": dur,
        "dt": DT,
        "r": flat,
        "m": ms,
        "a": yaw_series(pb["route"], times),
        "w": stops_from(pb["route"]),
        "i": [[round(t, 1), strip_prefix(s, order)] for t, s in pb["intents"]],
        "d": [[round(t, 1), who] + ([r[0], 1] if r[1] else [r[0]]) for t, who, text in pb["dialogue"] for r in [redact(text)]],
        "k": [[round(t, 1), door] for t, door in pb["doors"]],
    }
    dp = door_positions(pb, doors_yaml)
    data["dp"] = {k: dp[k] for k in sorted({d for _, d in pb["doors"]}) if k in dp}
    return data, pb


def dump(data):
    return json.dumps(data, separators=(",", ":"), ensure_ascii=False)


def write_if_changed(path, text):
    old = None
    if os.path.exists(path):
        with open(path, "rb") as f:
            old = f.read()
    new = text.encode("utf-8")
    if old != new:
        with open(path, "wb") as f:
            f.write(new)
        return True
    return False


def thin_path(flat, step=7):
    pts = [(flat[i], flat[i + 1]) for i in range(0, len(flat), 2)]
    keep = [pts[0]]
    for p in pts[1:]:
        if math.hypot(p[0] - keep[-1][0], p[1] - keep[-1][1]) >= step:
            keep.append(p)
    if keep[-1] != pts[-1]:
        keep.append(pts[-1])
    return "M" + "L".join("%d %d" % p for p in keep)


def replace_block(html, name, inner):
    pat = re.compile(r"(<!-- DATA:BEGIN %s -->)(.*?)(<!-- DATA:END %s -->)" % (re.escape(name), re.escape(name)), re.S)
    if not pat.search(html):
        sys.exit("marker DATA:%s missing in index.html" % name)
    return pat.sub(lambda m: m.group(1) + inner + m.group(3), html, count=1)


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    pb_dir, gz_dir = sys.argv[1], sys.argv[2]
    doors_yaml = sys.argv[3] if len(sys.argv) > 3 else os.path.join(os.path.dirname(ROOT), "sushruta_hcc", "config", "doors.yaml")
    os.makedirs(os.path.join(ROOT, "data"), exist_ok=True)
    all_data = {}
    for o in ORDERS:
        data, _ = build_order(pb_dir, gz_dir, o, doors_yaml)
        all_data[o] = data
        write_if_changed(os.path.join(ROOT, "data", o + ".json"), dump(data))

    # plan geometry
    with open(os.path.join(pb_dir, "plan-only.svg"), encoding="utf-8") as f:
        plan = f.read()
    walls = re.search(r'<path class="walls" fill-rule="evenodd" d="([^"]+)"', plan).group(1)
    doors = re.search(r'class="doors"[^>]*? d="([^"]+)"', plan)
    if not doors:
        doors = re.search(r'<path[^>]*class="doors"[^>]*d="([^"]+)"', plan)
    doors = doors.group(1)
    # Room labels at the places the robot visits for CT, OR and the lab (positions from the design plan).
    labels = [("CT", 520, 450), ("OR", 460, 830), ("lab", 1245, 1105)]
    base = ['<g id="planbase">',
            '<path class="walls" fill-rule="evenodd" d="%s"/>' % walls,
            '<path class="doors" fill="none" d="%s"/>' % doors,
            "</g>",
            '<g id="planlabels">' + "".join('<text x="%d" y="%d">%s</text>' % (x, y, t) for t, x, y in labels) + "</g>"]

    path = os.path.join(ROOT, "index.html")
    with open(path, "rb") as f:
        html = f.read().decode("utf-8")
    # the flat plan is kept only for pages that still carry its marker (the Gate 2 studies); the site uses the model
    new = replace_block(html, "plan", "\n" + "\n".join(base) + "\n") if "<!-- DATA:BEGIN plan -->" in html else html
    # the raised model of the floor, from the public collision meshes (tools/make_plan_layers.py, tools/make_model.py)
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    from make_model import model
    with open(os.path.join(pb_dir, "plan-layers.json"), encoding="utf-8") as f:
        layers = json.load(f)
    for name, sid in (("model-h", "h"), ("model-ex", "ex")):
        markup, vb = model(layers, sid)
        # one copy in the page: the Explorer's svg (data-model="h-svg") clones the hero's model when the script starts
        new = replace_block(new, name, "\n" + markup + "\n" if sid == "h" else "\n")
        new, k = re.subn(r'(<svg id="%s-svg" class="stagesvg model" (?:data-model="[\w-]+" )?)viewBox="[^"]*"( data-vb="[^"]*" data-vbp="[^"]*")?' % sid,
                         lambda m: m.group(1) + 'viewBox="%s" data-vb="%s" data-vbp="%s"' % (vb, vb, vb), new)
        if k != 1:
            sys.exit("model svg %s-svg not found" % sid)
    if new != html:
        with open(path, "wb") as f:
            f.write(new.encode("utf-8"))
        print("index.html updated")
    sizes = {o: os.path.getsize(os.path.join(ROOT, "data", o + ".json")) for o in ORDERS}
    print("data bytes:", sizes)


if __name__ == "__main__":
    main()
