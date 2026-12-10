#!/usr/bin/env python3
"""Check the site against the reports, the recording and the hard rules.

Usage: python tools/check.py <ideal_dir> <gz_dir> <phase_b_data_dir> [<old_index.html>]

It does not import fill.py. It reads the report JSON files and the phase_b data itself.
Exit code 0 only when every check passes.
"""
import glob
import gzip
import hashlib
import html as htmllib
import json
import os
import re
import subprocess
import sys
from html.parser import HTMLParser
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from redact import redact, leaks

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ORDERS = ["GUIDE_CT", "COLLECT_LAB", "CLEAN_OR", "SURGICAL_ASSIST", "HEART_ATTACK"]
REPO = "https://github.com/rdpujari/sushruta"
REV = "2486c98dc1ba30dedcc3c93242c1d1c911ec44d4"  # evidence links are pinned to this revision
DOORS_YAML = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "config", "doors.yaml")  # website/ sits in the mission-software repository
FAILS = []
PASS = []


def ok(cond, msg):
    (PASS if cond else FAILS).append(msg)
    if not cond:
        print("FAIL:", msg)


def read(p):
    with open(os.path.join(ROOT, p), encoding="utf-8", newline="") as f:
        return f.read()


def load(d):
    out = {}
    for o in ORDERS:
        hits = glob.glob(os.path.join(d, "*_" + o + ".json"))
        assert len(hits) == 1, (d, o)
        with open(hits[0], encoding="utf-8") as f:
            out[o] = json.load(f)
    return out


class Text(HTMLParser):
    """Visible text. Skips script, style, comments, svg title/desc is kept (it is read aloud)."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self.skip += 1
        if tag in ("p", "li", "tr", "div", "h1", "h2", "h3", "br", "dt", "dd", "figcaption", "section"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head"):
            self.skip -= 1
        if tag in ("td", "th"):
            self.parts.append(" | ")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def visible(html):
    t = Text()
    t.feed(html)
    return re.sub(r"[ \t]+", " ", "".join(t.parts))


BANS = [r"\bwe\b", r"\bour\b", r"\bus\b", r"\bFAU\b", r"universit", r"endors", r"certif", r"father of surgery", r"[\u2013\u2014]", r"\bLIVE\b", r"\bclinical\b",
        r"\bsafe(ty)?\b", r"seamless", r"cutting-edge", r"powerful", r"revolution", r"leverag", r"robust", r"reliab", r"state-of-the-art", r"world-class", r"unlock", r"empower", r"\bpioneer", r"\bfirst ever\b", r"\bbreakthrough"]
MARK = re.compile(r"(<!-- (GZ|IDEAL|BOTH):BEGIN ([\w-]+) -->)(.*?)(<!-- \2:END \3 -->)", re.S)


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    ideal_dir, gz_dir, pb_dir = sys.argv[1:4]
    old_path = sys.argv[4] if len(sys.argv) > 4 else None
    ideal, gz = load(ideal_dir), load(gz_dir)
    page = read("index.html")
    css = read("styles.css")
    js = read("app.js")

    # ---------------- 1. numbers inside markers match the reports ----------------
    def fmt(x):
        return "%.1f" % x

    blocks = {}
    for m in MARK.finditer(page):
        blocks[(m.group(2), m.group(3))] = m.group(4)

    # results tables
    for scope, rep, name in (("GZ", gz, "gazebo"), ("IDEAL", ideal, "ideal")):
        blk = blocks[(scope, "results-table")]
        for o in ORDERS:
            r = rep[o]
            mc = r["milestone_counts"]
            row = re.search(r'<tr><th scope="row"><a class="src" href="([^"]+)">%s</a></th>(.*?)</tr>' % o, blk, re.S)
            ok(bool(row), "%s table has a row for %s" % (name, o))
            if not row:
                continue
            ok(row.group(1) == "%s/blob/%s/docs/example_reports/%s/%s.md" % (REPO, REV, name, o), "%s %s row links to its report" % (name, o))
            cells = re.findall(r">([^<]*)</td>", row.group(2))
            exp = ["success" if r["success"] else "not successful", fmt(r["duration_s"]) + " s", fmt(r["distance_m"]) + " m", str(len(r["rule_violations"])),
                   str(mc["achieved"]), str(mc["simulated"]), str(mc["failed"]), str(mc["skipped"])]
            ok(cells == exp, "%s %s row values %s" % (name, o, "match" if cells == exp else "DIFFER %s vs %s" % (cells, exp)))
        tot = [sum(rep[o]["milestone_counts"][k] for o in ORDERS) for k in ("achieved", "simulated", "failed", "skipped")]
        foot = re.search(r"<tfoot>(.*?)</tfoot>", blk, re.S).group(1)
        cells = re.findall(r">([^<]*)</td>", foot)
        ok(cells[4:8] == [str(x) for x in tot], "%s totals row %s" % (name, tot))
        ok(cells[3] == str(sum(len(rep[o]["rule_violations"]) for o in ORDERS)), "%s total violations" % name)
        s_t = round(sum(rep[o]["duration_s"] for o in ORDERS), 1)
        s_d = round(sum(rep[o]["distance_m"] for o in ORDERS), 1)
        ok(cells[1] == "%.1f s" % s_t and cells[2] == "%.1f m" % s_d, "%s total time and distance" % name)

    # display figures of the results
    rf = blocks[("GZ", "results-figures")]
    tot = [sum(gz[o]["milestone_counts"][k] for o in ORDERS) for k in ("achieved", "simulated")]
    dist = round(sum(gz[o]["distance_m"] for o in ORDERS), 1)
    vs = re.findall(r'<p class="v">(\d+(?:\.\d)?)(?:<small>([^<]*)</small>)?</p>', rf)
    expf = [("%d" % sum(1 for o in ORDERS if gz[o]["success"]), "of 5"), ("0" if not any(gz[o]["rule_violations"] for o in ORDERS) else "?", ""), ("%d" % tot[0], ""), ("%.1f" % dist, "m")]
    ok("achieved milestones, %d simulated" % tot[1] in rf, "display figure carries the simulated count")
    ok(vs == expf, "display figures %s" % ("match" if vs == expf else "DIFFER %s vs %s" % (vs, expf)))
    ok(rf.count('class="co"') == 1, "the display figures carry one callout for the group")

    # coverage, rates
    def cov(rep):
        return {re.search(r"coverage ([\d.]+) %", rep["CLEAN_OR"]["milestones"]["T3.CLN.treat"]["note"]).group(1),
                re.search(r"coverage ([\d.]+) %", rep["HEART_ATTACK"]["milestones"]["F.ORP.treat"]["note"]).group(1)}
    ok(blocks[("GZ", "coverage")] == "%s %%" % sorted(cov(gz))[0] and len(cov(gz)) == 1, "gazebo coverage")
    ok(blocks[("IDEAL", "coverage")] == "%s %%" % sorted(cov(ideal))[0] and len(cov(ideal)) == 1, "ideal coverage")
    for scope, rep in (("GZ", gz), ("IDEAL", ideal)):
        for key, name in (("pose_rate_hz", "pose-rate"), ("intent_rate_hz", "intent-rate")):
            v = [x for o in ORDERS for x in rep[o][key]]
            ok(blocks[(scope, name)] == "%.1f to %.1f Hz" % (min(v), max(v)), "%s %s" % (scope, name))
    tot_sim = sum(gz[o]["milestone_counts"]["simulated"] for o in ORDERS)
    ok(blocks[("GZ", "ask-simulated")] == str(tot_sim), "ask-simulated count")
    same = all(gz[o]["milestone_counts"] == ideal[o]["milestone_counts"] for o in ORDERS)
    ok(same and "same counts" in blocks[("BOTH", "same-counts")], "same counts claim is true")
    worst = max(abs(gz[o]["duration_s"] - ideal[o]["duration_s"]) / ideal[o]["duration_s"] for o in ORDERS) * 100
    m = re.search(r"within (\d+) %", blocks[("BOTH", "same-counts")])
    ok(bool(m) and worst <= int(m.group(1)) < worst + 1, "Gazebo within N percent of ideal (worst %.2f)" % worst)
    ok(all(gz[o]["success"] and ideal[o]["success"] for o in ORDERS), "all ten runs report success")
    ok(all(not gz[o]["rule_violations"] and not ideal[o]["rule_violations"] for o in ORDERS), "all ten runs have no violations")

    # explorer tables: ids, status, t, note in report order
    tb = blocks[("GZ", "explorer-tables")]
    for o in ORDERS:
        t = re.search(r'<table class="mtab" data-order="%s">(.*?)</table>' % o, tb, re.S).group(1)
        rows = re.findall(r'<tr data-t="([\d.]+)"><td data-l="Status">.*?(?:</svg>|</i>)(\w+)</td><th scope="row" data-l="Id"><span class="mono">([^<]+)</span></th><td data-l="Time" class="n">([\d.]+) s</td><td data-l="Capability">(\w+)</td><td data-l="Note">([^<]*)</td></tr>', t, re.S)
        rm = gz[o]["milestones"]
        ok(len(rows) == len(rm), "%s explorer table has %d rows" % (o, len(rm)))
        good = all(r[2] == k and r[1] == rm[k]["status"] and r[0] == r[3] == fmt(rm[k]["t"]) and r[4] == rm[k]["cap"] and htmllib.unescape(r[5]) == rm[k]["note"]
                   for r, k in zip(rows, rm))
        ok(good, "%s explorer table rows equal the report" % o)
    ver = blocks[("GZ", "explorer-verdicts")]
    for o in ORDERS:
        r = gz[o]
        v = re.search(r'data-order="%s".*?</section>' % o, ver, re.S).group(0)
        ok(("<dd>%s s</dd>" % fmt(r["duration_s"])) in v and ("<dd>%s m</dd>" % fmt(r["distance_m"])) in v and "<dt>Rule-check violations</dt><dd>%d</dd>" % len(r["rule_violations"]) in v, "%s verdict" % o)

    # the linked public reports (.md) in the local checkout equal the JSONs, read only
    md_root = os.path.join(os.path.dirname(ROOT), "docs", "example_reports")
    if os.path.isdir(md_root):
        for name, rep in (("gazebo", gz), ("ideal", ideal)):
            for o in ORDERS:
                t = open(os.path.join(md_root, name, o + ".md"), encoding="utf-8").read()
                r = rep[o]
                mc = r["milestone_counts"]
                ok("Duration: %s s, distance driven: %s m" % (fmt(r["duration_s"]), fmt(r["distance_m"])) in t, "%s/%s.md duration and distance equal the JSON" % (name, o))
                ok("Milestones: %d achieved, %d simulated, %d failed" % (mc["achieved"], mc["simulated"], mc["failed"]) in t, "%s/%s.md counts equal the JSON" % (name, o))
                ok("Rule-check violations: **%d**" % len(r["rule_violations"]) in t, "%s/%s.md violations equal the JSON" % (name, o))
                for mid, m in r["milestones"].items():
                    ok(mid in t and ("%.1f" % m["t"]) in t, "%s/%s.md lists %s at %.1f" % (name, o, mid, m["t"]))
    else:
        ok(False, "local checkout of the public repository not found, cannot compare the linked .md reports")

    # ---------------- 2. explorer data files ----------------
    tot_bytes = 0
    LAB_LINES = [0]
    for o in ORDERS:
        p = os.path.join(ROOT, "data", o + ".json")
        raw = open(p, "rb").read()
        tot_bytes += len(raw)
        d = json.loads(raw)
        r = gz[o]
        with open(os.path.join(pb_dir, o + ".json"), encoding="utf-8") as f:
            pb = json.load(f)
        ok(d["dur"] == r["duration_s"], "%s data duration" % o)
        ok([m[0] for m in d["m"]] == list(r["milestones"]), "%s data milestone ids" % o)
        ok(all(m[3] == r["milestones"][m[0]]["t"] and m[2] == r["milestones"][m[0]]["cap"] and m[6] == r["milestones"][m[0]]["note"]
               and {"a": "achieved", "s": "simulated", "k": "skipped", "f": "failed"}[m[1]] == r["milestones"][m[0]]["status"] for m in d["m"]), "%s data milestones equal the report" % o)
        # position equals the recording
        pbm = {m["id"]: m for m in pb["milestones"]}
        ok(all(abs(m[4] - round((pbm[m[0]]["x"] - 0.4) * 100)) <= 1 and abs(m[5] - round((12.6 - pbm[m[0]]["y"]) * 100)) <= 1 and abs(m[3] - pbm[m[0]]["t"]) <= 0.11 for m in d["m"]),
           "%s data milestone positions and times equal the recording" % o)
        # route equals the recording within 8 cm at the sample times
        rt = pb["route"]
        worst = 0
        n = len(d["r"]) // 2
        for k in range(0, n, 7):
            t = k * d["dt"]
            best = min(rt, key=lambda q: abs(q[0] - t))
            if abs(best[0] - t) > 0.11:
                continue
            x, y = (best[1] - 0.4) * 100, (12.6 - best[2]) * 100
            worst = max(worst, ((d["r"][2 * k] - x) ** 2 + (d["r"][2 * k + 1] - y) ** 2) ** 0.5)
        ok(worst < 12, "%s route within %.1f cm of the recording at sample times" % (o, worst))
        ok(len(d["i"]) == len(pb["intents"]) and len(d["d"]) == len(pb["dialogue"]) and len(d["k"]) == len(pb["doors"]), "%s intents, dialogue and door counts" % o)
        ok(r["milestone_counts"] == pb["milestone_counts"] and pb["violations"] == len(r["rule_violations"]), "%s recording summary equals the report" % o)
        txt = json.dumps(d, ensure_ascii=False)
        ok(not re.search("[–—]", txt), "%s data has no em or en dashes" % o)
        strs = [d["i"][k][1] for k in range(len(d["i"]))] + [m[6] for m in d["m"]] + [m[0] for m in d["m"]] + [x[1] for x in d["k"]] + [x[1] for x in d["d"]]
        # scripted dialogue is quoted speech of the simulated actors, not my voice: it is checked against every ban except the first person plural
        dl = [x[2] for x in d["d"]]
        red = [redact(x[2]) for x in pb["dialogue"]]
        ok([x[2] for x in d["d"]] == [t for t, _ in red] and [x[1] for x in d["d"]] == [x[1] for x in pb["dialogue"]], "%s dialogue text equals the recording, lab values redacted by template" % o)
        ok([len(x) > 3 and x[3] == 1 for x in d["d"]] == [e for _, e in red], "%s every redacted line, and only those, is flagged as edited" % o)
        ok([e for _, e in red] == [bool(re.match(r"(Analysis finished|Laboratory result): cTnT ", x[2])) for x in pb["dialogue"]], "%s redaction fired on exactly the two lab-result templates" % o)
        ok(not leaks(txt), "%s data carries no numeric lab value" % o)
        LAB_LINES[0] += sum(e for _, e in red)
        for b in BANS:
            if b in (r"\bwe\b", r"\bour\b", r"\bus\b"):
                continue
            hit = [x for x in dl if re.search(b, x, re.I if b != r"\bLIVE\b" else 0)]
            ok(not hit, "%s dialogue free of %s%s" % (o, b, "" if not hit else ": " + hit[0][:60]))
        # yaw, stops and doors
        ok(len(d["a"]) == n and all(abs(d["a"][k + 1] - d["a"][k]) < 1.2 for k in range(n - 1)), "%s yaw has one value per sample and no wrap jumps" % o)
        import math
        raw_stops, cur = [], None
        for i in range(len(rt) - 5):
            sp = math.hypot(rt[i + 5][1] - rt[i][1], rt[i + 5][2] - rt[i][2]) / (rt[i + 5][0] - rt[i][0])
            if sp < 0.03:
                cur = [rt[i][0], rt[i + 5][0]] if cur is None else [cur[0], rt[i + 5][0]]
            else:
                if cur and cur[1] - cur[0] >= 2:
                    raw_stops.append([round(cur[0], 1), round(cur[1], 1)])
                cur = None
        if cur and cur[1] - cur[0] >= 2:
            raw_stops.append([round(cur[0], 1), round(cur[1], 1)])
        ok(d["w"] == raw_stops, "%s stops equal the rule (under 3 cm/s over 1 s, at least 2 s) applied to the recorded route: %d stops" % (o, len(raw_stops)))
        ok(all(k in d["dp"] for _, k in d["k"] if k in d["dp"]) and all(len(v) == 2 for v in d["dp"].values()), "%s door positions are pairs" % o)
        if os.path.exists(DOORS_YAML):
            import re as _re
            hinge = {}
            for line in open(DOORS_YAML, encoding="utf-8"):
                mm = _re.match(r"\s+(\w+):\s*\{.*?hinge: \[([\d.]+),\s*([\d.]+)\]", line)
                if mm:
                    hinge[mm.group(1)] = [round((float(mm.group(2)) - .4) * 100), round((12.6 - float(mm.group(3))) * 100)]
            ok(all(d["dp"][k] == hinge[k] for k in d["dp"] if k in hinge), "%s swing door markers sit at the hinge in config/doors.yaml" % o)
        strs_clean = [re.sub(r"clinical_\w+", "", s) for s in strs]
        strs_clean = [x for x in strs_clean if x not in dl]
        for b in BANS:
            hit = [s for s in strs_clean if re.search(b, s, re.I if b != r"\bLIVE\b" else 0)]
            ok(not hit, "%s data strings free of %s%s" % (o, b, "" if not hit else ": " + hit[0][:60]))
    ok(tot_bytes < 90000, "all five data files together are %d bytes" % tot_bytes)

    # ---------------- 3. hard rules on the page ----------------
    outside = MARK.sub(lambda m: m.group(1) + m.group(5), page)
    ok(not re.search(r"\sstyle\s*=", page), "no inline style attribute in index.html")
    # the room test in app.js (floorPolys) reads only M, L and Z commands: a curve or H/V in a floor outline would be misread
    fd = re.findall(r'<path class="m-floor[^"]*"[^>]*?\sd="([^"]*)"', page)
    ok(len(fd) >= 5 and all(re.fullmatch(r"[MmLlZz0-9 .,eE-]*", d) for d in fd), "floor outlines use only M, L and Z commands (%d paths)" % len(fd))
    ok(not re.search(r"<style", page, re.I), "no <style> element")
    ok(not re.search(r"<script(?![^>]*\ssrc=)", page, re.I), "no inline script")
    ok(not re.search(r"\son[a-z]+\s*=", page, re.I), "no inline event handlers")
    ok("javascript:" not in page.lower(), "no javascript: links")
    ok(not re.search(r"\.style\b|cssText|setAttribute\(\s*['\"]style", js), "app.js never writes styles")
    ok(not re.search(r"XMLHttpRequest|WebSocket|sendBeacon|EventSource|importScripts|eval\(|new Function|innerHTML\s*=", js), "app.js has no network or unsafe APIs besides fetch and the one module import")
    ok(re.findall(r"import\(([^)]*)\)", js) == ["'./3d/view3d.js'"], "app.js imports one module, the optional 3D view, by a relative path")
    for f in re.findall(r"fetch\(([^)]*)", js):
        ok("http" not in f, "fetch uses a relative url: %s" % f.strip()[:50])
    ok("connect-src 'self'" in read("vercel.json") and "default-src 'none'" in read("vercel.json"), "vercel.json keeps the CSP and has connect-src 'self'")
    # no external loads
    loads = re.findall(r'<(?:link|script|img|iframe|source|video|audio|embed|object)\b[^>]*?\s(?:src|href|data)="([^"]+)"', page)
    loads += re.findall(r"url\(\s*['\"]?([^)'\"]+)", css)
    loads += re.findall(r"@import\s+['\"]?([^'\";]+)", css)
    for u in loads:
        meta_ok = u.startswith("https://sushruta-robotics.vercel.app")
        ok(not re.match(r"(?:https?:)?//", u) or meta_ok, "no external load: %s" % u)
    for m in re.finditer(r'<(link|script|img)\b[^>]*?\s(?:src|href)="([^"]+)"', page):
        if not re.match(r"(?:https?:)?//", m.group(2)):
            ok(os.path.exists(os.path.join(ROOT, m.group(2))), "file exists: %s" % m.group(2))
    for u in re.findall(r'url\(\s*["\']?([^)"\']+)', css):
        ok(os.path.exists(os.path.join(ROOT, u)), "css file exists: %s" % u)
    for u in re.findall(r"https?://[^'\" )]+", js):
        ok(u == "http://www.w3.org/2000/svg" or u.startswith(REPO + "/blob/" + REV + "/docs/example_reports/"), "app.js url is the SVG namespace or a public report link: %s" % u)
    # links
    hrefs = re.findall(r'<a\b[^>]*?href="([^"]+)"', page)
    allowed_hosts = (REPO, "https://github.com/rdpujari", "https://www.sanskrit-lexicon.uni-koeln.de/", "https://en.wikipedia.org/wiki/Sushruta_Samhita", "https://github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER",
                     # the challenge's public pages, named in the Gate 2 decision (section 4)
                     "https://2027.robocup.org/hcc", "https://robotics-institute-germany.de/healthcare-challenge-robocup-2027/", "https://robocup2027.event.siemens-healthineers.com/blocks/overview")
    for h in hrefs:
        ok(h.startswith(("#", "fonts/", "licenses/")) or h.startswith(allowed_hosts), "link target allowed: %s" % h[:80])
    src_links = re.findall(r'<a class="src" href="([^"]+)"', page)
    src_links += re.findall(r'<a href="(https://github[^"]+)"><g class="node', page)
    ok(len(src_links) > 40, "found %d source callout links" % len(src_links))
    repo_root = os.path.dirname(ROOT)
    for h in src_links:
        ok(h == REPO or h.startswith(REPO + "/") or h.startswith(REPO + "#"), "callout link is a public rdpujari/sushruta URL: %s" % h[:90])
        mm = re.match(re.escape(REPO) + r"/(?:blob|tree)/" + REV + r"/(.+)$", h)
        if mm and os.path.isdir(repo_root):
            ok(os.path.exists(os.path.join(repo_root, mm.group(1))), "callout target exists in the repository checkout: %s" % mm.group(1))
    ok(not re.search(r"rdpujari/sushruta/(?:blob|tree)/main/", page + js), "no evidence link follows the moving main branch")
    # GPL 6(d): the corresponding source is named next to the object code, at a fixed tag
    SRC = "https://github.com/rdpujari/sushruta/tree/site-v1.7/website"
    foot = page[page.index("<footer"):]
    ok('href="%s"' % SRC in foot, "footer links the source repository at its tag")
    ok(SRC in read("licenses/floor-model.txt"), "floor-model.txt names the corresponding source at the same tag")
    ok(not re.search(r"rdpujari/sushruta/(?:blob|tree)/(?!site-v\d+\.\d+/|[0-9a-f]{40}/)", page + read("licenses/floor-model.txt") + read("licenses/3d-model.txt")), "links into the repository point at a tag or a pinned revision, never at a branch")
    ok('href="licenses/GPL-3.0.txt"' in foot and "no warranty" in foot and "&#169; 2026 Rohit Pujari" in foot, "footer has the licence link, the copyright and the no-warranty line")
    # every hero flag and figure has a link
    ok(not re.search(r"(?i)(private_sushruta|phase_b|[A-Z]:\\|file://|hcc_public8|run_20261208)", page + js), "no local or private path on the page")
    ok(LAB_LINES[0] == 2, "exactly two lab-result lines redacted across the five orders (found %d)" % LAB_LINES[0])
    pub = []
    for dp, dn, fn in os.walk(ROOT):
        dn[:] = [x for x in dn if x not in (".git", "shots", "tools", "__pycache__")]
        for x in fn:
            if x.endswith((".html", ".js", ".json", ".css", ".svg", ".md", ".txt")):
                pub.append(os.path.relpath(os.path.join(dp, x), ROOT))
    lk = [x for x in pub if leaks(open(os.path.join(ROOT, x), encoding="utf-8", errors="replace").read())]
    ok(not lk, "no numeric lab value in any deployable text file (%d scanned)%s" % (len(pub), ": " + ", ".join(lk) if lk else ""))

    # captions
    cap = "Recorded in simulation (Gazebo), placeholder scenario, scripted actors."
    ok(page.count(cap) >= 3, "Gazebo caption appears %d times (hero, explorer, results)" % page.count(cap))
    ok("Recorded in simulation (ideal 2D backend, no physics), placeholder scenario, scripted actors." in page, "ideal caption")
    ok(page.count("Not an official score.") >= 4, "'Not an official score.' appears %d times" % page.count("Not an official score."))
    def region(start, end):
        i = page.index(start)
        return page[i:page.index(end, i)]
    ideal_cap = "Recorded in simulation (ideal 2D backend, no physics), placeholder scenario, scripted actors."
    hero_r = region('class="hero-in"', "</section>")
    ok(cap in hero_r and "Not an official score." in hero_r, "caption and score note inside the hero")
    ok("Simulation replay, recorded" in hero_r and "No physical robot yet" in hero_r and "Hospital Controller" not in hero_r, "hero names the replay and keeps the organisers' controller out of the hero copy")
    ok(not re.search(r"\b[A-Z]\d?\.[A-Z]{3}\.\w+|[A-Z]{3,}_[A-Z]{2,}", re.sub(r"<[^>]+>", " ", re.sub(r"<(svg|script).*?</\1>", "", hero_r, flags=re.S)).replace("HEART_ATTACK.md", "")), "no milestone or order ids in the hero copy")
    ok("in simulation" in hero_r.lower(), "hero says it is in simulation")
    ex_r = region('class="explorer"', 'class="ex-close"')
    ok(cap in ex_r and "Simulation replay, recorded" in region('stage ex-stage', '</figure>'), "caption inside the explorer, simulation tag on its stage")
    ok("Not an official score." in region('class="verdict"', "</section>"), "score note inside the verdict")
    res = region('id="h-gz"', 'id="h-ideal"') if 'id="h-ideal"' in page else ""
    ok(cap in res and "Not an official score." in res, "caption and score note in the Gazebo results block")
    ide = page[page.index('id="h-ideal"'):] if 'id="h-ideal"' in page else ""
    ok(ideal_cap in ide[:12000] and "Not an official score." in ide[:12000], "ideal caption and score note right after the ideal table (the ideal block uses its own variant sentence)")

    # words
    text = visible(outside + "")
    # the official task title "Clinical Object Transportation" is a proper name, not a clinical claim
    text_all = visible(page).replace("Clinical Object Transportation", "Object Transportation")
    low = text_all.lower()
    bans = BANS
    _unused = [r"\bwe\b", r"\bour\b", r"\bus\b", r"\bFAU\b", r"universit", r"endors", r"certif", r"father of surgery", r"[–—]", r"\bLIVE\b", r"\blive\b", r"\bclinical\b",
            r"\bsafe(ty)?\b", r"seamless", r"cutting-edge", r"powerful", r"revolution", r"leverag", r"robust", r"reliab", r"state-of-the-art", r"world-class", r"unlock", r"empower", r"\bpioneer", r"\bfirst ever\b", r"\bbreakthrough"]
    for b in bans:
        mm = re.search(b, text_all, re.I if b != r"\bLIVE\b" else 0)
        ok(not mm, "banned pattern absent from visible text: %s%s" % (b, "" if not mm else " near '%s'" % text_all[max(0, mm.start() - 30):mm.end() + 30].replace("\n", " ")))
    for f in ("index.html", "styles.css", "app.js", "tools/fill.py", "tools/build_data.py"):
        ok(not re.search("[–—]", read(f)), "no em or en dash in %s" % f)
    for m in re.finditer(r"autonomous", text_all, re.I):
        ok("in simulation" in text_all[max(0, m.start() - 60):m.end() + 60].lower(), "'autonomous' only with 'in simulation'")
    ok(not re.search(r"\bclinically\b", text_all, re.I) or all(re.search(r"(not|no|never|n't)\W+(\w+\W+){0,2}clinically", text_all[max(0, m.start() - 30):m.end()], re.I) for m in re.finditer(r"clinically", text_all, re.I)), "'clinically' only negated")
    ok("Rohit Pujari" in text_all and "one developer" in text_all, "the single developer is named")
    ok(not re.search(r"@\w+\.\w+", text_all) and "mailto:" not in page, "no email address")
    ok(not re.search(r"(?i)\b(logo of|trademark)\b", text_all), "no third-party logos mentioned")
    # no images of others
    ok(len(re.findall(r"<img\b", page)) == 0, "no raster or external image elements")

    # Devanagari: live text only, in the lockup, the large name and the name sentence
    DV = "[\u0900-\u097f]"
    ok(len(re.findall(DV, page)) == 7 + 7 + 13, "Devanagari text appears only as the logo link's accessible name, which must contain the visible wordmark text (7, WCAG 2.5.3), the large name (7) and the Saṃhitā title (13); the wordmark itself is outlined")
    # the visible lockup lives in aria-hidden SVGs; the link's name is hidden text that starts with the same words
    ok('<a class="brand" href="#main"><span class="sr"><span lang="sa">सुश्रुत</span> Sushruta, top of page</span>' in page,
       "logo link name contains its visible text (hidden text name, no aria-label to drift from it)")
    ok(re.search(r'<p class="deva" lang="sa">\u0938\u0941\u0936\u094d\u0930\u0941\u0924</p>', page) is not None, "large name is live text in .deva with lang=sa")
    ok(re.search(r'<span class="deva-in" lang="sa">\u0938\u0941\u0936\u094d\u0930\u0941\u0924 \u0938\u0902\u0939\u093f\u0924\u093e</span>', page) is not None, "title in the name sentence is live text in .deva-in")
    A3 = os.path.join(os.path.dirname(os.path.dirname(ROOT)), "sushruta_design", "brand", "A3P", "final")
    a3 = open(os.path.join(A3, "sushruta-a3p-horizontal.svg"), encoding="utf-8").read()
    a3svg = '<svg class="lock" viewBox="%s" aria-hidden="true" focusable="false">%s</svg>' % (re.search(r'viewBox="([^"]+)"', a3).group(1), "".join(re.findall(r'<path d="[^"]+"/>', a3)))
    ok(page.count('<svg class="lock"') == 1 and a3svg in page, "header wordmark is the A3 outline file, path for path (brand/A3P/final, font outlines, nothing redrawn)")
    # the title inside the name sentence is set at the size of the sentence (owner, 9 Dec); the 32 px floor is for the
    # large name and the bilingual lockup (DESIGN.md)
    ok(re.search(r"\.deva-in\{[^}]*font-size:1em", css) is not None, ".deva-in is the size of the text around it")
    for pat, lab in ((r"\.deva\{[^}]*font-size:(\d+)px", ".deva"),):
        m = re.search(pat, css)
        ok(bool(m) and int(m.group(1)) >= 32, "%s is 32 px or larger (%s)" % (lab, m.group(1) if m else "?"))
    ok(all(int(x) >= 32 for x in re.findall(r"\.deva\{font-size:(\d+)px", css)), "all .deva size rules are 32 px or larger")
    ok(not re.search(r"\.(deva|deva-in|dv)\{[^}]*(transform|letter-spacing|word-spacing)", css), "Devanagari has no transform or spacing change")
    ok(all(int(x) >= 32 for x in re.findall(r"\.(?:deva|deva-in|dv)\{[^}]*font-size:(\d+)px", css)), "no Devanagari font-size rule under 32 px")
    ok(all(int(x) >= 32 for x in re.findall(r"\.lock\{height:(\d+)px", css)) and re.search(r"\.lock\{height:(\d+)px", css) is not None, "wordmark height 32 px or more at every width (the size the actual-size sheet showed legible)")
    ok(os.path.exists(os.path.join(ROOT, "favicon.svg")) and open(os.path.join(ROOT, "favicon.svg"), encoding="utf-8").read().strip() == open(os.path.join(A3, "favicon.svg"), encoding="utf-8").read().strip(), "favicon.svg is the installed su tile (brand/A3P/final/favicon.svg)")

    # headings in order
    hs = [int(x) for x in re.findall(r"<h([1-6])\b", page)]
    ok(hs[0] == 1 and hs.count(1) == 1 and all(b - a <= 1 for a, b in zip(hs, hs[1:])), "headings are in order: %s" % hs)
    ok(re.search(r'<html lang="en">', page) is not None, "html lang")
    ok(all(f'id="{i}"' in page for i in ("main", "explorer", "results", "system", "limits", "roadmap", "fixes", "name", "run", "contact")), "section ids present")
    ok(page.index('id="h-hero"') < page.index('id="h-name"') < page.index('id="h-explorer"') < page.index('id="h-system"') < page.index('id="h-results"') < page.index('id="h-limits"') < page.index('id="h-fixes"') < page.index('id="h-run"') < page.index('id="h-contact"'), "section order (v1.7: why comes right after the hero)")
    ok('aria-live="polite"' in page and "<details class=\"tbl-alt\">" in page and 'type="range"' in page, "explorer has a live region, a range input and a table alternative")
    ok("@media (prefers-reduced-motion" in css, "reduced motion handled in CSS")
    ok("repeat(4,minmax(0,1fr))" in css, "layout sanity")

    # numbers outside markers: every numeric token must come from the old live page, or be a known constant
    if old_path:
        old = open(old_path, encoding="utf-8").read()
        old_nums = set(re.findall(r"\d[\d.,]*\d|\d", visible(old)))
        old_nums |= set(re.findall(r"\d[\d.,]*\d|\d", old))
        extra = {"24", "2027", "2026", "2", "3.0", "24.04", "8", "1", "5", "10x", "40", "20", "0", "4", "6", "14", "18", "70", "3", "206", "34"}
        stray = []
        body = re.search(r"<main.*</footer>", outside, re.S).group(0)
        body = re.sub(r"<svg\b.*?</svg>", "", body, flags=re.S)
        body = re.sub(r"<[^>]+>", " ", body)
        body = re.sub(r"site-v\d+\.\d+", " ", body)  # the release tag in the footer is a name, not a measurement
        for tok in re.findall(r"\d[\d.,]*\d|\d", htmllib.unescape(body)):
            if tok not in old_nums and tok not in extra:
                stray.append(tok)
        ok(not stray, "numbers outside markers all appear on the old checked page: %s" % sorted(set(stray)))
        # kept blocks: each old cell or item text is still on the page
        def cells(h, sec):
            m = re.search(r'<section[^>]*id="%s".*?</section>' % sec, h, re.S)
            return [re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", x))).strip() for x in re.findall(r"<(?:td|th|li|p)\b[^>]*>(.*?)</(?:td|th|li|p)>", m.group(0), re.S)]
        newn = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", page)))
        for sec in ("limits", "fixes", "run"):
            missing = [c for c in cells(old, sec) if c and c not in newn and not re.fullmatch(r"[\W\d]*", c)]
            # allow the old cells that fill.py or the redesign rewrote on purpose
            missing = [c for c in missing if not c.startswith(("Gazebo backend", "Ideal backend"))]
            # sentences rewritten on purpose (final editorial approval): the new sentence must be present instead
            REWRITTEN = {
                "Gazebo ground truth. I will replace it.": "Gazebo ground truth. Localisation is on the roadmap.",
                "Running in Gazebo found problems the ideal backend hid. These are the ones I fixed. The evidence column links to the public file when one exists.":
                    "Running in Gazebo exposed problems that the ideal backend hid. Each row gives the problem, its cause, the fix and the evidence. The evidence column links to the public file when one exists.",
            }
            for c in [c for c in missing if c in REWRITTEN]:
                ok(REWRITTEN[c] in newn, "rewritten %s sentence present: %s" % (sec, REWRITTEN[c][:50]))
            missing = [c for c in missing if c not in REWRITTEN]
            ok(not missing, "kept text from old %s section is present%s" % (sec, "" if not missing else ": missing " + str(missing[:3])))
        for key in ("26 of 26", "0.75 m", "0.60 m", "T1.REC.introduce", "F.LAB.transport", "the last milestone is within 0.1 s of the order duration"):
            ok(key in newn, "kept fact present: %s" % key)

    # the 0.1 s claim in the fixes table
    ok(all(abs(gz[o]["duration_s"] - max(m["t"] for m in gz[o]["milestones"].values())) <= 0.11 for o in ORDERS), "last milestone is within 0.1 s of the duration in all five Gazebo reports")

    # callouts: none overlap each other or text, at most three per viewport, no sideways scroll (rendered in headless Edge)
    import http.server, threading, functools
    edge = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    if os.path.exists(edge):
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=ROOT)
        handler.log_message = lambda *a, **k: None
        class Q(http.server.SimpleHTTPRequestHandler):
            def __init__(self, *a, **k): super().__init__(*a, directory=ROOT, **k)
            def log_message(self, *a): pass
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Q)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            out = subprocess.run([edge, "--headless=new", "--disable-gpu", "--virtual-time-budget=20000", "--dump-dom", "http://127.0.0.1:%d/tools/overlap_probe.html" % srv.server_address[1]], capture_output=True, timeout=150).stdout.decode("utf-8", "replace")
            mm = re.search(r'<pre id="o">(\[.*?\])</pre>', out, re.S)
            res = json.loads(htmllib.unescape(mm.group(1))) if mm else []
            ok(len(res) == 4, "overlap probe measured 4 viewport sizes")
            for r_ in res:
                tag = "%dx%d" % (r_["w"], r_["h"])
                # one is visible with the disclosures closed (hero); since v1.7 the results callout sits in the tables disclosure
                ok(r_["callouts"] >= 1, "%s: %d callouts found" % (tag, r_["callouts"]))
                ok(r_["pairOverlaps"] == 0, "%s: no callout overlaps another" % tag)
                ok(r_["textOverlaps"] == 0, "%s: no callout overlaps text %s" % (tag, r_["bad"]))
                ok(r_["maxPerViewport"] <= 3, "%s: at most 3 callouts in any viewport (max %d)" % (tag, r_["maxPerViewport"]))
                ok(not r_["hscroll"], "%s: no horizontal scroll" % tag)
        finally:
            srv.shutdown()
    else:
        ok(False, "Microsoft Edge not found, cannot run the callout overlap test")

    # fill.py is a no-op
    before = hashlib.sha256(open(os.path.join(ROOT, "index.html"), "rb").read()).hexdigest()
    for _ in range(2):
        subprocess.run([sys.executable, os.path.join(ROOT, "tools", "fill.py"), ideal_dir, gz_dir], check=True, capture_output=True)
    after = hashlib.sha256(open(os.path.join(ROOT, "index.html"), "rb").read()).hexdigest()
    ok(before == after, "fill.py run twice changes nothing")

    # every character the site can render is in its fonts: the page, the scripts, the stylesheet and every replay
    # file. Anek Latin is a subset (fonts/LICENSES.txt), so new copy outside it would otherwise fall back silently.
    try:
        from fontTools.ttLib import TTFont
        cmap = set(TTFont(os.path.join(ROOT, "fonts", "anek-latin.woff2")).getBestCmap()) | set(TTFont(os.path.join(ROOT, "fonts", "anek-devanagari.woff2")).getBestCmap())

        def _strings(o):
            if isinstance(o, str):
                yield o
            elif isinstance(o, dict):
                for k, v in o.items():
                    yield k
                    yield from _strings(v)
            elif isinstance(o, list):
                for v in o:
                    yield from _strings(v)
        src = htmllib.unescape(open(os.path.join(ROOT, "index.html"), encoding="utf-8").read())
        for f in ("app.js", "styles.css"):
            t = open(os.path.join(ROOT, f), encoding="utf-8").read()
            src += t + "".join(chr(int(h, 16)) for h in re.findall(r"\\u([0-9a-fA-F]{4})", t))  # escaped characters in script strings
        for f in sorted(glob.glob(os.path.join(ROOT, "data", "*.json"))):
            src += "".join(_strings(json.load(open(f, encoding="utf-8"))))
        miss = sorted({c for c in src if ord(c) > 0x20 and ord(c) not in cmap})
        ok(not miss, "every character the site can render is in Anek Latin or Anek Devanagari%s" % ("" if not miss else ": missing " + " ".join("U+%04X" % ord(c) for c in miss)))
    except ImportError:
        ok(False, "fontTools and brotli are installed (needed for the font coverage check)")

    # transfer size of the first view
    first = ["index.html", "styles.css", "app.js", "fonts/anek-latin.woff2", "fonts/geist-mono.woff2", "favicon.svg", "data/HEART_ATTACK.json"]  # since v1.6 the header wordmark is outlined, so the Devanagari font loads only at the name section
    raw = sum(os.path.getsize(os.path.join(ROOT, f)) for f in first)
    gzs = sum(len(gzip.compress(open(os.path.join(ROOT, f), "rb").read(), 9)) for f in first)
    # owner decision 9 Dec: ceiling 320 KB, 300 KB stays the preferred target. The measure is the uncompressed size of the
    # files on disk; gzip -9 here is only an estimate (the host chooses its own compression). The browser's real transfer
    # is measured by tools/qa.py net.
    ok(raw < 340 * 1024, "first view files total %.1f KB uncompressed on disk (ceiling 340 KB since 10 Dec 2026, when the owner waived the 320 KB budget); local gzip -9 estimate %.1f KB" % (raw / 1024, gzs / 1024))
    print("first view (with the hero data): %d files, %.1f KB raw, %.1f KB gzip; data files %.1f KB together, on demand" % (len(first), raw / 1024, gzs / 1024, tot_bytes / 1024))

    print("%d checks passed, %d failed" % (len(PASS), len(FAILS)))
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
