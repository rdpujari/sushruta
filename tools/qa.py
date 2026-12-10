"""QA harness for the local site (Playwright, Chromium). Not deployed.

usage:
  python tools/qa.py shots BASE_URL PAGE OUTDIR PREFIX     frames at 1440 and 320/360/390/430 (+ landscape), hero and Explorer
  python tools/qa.py sweep BASE_URL PAGE                   callout sweep: every order, whole timeline, 4 widths, 2 orientations
  python tools/qa.py picker BASE_URL PAGE                  order picker: all 20 transitions with mouse, keyboard and touch
  python tools/qa.py touch|loadrace|agree|firstvisit|focusvis|reflow BASE_URL PAGE   behavioural tests (see each function)
  python tools/qa.py targets BASE_URL PAGE                 WCAG 2.5.8 pointer target size, desktop and phone
  python tools/qa.py contrast BASE_URL PAGE                WCAG 1.4.11: computed colours of the model's marks against both floor tones
  python tools/qa.py net BASE_URL PAGE                     vercel.json headers on every response type, no other origin, no CSP violation
  python tools/qa.py perf BASE_URL PAGE [OUT.json]         lab frame cost, layouts, LCP and CLS, desktop and phone

BASE_URL is the local server (serve.py), for example http://127.0.0.1:8765. PAGE is a path such as index.html.
Exit code 1 when a check fails.
"""
import os
import math
import sys
from playwright.sync_api import sync_playwright

ORDERS = ["GUIDE_CT", "COLLECT_LAB", "CLEAN_OR", "SURGICAL_ASSIST", "HEART_ATTACK"]
PHONES = [(320, 640), (360, 780), (390, 844), (430, 932)]


def ctx(b, w, h, phone):
    if phone:
        return b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2, is_mobile=True, has_touch=True)
    return b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)


def settle(p, ms=1200):
    p.wait_for_timeout(ms)


def to_explorer(p):
    p.evaluate("""() => { document.documentElement.style.scrollBehavior = 'auto';
      const s = document.querySelector('.ex-main') || document.querySelector('#explorer');
      scrollTo(0, s.getBoundingClientRect().top + scrollY - 8); }""")
    p.wait_for_timeout(300)


def pause_explorer(p):
    p.evaluate("""() => { const b = document.getElementById('ex-play'); if (b && /pause/i.test(b.textContent)) b.click(); }""")


def shots(base, page, out, prefix):
    os.makedirs(out, exist_ok=True)
    sizes = [(1440, 900, False)] + [(w, h, True) for w, h in PHONES] + [(844, 390, True)]
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for w, h, phone in sizes:
            c = ctx(b, w, h, phone)
            p = c.new_page()
            tag = "%s-%dx%d" % (prefix, w, h)
            p.goto("%s/%s?t=486.8" % (base, page))
            settle(p)
            p.screenshot(path=os.path.join(out, tag + "-hero.png"))
            p.goto("%s/%s?order=HEART_ATTACK&xt=486.8" % (base, page))
            settle(p)
            to_explorer(p)
            pause_explorer(p)
            p.wait_for_timeout(300)
            p.screenshot(path=os.path.join(out, tag + "-explorer.png"))
            sw = p.evaluate("document.documentElement.scrollWidth")
            print(tag, "scrollWidth", sw, "OK" if sw <= w else "OVERFLOW")
            c.close()
        b.close()


# Geometry check run in the page: the robot callout label must sit inside its stage and must not intersect
# any visible text element outside the svg (captions, tags, controls) or the stage tag.
SWEEP_JS = """(stageSel) => {
  const out = [];
  const visible = e => {
    const r = e.getBoundingClientRect();
    let l = r.left, t = r.top, rt = r.right, b = r.bottom;
    for (let a = e.parentElement; a; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (/(auto|scroll|hidden|clip)/.test(cs.overflowX + ' ' + cs.overflowY)) {
        const c = a.getBoundingClientRect();
        l = Math.max(l, c.left); t = Math.max(t, c.top); rt = Math.min(rt, c.right); b = Math.min(b, c.bottom);
      }
    }
    return rt - l > 0.5 && b - t > 0.5 ? { left: l, top: t, right: rt, bottom: b } : null;
  };
  document.querySelectorAll('.pin-t').forEach(t => {
    const svg = t.ownerSVGElement, stage = svg.parentNode;
    const r = t.getBoundingClientRect(), s = stage.getBoundingClientRect();
    if (!r.width) return;
    const inside = r.left >= s.left - 1 && r.right <= s.right + 1 && r.top >= s.top - 1 && r.bottom <= s.bottom + 1;
    if (!inside) out.push({kind: 'outside', id: svg.id, r: [r.left, r.top, r.right, r.bottom].map(Math.round), s: [s.left, s.top, s.right, s.bottom].map(Math.round)});
    const texts = [...document.querySelectorAll('p, h1, h2, h3, button, a, label, .sub, .stage-tag, .clock')]
      .filter(e => !svg.contains(e) && e.offsetParent !== null);
    // names drawn in the model: a name that is showing must not sit under the callout or on another name
    const shown = [...svg.querySelectorAll('.m-lab, .m-elab')].filter(l => { const cs = getComputedStyle(l); return cs.display !== 'none' && !l.classList.contains('yield') && l.getBoundingClientRect().width; });
    const hit = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    for (const l of shown) if (hit(r, l.getBoundingClientRect())) out.push({kind: 'pin-label', id: svg.id, with: l.textContent});
    for (let i = 0; i < shown.length; i++) for (let j = i + 1; j < shown.length; j++)
      if (hit(shown[i].getBoundingClientRect(), shown[j].getBoundingClientRect())) out.push({kind: 'label-label', id: svg.id, with: shown[i].textContent + ' / ' + shown[j].textContent});
    for (const e of texts) {
      const q = visible(e);  // what is actually painted: clipped by every scrolling or clipping ancestor
      if (!q) continue;
      if (r.left < q.right && r.right > q.left && r.top < q.bottom && r.bottom > q.top) {
        out.push({kind: 'overlap', id: svg.id, with: e.tagName + '.' + e.className, text: (e.textContent || '').trim().slice(0, 40)});
        break;
      }
    }
  });
  return out;
}"""


def sweep(base, page, step=7.5, sizes=None):
    fails = 0
    sizes = sizes or [(w, h) for w, h in PHONES] + [(h, w) for w, h in PHONES] + [(1440, 900)]
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for w, h in sizes:
            phone = w < 1000
            c = ctx(b, w, h, phone)
            p = c.new_page()
            for o in ORDERS:
                p.goto("%s/%s?order=%s&t=0" % (base, page, o))
                settle(p, 900)
                dur = p.evaluate("() => { const e = document.getElementById('ex'); return e && e.sushruta ? e.sushruta.state().dur : null }")
                hero = o == "HEART_ATTACK" and p.evaluate("() => !!(document.getElementById('h-svg') || {}).sushruta")
                if not dur:
                    print("no test hook on", w, h, o); fails += 1; continue
                bad = 0
                kinds = {}
                t = 0.0
                while t <= dur + 0.01:
                    # hero (HEART_ATTACK only) and Explorer: seek through the hooks, then check both stages in place
                    p.evaluate("(t) => { document.getElementById('ex').sushruta.seek(t); const h = document.getElementById('h-svg'); if (h && h.sushruta) h.sushruta.seek(t); }", t)
                    for where in (("hero", "explorer") if hero else ("explorer",)):
                        if where == "explorer":
                            to_explorer(p)
                        else:
                            p.evaluate("() => scrollTo(0, 0)")
                        res = p.evaluate(SWEEP_JS, "")
                        if res:
                            bad += 1
                            for r in res:
                                k = "%s %s %s" % (where, r.get("kind"), r.get("with", ""))
                                kinds[k] = kinds.get(k, 0) + 1
                            if bad <= 3:
                                print("  FAIL %dx%d %s t=%.1f %s %s" % (w, h, o, t, where, res[:2]))
                    t += step
                print("%dx%d %s: %s" % (w, h, o, "ok" if not bad else "%d failing steps" % bad))
                for k, n in sorted(kinds.items(), key=lambda kv: -kv[1]):
                    print("    %4d  %s" % (n, k))
                fails += bad
            c.close()
        b.close()
    return fails


def picker(base, page):
    """All 20 ordered pairs (from -> to), driven three ways. A pass needs the right radio checked and the URL updated."""
    fails = 0
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for mode in ("mouse", "keyboard", "touch"):
            phone = mode == "touch"
            c = ctx(b, 390, 844, True) if phone else ctx(b, 1440, 900, False)
            p = c.new_page()
            p.add_init_script("""window.__log = [];
              for (const ev of ['pointerdown', 'focusin', 'change', 'click'])
                document.addEventListener(ev, e => { const t = e.target; window.__log.push([ev, t.id || t.tagName, Math.round(e.clientX || 0), Math.round(e.clientY || 0),
                  (document.querySelector('input[name=order]:checked') || {}).value]); }, true);""")
            for a in ORDERS:
                for z in ORDERS:
                    if a == z:
                        continue
                    p.goto("%s/%s?order=%s&xt=100.7" % (base, page, a))
                    settle(p, 700)
                    p.evaluate("() => { window.__log.length = 0 }")
                    lab = p.locator('#o-%s' % z)  # the transparent input is the hit target; its label has pointer-events:none
                    if mode == "mouse":
                        lab.click()
                    elif mode == "touch":
                        lab.scroll_into_view_if_needed()
                        box = lab.bounding_box()
                        p.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                    else:
                        p.locator('input[name=order]:checked').focus()
                        ia, iz = ORDERS.index(a), ORDERS.index(z)
                        key = "ArrowDown" if iz > ia else "ArrowUp"
                        for _ in range(abs(iz - ia)):
                            p.keyboard.press(key)
                    p.wait_for_timeout(400)
                    got = p.evaluate("() => (document.querySelector('input[name=order]:checked') || {}).value")
                    url = p.evaluate("() => new URLSearchParams(location.search).get('order')")
                    ok = got == z and url == z
                    if not ok:
                        fails += 1
                        print("  FAIL %s %s -> %s: checked=%s url=%s log=%s" % (mode, a, z, got, url, p.evaluate("() => window.__log.slice(0, 8)")))
            print(mode, "done")
            c.close()
        b.close()
    return fails


def touch(base, page):
    """Real touch at 320, 360, 390 and 430 px: tap each task, play and pause both replays, drag the scrubber with
    touch events, tap a transcript time, then turn the phone. Every step reads the page state back."""
    fails = []
    def need(cond, what):
        if not cond:
            fails.append(what); print("  FAIL", what)
    state = "() => document.getElementById('ex').sushruta.state()"
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for w, h in PHONES:
            tag = "%dx%d" % (w, h)
            c = ctx(b, w, h, True); p = c.new_page()
            cdp = c.new_cdp_session(p)
            p.goto("%s/%s" % (base, page)); settle(p, 1500)
            # hero: tap pause, then play
            pp = p.locator("#h-pp"); pp.scroll_into_view_if_needed(); p.wait_for_timeout(200); box = pp.bounding_box()
            p.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2); p.wait_for_timeout(300)
            need(pp.inner_text().strip() in ("Play", "Replay"), tag + " hero pause by tap (button says %r)" % pp.inner_text())
            p.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2); p.wait_for_timeout(300)
            need(pp.inner_text().strip() == "Pause", tag + " hero play by tap")
            p.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            # tasks
            for o in ORDERS:
                inp = p.locator("#o-" + o); inp.scroll_into_view_if_needed(); bb = inp.bounding_box()
                p.touchscreen.tap(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2); p.wait_for_timeout(700)
                need(p.evaluate(state)["order"] == o, tag + " tap task " + o)
            # play and pause by tap
            to_explorer(p)
            pl = p.locator("#ex-play"); pl.scroll_into_view_if_needed(); bb = pl.bounding_box()
            t0 = p.evaluate(state)["t"]
            p.touchscreen.tap(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2); p.wait_for_timeout(1500)
            st = p.evaluate(state)
            need(st["playing"] and st["t"] != t0, tag + " explorer play by tap")
            p.touchscreen.tap(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2); p.wait_for_timeout(300)
            need(not p.evaluate(state)["playing"], tag + " explorer pause by tap")
            # scrub with a touch drag to a quarter of the track
            rg = p.locator("#ex-range"); rg.scroll_into_view_if_needed(); rb = rg.bounding_box()
            y = rb["y"] + rb["height"] / 2
            val = float(p.evaluate("() => document.getElementById('ex-range').value")); mx = float(p.evaluate("() => document.getElementById('ex-range').max"))
            x0 = rb["x"] + rb["width"] * val / mx; x1 = rb["x"] + rb["width"] * 0.25
            cdp.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x0, "y": y}]})
            for k in range(1, 9):
                cdp.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [{"x": x0 + (x1 - x0) * k / 8, "y": y}]})
                p.wait_for_timeout(30)
            cdp.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []}); p.wait_for_timeout(400)
            st = p.evaluate(state)
            need(abs(st["t"] / st["dur"] - 0.25) < 0.06, tag + " scrub by touch drag to 25 %% (got %.0f %%)" % (100 * st["t"] / st["dur"]))
            # transcript: tap the third time button
            tb = p.locator("#ex-tx .tx-t").nth(2); tb.scroll_into_view_if_needed(); bb = tb.bounding_box()
            want = float(tb.inner_text().split()[0])
            p.touchscreen.tap(bb["x"] + bb["width"] / 2, bb["y"] + bb["height"] / 2); p.wait_for_timeout(500)
            got = p.evaluate(state)["t"]
            need(abs(got - want) < 0.15, tag + " transcript tap goes to %.1f s (got %.1f)" % (want, got))
            # turn the phone
            p.set_viewport_size({"width": h, "height": w}); p.wait_for_timeout(700)
            ov = p.evaluate("() => document.documentElement.scrollWidth > innerWidth + 1")
            need(not ov, tag + " landscape: no sideways scroll")
            res = p.evaluate(SWEEP_JS, "")
            need(not res, tag + " landscape: callout clear %s" % res[:1])
            p.set_viewport_size({"width": w, "height": h}); p.wait_for_timeout(700)
            need(not p.evaluate(SWEEP_JS, ""), tag + " back to portrait: callout clear")
            print(tag, "touch done")
            c.close()
        b.close()
    return len(fails)


def loadrace(base, page):
    """Switch task while the next run is still loading (1.5 s of network latency, runs not fetched before), use every
    control during the wait, then check: no page error, and the new run arrives whole (its own duration)."""
    fails = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        c = ctx(b, 1440, 900, False)
        p = c.new_page()
        errs = []
        p.on("pageerror", lambda e: errs.append(str(e)))
        p.goto("%s/%s?order=GUIDE_CT" % (base, page)); settle(p, 1500)
        st = "() => document.getElementById('ex').sushruta.state()"
        cdp = c.new_cdp_session(p)
        cdp.send("Network.enable")
        for o in ["COLLECT_LAB", "CLEAN_OR"]:
            cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 1500, "downloadThroughput": -1, "uploadThroughput": -1})
            p.locator("#o-" + o).check(); p.wait_for_timeout(100)
            to_explorer(p)
            before = p.evaluate(st)
            for sel in ("#ex-next", "#ex-prev", "#ex-play"):
                p.locator(sel).click()
            p.evaluate("() => { const r = document.getElementById('ex-range'); r.value = '30'; r.dispatchEvent(new Event('input', {bubbles: true})); }")
            p.locator("#ex-range").focus(); p.keyboard.press("PageUp")
            mid = p.evaluate(st)  # still inside the load window: no run may be active and the clock must not move
            in_window = not mid["dur"] and abs(mid["t"] - before["t"]) < 1e-6 and not mid["playing"]
            print("%s during load: dur=%s t %.1f -> %.1f playing=%s %s" % (o, mid["dur"], before["t"], mid["t"], mid["playing"], "ok" if in_window else "FAIL"))
            p.wait_for_timeout(3000)
            cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
            s_ = p.evaluate(st)
            want = p.evaluate("(o) => fetch('data/' + o + '.json').then(r => r.json()).then(d => d.dur)", o)
            ok = in_window and s_["order"] == o and abs(s_["dur"] - want) < 1e-6 and not errs
            print("%s: order=%s dur=%s want=%s t=%.1f errors=%s %s" % (o, s_["order"], s_["dur"], want, s_["t"], errs[:2], "ok" if ok else "FAIL"))
            if not ok:
                fails.append(o)
        b.close()
    return len(fails)


AGREE_JS = """(o) => {
  const sv = document.getElementById('ex-svg'), q = s => Array.from(document.querySelectorAll(s));
  const vis = e => !!e && !e.closest('[hidden]') && e.getClientRects().length > 0;
  const ev = document.getElementById('ex-evidence'); if (ev) ev.open = true;
  const nums = (sv.querySelector('.ghost').getAttribute('d') || '').match(/-?[0-9.]+/g) || [];
  const tr = (sv.querySelector('.robot').getAttribute('transform') || '').match(/-?[0-9.]+/g) || [];
  return {
    checked: (q('input[name]').find(r => r.id && r.id.startsWith('o-') && r.checked) || {}).value || null,
    ghost: nums.map(Number), robot: tr.slice(0, 2).map(Number),
    t: Number(document.getElementById('ex-range').value), dur: document.getElementById('ex-dur').textContent,
    rmax: Number(document.getElementById('ex-range').max),
    verdicts: q('.verdict').filter(vis).map(v => v.dataset.order),
    tables: q('.mtab').filter(vis).map(v => [v.dataset.order, v.tBodies[0] ? v.tBodies[0].rows.length : -1]),
    ticks: q('#ex-tl .tl-tick').length,
    say: q('#ex-tx .tx-say').length, door: q('#ex-tx .tx-door').length, ms: q('#ex-tx .tx-ms').length,
    firstSay: (document.querySelector('#ex-tx .tx-say .tx-b') || {}).textContent || '' };
}"""


def agree_check(p, base, o, data):
    """Everything on screen for the Explorer must belong to order o: compared with data/o.json fetched here, not with
    the page's own state."""
    d = data[o]
    s = p.evaluate(AGREE_JS, o)
    bad = []
    r = d["r"]
    if s["checked"] != o: bad.append("picker shows %s" % s["checked"])
    if [round(x) for x in s["ghost"]] != [round(x) for x in r]: bad.append("route drawn is not this order's (%d vs %d numbers)" % (len(s["ghost"]), len(r)))
    if s["dur"] != "%.1f s" % d["dur"]: bad.append("duration shown %r, data %.1f" % (s["dur"], d["dur"]))
    if abs(s["rmax"] - math.ceil(d["dur"] * 2) / 2) > 1e-6: bad.append("slider max %s" % s["rmax"])
    if s["verdicts"] != [o]: bad.append("verdicts shown %s" % s["verdicts"])
    if s["tables"] != [[o, len(d["m"])]]: bad.append("milestone tables shown %s, data has %d" % (s["tables"], len(d["m"])))
    if s["ticks"] != len(d["m"]): bad.append("timeline has %d milestone ticks, data %d" % (s["ticks"], len(d["m"])))
    if (s["say"], s["door"], s["ms"]) != (len(d["d"]), len(d["k"]), len(d["m"])):
        bad.append("transcript has %d lines, %d doors, %d milestones; data %d, %d, %d" % (s["say"], s["door"], s["ms"], len(d["d"]), len(d["k"]), len(d["m"])))
    if d["d"] and d["d"][0][2][:30] not in s["firstSay"]: bad.append("first line is not this order's")
    # the robot sits on this order's route at the time the slider shows (slider is rounded to 0.5 s)
    n = len(r) // 2
    pts = [(r[2 * i], r[2 * i + 1]) for i in range(n)]
    k = min(range(n), key=lambda i: (pts[i][0] - s["robot"][0]) ** 2 + (pts[i][1] - s["robot"][1]) ** 2) if s["robot"] else -1
    near = k >= 0 and math.hypot(pts[k][0] - s["robot"][0], pts[k][1] - s["robot"][1]) < 30
    if not near: bad.append("robot at %s is off this order's route" % s["robot"])
    return bad


def agree(base, page):
    """Selected order, drawn route, robot, duration, verdict, milestone table, timeline and transcript all agree with the
    data file, after a direct load, after a switch during playback, and after a switch made while another run loads."""
    import json, urllib.request
    data = {o: json.loads(urllib.request.urlopen("%s/data/%s.json" % (base, o)).read().decode("utf-8")) for o in ORDERS}
    fails = 0
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for o in ORDERS:
            c = ctx(b, 1440, 900, False); p = c.new_page(); errs = []
            p.on("pageerror", lambda e: errs.append(str(e)))
            p.goto("%s/%s?order=%s" % (base, page, o)); settle(p, 1500)
            bad = agree_check(p, base, o, data) + errs
            print("direct %-16s %s" % (o, "ok" if not bad else "FAIL " + "; ".join(bad))); fails += bool(bad)
            c.close()
        for i, o in enumerate(ORDERS):
            a = ORDERS[(i + 1) % 5]
            c = ctx(b, 1440, 900, False); p = c.new_page(); errs = []
            p.on("pageerror", lambda e: errs.append(str(e)))
            p.goto("%s/%s?order=%s" % (base, page, a)); settle(p, 1500); to_explorer(p)
            p.locator("#ex-play").click(); p.wait_for_timeout(1500)
            p.locator("#o-" + o).check(force=True); p.wait_for_timeout(1500)
            if p.evaluate("() => /Pause/.test(document.getElementById('ex-play').textContent)"): p.locator("#ex-play").click()
            p.wait_for_timeout(300)
            bad = agree_check(p, base, o, data) + errs
            print("playing %s -> %-16s %s" % (a, o, "ok" if not bad else "FAIL " + "; ".join(bad))); fails += bool(bad)
            c.close()
        for i, o in enumerate(ORDERS):
            a, mid = ORDERS[(i + 1) % 5], ORDERS[(i + 2) % 5]
            c = ctx(b, 1440, 900, False); p = c.new_page(); errs = []
            p.on("pageerror", lambda e: errs.append(str(e)))
            p.goto("%s/%s?order=%s" % (base, page, a)); settle(p, 1500); to_explorer(p)
            cdp = c.new_cdp_session(p); cdp.send("Network.enable")
            cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 1500, "downloadThroughput": -1, "uploadThroughput": -1})
            p.locator("#o-" + mid).check(force=True); p.wait_for_timeout(300)  # mid is still loading
            p.locator("#o-" + o).check(force=True); p.wait_for_timeout(4500)
            cdp.send("Network.emulateNetworkConditions", {"offline": False, "latency": 0, "downloadThroughput": -1, "uploadThroughput": -1})
            bad = agree_check(p, base, o, data) + errs
            print("loading %s, %s -> %-16s %s" % (a, mid, o, "ok" if not bad else "FAIL " + "; ".join(bad))); fails += bool(bad)
            c.close()
        b.close()
    print("agree failures: %d" % fails)
    return fails


def firstvisit(base, page):
    """A normal first visit (no query): the Explorer starts on scroll, on a tap and on a key, and the hero plays."""
    fails = 0
    st = "() => { const s = document.getElementById('ex').sushruta.state(); return s.dur || 0; }"
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for how in ("scroll", "tap", "key"):
            c = ctx(b, 390, 844, True) if how == "tap" else ctx(b, 1440, 900, False)
            p = c.new_page(); errs = []
            p.on("pageerror", lambda e: errs.append(str(e)))
            if how != "scroll":  # an observer that never fires: only the tap or the key can start the Explorer
                p.add_init_script("window.IntersectionObserver = class { observe() {} unobserve() {} disconnect() {} };")
            p.goto("%s/%s" % (base, page)); p.wait_for_timeout(1500)
            before = p.evaluate(st)
            hero = p.evaluate("() => document.getElementById('h-clock').textContent")
            if how == "scroll":
                p.mouse.wheel(0, 900); p.wait_for_timeout(400); to_explorer(p)
            elif how == "tap":
                p.locator("#ex-play").tap()
            else:
                p.locator("#ex-play").focus(); p.keyboard.press("Tab")
            if how != "scroll":
                p.wait_for_timeout(300)
                if not p.evaluate(st): p.wait_for_timeout(2500)
            p.wait_for_timeout(2500)
            after = p.evaluate(st)
            want = p.evaluate("() => { const o = document.querySelector('input[id^=o-]:checked').value; return fetch('data/' + o + '.json').then(r => r.json()).then(d => d.dur); }")
            ok = not before and abs(after - want) < 1e-6 and hero.strip() != "" and not errs
            print("first visit, %-6s explorer dur before %s after %s (want %s), hero clock %r %s" % (how, before, after, want, hero, "ok" if ok else "FAIL %s" % errs))
            fails += not ok
            c.close()
        b.close()
    print("firstvisit failures: %d" % fails)
    return fails


def focusvis(base, page):
    """Keyboard focus is never hidden under the sticky phone controls (WCAG 2.4.11): tab through the Explorer at phone
    sizes and check each focused element against the sticky bar."""
    fails = 0
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for w, h in [(320, 640), (390, 844), (640, 360)]:
            c = ctx(b, w, h, True); p = c.new_page()
            p.goto("%s/%s?order=COLLECT_LAB" % (base, page)); settle(p, 1500)
            p.locator("#o-GUIDE_CT").focus()
            hidden = []
            for i in range(60):
                p.keyboard.press("Tab"); p.wait_for_timeout(60)
                r = p.evaluate("""() => { const a = document.activeElement, bar = document.querySelector('.ex-ctl');
                  if (!a || !bar || bar.contains(a) || getComputedStyle(bar).position !== 'sticky') return null;
                  const x = a.getBoundingClientRect(), y = bar.getBoundingClientRect();
                  if (!x.height) return null;
                  const span = (t, b_) => Math.max(0, b_ - t);
                  const inView = span(Math.max(x.top, 0), Math.min(x.bottom, innerHeight));
                  const underBar = span(Math.max(x.top, y.top, 0), Math.min(x.bottom, y.bottom, innerHeight));
                  const vis = inView - underBar;
                  return vis < Math.min(x.height, 8) ? (a.id || a.className || a.tagName) + ' ' + Math.round(x.top) + '..' + Math.round(x.bottom) + ' bar ' + Math.round(y.top) : ''; }""")
                if r: hidden.append(r)
            # the hard case: a control placed under the stuck bar (only content before the bar can be under it) gets focus
            FOC = "Array.from(document.querySelectorAll('#explorer button, #explorer summary, #explorer a[href], #explorer select, #explorer input')).filter(e => e.getClientRects().length && e.tabIndex >= 0 && !e.closest('details:not([open]) > :not(summary)') && (document.querySelector('.ex-ctl').compareDocumentPosition(e) & Node.DOCUMENT_POSITION_PRECEDING))"
            n = p.evaluate("() => " + FOC + ".length")
            VIS = """(a) => { const bar = document.querySelector('.ex-ctl'), y = bar.getBoundingClientRect(), x = a.getBoundingClientRect();
              const sp = (t, b_) => Math.max(0, b_ - t);
              return [a.id || a.className || a.tagName, Math.round(sp(Math.max(x.top, 0), Math.min(x.bottom, innerHeight)) - sp(Math.max(x.top, y.top, 0), Math.min(x.bottom, y.bottom, innerHeight))), Math.round(x.height)]; }"""
            tried = 0
            for k in range(n):
                el = p.evaluate_handle("(k) => " + FOC + "[k]", k)
                p.evaluate("""(e) => { e.blur(); const bar = document.querySelector('.ex-ctl');
                  scrollBy(0, e.getBoundingClientRect().top - (innerHeight - bar.getBoundingClientRect().height) - 4); }""", el)
                p.wait_for_timeout(60)
                if not p.evaluate("(e) => { const y = document.querySelector('.ex-ctl').getBoundingClientRect(); const x = e.getBoundingClientRect(); return y.bottom >= innerHeight - 2 && x.top < y.bottom && x.bottom > y.top; }", el):
                    continue  # could not be placed under a stuck bar
                tried += 1
                el.focus(); p.wait_for_timeout(120)  # as a Tab onto it: the browser scrolls only if it thinks the control is hidden
                r = p.evaluate(VIS, el)
                if r[1] < min(r[2], 8): hidden.append("%s visible %d of %d px" % tuple(r))
            under = [None] * tried
            print("%dx%d: %d controls placed under the bar, %s" % (w, h, len(under), "ok" if not hidden else "FAIL hidden under the sticky controls: %s" % hidden[:4]))
            fails += bool(hidden)
            c.close()
        b.close()
    print("focusvis failures: %d" % fails)
    return fails


TEXT_SPACING = "*{line-height:1.5!important;letter-spacing:.12em!important;word-spacing:.16em!important}p{margin-bottom:2em!important}"


def reflow(base, page):
    """WCAG 1.4.10 and 1.4.12: at 320 CSS px (400 % zoom of 1280) and with the text-spacing override, no horizontal
    scroll, and no text clipped by its own box. 200 % zoom of 1280 is 640 px wide."""
    fails = 0
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for w, h, sp in [(640, 400, False), (320, 256, False), (1280, 800, True), (390, 844, True), (320, 640, True)]:
            c = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1, bypass_csp=True)
            p = c.new_page(); p.goto("%s/%s?order=COLLECT_LAB&xt=81" % (base, page)); settle(p, 1500)
            if sp:
                p.add_style_tag(content=TEXT_SPACING); p.wait_for_timeout(500)
            # paint every section: content-visibility:auto skips layout off screen, and its paint containment clips an
            # overflowing section instead of scrolling the page, so also look for any box that runs past the viewport
            p.evaluate("() => document.querySelectorAll('section').forEach(e => e.style.contentVisibility = 'visible')"); p.wait_for_timeout(300)
            r = p.evaluate("""() => {
              const hs = document.documentElement.scrollWidth > innerWidth + 1;
              const clipped = [];
              document.querySelectorAll('main *').forEach(e => {
                if (!e.getClientRects().length || e.closest('[hidden], details:not([open]) > :not(summary), .sr, .ph-sr, svg *')) return;
                let sc = e.parentElement; while (sc && sc !== document.body && !/auto|scroll/.test(getComputedStyle(sc).overflowX)) sc = sc.parentElement;
                if (sc && sc !== document.body) return;
                const r = e.getBoundingClientRect();
                if (r.right > innerWidth + 1 && r.width > 0) clipped.push('past the viewport: ' + (e.id || e.className.baseVal || e.className || e.tagName) + ' right ' + Math.round(r.right));
              });
              document.querySelectorAll('main p, main li, main h1, main h2, main h3, main button, main summary, main td, main th, main label, main a').forEach(e => {
                if (!e.getClientRects().length || e.closest('[hidden], details:not([open]) > :not(summary), .sr, .ph-sr')) return;
                const cs = getComputedStyle(e);
                const cut = (e.scrollWidth > e.clientWidth + 1 && /hidden|clip/.test(cs.overflowX)) || (e.scrollHeight > e.clientHeight + 1 && /hidden|clip/.test(cs.overflowY));
                if (cut) clipped.push((e.id || e.className || e.tagName) + ': ' + e.textContent.trim().slice(0, 40));
              });
              return {hs: hs, clipped: clipped};
            }""")
            ok = not r["hs"] and not r["clipped"]
            print("%dx%d%s: %s" % (w, h, " text-spacing" if sp else "", "ok" if ok else "FAIL hscroll=%s clipped=%s" % (r["hs"], r["clipped"][:5])))
            fails += not ok
            c.close()
        b.close()
    print("reflow failures: %d" % fails)
    return fails


TARGETS_JS = """() => {
  const sel = 'a[href], button, input, select, textarea, summary, [role=slider], [tabindex]:not([tabindex="-1"])';
  const vis = e => { if (e.closest('[hidden]')) return false; const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width > 1 && r.height > 1 && cs.visibility !== 'hidden' && cs.display !== 'none' && +cs.opacity !== 0; };
  const els = [...document.querySelectorAll(sel)].filter(vis);
  const box = e => { const r = e.getBoundingClientRect(); return {x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height}; };
  const all = els.map(e => ({e, b: box(e)}));
  const name = e => (e.id ? '#' + e.id : e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.trim().split(/\\s+/).join('.') : '')) + ' "' + (e.getAttribute('aria-label') || e.textContent || e.value || '').trim().replace(/\\s+/g, ' ').slice(0, 30) + '"';
  const small = all.filter(t => t.b.w < 24 || t.b.h < 24);
  const c = t => [t.b.x + t.b.w / 2, t.b.y + t.b.h / 2];
  const hitsRect = (p, b) => { const dx = Math.max(b.x - p[0], 0, p[0] - (b.x + b.w)), dy = Math.max(b.y - p[1], 0, p[1] - (b.y + b.h)); return dx * dx + dy * dy < 144; };
  return small.map(t => {
    const e = t.e, cs = getComputedStyle(e);
    const inline = e.tagName === 'A' && cs.display === 'inline' && !!e.closest('p, li, td, dd, figcaption, dt');
    const p = c(t);
    const crowd = all.filter(o => o !== t && o.e !== e && !o.e.contains(e) && !e.contains(o.e) &&
      (hitsRect(p, o.b) || (small.includes(o) && Math.hypot(c(o)[0] - p[0], c(o)[1] - p[1]) < 24)));
    return {n: name(e), w: Math.round(t.b.w * 10) / 10, h: Math.round(t.b.h * 10) / 10, inline, spaced: !crowd.length, crowd: crowd.slice(0, 3).map(o => name(o.e))};
  });
}"""


def targets(base, page):
    """WCAG 2.5.8 (target size, minimum): every pointer target under 24 x 24 CSS px, desktop and phone, page start and
    Explorer with a run loaded. A target passes if it is at least 24 x 24, an inline link in text, or spaced (a 24 px circle
    on its centre touches no other target). The rest are printed for a human ruling (equivalent control, essential)."""
    out = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for w, h, phone in [(1440, 900, False), (390, 844, True)]:
            c = ctx(b, w, h, phone); p = c.new_page()
            p.goto("%s/%s?order=COLLECT_LAB&xt=81" % (base, page)); settle(p, 1500)
            # sections below the fold are skipped by content-visibility:auto and report placeholder boxes: paint them all first
            p.evaluate("() => { document.querySelectorAll('details').forEach(d => d.open = true); document.querySelectorAll('section').forEach(e => e.style.contentVisibility = 'visible'); }"); p.wait_for_timeout(300)
            for r in p.evaluate(TARGETS_JS):
                if r["inline"] or r["spaced"]:
                    continue
                out.append(r); print("%dx%d  %5.1f x %-5.1f %s  near: %s" % (w, h, r["w"], r["h"], r["n"], "; ".join(r["crowd"])))
            c.close()
        b.close()
    print("targets under 24 px, not inline, not spaced: %d" % len(out))
    return len(out)


CONTRAST_JS = """() => {
  const svg = document.querySelector('#ex-svg') || document.querySelector('svg.stagesvg.model');
  const probe = cls => { let e = svg.querySelector('.' + cls.split(' ').join('.')); let tmp = null;
    if (!e) { tmp = document.createElementNS('http://www.w3.org/2000/svg', 'path'); tmp.setAttribute('class', cls); svg.appendChild(tmp); e = tmp; }
    const cs = getComputedStyle(e), r = { fill: cs.fill, stroke: cs.stroke, sw: parseFloat(cs.strokeWidth) }; if (tmp) tmp.remove(); return r; };
  const pin = svg.querySelector('.pin'), kids = pin ? [...pin.children].map(c => c.getAttribute('class')) : [];
  return { room: probe('m-floor m-room').fill, corr: probe('m-floor m-corr').fill,
    marks: { 'route ahead (.ghost)': probe('ghost').stroke, 'current leg (.active)': probe('active').stroke,
             'heading (.robot path)': (svg.querySelector('.robot path') ? getComputedStyle(svg.querySelector('.robot path')).stroke : ''),
             'door request (.doormk)': probe('doormk').stroke, 'achieved milestone rim (.ms-a)': probe('ms-a').stroke,
             'callout square rim (.pin-s)': probe('pin-s').stroke, 'callout leader outline (.pin-o)': probe('pin-o').stroke },
    leader: { o: probe('pin-o').sw, l: probe('pin-l').sw, order: kids.indexOf('pin-o') >= 0 && kids.indexOf('pin-o') < kids.indexOf('pin-l') } };
}"""


def _rgb(c):
    v = [float(x) for x in c[c.index("(") + 1:c.index(")")].split(",")[:3]]
    v = [x / 255 for x in v]
    v = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]


def contrast(base, page):
    """WCAG 1.4.11 (non-text contrast) for the marks on the floor model, from the browser's computed styles: every mark
    keeps 3:1 against both floor tones (rooms and corridor), and the white callout leader sits on a dark outline at least
    1.5 px wider on each side, drawn underneath it."""
    bad = 0
    with sync_playwright() as pw:
        b = pw.chromium.launch(); c = ctx(b, 1440, 900, False); p = c.new_page()
        p.goto("%s/%s?order=COLLECT_LAB&xt=81" % (base, page)); settle(p, 1500)
        r = p.evaluate(CONTRAST_JS)
        floors = {"room": _rgb(r["room"]), "corridor": _rgb(r["corr"])}
        for name, col in r["marks"].items():
            if not col.startswith("rgb"):
                print("FAIL %s: no colour (%s)" % (name, col)); bad += 1; continue
            for fl, lf in floors.items():
                hi, lo = sorted([_rgb(col), lf], reverse=True); ratio = (hi + 0.05) / (lo + 0.05)
                ok = ratio >= 3.0; bad += not ok
                print("%s %-34s %-18s on %-8s %.2f:1" % ("ok  " if ok else "FAIL", name, col, fl, ratio))
        lw = r["leader"]
        ok = lw["order"] and lw["o"] - lw["l"] >= 3.0; bad += not ok
        print("%s callout leader: outline %.1f px under the %.1f px white line, drawn first: %s" % ("ok  " if ok else "FAIL", lw["o"], lw["l"], lw["order"]))
        c.close(); b.close()
    print("contrast failures: %d" % bad)
    return bad
CSP_WATCH = """() => { window.__csp = []; document.addEventListener('securitypolicyviolation', e => window.__csp.push(e.violatedDirective + ' ' + e.blockedURI)); }"""


def net(base, page):
    """Headers, CSP and network, through the local server that sends the vercel.json headers (not the production host).
    1. Every response carries each vercel.json header, for every resource type requested.
    2. No request leaves the local origin, through a first visit, all five orders played, the evidence panels opened.
    3. No securitypolicyviolation event fires.
    4. First-visit transfer: the files a fresh 1440 x 900 visit requests before any scroll, with CDP encodedDataLength
       (the local server sends files uncompressed, so this equals the raw size; the host compresses)."""
    import json
    from urllib.parse import urlparse
    want = {h["key"].lower(): h["value"] for h in json.load(open(os.path.join(os.path.dirname(__file__), "..", "vercel.json")))["headers"][0]["headers"]}
    origin = urlparse(base).netloc
    fails = 0
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        c = ctx(b, 1440, 900, False); p = c.new_page(); p.add_init_script("(" + CSP_WATCH + ")()")
        cdp = c.new_cdp_session(p); cdp.send("Network.enable")
        enc, urls, types, off, bad = {}, {}, {}, [], []
        cdp.on("Network.requestWillBeSent", lambda e: urls.__setitem__(e["requestId"], e["request"]["url"]))
        cdp.on("Network.loadingFinished", lambda e: enc.__setitem__(e["requestId"], e["encodedDataLength"]))
        def on_resp(r):
            u = urlparse(r.url)
            if u.scheme in ("data", "blob"): return
            if u.netloc != origin: off.append(r.url); return
            h = r.all_headers(); types.setdefault(r.request.resource_type, 0); types[r.request.resource_type] += 1
            miss = [k for k, v in want.items() if h.get(k) != v]
            if miss: bad.append((r.url, miss))
        p.on("response", on_resp)
        p.on("request", lambda r: off.append(r.url) if urlparse(r.url).scheme not in ("data", "blob") and urlparse(r.url).netloc != origin else None)
        p.goto("%s/%s" % (base, page)); settle(p, 2500)
        first = {urls[k]: v for k, v in enc.items()}
        tot = sum(first.values())
        print("first visit, before any scroll: %d requests, %.1f KB transferred (encodedDataLength, uncompressed local server)" % (len(first), tot / 1024))
        for u, v in sorted(first.items(), key=lambda kv: -kv[1]):
            print("  %7.1f KB  %s" % (v / 1024, urlparse(u).path))
        # exercise: every order, play a little, open every disclosure, the transcript and the evidence links' targets stay local
        for o in ORDERS:
            p.evaluate("o => { const r = document.querySelector('input[value=\"' + o + '\"]'); if (r) r.click(); }", o)
            settle(p, 1200); p.evaluate("() => { const b = document.getElementById('ex-play'); if (b) b.click(); }"); settle(p, 1500)
        p.evaluate("() => { document.querySelectorAll('details').forEach(d => d.open = true); scrollTo(0, document.body.scrollHeight); }"); settle(p, 1500)
        for path in ("favicon.svg", "og.png", "no-such-file"):  # types a headless visit does not request, and an error page
            r = c.request.get("%s/%s" % (base, path)); h = r.headers
            miss = [k for k, v in want.items() if h.get(k) != v]
            types["direct " + path + " " + str(r.status)] = 1
            if miss: bad.append((path, miss))
        csp = p.evaluate("() => window.__csp")
        print("resource types checked:", types)
        print("responses missing a vercel.json header:", len(bad), bad[:3])
        print("requests to another origin:", len(off), sorted(set(off))[:5])
        print("CSP violations:", len(csp), csp[:5])
        fails = len(bad) + len(off) + len(csp)
        c.close(); b.close()
    print("net failures: %d" % fails)
    return fails


PERF_OBS = """() => { window.__pf = {lcp: 0, cls: 0, long: [], ev: []};
  new PerformanceObserver(l => l.getEntries().forEach(e => window.__pf.lcp = e.startTime)).observe({type: 'largest-contentful-paint', buffered: true});
  new PerformanceObserver(l => l.getEntries().forEach(e => { if (!e.hadRecentInput) window.__pf.cls += e.value; })).observe({type: 'layout-shift', buffered: true});
  new PerformanceObserver(l => l.getEntries().forEach(e => window.__pf.long.push(e.duration))).observe({type: 'longtask', buffered: true});
  new PerformanceObserver(l => l.getEntries().forEach(e => window.__pf.ev.push([e.name, e.duration]))).observe({type: 'event', buffered: true, durationThreshold: 16}); }"""
FRAMES = """(ms) => new Promise(res => { const f = []; let last = performance.now(); const end = last + ms;
  const step = now => { f.push(now - last); last = now; if (now < end) requestAnimationFrame(step); else res(f); }; requestAnimationFrame(step); })"""


def perf(base, page, out=None):
    """Lab measurements of rendering and playback (not field Core Web Vitals). Runs one browser at a time.
    For each profile: page load (LCP, CLS, long tasks), hero playback, hero while scrolled away, Explorer playback,
    and the input delay of switching task. Layout and style counts come from CDP Performance.getMetrics."""
    import json
    rows = {}
    profiles = [("desktop 1440x900, no throttle", 1440, 900, False, 1), ("phone 390x844, CPU 4x slower", 390, 844, True, 4)]

    def metrics(cdp):
        return {m["name"]: m["value"] for m in cdp.send("Performance.getMetrics")["metrics"]}

    def window(p, cdp, ms):
        a = metrics(cdp)
        fr = p.evaluate(FRAMES, ms)
        z = metrics(cdp)
        fr = sorted(fr[1:])
        q = lambda k: fr[min(len(fr) - 1, int(k * len(fr)))] if fr else 0
        sec = ms / 1000
        return {"frames_per_s": round(len(fr) / sec, 1), "frame_p50_ms": round(q(0.5), 1), "frame_p95_ms": round(q(0.95), 1),
                "frames_over_50ms": sum(1 for x in fr if x > 50),
                "layouts_per_s": round((z["LayoutCount"] - a["LayoutCount"]) / sec, 1),
                "style_recalcs_per_s": round((z["RecalcStyleCount"] - a["RecalcStyleCount"]) / sec, 1),
                "layout_ms_per_s": round((z["LayoutDuration"] - a["LayoutDuration"]) * 1000 / sec, 1),
                "style_ms_per_s": round((z["RecalcStyleDuration"] - a["RecalcStyleDuration"]) * 1000 / sec, 1),
                "script_ms_per_s": round((z["ScriptDuration"] - a["ScriptDuration"]) * 1000 / sec, 1),
                "task_ms_per_s": round((z["TaskDuration"] - a["TaskDuration"]) * 1000 / sec, 1)}
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for name, w, h, phone, cpu in profiles:
            c = ctx(b, w, h, phone)
            p = c.new_page()
            cdp = c.new_cdp_session(p)
            cdp.send("Performance.enable")
            if cpu > 1:
                cdp.send("Emulation.setCPUThrottlingRate", {"rate": cpu})
            p.add_init_script(PERF_OBS.replace("() => {", "(() => {", 1) + ")();")
            p.goto("%s/%s" % (base, page))
            p.wait_for_timeout(3000)
            pf = p.evaluate("() => window.__pf")  # read before any scroll: a scroll ends the largest-contentful-paint search
            r = {"load (first 3 s, before any scroll)": {"lcp_ms": round(pf["lcp"]), "cls": round(pf["cls"], 4), "long_tasks": len(pf["long"]),
                 "longest_task_ms": round(max(pf["long"] or [0]))}}
            r["hero playing"] = window(p, cdp, 4000)
            p.evaluate("() => scrollTo(0, document.body.scrollHeight)")
            p.wait_for_timeout(300)
            r["hero off-screen (scrolled to the end)"] = window(p, cdp, 3000)
            p.evaluate("() => scrollTo(0, 0)")
            p.wait_for_timeout(300)
            if p.evaluate("() => /Pause/.test(document.getElementById('h-pp').textContent)"):
                p.click("#h-pp")
            to_explorer(p)
            p.wait_for_timeout(800)
            p.click("#ex-play")
            p.wait_for_timeout(300)
            r["explorer playing"] = window(p, cdp, 4000)
            p.click("#ex-play")
            pf0 = p.evaluate("() => window.__pf.ev.length")
            p.locator("#o-CLEAN_OR").check(force=True)
            p.wait_for_timeout(1200)
            pf = p.evaluate("() => window.__pf")
            r["task switch"] = {"slowest_input_ms": round(max([e[1] for e in pf["ev"][pf0:]] or [0]))}
            rows[name] = r
            c.close()
        b.close()
    for name, r in rows.items():
        print("==", name)
        for k, v in r.items():
            print("  %-38s %s" % (k, v))
    if out:
        with open(out, "w", encoding="utf-8") as f:
            json.dump(rows, f, indent=1)
    return rows


ROOMS_JS = """async () => {
  const out = {};
  for (const o of ['GUIDE_CT', 'COLLECT_LAB', 'CLEAN_OR', 'SURGICAL_ASSIST', 'HEART_ATTACK']) {
    const d = await (await fetch('data/' + o + '.json')).json();
    const fl = [...document.querySelectorAll('#h-svg .m-floor[data-room]')];
    let bad = 0, n = 0, first = null;
    for (let i = 0; i < d.r.length / 2; i++) {
      const x = d.r[2 * i], y = d.r[2 * i + 1], pt = new DOMPoint(x, y);
      let a = ''; for (const f of fl) if (f.isPointInFill(pt)) { a = f.dataset.room; break; }
      let b = ''; for (const f of fl) if (window.__inPolys(window.__floorPolys(f.getAttribute('d') || ''), x, y)) { b = f.dataset.room; break; }
      n++; if (a !== b) { bad++; if (!first) first = [i, x, y, a, b]; }
    }
    out[o] = {n, bad, first};
  }
  return out;
}"""


def rooms(base, page):
    """The room under the robot comes from a script polygon test (floorPolys and inPolys in app.js), not from the
    browser. For every recorded pose of all five runs, it must name the same room as the browser's isPointInFill on the
    same floor paths. The two functions are read from the served app.js, so the test runs the shipped code."""
    import urllib.request
    src = urllib.request.urlopen("%s/app.js" % base).read().decode("utf-8")
    code = src[src.index("function floorPolys"):src.index("function Stage(")]
    fails = 0
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        c = b.new_context(bypass_csp=True); p = c.new_page()
        p.goto("%s/%s" % (base, page), wait_until="networkidle")
        p.evaluate("(code) => { const f = new Function(code + '; return [floorPolys, inPolys];')(); window.__floorPolys = f[0]; window.__inPolys = f[1]; }", code)
        for o, r in p.evaluate(ROOMS_JS).items():
            print("%-15s %5d poses, %d disagree%s" % (o, r["n"], r["bad"], "" if not r["first"] else ", first " + str(r["first"])))
            fails += r["bad"] + (r["n"] == 0)
        b.close()
    print("rooms failures: %d" % fails)
    return fails


MONO_JS = r"""() => { document.querySelectorAll('main section').forEach(s => s.style.contentVisibility = 'visible');
  document.querySelectorAll('details').forEach(d => d.open = true);
  const all = document.getElementById('tx-all'); if (all && all.getAttribute('aria-pressed') !== 'true') all.click();
  const out = new Set(), w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = w.nextNode(); n; n = w.nextNode()) {
    const e = n.parentElement; if (!e || !n.data.trim()) continue;
    if (/^"?Geist Mono/.test(getComputedStyle(e).fontFamily)) for (const c of n.data) out.add(c);
  }
  for (const e of document.querySelectorAll('*')) for (const ps of ['::before', '::after']) {
    const cs = getComputedStyle(e, ps); if (cs.content === 'none' || !/^"?Geist Mono/.test(cs.fontFamily)) continue;
    if (/counter\(/.test(cs.content)) '0123456789'.split('').forEach(c => out.add(c)); else for (const c of cs.content.replace(/^"|"$/g, '')) out.add(c);
  }
  return [...out].join(''); }"""


def mono(base, page):
    """Every character the page sets in Geist Mono is in the Geist Mono file: all five runs loaded, every folded section
    open, every transcript entry shown (code, source links, times, milestone ids, step numbers)."""
    from fontTools.ttLib import TTFont
    cmap = set(TTFont(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "fonts", "geist-mono.woff2")).getBestCmap())
    seen = set()
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        p = b.new_page(viewport={"width": 1440, "height": 900})
        for o in ["GUIDE_CT", "COLLECT_LAB", "CLEAN_OR", "SURGICAL_ASSIST", "HEART_ATTACK"]:
            p.goto("%s/%s?order=%s&xt=0" % (base, page, o), wait_until="networkidle"); p.wait_for_timeout(800)
            seen |= set(p.evaluate(MONO_JS))
        b.close()
    miss = sorted(c for c in seen if ord(c) > 0x20 and ord(c) not in cmap)
    print("Geist Mono: %d characters set in it, %d missing%s" % (len(seen), len(miss), "" if not miss else ": " + " ".join("U+%04X" % ord(c) for c in miss)))
    print("mono failures: %d" % len(miss))
    return len(miss)


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "shots" and len(sys.argv) == 6:
        shots(*sys.argv[2:6])
    elif cmd == "sweep" and len(sys.argv) in (4, 5):
        # optional fifth argument: other sizes, e.g. 600x900,768x1024,1024x768 (below 1000 px wide runs as a touch device)
        extra = [tuple(int(v) for v in s.split("x")) for s in sys.argv[4].split(",")] if len(sys.argv) == 5 else None
        n = sweep(sys.argv[2], sys.argv[3], sizes=extra)
        print("sweep failures:", n)
        sys.exit(1 if n else 0)
    elif cmd == "touch" and len(sys.argv) == 4:
        n = touch(sys.argv[2], sys.argv[3])
        print("touch failures:", n)
        sys.exit(1 if n else 0)
    elif cmd == "loadrace" and len(sys.argv) == 4:
        n = loadrace(sys.argv[2], sys.argv[3])
        print("loadrace failures:", n)
        sys.exit(1 if n else 0)
    elif cmd in ("agree", "rooms", "mono", "firstvisit", "focusvis", "reflow", "targets", "net", "contrast") and len(sys.argv) == 4:
        sys.exit(1 if globals()[cmd](sys.argv[2], sys.argv[3]) else 0)
    elif cmd == "perf" and len(sys.argv) in (4, 5):
        perf(sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) == 5 else None)
    elif cmd == "picker" and len(sys.argv) == 4:
        n = picker(sys.argv[2], sys.argv[3])
        print("picker failures:", n)
        sys.exit(1 if n else 0)
    else:
        sys.exit(__doc__)
