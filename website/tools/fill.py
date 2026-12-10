#!/usr/bin/env python3
"""Write every result number into index.html from the referee report JSON files.

Usage: python tools/fill.py <ideal_dir> <gz_dir>

Only the text between  <!-- SCOPE:BEGIN name -->  and  <!-- SCOPE:END name -->
is replaced. SCOPE is GZ (Gazebo reports), IDEAL (ideal reports) or BOTH.
Running it twice changes nothing.
"""
import glob
import json
import math
import os
import re
import sys
from decimal import Decimal
from html import escape

ORDERS = ["GUIDE_CT", "COLLECT_LAB", "CLEAN_OR", "SURGICAL_ASSIST", "HEART_ATTACK"]
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = "https://github.com/rdpujari/sushruta"
REV = "2486c98dc1ba30dedcc3c93242c1d1c911ec44d4"  # the revision that holds the reports: links stay valid when main moves
REPORTS = REPO + "/blob/" + REV + "/docs/example_reports/%s/%s.md"
REPORT_DIR = REPO + "/tree/" + REV + "/docs/example_reports/%s"
# Official task titles, mapped to orders in the Gate 2 decision (GATE2-DECISION.md, 9 Dec 2026); re-check the public pages
# before publication. They name the challenge task each run aims at, not a claim that the task is fully done.
TITLE = {
    "GUIDE_CT": "Patient Interaction and Guidance",
    "COLLECT_LAB": "Clinical Object Transportation",
    "CLEAN_OR": "Room Preparation and Cleaning",
    "SURGICAL_ASSIST": "Surgical Assistance",
    "HEART_ATTACK": "Final: Heart Attack Patient",
}
OBJECTIVE = {
    "GUIDE_CT": "Meet a patient and guide them to the CT scan.",
    "COLLECT_LAB": "Collect blood samples and tow a trolley to the lab.",
    "CLEAN_OR": "Clean the operating room and set out the instruments.",
    "SURGICAL_ASSIST": "Bring an item to the surgeon and handle the waste.",
    "HEART_ATTACK": "One heart-attack patient, every phase in one run.",
}
GLYPH = {"achieved": "g-ach", "simulated": "g-sim", "skipped": "g-skip", "failed": "g-fail"}
KINDS = ["achieved", "simulated", "failed", "skipped"]


def load(d):
    out = {}
    for o in ORDERS:
        hits = glob.glob(os.path.join(d, "*_" + o + ".json"))
        if len(hits) != 1:
            sys.exit("expected exactly one report for %s in %s" % (o, d))
        with open(hits[0], encoding="utf-8") as f:
            out[o] = json.load(f)
    return out


def num(x):
    """Format a JSON number the way the report prints it: one decimal."""
    return "%.1f" % Decimal(str(x))


def glyph(kind, cls=""):
    # the two common marks are plain CSS boxes (styles.css, i.gl); the rarer ones keep their svg symbol
    if kind in ("achieved", "simulated"):
        return '<i class="gl %s%s" aria-hidden="true"></i>' % (kind[:3], " " + cls if cls else "")
    return '<svg class="gl %s %s" aria-hidden="true"><use href="#%s"/></svg>' % (kind[:3], cls, GLYPH[kind])


def link(backend, order, text=None):
    text = text or "%s/%s.md" % (backend, order)
    return '<a class="src" href="%s">%s</a>' % (REPORTS % (backend, order), escape(text))


def counts(r):
    mc = r["milestone_counts"]
    return [mc[k] for k in KINDS]


class Ctx:
    def __init__(self, ideal, gz):
        self.ideal, self.gz = ideal, gz

    def rep(self, scope):
        return {"GZ": self.gz, "IDEAL": self.ideal}[scope]


def backend_name(scope):
    return {"GZ": "gazebo", "IDEAL": "ideal"}[scope]


# ---------- generators: (scope, name) -> function(ctx) ----------
G = {}


def gen(scope, name):
    def deco(fn):
        G[(scope, name)] = fn
        return fn
    return deco


def ms_by_id(r):
    return r["milestones"]


@gen("GZ", "results-figures")
def _(c):
    rep = c.gz
    ok = sum(1 for o in ORDERS if rep[o]["success"])
    viol = sum(len(rep[o]["rule_violations"]) for o in ORDERS)
    t = total_row(rep)
    dist = sum(Decimal(str(rep[o]["distance_m"])) for o in ORDERS)

    def fig(v, small, label):
        return '<div class="bf"><p class="v">%s<small>%s</small></p><p class="l">%s</p></div>' % (v, small, label)
    parts = [
        fig("%d" % ok, "of %d" % len(ORDERS), "orders ended in success"),
        fig("%d" % viol, "", "rule-check violations"),
        '<div class="bf"><p class="v">%d</p><p class="l">achieved milestones, %d simulated</p></div>' % (t[0], t[1]),
        fig(num(dist), "m", "driven in total"),
    ]
    src = ('<a class="co" href="https://github.com/rdpujari/sushruta/tree/2486c98dc1ba30dedcc3c93242c1d1c911ec44d4/docs/example_reports/gazebo">'
           '<svg class="cog" viewBox="0 0 28 22" aria-hidden="true"><use href="#g-co"/></svg><span>gazebo/, the five public reports</span></a>')
    return '\n<div class="bigfigs">' + "".join(parts) + '</div>\n' + src + '\n'


def pick(r):
    return "%s s, %s m" % (num(r["duration_s"]), num(r["distance_m"]))


@gen("GZ", "explorer-picker")
def _(c):
    rows = []
    for i, o in enumerate(ORDERS):
        r = c.gz[o]
        rows.append('<div class="opt"><input type="radio" name="order" id="o-%s" value="%s"%s><label for="o-%s"><span class="oname">%s</span><span class="odesc">%s</span><span class="ometa"><span class="mono">%s</span> %s</span></label></div>' % (
            o, o, " checked" if o == "HEART_ATTACK" else "", o, TITLE[o], OBJECTIVE[o], o, pick(r)))
    return "\n" + "\n".join(rows) + "\n"


def kind_counts_text(r):
    mc = r["milestone_counts"]
    bits = ["%d %s" % (mc[k], k) for k in ["achieved", "simulated", "failed"]]
    if mc["skipped"]:
        bits.append("%d skipped" % mc["skipped"])
    return ", ".join(bits)


@gen("GZ", "explorer-verdicts")
def _(c):
    out = []
    for o in ORDERS:
        r = c.gz[o]
        res = "success" if r["success"] else "not successful"
        out.append(
            '<section class="verdict" data-order="%s" aria-labelledby="v-%s">\n'
            '<h3 id="v-%s">Referee verdict for %s</h3>\n'
            '<dl><div><dt>Result</dt><dd>%s</dd></div><div><dt>Duration</dt><dd>%s s</dd></div>'
            '<div><dt>Distance driven</dt><dd>%s m</dd></div><div><dt>Rule-check violations</dt><dd>%d</dd></div>'
            '<div><dt>Milestones</dt><dd>%s</dd></div></dl>\n'
            '<p class="small">Self-assessment by the project&#8217;s automated referee. Not an official score.</p>\n'
            '<p class="small">Source: %s</p>\n</section>' % (
                o, o, o, o, res, num(r["duration_s"]), num(r["distance_m"]), len(r["rule_violations"]),
                kind_counts_text(r), link("gazebo", o, "gazebo/%s.md, public report" % o)))
    return "\n" + "\n".join(out) + "\n"


@gen("GZ", "explorer-tables")
def _(c):
    out = []
    for o in ORDERS:
        r = c.gz[o]
        rows = []
        for mid, m in r["milestones"].items():
            rows.append('<tr data-t="%s"><td data-l="Status">%s%s</td><th scope="row" data-l="Id"><span class="mono">%s</span></th><td data-l="Time" class="n">%s s</td><td data-l="Capability">%s</td><td data-l="Note">%s</td></tr>' % (
                num(m["t"]), glyph(m["status"]), m["status"], escape(mid), num(m["t"]), escape(m["cap"]), escape(m["note"])))
        out.append('<table class="mtab" data-order="%s">\n<caption>%s milestones, in the order of the public report. %s</caption>\n'
                   '<thead><tr><th scope="col">Status</th><th scope="col">Id</th><th scope="col">Time</th><th scope="col">Capability</th><th scope="col">Note</th></tr></thead>\n<tbody>\n%s\n</tbody>\n</table>' % (
                       o, o, link("gazebo", o, "gazebo/%s.md" % o), "\n".join(rows)))
    return "\n" + "\n".join(out) + "\n"


def total_row(rep):
    t = [sum(rep[o]["milestone_counts"][k] for o in ORDERS) for k in KINDS]
    return t


@gen("GZ", "totals-line")
def _(c):
    t = total_row(c.gz)
    v = sum(len(c.gz[o]["rule_violations"]) for o in ORDERS)
    return "Over the five orders in Gazebo: %d achieved, %d simulated, %d failed, %d skipped, %d rule-check violations." % (t[0], t[1], t[2], t[3], v)


@gen("BOTH", "same-counts")
def _(c):
    same = all(c.gz[o]["milestone_counts"] == c.ideal[o]["milestone_counts"] for o in ORDERS)
    worst = max(abs(Decimal(str(c.gz[o]["duration_s"])) - Decimal(str(c.ideal[o]["duration_s"]))) / Decimal(str(c.ideal[o]["duration_s"])) for o in ORDERS) * 100
    pct = int(math.ceil(worst))
    a = "Both backends give the same counts for every order." if same else "The two backends differ in some counts. See the tables."
    return "%s Gazebo times are within %d %% of the ideal times." % (a, pct)


@gen("GZ", "results-chart")
def _(c):
    rows = []
    for o in ORDERS:
        r = c.gz[o]
        mc = r["milestone_counts"]
        # the row of squares is hidden as a whole (aria-hidden on .units), so each square needs no attribute of its own
        sq = "".join(glyph(k).replace(' aria-hidden="true"', '') for k in KINDS for _ in range(mc[k]))
        # a row is the mission's summary: its name and order id, one square per milestone, the counts, its time and distance
        rows.append('<div class="crow"><p class="cname"><span class="ctitle">%s</span><a class="src" href="%s">%s</a></p><span class="units" aria-hidden="true">%s</span><p class="ctext">%s<span class="cmeta">%s</span></p></div>' % (
            escape(TITLE[o]), REPORTS % ("gazebo", o), o, sq, kind_counts_text(r), pick(r)))
    return "\n" + "\n".join(rows) + "\n"


def results_table(rep, backend):
    rows = []
    for o in ORDERS:
        r = rep[o]
        mc = r["milestone_counts"]
        rows.append('<tr><th scope="row"><a class="src" href="%s">%s</a></th><td data-l="Result">%s</td><td data-l="Time" class="n">%s s</td><td data-l="Distance" class="n">%s m</td><td data-l="Violations" class="n">%d</td>'
                    '<td data-l="Achieved" class="n">%d</td><td data-l="Simulated" class="n">%d</td><td data-l="Failed" class="n">%d</td><td data-l="Skipped" class="n">%d</td></tr>' % (
                        REPORTS % (backend, o), o, "success" if r["success"] else "not successful", num(r["duration_s"]), num(r["distance_m"]),
                        len(r["rule_violations"]), mc["achieved"], mc["simulated"], mc["failed"], mc["skipped"]))
    t = total_row(rep)
    dur = sum(Decimal(str(rep[o]["duration_s"])) for o in ORDERS)
    dist = sum(Decimal(str(rep[o]["distance_m"])) for o in ORDERS)
    viol = sum(len(rep[o]["rule_violations"]) for o in ORDERS)
    foot = ('<tr><th scope="row">Total</th><td data-l="Result">%d of 5 success</td><td data-l="Time" class="n">%s s</td><td data-l="Distance" class="n">%s m</td><td data-l="Violations" class="n">%d</td>'
            '<td data-l="Achieved" class="n">%d</td><td data-l="Simulated" class="n">%d</td><td data-l="Failed" class="n">%d</td><td data-l="Skipped" class="n">%d</td></tr>') % (
        sum(1 for o in ORDERS if rep[o]["success"]), "%.1f" % dur, "%.1f" % dist, viol, t[0], t[1], t[2], t[3])
    head = ('<thead><tr><th scope="col">Order</th><th scope="col">Result</th><th scope="col" class="n">Time</th><th scope="col" class="n">Distance</th><th scope="col" class="n">Violations</th>'
            '<th scope="col" class="n">%s Achieved</th><th scope="col" class="n">%s Simulated</th><th scope="col" class="n">%s Failed</th><th scope="col" class="n">%s Skipped</th></tr></thead>') % (
        glyph("achieved"), glyph("simulated"), glyph("failed"), glyph("skipped"))
    return '\n<table class="res">\n<caption class="sr">%s backend, one row per order, with totals</caption>\n%s\n<tbody>\n%s\n</tbody>\n<tfoot>\n%s\n</tfoot>\n</table>\n' % (
        backend.capitalize(), head, "\n".join(rows), foot)


@gen("GZ", "results-table")
def _(c):
    return results_table(c.gz, "gazebo")


@gen("IDEAL", "results-table")
def _(c):
    return results_table(c.ideal, "ideal")


def coverage(rep):
    a = re.search(r"coverage ([\d.]+) %", rep["CLEAN_OR"]["milestones"]["T3.CLN.treat"]["note"]).group(1)
    b = re.search(r"coverage ([\d.]+) %", rep["HEART_ATTACK"]["milestones"]["F.ORP.treat"]["note"]).group(1)
    return a, b


@gen("GZ", "coverage")
def _(c):
    a, b = coverage(c.gz)
    return "%s %%" % a if a == b else "%s to %s %%" % (min(a, b), max(a, b))


@gen("IDEAL", "coverage")
def _(c):
    a, b = coverage(c.ideal)
    return "%s %%" % a if a == b else "%s to %s %%" % (min(a, b), max(a, b))


@gen("BOTH", "reentries")
def _(c):
    vals = set()
    for rep in (c.gz, c.ideal):
        for o, k in (("CLEAN_OR", "T3.CLN.treat"), ("HEART_ATTACK", "F.ORP.treat")):
            vals.add(re.search(r"re-entries (\d+)", rep[o]["milestones"][k]["note"]).group(1))
    return "Re-entries into cleaned floor: %s in both backends." % vals.pop() if len(vals) == 1 else "Re-entries differ. See the reports."


@gen("GZ", "coverage-src")
def _(c):
    return "Source: %s, %s" % (link("gazebo", "CLEAN_OR", "gazebo/CLEAN_OR.md, T3.CLN.treat"), link("gazebo", "HEART_ATTACK", "gazebo/HEART_ATTACK.md, F.ORP.treat"))


def rng(rep, key):
    vals = [Decimal(str(v)) for o in ORDERS for v in rep[o][key]]
    return "%.1f to %.1f Hz" % (min(vals), max(vals))


for _s in ("GZ", "IDEAL"):
    G[(_s, "pose-rate")] = (lambda s: lambda c: rng(c.rep(s), "pose_rate_hz"))(_s)
    G[(_s, "intent-rate")] = (lambda s: lambda c: rng(c.rep(s), "intent_rate_hz"))(_s)


@gen("GZ", "rate-src")
def _(c):
    return 'Source: <a class="src" href="%s">gazebo/ reports, header line "Pose rate"</a>' % (REPORT_DIR % "gazebo")


@gen("GZ", "fix-heart")
def _(c):
    assert c.gz["HEART_ATTACK"]["success"]
    return ('\n<tr><th scope="row" data-l="Problem">HEART_ATTACK stopped at table wipe position 2</th><td data-l="Cause">A 1 cm gap sat between the motion deadband (0.06 m) and the strict arrival tolerance (0.05 m).</td>'
            '<td data-l="Fix">Deadband 0.04 m.</td><td data-l="Evidence" class="ev">%s</td></tr>\n        ') % link("gazebo", "HEART_ATTACK", "Referee report, 8 Dec: HEART_ATTACK passes in Gazebo")


@gen("GZ", "ask-simulated")
def _(c):
    return "%d" % total_row(c.gz)[1]


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    ctx = Ctx(load(sys.argv[1]), load(sys.argv[2]))
    path = os.path.join(ROOT, "index.html")
    with open(path, "rb") as f:
        html = f.read().decode("utf-8")
    pat = re.compile(r"<!-- (GZ|IDEAL|BOTH):BEGIN ([\w-]+) -->(.*?)<!-- \1:END \2 -->", re.S)
    seen = set()

    def sub(m):
        key = (m.group(1), m.group(2))
        if key not in G:
            sys.exit("no generator for %s:%s" % key)
        seen.add(key)
        return "<!-- %s:BEGIN %s -->%s<!-- %s:END %s -->" % (key[0], key[1], G[key](ctx), key[0], key[1])
    new = pat.sub(sub, html)
    unused = set(G) - seen
    if unused:
        print("generators without a marker:", sorted(unused))
    if new != html:
        with open(path, "wb") as f:
            f.write(new.encode("utf-8"))
        print("index.html updated")
    else:
        print("index.html unchanged")


if __name__ == "__main__":
    main()
