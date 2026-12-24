"""Route drawings for the mission cards: data/cards.json, one simplified path per order, in plan units.
Made only from the published replay files:  python tools/make_cards.py"""
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDERS = ["GUIDE_CT", "COLLECT_LAB", "CLEAN_OR", "SURGICAL_ASSIST", "HEART_ATTACK"]
TOL = 5  # plan units, 5 cm: well under a pixel at card size


def simplify(p):
    """Douglas-Peucker."""
    if len(p) < 3:
        return p
    (ax, ay), (bx, by) = p[0], p[-1]
    n = ((bx - ax) ** 2 + (by - ay) ** 2) ** 0.5
    d = [abs((bx - ax) * (ay - y) - (ax - x) * (by - ay)) / n if n else ((x - ax) ** 2 + (y - ay) ** 2) ** 0.5 for x, y in p]
    k = max(range(len(p)), key=d.__getitem__)
    return simplify(p[:k + 1])[:-1] + simplify(p[k:]) if d[k] > TOL else [p[0], p[-1]]


out = {}
for o in ORDERS:
    with open(os.path.join(ROOT, "data", o + ".json"), encoding="utf-8") as f:
        r = json.load(f)["r"]
    out[o] = "M" + "L".join("%d %d" % q for q in simplify(list(zip(r[::2], r[1::2]))))
with open(os.path.join(ROOT, "data", "cards.json"), "w", encoding="utf-8", newline="\n") as f:
    json.dump(out, f, separators=(",", ":"))
    f.write("\n")
