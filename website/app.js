/* Sushruta site v2. No inline styles, no external requests.
   Replay data is fetched from data/<ORDER>.json on demand (same origin).
   One stage engine draws both the hero replay and the Mission Explorer.
   One playback schedule (Pace) maps viewing time to recorded time. It never changes
   a recorded time, an order or a position: it only decides how fast the recorded clock runs. */
(() => {
'use strict';
const root = document.documentElement;
root.classList.add('js');
const NS = 'http://www.w3.org/2000/svg';
const $ = id => document.getElementById(id);
const ready = fn => document.readyState === 'loading' ? document.addEventListener('DOMContentLoaded', fn) : fn();
const f1 = x => (Math.round(x * 10) / 10).toFixed(1);
/* on a phone the mission rows above carry each order's counts, time and distance, so the two full tables start folded */
ready(() => { const t = $('res-tables'); if (t && matchMedia('(max-width:760px)').matches) t.open = false; });
const STATUS = { a: 'achieved', s: 'simulated', k: 'skipped', f: 'failed' };
const REPORT = 'https://github.com/rdpujari/sushruta/blob/2486c98dc1ba30dedcc3c93242c1d1c911ec44d4/docs/example_reports/gazebo/';
const EDITED = 'Edited: the simulated lab values are not published.';

function svgEl(name, attrs, parent) {
  const e = document.createElementNS(NS, name);
  for (const k in attrs) e.setAttribute(k, attrs[k]);
  if (parent) parent.appendChild(e);
  return e;
}
function lastIndex(arr, t, idx) { // last element with time <= t
  let lo = 0, hi = arr.length - 1, ans = -1;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (arr[m][idx] <= t + 1e-6) { ans = m; lo = m + 1; } else hi = m - 1; }
  return ans;
}

/* data, one fetch per order */
const cache = {};
let dataBase = 'data/';
function load(order) {
  if (!cache[order]) {
    cache[order] = fetch(dataBase + order + '.json', { credentials: 'same-origin' })
      .then(r => { if (!r.ok) throw new Error(r.status); return r.json(); })
      .catch(e => { delete cache[order]; throw e; });
  }
  return cache[order];
}

/* the 3D view (3d/view3d.js), fetched once for the opening map and the Explorer; offered on desktop computers with a mouse */
let v3m;
const view3d = () => v3m || (v3m = import('./3d/view3d.js'));
const can3d = () => !!window.WebGLRenderingContext && matchMedia('(min-width:960px) and (pointer:fine)').matches;

/* ------------------------------------------------------------ playback schedule */
const LINGER = 14;   // a line stays on screen for up to 14 s of recorded time
const BASE = 24;     // recorded seconds per second between events
const FLOOR = 1;     // while the robot moves, never slower than real time; below that the clock holds instead
const readSecs = text => Math.max(1.8, text.trim().split(/\s+/).length / 3.2 + 0.5);
function lineAtT(d, t) { const i = lastIndex(d.d, t, 0); return i >= 0 && t - d.d[i][0] < LINGER ? i : -1; }

function Pace(d) {
  const dur = d.dur, dl = d.d, win = [], holds = [];
  dl.forEach((l, j) => {
    const nxt = j + 1 < dl.length ? dl[j + 1][0] : Infinity;
    const t1 = Math.min(nxt, l[0] + LINGER, dur), g = Math.max(0, t1 - l[0]), R = readSecs(l[2]);
    if (g / R >= FLOOR) win.push([l[0], t1, R]);
    else { if (g > 0) win.push([l[0], t1, g / FLOOR]); holds.push([l[0], R - g / FLOOR, j]); }
  });
  /* a long wait with nobody speaking: at least 2.5 s on screen */
  stopSpans(d).forEach(sp => {
    if (sp.t1 - sp.t0 >= 10 && !dl.some(l => l[0] >= sp.t0 && l[0] <= sp.t1)) win.push([sp.t0, sp.t1, 2.5]);
  });
  const bp = new Set([0, dur]);
  win.forEach(x => { bp.add(x[0]); bp.add(x[1]); });
  holds.forEach(h => bp.add(h[0]));
  const pts = [...bp].filter(x => x >= 0 && x <= dur).sort((a, b) => a - b);
  const segs = [];
  let w = 0;
  pts.forEach((a, i) => {
    holds.filter(h => h[0] === a).forEach(h => { segs.push({ w0: w, w1: w + h[1], t0: a, t1: a, r: 0, line: h[2] }); w += h[1]; });
    if (i + 1 < pts.length) {
      const b = pts[i + 1];
      let r = BASE;
      win.forEach(x => { if (x[1] > x[0] && x[0] <= a + 1e-9 && b <= x[1] + 1e-9) r = Math.min(r, (x[1] - x[0]) / x[2]); });
      r = Math.max(FLOOR, Math.min(BASE, r));
      if (b > a) { segs.push({ w0: w, w1: w + (b - a) / r, t0: a, t1: b, r: r, line: -1 }); w += (b - a) / r; }
    }
  });
  const total = w;
  function seg(wv) {
    let lo = 0, hi = segs.length - 1;
    while (lo < hi) { const m = (lo + hi + 1) >> 1; if (segs[m].w0 <= wv) lo = m; else hi = m - 1; }
    return segs[lo];
  }
  function at(wv) {
    wv = Math.max(0, Math.min(total, wv));
    const s = seg(wv);
    if (s.r === 0) return { t: s.t0, rate: 0, line: s.line };
    const t = Math.min(s.t1, s.t0 + (wv - s.w0) * s.r);
    return { t: t, rate: s.r, line: lineAtT(d, t) };
  }
  function wAt(t) { // first viewing time at which the recorded clock shows t (before any hold at t)
    for (const s of segs) if (t <= s.t1 + 1e-9 && t >= s.t0 - 1e-9) return s.r === 0 ? s.w0 : s.w0 + (t - s.t0) / s.r;
    return total;
  }
  function wAtLine(j) { const h = segs.find(s => s.r === 0 && s.line === j); return h ? h.w0 : wAt(dl[j][0]); }
  return { total: total, at: at, wAt: wAt, wAtLine: wAtLine, segs: segs };
}

/* ---------------------------------------------------------------- the stage */
/* floor outlines are written as M x y, then relative l pairs, then z (tools/make_model.py) */
function floorPolys(d) {
  const out = []; let cur = null, x = 0, y = 0, cmd = '';
  const tok = d.match(/[MmLlZz]|-?\d*\.?\d+(?:e-?\d+)?/g) || [];
  for (let i = 0; i < tok.length;) {
    const c = tok[i];
    if (/[A-Za-z]/.test(c)) { cmd = c; i++; if (cmd === 'z' || cmd === 'Z') { cur = null; } continue; }
    const a = +tok[i], b = +tok[i + 1]; i += 2;
    if (cmd === 'M' || cmd === 'm') { x = cmd === 'M' || !cur ? a : x + a; y = cmd === 'M' || !cur ? b : y + b; cur = [x, y]; out.push(cur); cmd = cmd === 'M' ? 'L' : 'l'; }
    else { x = cmd === 'L' ? a : x + a; y = cmd === 'L' ? b : y + b; if (!cur) { cur = []; out.push(cur); } cur.push(x, y); }
  }
  return out;
}
/* nonzero winding over all subpaths, the SVG default fill rule */
function inPolys(polys, px, py) {
  let wn = 0;
  for (const q of polys) {
    const n = q.length / 2;
    for (let i = 0; i < n; i++) {
      const x1 = q[2 * i], y1 = q[2 * i + 1], j = (i + 1) % n, x2 = q[2 * j], y2 = q[2 * j + 1];
      const side = (x2 - x1) * (py - y1) - (px - x1) * (y2 - y1);
      /* a point on an outline counts as inside, as it does for isPointInFill */
      if (Math.abs(side) < 1e-6 && px >= Math.min(x1, x2) && px <= Math.max(x1, x2) && py >= Math.min(y1, y2) && py <= Math.max(y1, y2)) return true;
      if (y1 <= py) { if (y2 > py && side > 0) wn++; } else if (y2 <= py && side < 0) wn--;
    }
  }
  return wn !== 0;
}
function Stage(svg, rot) {
  const mq = matchMedia('(max-width:760px)');
  /* a model stage has a .stage-top group above its walls: the route stays on the floor (under the walls), the robot,
     stops and milestones draw on top so walls never hide them. Floors with data-room light up when the robot is inside. */
  const top = svg.querySelector('.stage-top') || rot;
  const floors = Array.from(svg.querySelectorAll('.m-floor[data-room]'));
  /* each floor as polygons in its own (plan) units, parsed once: a frame tests the robot against them in script, so
     drawing never asks the browser for geometry (isPointInFill forced a second layout on every frame) */
  floors.forEach(f => { f._poly = floorPolys(f.getAttribute('d') || ''); });
  const roomLabs = Array.from(svg.querySelectorAll('.m-lab[data-room]'));
  const allLabs = Array.from(svg.querySelectorAll('.m-lab, .m-elab'));
  const inv = top.dataset ? top.dataset.inv : '';  /* undoes the floor transform, so text in the top layer stands upright */
  const ghost = svgEl('path', { class: 'ghost' }, rot);
  const trail = svgEl('path', { class: 'trail' }, rot);
  const active = svgEl('path', { class: 'active' }, rot);
  const stopG = svgEl('g', { class: 'stops' }, top);
  const marks = svgEl('g', { class: 'marks' }, top);
  const doorsG = svgEl('g', { class: 'doors-mk' }, top);
  const robot = svgEl('g', { class: 'robot' }, top);
  const rbHalo = svgEl('circle', { class: 'halo', r: 1 }, robot);
  const rbBody = svgEl('rect', {}, robot);
  const rbHead = svgEl('path', {}, robot);
  const stopBox = svgEl('rect', { class: 'stopbox' }, stopG);
  stopBox.classList.add('off');
  /* data-pin: an ID3+ callout rises from the robot to a square and a label, drawn upright in the svg's own frame */
  const pin = 'pin' in svg.dataset ? svgEl('g', { class: 'pin', 'aria-hidden': 'true' }, svg) : null;
  let pinLineO, pinLine, pinSq, pinT1, pinT2, pinT3, pinBg;
  if (pin) {
    pinBg = svgEl('rect', { class: 'pin-b' }, pin);  /* a black plate under the label: it reads on any floor or wall */
    pinLineO = svgEl('path', { class: 'pin-o' }, pin);  /* dark outline under the white leader: 3:1 on both floors */
    pinLine = svgEl('path', { class: 'pin-l' }, pin); pinSq = svgEl('rect', { class: 'pin-s' }, pin);
    const tx = svgEl('text', { class: 'pin-t' }, pin); pinT1 = svgEl('tspan', { class: 'pin-n' }, tx); pinT2 = svgEl('tspan', { class: 'pin-v', dx: 8 }, tx);
    pinT3 = svgEl('tspan', { class: 'pin-r' }, tx);  /* second line: the room the robot is in (model stages only) */
    pinT1.textContent = 'Sushruta';
  }
  /* placePin runs every frame. Everything it needs from the layout is measured once per layout() (svg-relative, so a
     scroll does not change it) or once per new text, so a frame only writes attributes and never forces a layout. */
  function placePin(stopped) {
    const G = S.pg; if (!G) return;
    const u = S.u, rx = S.rx, ry = S.ry;
    const p = new DOMPoint(rx, ry).matrixTransform(G.m2s), tl = G.tl, br = G.br;
    const q = 9 * u, l2 = S.hereName ? 17 * u : 0;
    const room = p.y - tl.y - 22 * u - l2, below = room < 24 * u;  /* no room above: hang the callout below the robot */
    const L = below ? -Math.min(70 * u, br.y - p.y - 24 * u - l2) : Math.min(70 * u, room), left = p.x + 150 * u > br.x;
    const tx = pinT1.parentNode;
    if (pinT2.textContent !== stopped) pinT2.textContent = stopped;
    if (pinT3.textContent !== (S.hereName || '')) pinT3.textContent = S.hereName || '';
    const ld = 'M' + p.x.toFixed(1) + ' ' + (p.y + (below ? 12 : -12) * u).toFixed(1) + 'V' + (p.y - L).toFixed(1);
    pinLineO.setAttribute('d', ld); pinLine.setAttribute('d', ld);
    pinSq.setAttribute('x', p.x - q / 2); pinSq.setAttribute('y', below ? p.y - L : p.y - L - q); pinSq.setAttribute('width', q); pinSq.setAttribute('height', q);
    let x = left ? p.x - q : p.x + q;
    const y = below ? p.y - L + 15 * u : p.y - L - 1.5 * u - l2;
    tx.setAttribute('font-size', 14 * u); tx.setAttribute('stroke-width', (4 * u).toFixed(2));
    tx.setAttribute('text-anchor', left ? 'end' : 'start');
    pinT3.setAttribute('dy', l2 ? 17 * u : 0);
    /* the text's box relative to its anchor, measured once for each text and side */
    const key = stopped + '|' + pinT3.textContent + '|' + left;
    let b = G.tw.get(key);
    if (!b) {
      tx.setAttribute('x', x); tx.setAttribute('y', y); pinT3.setAttribute('x', x);
      const bb = tx.getBBox(); b = { dx: bb.x - x, dy: bb.y - y, w: bb.width, h: bb.height }; G.tw.set(key, b);
    }
    const pad = 4 * u;  /* nudge back inside if a long label still crosses a side */
    if (x + b.dx < tl.x + pad) x += tl.x + pad - (x + b.dx);
    else if (x + b.dx + b.w > br.x - pad) x -= x + b.dx + b.w - br.x + pad;
    tx.setAttribute('x', x); tx.setAttribute('y', y); pinT3.setAttribute('x', x);
    const px_ = 5 * u, py_ = 3 * u;
    pinBg.setAttribute('x', (x + b.dx - px_).toFixed(1)); pinBg.setAttribute('y', (y + b.dy - py_).toFixed(1));
    pinBg.setAttribute('width', (b.w + 2 * px_).toFixed(1)); pinBg.setAttribute('height', (b.h + 2 * py_).toFixed(1));
    /* a room name under the callout gives way to it */
    if (allLabs.length) {
      const k = 3 * u, pr = { l: x + b.dx, r: x + b.dx + b.w, t: y + b.dy, b: y + b.dy + b.h };
      const y0 = p.y + (below ? 12 : -12) * u, y1 = p.y - L, lr = { l: p.x - u, r: p.x + u, t: Math.min(y0, y1), b: Math.max(y0, y1) };
      const hit = (a, c) => a.l - k < c.r && a.r + k > c.l && a.t - k < c.b && a.b + k > c.t;
      allLabs.forEach(l => {
        const shown = !l.classList.contains('crowd') && !(S.small && (l.classList.contains('m-elab') || !l.classList.contains('here')));
        let r = shown && G.lab.get(l);
        if (shown && !r) { const bb = l.getBBox(); r = { l: bb.x, r: bb.x + bb.width, t: bb.y, b: bb.y + bb.height }; if (bb.width) G.lab.set(l, r); }
        const y_ = !!(shown && r && r.r > r.l && (hit(r, pr) || hit(r, lr)));
        if (l.classList.contains('yield') !== y_) l.classList.toggle('yield', y_);
      });
    }
  }

  const S = { d: null, groups: [], doors: {}, u: 2, t: 0 };

  function orient() {
    /* data-vb / data-vbp give a stage its desktop and phone frames */
    const f = mq.matches ? svg.dataset.vbp || svg.dataset.vb : svg.dataset.vb;
    if (f) svg.setAttribute('viewBox', f);
  }
  /* of two touching names, the room the robot is in keeps its name; otherwise the one placed smaller gives way */
  function crowd() {
    roomLabs.forEach(l => l.classList.remove('crowd'));
    (S.pairs || []).forEach(([a, b]) => {
      const lose = a.classList.contains('here') ? b : b.classList.contains('here') ? a : +a.dataset.fs < +b.dataset.fs ? a : b;
      lose.classList.add('crowd');
    });
  }
  function layout() {
    orient();
    const m = svg.getScreenCTM();
    const u = S.u = m && m.a > 0.01 ? 1 / Math.hypot(m.a, m.b) : 2;
    /* on the model the robot is the one round thing on a plan of squares: a dark disc on a white rim, its heading in the accent */
    const md = svg.classList.contains('model'), rb = md ? 7 : 10;
    rbBody.setAttribute('x', -rb * u); rbBody.setAttribute('y', -rb * u); rbBody.setAttribute('width', 2 * rb * u); rbBody.setAttribute('height', 2 * rb * u);
    if (md) { rbBody.setAttribute('rx', rb * u); rbBody.setAttribute('ry', rb * u); }
    rbHead.setAttribute('d', md ? 'M' + (4 * u) + ' 0H' + (24 * u) : 'M0 0H' + (32 * u));
    rbHalo.setAttribute('r', (md ? 13 : 26) * u);
    const sb = 44 * u;
    stopBox.setAttribute('x', -sb / 2); stopBox.setAttribute('y', -sb / 2); stopBox.setAttribute('width', sb); stopBox.setAttribute('height', sb);
    if (allLabs.length) {
      /* a phone-sized stage keeps the whole plan in view and names only the room the robot is in, at a readable size;
         elsewhere names keep their placed size unless that would read smaller than 10.5 px */
      const small = svg.getBoundingClientRect().width < 600;
      svg.classList.toggle('m-small', small);
      roomLabs.forEach(l => {
        if (!l.dataset.fs) l.dataset.fs = l.getAttribute('font-size') || 30;
        l.setAttribute("font-size", (small ? 13 * u : Math.max(+l.dataset.fs, 12 * u)).toFixed(1));
      });
      svg.querySelectorAll('.m-elab').forEach(l => {  /* equipment names: same 10.5 px floor (hidden on small stages) */
        if (!l.dataset.fs) l.dataset.fs = l.getAttribute('font-size') || 17;
        l.setAttribute('font-size', Math.max(+l.dataset.fs, 10.5 * u).toFixed(1));
      });
      /* names grown to the minimum size can touch a neighbour: note each touching pair once per layout */
      S.pairs = [];
      if (!small) {
        roomLabs.forEach(l => l.classList.remove('crowd'));  /* a hidden name measures as empty */
        const r = roomLabs.map(l => l.getBoundingClientRect()), g = 2;
        for (let i = 0; i < r.length; i++) for (let j = i + 1; j < r.length; j++)
          if (r[i].left < r[j].right + g && r[j].left < r[i].right + g && r[i].top < r[j].bottom + g && r[j].top < r[i].bottom + g) S.pairs.push([roomLabs[i], roomLabs[j]]);
      }
      crowd();
    }
    S.small = !!(allLabs.length && svg.classList.contains('m-small'));
    if (pin) {
      /* the callout's frame, svg-relative: the robot layer to svg units, and the visible stage below the stage tag */
      const tm = top.getScreenCTM();
      if (m && tm && m.a > 0.01) {
        const mi = m.inverse(), box = svg.parentNode.getBoundingClientRect();
        const tag = svg.parentNode.querySelector('.stage-tag'), tb = tag && tag.getBoundingClientRect();
        const tl = new DOMPoint(box.left, tb && tb.height && tb.top < box.top + box.height / 3 ? Math.max(box.top, tb.bottom + 2) : box.top).matrixTransform(mi);
        const br = new DOMPoint(box.right, box.bottom).matrixTransform(mi);
        S.pg = { m2s: mi.multiply(tm), tl: tl, br: br, tw: new Map(), lab: new Map() };
      } else S.pg = null;
    }
    placeMarks();
    placeDoors();
    if (S.d) draw(S.t);
  }

  function setData(d) {
    S.d = d; S.t = 0;
    const r = d.r, n = r.length / 2;
    S.n = n;
    ghost.setAttribute('d', 'M' + Array.from({ length: n }, (_, i) => r[2 * i] + ' ' + r[2 * i + 1]).join('L'));
    S.groups = []; marks.replaceChildren();
    const by = {};
    d.m.forEach((m, i) => {
      const key = m[1] + ':' + Math.round(m[4] / 40) + ',' + Math.round(m[5] / 40);
      if (!by[key]) { by[key] = { status: m[1], x: m[4], y: m[5], items: [] }; S.groups.push(by[key]); }
      by[key].items.push(i);
    });
    S.groups.sort((a, b) => d.m[a.items[0]][3] - d.m[b.items[0]][3]);
    S.groups.forEach(g => {
      g.node = svgEl('g', {}, marks);
      g.sq = svgEl('rect', { class: { a: 'ms-a', s: 'ms-s', k: 'ms-k', f: 'ms-f' }[g.status] }, g.node);
      if (g.status === 'f') g.x2 = svgEl('path', { class: 'ms-x' }, g.node);
      g.cnt = svgEl('text', { class: 'mcnt' }, g.node);
      g.node.classList.add('off');
    });
    doorsG.replaceChildren(); S.doors = {};
    for (const id in (d.dp || {})) {
      S.doors[id] = { p: d.dp[id], node: svgEl('path', { class: 'doormk' }, doorsG) };
      S.doors[id].node.classList.add('off');
    }
    layout();
  }
  function placeMarks() {
    if (!S.d) return;
    const u = S.u, sz = 12 * u, step = sz * 1.45, placed = [];
    S.groups.forEach(g => {
      let x = g.x;
      while (placed.some(q => Math.abs(q[0] - x) < step && Math.abs(q[1] - g.y) < step)) x += step;
      placed.push([x, g.y]); g.px = x;
      const h = (g.status === 'a' ? sz : sz * 0.9) / 2;
      g.sq.setAttribute('x', x - h); g.sq.setAttribute('y', g.y - h); g.sq.setAttribute('width', h * 2); g.sq.setAttribute('height', h * 2);
      if (g.x2) g.x2.setAttribute('d', 'M' + (x - h * 0.5) + ' ' + (g.y - h * 0.5) + 'L' + (x + h * 0.5) + ' ' + (g.y + h * 0.5) + 'M' + (x + h * 0.5) + ' ' + (g.y - h * 0.5) + 'L' + (x - h * 0.5) + ' ' + (g.y + h * 0.5));
      const fs = 7.7 * u, o = h + 1.5 * u;
      const bx = x + o, by = g.y - o + fs * 0.7;
      g.cnt.setAttribute('x', bx); g.cnt.setAttribute('y', by);
      g.cnt.setAttribute('font-size', fs); g.cnt.setAttribute('stroke-width', 2.5 * u);
      if (inv) g.cnt.setAttribute('transform', 'translate(' + bx + ' ' + by + ') ' + inv + ' translate(' + -bx + ' ' + -by + ')');
    });
  }
  function placeDoors() {
    const k = 10 * S.u;
    for (const id in S.doors) {
      const x = S.doors[id].p[0], y = S.doors[id].p[1];
      S.doors[id].node.setAttribute('d', 'M' + (x - k) + ' ' + y + 'H' + (x + k) + 'M' + x + ' ' + (y - k) + 'V' + (y + k));
    }
  }
  function pos(t) {
    const d = S.d, r = d.r, a = d.a, n = S.n;
    if (n < 2) return [r[0], r[1], a[0], 0];
    const i = Math.min(Math.max(t / d.dt, 0), n - 1), k = Math.min(Math.floor(i), n - 2), f = i - k;
    return [r[2 * k] + f * (r[2 * k + 2] - r[2 * k]), r[2 * k + 1] + f * (r[2 * k + 3] - r[2 * k + 1]), a[k] + f * (a[k + 1] - a[k]), k];
  }
  function draw(t) {
    const d = S.d; if (!d) return null;
    t = Math.max(0, Math.min(d.dur, t)); S.t = t;
    const p0 = pos(t), x = p0[0], y = p0[1], ang = p0[2], k = p0[3], r = d.r;
    let p = 'M' + r[0] + ' ' + r[1];
    for (let i = 1; i <= k; i++) p += 'L' + r[2 * i] + ' ' + r[2 * i + 1];
    trail.setAttribute('d', p + 'L' + x.toFixed(1) + ' ' + y.toFixed(1));
    /* the active leg: from the end of the last stop (or the start) to now */
    let w0 = 0;
    for (const w of d.w) if (w[1] <= t) w0 = w[1];
    const k0 = Math.min(k, Math.floor(w0 / d.dt));
    let pa = 'M' + r[2 * k0] + ' ' + r[2 * k0 + 1];
    for (let i = k0 + 1; i <= k; i++) pa += 'L' + r[2 * i] + ' ' + r[2 * i + 1];
    active.setAttribute('d', pa + 'L' + x.toFixed(1) + ' ' + y.toFixed(1));
    if (floors.length) {
      let here = '';
      for (const f of floors) if (inPolys(f._poly, x, y)) { here = f.dataset.room; break; }
      if (here !== S.here) {
        S.here = here;
        const f = floors.find(q => q.dataset.room === here); S.hereName = f ? f.dataset.name : '';
        floors.forEach(f => f.classList.toggle('here', f.dataset.room === here));
        roomLabs.forEach(l => l.classList.toggle('here', l.dataset.room === here));
        crowd();
      }
    }
    robot.setAttribute('transform', 'translate(' + x.toFixed(1) + ' ' + y.toFixed(1) + ') rotate(' + (ang * 180 / Math.PI).toFixed(1) + ')');
    S.rx = x; S.ry = y;
    S.groups.forEach(g => {
      const nOk = g.items.filter(i => d.m[i][3] <= t + 1e-6).length;
      g.node.classList.toggle('off', nOk === 0);
      g.cnt.textContent = g.items.length > 1 ? nOk : '';
    });
    for (const id in S.doors) S.doors[id].node.classList.add('off');
    const kk = lastIndex(d.k, t, 0);
    for (let i = kk; i >= 0 && t - d.k[i][0] < 6; i--) if (S.doors[d.k[i][1]]) S.doors[d.k[i][1]].node.classList.remove('off');
    const si = d.w.findIndex(w => w[0] <= t && t <= w[1]);
    stopBox.classList.toggle('off', si < 0);
    if (si >= 0) stopBox.setAttribute('transform', 'translate(' + x.toFixed(1) + ' ' + y.toFixed(1) + ')');
    if (pin) placePin(si >= 0 ? 'stopped ' + Math.max(1, Math.round(t - d.w[si][0])) + ' s' : (t <= 0 ? 'at the start' : 'moving'));
    return { x: x, y: y, stop: si };
  }
  if ('ResizeObserver' in window) new ResizeObserver(() => { layout(); }).observe(svg); else addEventListener('resize', layout);
  if (document.fonts && document.fonts.ready) document.fonts.ready.then(() => layout());  /* text widths change once the fonts are in */
  mq.addEventListener('change', layout);
  return { setData: setData, draw: draw, layout: layout, room: () => S.hereName || '' };
}

function intentAt(d, t) { const i = lastIndex(d.i, t, 0); return i >= 0 ? d.i[i][1] : ''; }
function stopText(d, t, si) {
  if (si < 0) return '';
  return 'Stopped ' + Math.max(1, Math.round(t - d.w[si][0])) + ' s';
}
/* consecutive stops that share an intent become one span */
function stopSpans(d) {
  const out = [];
  d.w.forEach((w, i) => {
    const it = intentAt(d, (w[0] + w[1]) / 2), last = out[out.length - 1];
    if (last && last.intent === it) { last.t1 = w[1]; last.n++; last.idx.push(i); }
    else out.push({ t0: w[0], t1: w[1], n: 1, intent: it, idx: [i] });
  });
  return out;
}
function cap1(s) { return s.charAt(0).toUpperCase() + s.slice(1); }
function lineNode(l, cls) {
  const sp = document.createElement('span'), b = document.createElement('b');
  if (cls) sp.className = cls;
  b.textContent = cap1(l[1]);
  sp.append(b, l[2]);
  if (l[3] === 1) { const e = document.createElement('i'); e.className = 'ed'; e.textContent = EDITED; sp.append(' ', e); }
  return sp;
}
/* the current line, with the line before it above it when that one was spoken shortly before */
function setSub(el, d, t, line) {
  const past = line < 0 ? lastIndex(d.d, t, 0) : -1;
  const key = line + ':' + past;
  if (el.dataset.k === key) return false;
  el.dataset.k = key;
  el.replaceChildren();
  if (line >= 0) {
    const prev = line - 1;
    if (prev >= 0 && d.d[line][0] - d.d[prev][0] < 12) el.appendChild(lineNode(d.d[prev], 'prev'));
    el.appendChild(lineNode(d.d[line], 'cur'));
  } else if (past >= 0) {
    /* nobody is speaking: the last recorded line stays, dimmed and marked with its recorded time, so it never reads as current */
    const at = document.createElement('span'); at.className = 'at'; at.textContent = 'Last line, at ' + f1(d.d[past][0]) + ' s';
    const n = lineNode(d.d[past], 'past'); n.prepend(at); el.appendChild(n);
  }
  return true;
}
function rateText(rate, fixed) {
  if (fixed) return 'Playback ' + fixed + 'x';
  if (rate === 0) return 'Held for reading, recorded clock stopped';
  return rate >= BASE - 0.01 ? 'Playback ' + BASE + 'x' : 'Reading pace, ' + (rate < 10 ? rate.toFixed(1) : Math.round(rate)) + 'x';
}

ready(() => {
  /* printing opens every folded section, so a printout has all the text; the page folds them back afterwards */
  let folded = [];
  addEventListener('beforeprint', () => { root.classList.add('pr'); folded = [...document.querySelectorAll('details:not([open])')]; folded.forEach(d => { d.open = true; }); });
  addEventListener('afterprint', () => { folded.forEach(d => { d.open = false; }); folded = []; root.classList.remove('pr'); });
  /* wide screens have room beside the drawing and under the headings: these two sections start open there */
  if (matchMedia('(min-width:1100px)').matches) document.querySelectorAll('details[data-wide]').forEach(d => { d.open = true; });
  /* menu */
  const btn = document.querySelector('.menu-btn');
  const nav = $('site-nav');
  if (btn && nav) {
    const set = open => { nav.classList.toggle('open', open); btn.setAttribute('aria-expanded', String(open)); btn.textContent = open ? 'Close' : 'Menu'; };
    btn.addEventListener('click', () => set(!nav.classList.contains('open')));
    nav.addEventListener('click', e => { if (e.target.closest('a')) set(false); });
    document.addEventListener('keydown', e => { if (e.key === 'Escape' && nav.classList.contains('open')) { set(false); btn.focus(); } });
  }

  /* the header leaves while reading down and comes back on the way up; the menu marks the section on screen */
  const top = document.querySelector('.top');
  let lastY = scrollY;
  addEventListener('scroll', () => {
    const y = Math.max(0, scrollY);
    if (Math.abs(y - lastY) < 8) return;
    top.classList.toggle('away', y > lastY && y > 160 && !top.matches(':focus-within')); lastY = y;
  }, { passive: true });
  top.addEventListener('focusin', () => top.classList.remove('away'));
  if (nav && 'IntersectionObserver' in window) {
    const spy = new IntersectionObserver(es => es.forEach(e => {
      const a = nav.querySelector('a[href="#' + e.target.id + '"]');
      if (e.isIntersecting) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    }), { rootMargin: '-35% 0px -64% 0px' });
    nav.querySelectorAll('a[href^="#"]').forEach(a => { const s = $(a.hash.slice(1)); if (s) spy.observe(s); });
    const fill = new IntersectionObserver(es => es.forEach(e => { if (e.isIntersecting) { e.target.classList.add('in'); fill.unobserve(e.target); } }));
    document.querySelectorAll('.units').forEach(u => fill.observe(u));
  }
  /* pointing at a connection leaves only its own parts of the system drawing at full strength */
  const sys = document.querySelector('.sysdiag');
  document.querySelectorAll('.conn li').forEach((li, i) => {
    const parts = sys.querySelectorAll('.c' + (i + 1));
    ['pointerenter', 'pointerleave'].forEach((t, off) => li.addEventListener(t, () => { sys.classList.toggle('pick', !off); parts.forEach(n => n.classList.toggle('hit', !off)); }));
  });
  /* one copy button per command; the comment lines are not copied */
  if (navigator.clipboard) document.querySelectorAll('.cmd').forEach(c => {
    const text = [...c.childNodes].filter(n => n.nodeType === 3).map(n => n.data).join('').trim();
    const b = document.createElement('button'); b.type = 'button'; b.className = 'cp'; b.textContent = 'Copy'; b.setAttribute('aria-label', 'Copy: ' + text);
    const say = t => { b.textContent = t; clearTimeout(b.t); b.t = setTimeout(() => { b.textContent = 'Copy'; }, 1800); };
    b.addEventListener('click', () => navigator.clipboard.writeText(text).then(() => say('Copied'), () => say('Not copied')));
    c.prepend(b);
  });

  const baseEl = document.querySelector('[data-base]');
  if (baseEl) dataBase = baseEl.dataset.base;
  const q = new URLSearchParams(location.search);
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const fixedPace = q.get('pace') === 'fixed';
  const MAXDT = 0.1; // a background tab must not skip a hold

  /* the page carries one copy of the floor model, in the hero; an svg with data-model gets a clone of it */
  document.querySelectorAll('svg[data-model]').forEach(sv => {
    const src = $(sv.dataset.model), pre = sv.id.replace(/-svg$/, '');
    if (!src || sv.querySelector('.m-floors')) return;
    src.querySelectorAll(':scope > .m-floors, :scope > [id$="-rot"], :scope > .m-body, :scope > .stage-top, :scope > .m-labels').forEach(n => {
      const c = n.cloneNode(true); if (c.id) c.id = pre + '-rot'; sv.appendChild(c);
    });
  });

  /* ------------------------------------------------------------ hero replay */
  /* The hero plays a recorded excerpt (data-from to data-to on the section) at reading pace and lights the step of the
     story (li[data-t0][data-t1]) that the recorded time is in. The whole run is in the Mission Explorer. */
  const hs = $('h-svg');
  if (hs) {
    const stage = Stage(hs, $('h-rot'));
    const sec = hs.closest('section');
    const el = { clock: $('h-clock'), rate: $('h-rate'), pp: $('h-pp') };
    const beats = Array.from(sec.querySelectorAll('.beats li[data-t0]'));
    beats.forEach(b => {  /* each step's progress rule, made here: without the script it would show nothing */
      const s = svgEl('svg', { class: 'bb', 'aria-hidden': 'true', focusable: 'false', width: '100%', height: 4 });
      svgEl('line', { class: 'bb-0', x1: 0, x2: '100%', y1: 2, y2: 2 }, s); svgEl('line', { class: 'bb-1', x1: 0, x2: '0%', y1: 2, y2: 2 }, s);
      b.prepend(s);
      /* each step's name becomes a button that plays the excerpt from that step */
      const name = b.querySelector('b');
      if (name) {
        const bt = document.createElement('button');
        bt.type = 'button'; bt.className = 'bt';
        bt.setAttribute('aria-label', 'Play from step ' + (beats.indexOf(b) + 1) + ': ' + name.textContent);
        name.replaceWith(bt); bt.appendChild(name);
      }
    });
    /* the step that is playing, set large beside the model: a copy for the eye only, the list keeps the words for
       screen readers. The robot's recorded line is set as a quotation; the summaries say they are summaries. */
    const voice = $('h-voice'), live = voice && voice.querySelector('.v-live');
    const vL = live && live.querySelector('.v-l'), vT = live && live.querySelector('.v-t'), vS = live && live.querySelector('.v-s');
    const fill = (box, b) => {
      const q = b.querySelector('q'), sp = q || b.querySelector('span'), src = b.querySelector('i');
      box.querySelector('.v-l').textContent = (beats.indexOf(b) + 1) + ' ' + b.querySelector('b').textContent;
      box.querySelector('.v-t').textContent = q ? '“' + q.textContent + '”' : (sp ? sp.textContent : '');
      box.querySelector('.v-s').textContent = src ? src.textContent : '';
      box.classList.toggle('v-q', !!q);
    };
    /* every step is also set, invisible, in the same cell: the block is as tall as the longest step at any width,
       so the bar below never moves and no fixed reserve is needed */
    if (live) beats.forEach(b => { const s = live.cloneNode(true); s.className = 'v-sz'; fill(s, b); voice.appendChild(s); });
    let vOn = null;
    const setVoice = b => {
      if (!voice || b === vOn) return; vOn = b;
      if (!b) { voice.classList.remove('on'); return; }
      fill(live, b); voice.classList.add('on');
      if (film.on) film.said(live);
    };
    const H = { w: 0, t: 0, line: -1, rate: BASE, playing: false, last: 0, raf: 0, d: null, P: null, t0: 0, t1: 0, w0: 0, w1: 0 };
    /* wide screens with a mouse and WebGL: scrolling plays the excerpt and moves the camera (wide.js). Decided before the first
       paint, so nothing moves later. A held time, reduced motion or data saving keeps the replay with its buttons. */
    const film = { on: false };
    if (can3d() && innerWidth >= 1100 && innerHeight >= 640 && !reduce && !fixedPace && !q.get('t') && !(navigator.connection && navigator.connection.saveData) && document.createElement('canvas').getContext('webgl2')) {
      film.on = true; film.go = film.said = () => {}; sec.classList.add('film');
    }
    const wOf = t => fixedPace ? t / BASE : H.P.wAt(t);
    const paint = () => {
      const d = H.d; stage.draw(H.t); if (H.v) H.v.draw(d, H.t);
      el.clock.textContent = f1(H.t) + ' s';
      const rt = H.playing ? rateText(H.rate, fixedPace ? BASE : 0) : 'Paused';
      if (el.rate.textContent !== rt) el.rate.textContent = rt;
      beats.forEach(b => {  /* each step's top rule fills as its part of the excerpt plays: the steps are the timeline */
        const a = +b.dataset.t0, z = +b.dataset.t1;
        const pl = b.querySelector('.bb-1'); if (pl) pl.setAttribute('x2', (Math.max(0, Math.min(1, (H.t - a) / (z - a))) * 100).toFixed(1) + '%');
        const on = H.t >= +b.dataset.t0 - 1e-6 && (H.t < +b.dataset.t1 || b === beats[beats.length - 1]);
        if (b.classList.contains('on') !== on) b.classList.toggle('on', on);
        const dn = H.t >= +b.dataset.t1 && !on;
        if (b.classList.contains('done') !== dn) b.classList.toggle('done', dn);
        if (on) { if (!b.hasAttribute('aria-current')) b.setAttribute('aria-current', 'step'); setVoice(b); }
        else if (b.hasAttribute('aria-current')) b.removeAttribute('aria-current');
      });
    };
    const atEnd = () => H.w >= H.w1 - 1e-6;
    const setBtn = () => { el.pp.textContent = H.playing ? 'Pause' : (atEnd() ? 'Replay' : 'Play'); };
    const seekW = w => {
      H.w = Math.max(H.w0, Math.min(H.w1, w));
      if (fixedPace) { H.t = Math.min(H.d.dur, H.w * BASE); H.line = lineAtT(H.d, H.t); H.rate = BASE; }
      else { const a = H.P.at(H.w); H.t = a.t; H.line = a.line; H.rate = a.rate; }
    };
    /* test hook for tools/qa.py: pause and show recorded time t (clamped to the excerpt) */
    hs.sushruta = { seek: t => { if (!H.d) return; H.playing = false; cancelAnimationFrame(H.raf); seekW(wOf(t)); paint(); setBtn(); }, dur: () => H.d ? H.d.dur : 0, range: () => [H.t0, H.t1] };
    const tick = now => {
      if (!H.playing) return;
      if (!H.vis) { H.raf = 0; return; }  /* scrolled away: the loop stops and the recording holds until it is back in view */
      seekW(H.w + Math.min(MAXDT, (now - H.last) / 1000)); H.last = now;
      if (atEnd()) { H.playing = false; paint(); setBtn(); return; }
      paint(); H.raf = requestAnimationFrame(tick);
    };
    const play = () => {
      if (atEnd()) seekW(H.w0);
      H.playing = true; H.last = performance.now(); setBtn(); paint(); H.raf = requestAnimationFrame(tick);
    };
    const pause = () => { H.playing = false; cancelAnimationFrame(H.raf); setBtn(); paint(); };
    H.vis = true;
    if ('IntersectionObserver' in window) new IntersectionObserver(es => {
      H.vis = es[es.length - 1].isIntersecting;
      if (H.vis && H.playing && !H.raf) { H.last = performance.now(); H.raf = requestAnimationFrame(tick); }
    }).observe(sec);
    el.pp.addEventListener('click', () => H.playing ? pause() : play());
    beats.forEach(b => { const bt = b.querySelector('.bt'); if (bt) bt.addEventListener('click', () => {
      if (!H.d) return;
      if (film.on) return film.go(+b.dataset.t0);
      pause(); seekW(wOf(+b.dataset.t0)); paint();
      if (!reduce) play(); else setBtn();
    }); });
    /* "Watch the whole run" opens the Explorer on that order */
    sec.querySelectorAll('a[data-order]').forEach(a => a.addEventListener('click', () => {
      pause();
      const r = document.getElementById('o-' + a.dataset.order);
      if (r && !r.checked) { r.checked = true; r.dispatchEvent(new Event('change', { bubbles: true })); }
    }));
    load('HEART_ATTACK').then(d => {
      H.d = d; H.P = Pace(d); stage.setData(d);
      H.t0 = Math.max(0, Number(sec.dataset.from) || 0); H.t1 = Math.min(d.dur, Number(sec.dataset.to) || d.dur);
      H.w0 = wOf(H.t0); H.w1 = wOf(H.t1);
      el.pp.disabled = false;
      const ft = q.get('t');
      if (film.on) {
        seekW(H.w0); paint();
        import('./wide.js').then(m => m.film(sec, hs, film, view3d, { d, from: H.t0, to: H.t1, seek: t => { seekW(wOf(t)); H.t = t; paint(); }, use: v => { H.v = v; paint(); }, off: () => { film.on = false; H.v = null; sec.classList.remove('film'); setBtn(); paint(); } }));
        return;
      }
      if (ft !== null && ft !== '') { seekW(wOf(Number(ft) || 0)); paint(); setBtn(); }
      else if (reduce) { seekW(wOf(Number(sec.dataset.still) || H.t0)); paint(); setBtn(); }  /* still: the moment named by data-still */
      else play();
      /* once the page has loaded, the opening map becomes the 3D view; the drawing stays until then and if it fails */
      if (can3d() && !(navigator.connection && navigator.connection.saveData)) {
        const go = () => view3d().then(m => m.mount(hs.parentNode, true)).then(v => { H.v = v; v.show(true); paint(); }, () => {});
        const idle = () => 'requestIdleCallback' in window ? requestIdleCallback(go, { timeout: 2000 }) : setTimeout(go, 300);
        if (document.readyState === 'complete') idle(); else addEventListener('load', idle, { once: true });
      }
    }).catch(() => { el.pp.disabled = true; el.pp.textContent = 'Unavailable'; el.clock.textContent = 'The recording could not be loaded. Reload the page to try again; the Mission Explorer and the public reports have the same facts.'; });
  }

  /* ---------------------------------------------------------------- explorer */
  const ex = $('ex');
  if (!ex) return;
  dataBase = ex.dataset.base || dataBase;
  const el = {
    svg: $('ex-svg'), time: $('ex-time'), dur: $('ex-dur'), rate: $('ex-rate'), live: $('ex-live'), intent: $('ex-intent'), stop: $('ex-stop'), door: $('ex-door'),
    sub: $('ex-sub'), play: $('ex-play'), range: $('ex-range'), speed: $('ex-speed'), prev: $('ex-prev'), next: $('ex-next'), tl: $('ex-tl'), src: $('ex-src'),
    tx: $('ex-tx'), txAll: $('tx-all')
  };
  const stage = Stage(el.svg, $('ex-rot'));
  const radios = [...ex.querySelectorAll('input[name=order]')];
  const E = { order: null, d: null, P: null, w: 0, t: 0, line: -1, rate: BASE, playing: false, last: 0, raf: 0, lastMs: -2, lastI: -2, lastK: -2, txCur: -2, announce: 0 };
  const fixedRate = () => el.speed.value === 'pace' ? 0 : Number(el.speed.value);

  /* ---- transcript and events: every dialogue line, every long wait, and on request milestones and door requests */
  function buildTranscript() {
    const d = E.d, items = [];
    d.d.forEach((l, j) => items.push({ t: l[0], kind: 'say', line: j, l: l }));
    stopSpans(d).forEach(sp => { if (sp.t1 - sp.t0 >= 10) items.push({ t: sp.t0, kind: 'wait', text: 'Waited ' + Math.round(sp.t1 - sp.t0) + ' s: ' + sp.intent }); });
    d.k.forEach(k => items.push({ t: k[0], kind: 'door', text: 'Door request: ' + k[1] }));
    d.m.forEach(m => items.push({ t: m[3], kind: 'ms', text: m[0] + ', ' + STATUS[m[1]] + '. ' + cap1(m[6]) }));
    const rank = { wait: 0, door: 1, say: 2, ms: 3 };
    items.sort((a, b) => a.t - b.t || rank[a.kind] - rank[b.kind] || (a.line || 0) - (b.line || 0));
    E.tx = items;
    el.tx.replaceChildren();
    items.forEach(it => {
      const li = document.createElement('li');
      li.className = 'tx-' + it.kind;
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'tx-t'; b.textContent = f1(it.t) + ' s';
      b.setAttribute('aria-label', 'Go to ' + f1(it.t) + ' s');
      b.addEventListener('click', () => { pause(); if (it.kind === 'say') seekW(E.P.wAtLine(it.line)); else setT(it.t); });
      const body = document.createElement('span'); body.className = 'tx-b';
      if (it.kind === 'say') body.appendChild(lineNode(it.l));
      else body.textContent = it.text;
      li.append(b, body);
      it.li = li;
      el.tx.appendChild(li);
    });
    if (!d.d.length) {
      const li = document.createElement('li'); li.className = 'tx-none'; li.textContent = 'Nobody speaks in this order. Long waits are listed.'; el.tx.prepend(li);
    }
    E.txCur = -2;
  }
  function txCurrent() {
    const items = E.tx || [], t = E.t;
    let c = -1;
    for (let i = 0; i < items.length; i++) { if (items[i].t <= t + 1e-6 && (!items[i].li.hidden)) c = i; else if (items[i].t > t + 1e-6) break; }
    if (E.line >= 0) {
      const j = items.findIndex(it => it.kind === 'say' && it.line === E.line);
      if (j >= 0 && (c < 0 || items[j].t >= items[c].t - 1e-6)) c = j;
    }
    return c;
  }
  function paintTranscript() {
    const c = txCurrent();
    if (c === E.txCur) return;
    if (E.txCur >= 0 && E.tx[E.txCur]) { E.tx[E.txCur].li.classList.remove('now'); E.tx[E.txCur].li.removeAttribute('aria-current'); }
    E.txCur = c;
    if (c < 0) return;
    const li = E.tx[c].li;
    li.classList.add('now'); li.setAttribute('aria-current', 'true');
    el.tx.scrollTop = Math.max(0, li.offsetTop - el.tx.clientHeight / 3); // scrolls the list only, never the page
  }
  el.txAll.addEventListener('click', () => {
    const on = el.txAll.getAttribute('aria-pressed') !== 'true';
    el.txAll.setAttribute('aria-pressed', String(on));
    el.txAll.textContent = on ? 'Hide milestones and door requests' : 'Show milestones and door requests';
    el.tx.classList.toggle('all', on);
    (E.tx || []).forEach(it => { if (it.kind === 'ms' || it.kind === 'door') it.li.hidden = !on; });
    E.txCur = -2; paintTranscript();
  });

  /* the subtitle, intent and status lines keep the height of the tallest text the loaded run can put in them: a hidden
     copy of each possible text sits in the same grid cell (.slot), so the playback bar below never moves while the run
     plays, at any width, with nothing measured */
  /* on phones the reserve leaves out the line before; it shows above the current line only when the reserve has room, so the controls never move */
  function fitSub() {
    const s = el.sub; s.classList.remove('nofit');
    if (s.querySelector('.prev') && s.parentNode.offsetHeight > s.parentNode.querySelector('.sl-sz').offsetHeight) s.classList.add('nofit');
  }
  function sizeReserves() {
    const d = E.d; if (!d || E.sized === d) return; E.sized = d;
    const fill = (node, make) => {
      const box = node.parentNode.querySelector('.sl-sz'); box.replaceChildren();
      make(() => { const c = node.cloneNode(false); c.removeAttribute('id'); c.removeAttribute('data-k'); box.appendChild(c); return c; });
    };
    fill(el.sub, add => d.d.forEach((l, i) => [i, -1].forEach(line => setSub(add(), d, l[0] + 1e-3, line))));
    const rooms = [...new Set([...document.querySelectorAll('#h-svg .m-floor[data-name]')].map(f => f.dataset.name))];
    fill(el.stop, add => rooms.concat(['']).forEach(r => { add().textContent = (r ? 'In the ' + r + '. ' : '') + 'Stopped 888 s, since ' + f1(d.dur) + ' s'; }));
    fill(el.intent, add => ['Not started'].concat(d.i.map(x => cap1(x[1]))).forEach(txt => { add().textContent = txt; }));
  }
  function buildTimeline() {
    if (!E.d) return;
    sizeReserves();
    const d = E.d, svg = el.tl;
    const W = Math.max(240, Math.round(svg.parentNode.clientWidth));
    const pad = 8, x0 = pad, x1 = W - pad;
    const X = t => x0 + (t / d.dur) * (x1 - x0);
    svg.replaceChildren();
    svgEl('title', { id: 'tl-t' }, svg).textContent = 'Timeline of the recorded run';
    svgEl('desc', { id: 'tl-d' }, svg).textContent = "Milestones by status, the robot's intent in bands, stops with their intent, dialogue lines and door requests, all placed at their recorded times. The milestone table and the transcript have the same facts as text. Previous and Next step through the same milestones as the squares.";
    let y = 0;
    const label = (txt, yy) => { svgEl('text', { class: 'tl-lab', x: x0, y: yy }, svg).textContent = txt; };
    label('Milestones', y + 12); y += 20;
    const lanes = [], lane = [];
    d.m.forEach((m, i) => { const x = X(m[3]); let l = 0; while (lanes[l] !== undefined && x - lanes[l] < 15) l++; lanes[l] = x; lane[i] = l; });
    const nl = Math.max(1, lanes.length), LH = 17;
    d.m.forEach((m, i) => {
      const cx = X(m[3]), cy = y + lane[i] * LH + 7;
      const g = svgEl('g', { class: 'tl-tick' }, svg);
      svgEl('title', {}, g).textContent = m[0] + ', ' + STATUS[m[1]] + ', ' + f1(m[3]) + ' s';
      const sz = m[1] === 'a' ? 12 : 11;
      svgEl('rect', { class: { a: 'tk-a', s: 'tk-s', k: 'tk-k', f: 'tk-f' }[m[1]], x: cx - sz / 2, y: cy - sz / 2, width: sz, height: sz }, g);
      if (m[1] === 'f') svgEl('path', { class: 'tk-x', d: 'M' + (cx - 3) + ' ' + (cy - 3) + 'L' + (cx + 3) + ' ' + (cy + 3) + 'M' + (cx + 3) + ' ' + (cy - 3) + 'L' + (cx - 3) + ' ' + (cy + 3) }, g);
      g.addEventListener('click', () => { pause(); setT(m[3]); });
    });
    y += nl * LH + 8;
    label('Robot intent, and stops with the intent at that moment', y + 12); y += 24;
    E.bands = [];
    d.i.forEach((it, i) => {
      const a = X(it[0]), b = X(i + 1 < d.i.length ? d.i[i + 1][0] : d.dur);
      const r = svgEl('rect', { class: 'tl-band' + (i % 2 ? ' alt' : ''), x: a, y: y, width: Math.max(1, b - a - 1), height: 14 }, svg);
      svgEl('title', {}, r).textContent = it[1] + ', from ' + f1(it[0]) + ' s';
      E.bands.push(r);
    });
    E.stopEls = []; E.spans = stopSpans(d);
    E.spans.forEach(sp => {
      const a = X(sp.t0), b = X(sp.t1);
      const r = svgEl('rect', { class: 'tl-stop', x: a, y: y - 3, width: Math.max(3, b - a), height: 20 }, svg);
      svgEl('title', {}, r).textContent = (sp.n > 1 ? sp.n + ' stops' : 'stop') + ' from ' + f1(sp.t0) + ' to ' + f1(sp.t1) + ' s. Intent: ' + sp.intent;
      sp.el = r;
    });
    y += 24;
    const rowEnd = [-1e9, -1e9];
    E.spans.filter(sp => sp.t1 - sp.t0 >= 10).forEach(sp => {
      const txt = (sp.n > 1 ? sp.n + ' stops, ' : '') + sp.intent;
      const xs = X(sp.t0), row = rowEnd[0] + 8 <= xs ? 0 : rowEnd[1] + 8 <= xs ? 1 : -1;
      if (row < 0) return;
      const room = Math.floor((x1 - xs) / 5.6);
      if (room < 8) return;
      const tx = svgEl('text', { class: 'tl-stl', x: xs, y: y + 6 + row * 12 }, svg);
      tx.textContent = txt.length > room ? txt.slice(0, Math.max(3, room - 3)) + '...' : txt;  /* three stops: the Geist Mono subset has no ellipsis glyph */
      rowEnd[row] = xs + Math.min(txt.length, room) * 5.6;
    });
    y += 30;
    label('Dialogue lines and door requests', y + 12); y += 18;
    d.d.forEach(it => { const x = X(it[0]); svgEl('title', {}, svgEl('line', { class: 'tl-d', x1: x, x2: x, y1: y, y2: y + 13 }, svg)).textContent = 'dialogue line, ' + it[1] + ', ' + f1(it[0]) + ' s'; });
    y += 18;
    d.k.forEach(it => { const x = X(it[0]); svgEl('title', {}, svgEl('rect', { class: 'tl-k', x: x - 6, y: y, width: 12, height: 4 }, svg)).textContent = 'door request, ' + it[1] + ', ' + f1(it[0]) + ' s'; });
    y += 12;
    const step = d.dur > 300 ? 60 : 30;
    svgEl('line', { class: 'tl-base', x1: x0, x2: x1, y1: y + 2, y2: y + 2 }, svg);
    const ticks = []; for (let t = 0; t <= d.dur + 1e-6; t += step) ticks.push(t);
    let keepLeft = Infinity;
    for (let k = ticks.length - 1; k >= 0; k--) {
      const t = ticks[k], x = X(t);
      svgEl('line', { class: 'tl-base', x1: x, x2: x, y1: y + 2, y2: y + 7 }, svg);
      const tx = svgEl('text', { class: 'tl-lab', x: x, y: y + 21, 'text-anchor': t === 0 ? 'start' : (x > x1 - 22 ? 'end' : 'middle') }, svg);
      tx.textContent = t + ' s';
      const bb = tx.getBBox();
      if (bb.x + bb.width + 8 > keepLeft) tx.remove(); else keepLeft = bb.x;
    }
    y += 28;
    E.tlHead = svgEl('line', { class: 'tl-head', x1: 0, x2: 0, y1: 0, y2: y }, svg);
    svg.setAttribute('width', W); svg.setAttribute('height', y); svg.setAttribute('viewBox', '0 0 ' + W + ' ' + y);
    E.tlX = X; E.lastI = -2;
    render();
  }

  function render() {
    const d = E.d; if (!d) return;
    const t = Math.max(0, Math.min(d.dur, E.t));
    const info = stage.draw(t);
    el.time.textContent = f1(t) + ' s';
    const rt = E.playing ? rateText(E.rate, fixedRate()) : 'Paused';
    if (el.rate.textContent !== rt) el.rate.textContent = rt;
    const mi = lastIndex(d.m, t, 3);
    if (mi !== E.lastMs) {
      E.lastMs = mi; setLive(mi);
      document.querySelectorAll('.mtab tr.row-on').forEach(tr => tr.classList.remove('row-on'));
      if (mi >= 0) { const row = document.querySelectorAll('.mtab[data-order="' + d.order + '"] tbody tr')[mi]; if (row) row.classList.add('row-on'); }
    }
    const ii = lastIndex(d.i, t, 0);
    if (ii !== E.lastI) {
      E.lastI = ii; el.intent.textContent = ii >= 0 ? cap1(d.i[ii][1]) : 'Not started';
      if (E.bands) E.bands.forEach((b, k) => b.classList.toggle('now', k === ii));
    }
    /* the room the callout names, also as text: the drawing itself is one image to assistive technology */
    const rm = stage.room();
    const stTxt = (rm ? 'In the ' + (/^[A-Z][a-z]/.test(rm) ? rm.charAt(0).toLowerCase() + rm.slice(1) : rm) + '. ' : '') + (info.stop >= 0 ? stopText(d, t, info.stop) + ', since ' + f1(d.w[info.stop][0]) + ' s' : (t <= 0 ? 'At the start' : 'Moving'));
    if (el.stop.textContent !== stTxt) el.stop.textContent = stTxt;
    el.stop.classList.toggle('is-stop', info.stop >= 0);
    (E.spans || []).forEach(sp => sp.el.classList.toggle('now', info.stop >= 0 && sp.idx.indexOf(info.stop) >= 0));
    if (setSub(el.sub, d, t, E.line)) fitSub();
    const ki = lastIndex(d.k, t, 0);
    if (ki !== E.lastK) { E.lastK = ki; el.door.textContent = ki >= 0 ? d.k[ki][1] + ' at ' + f1(d.k[ki][0]) + ' s (' + (ki + 1) + ' of ' + d.k.length + ' requests)' : 'none yet'; }
    if (E.tlHead) { const x = E.tlX(t); E.tlHead.setAttribute('x1', x); E.tlHead.setAttribute('x2', x); }
    if (document.activeElement !== el.range || E.playing) el.range.value = String(Math.round(t * 2) / 2);
    el.range.setAttribute('aria-valuetext', f1(t) + ' seconds of recorded time' + (mi >= 0 ? ', last milestone ' + d.m[mi][0] : ', before the first milestone'));
    paintTranscript();
    if (E.v) E.v.draw(d, t);
  }
  function setLive(mi) {
    const d = E.d; el.live.replaceChildren();
    if (mi < 0) { el.live.textContent = 'No milestone logged yet.'; return; }
    const m = d.m[mi], b = document.createElement('span'); b.className = 'mid'; b.textContent = m[0];
    el.live.append(b, ', ' + STATUS[m[1]] + ', at ' + f1(m[3]) + ' s. ' + cap1(m[6]));
  }
  /* seek by viewing time (reading pace) or by recorded time; both keep t, w and the current line consistent */
  function seekW(w) {
    if (!E.d) return;
    const a = E.P.at(w);
    E.w = Math.max(0, Math.min(E.P.total, w)); E.t = a.t; E.line = a.line; E.rate = a.rate;
    render();
  }
  function setT(t) {
    if (!E.d) return;
    t = Math.max(0, Math.min(E.d.dur, t));
    E.t = t; E.w = E.P.wAt(t); E.line = E.P.at(E.w).line; E.rate = fixedRate() || BASE;
    render();
  }

  function tick(now) {
    if (!E.playing) return;
    if (!E.vis) { E.raf = 0; return; }  /* scrolled away: hold until the Explorer is back in view */
    const dt = Math.min(MAXDT, (now - E.last) / 1000); E.last = now;
    const fr = fixedRate();
    if (fr) { E.t = Math.min(E.d.dur, E.t + dt * fr); E.w = E.P.wAt(E.t); E.line = lineAtT(E.d, E.t); E.rate = fr; render(); }
    else seekW(E.w + dt);
    if (E.t >= E.d.dur - 1e-6 && (fr || E.w >= E.P.total - 1e-6)) { pause(); return; }
    E.raf = requestAnimationFrame(tick);
  }
  function play() {
    if (!E.d) return;
    if (E.t >= E.d.dur - 1e-6) seekW(0);
    E.playing = true; E.last = performance.now();
    el.live.setAttribute('aria-live', 'off');
    el.play.textContent = 'Pause'; el.play.setAttribute('aria-label', 'Pause the recording');
    render();
    E.raf = requestAnimationFrame(tick);
  }
  function pause() {
    if (!E.playing && el.play.textContent === 'Play') return;
    E.playing = false; cancelAnimationFrame(E.raf);
    el.play.textContent = 'Play'; el.play.setAttribute('aria-label', 'Play the recording');
    el.live.setAttribute('aria-live', 'polite');
    render();
    /* re-announce once the region is polite again. It reads the state when it fires, not when it was set,
       so a scrub, a step or an order switch inside these 50 ms is never overwritten by a stale milestone. */
    const token = ++E.announce;
    setTimeout(() => { if (token === E.announce && E.d && !E.playing) setLive(E.lastMs); }, 50);
  }
  E.vis = true;
  if ('IntersectionObserver' in window) new IntersectionObserver(es => {
    E.vis = es[es.length - 1].isIntersecting;
    if (E.vis && E.playing && !E.raf) { E.last = performance.now(); E.raf = requestAnimationFrame(tick); }
  }).observe(ex);
  el.play.addEventListener('click', () => E.playing ? pause() : play());
  el.range.addEventListener('input', () => { if (E.playing) pause(); setT(Number(el.range.value)); });
  el.range.addEventListener('keydown', e => {
    if (e.key !== 'PageUp' && e.key !== 'PageDown') return;
    e.preventDefault(); if (E.playing) pause(); setT(E.t + (e.key === 'PageUp' ? 10 : -10));
  });
  el.next.addEventListener('click', () => { if (!E.d) return; pause(); const n = E.d.m.find(m => m[3] > E.t + 0.05); setT(n ? n[3] : E.d.dur); });
  el.prev.addEventListener('click', () => { if (!E.d) return; pause(); let p = null; E.d.m.forEach(m => { if (m[3] < E.t - 0.05) p = m; }); setT(p ? p[3] : 0); });
  el.speed.addEventListener('change', () => { if (E.d) { E.w = E.P.wAt(E.t); render(); } });

  function showOrder(order, t) {
    pause();
    E.order = order; E.announce++;
    E.d = null;  /* until the new run arrives, the controls must not act on the previous one */
    el.live.textContent = 'Loading the recorded run.';
    document.querySelectorAll('.verdict').forEach(v => v.toggleAttribute('hidden', v.dataset.order !== order));
    document.querySelectorAll('.mtab').forEach(v => v.toggleAttribute('hidden', v.dataset.order !== order));
    el.src.setAttribute('href', REPORT + order + '.md');
    el.src.querySelector('span').textContent = 'gazebo/' + order + '.md';
    ex.classList.remove('failed');
    load(order).then(d => {
      if (E.order !== order) return;
      E.d = d; E.P = Pace(d); E.lastMs = -2; E.lastK = -2; E.lastI = -2;
      stage.setData(d);
      el.dur.textContent = f1(d.dur) + ' s'; el.range.max = String(Math.ceil(d.dur * 2) / 2);
      el.sub.dataset.k = '';
      buildTranscript();
      if (el.txAll.getAttribute('aria-pressed') !== 'true') E.tx.forEach(it => { if (it.kind === 'ms' || it.kind === 'door') it.li.hidden = true; });
      const t0 = (t === undefined || t === 'end') ? d.dur : Math.max(0, Math.min(d.dur, Number(t) || 0));
      E.t = t0; E.w = E.P.wAt(t0); E.line = E.P.at(E.w).line;
      buildTimeline();
      ex.classList.add('has-run');
    }).catch(() => {
      if (E.order !== order) return;
      ex.classList.add('failed');
      el.live.textContent = 'The recorded run could not be loaded. Reload the page to try again; the milestone table, the referee verdict and the public report have the same facts.';
      el.intent.textContent = 'The recorded run could not be loaded.';
    });
  }
  function wireTables() {
    document.querySelectorAll('.mtab').forEach(tb => {
      const hr = tb.querySelector('thead tr'), th = document.createElement('th'); th.scope = 'col'; th.textContent = 'On the plan'; hr.appendChild(th);
      tb.querySelectorAll('tbody tr').forEach(tr => {
        const td = document.createElement('td'); td.setAttribute('data-l', 'On the plan');
        const b = document.createElement('button'); b.type = 'button'; b.className = 'go'; b.textContent = 'Go to ' + f1(Number(tr.dataset.t)) + ' s';
        b.addEventListener('click', () => { if (!E.d) return; pause(); setT(Number(tr.dataset.t)); el.svg.scrollIntoView({ block: 'nearest' }); });
        td.appendChild(b); tr.appendChild(td);
      });
    });
  }
  wireTables();
  radios.forEach(r => r.addEventListener('change', () => {
    if (!r.checked) return;
    showOrder(r.value);
    const u = new URL(location.href); u.searchParams.set('order', r.value); u.searchParams.delete('xt'); history.replaceState(null, '', u);
  }));

  if (matchMedia('(min-width:1100px)').matches) import('./wide.js').then(m => { m.cards(radios, dataBase); m.figures(); });

  let first = radios.find(r => r.checked).value;
  if (q.get('order') && radios.some(r => r.value === q.get('order'))) { first = q.get('order'); radios.forEach(r => { r.checked = r.value === first; }); }
  const qt = q.get('xt') || undefined;
  document.querySelectorAll('.verdict').forEach(v => v.toggleAttribute('hidden', v.dataset.order !== first));
  document.querySelectorAll('.mtab').forEach(v => v.toggleAttribute('hidden', v.dataset.order !== first));
  el.live.textContent = 'The recorded run loads when this section comes into view.';
  let started = false;
  const start = () => { if (started) return; started = true; if (!E.order) showOrder(first, qt); };  /* a mission picked before this ran stays picked */
  if (q.get('order') || q.get('xt') || !('IntersectionObserver' in window)) start();
  else new IntersectionObserver((es, o) => { if (es.some(e => e.isIntersecting)) { o.disconnect(); start(); } }, { rootMargin: '120px 0px' }).observe(ex);  /* close enough to be ready when it scrolls in, far enough that a desktop first view does not build it */
  ex.addEventListener('pointerdown', start, { once: true });
  ex.addEventListener('keydown', start, { once: true });
  if ('ResizeObserver' in window) {
    let w = 0;
    new ResizeObserver(es => { const nw = Math.round(es[0].contentRect.width); if (nw !== w) { w = nw; buildTimeline(); fitSub(); } }).observe(el.tl.parentNode);
  }
  /* the Explorer's 3D view, on request; the plan stays the default and the fallback */
  const b3 = $('ex-3d');
  if (b3 && can3d()) {
    b3.hidden = false;
    b3.addEventListener('click', () => {
      const on = b3.getAttribute('aria-pressed') !== 'true';
      b3.setAttribute('aria-pressed', String(on)); b3.disabled = true;
      (E.v3 = E.v3 || view3d().then(m => m.mount(el.svg.parentNode))).then(v => { E.v = v; v.show(on); b3.disabled = false; render(); },
        () => { b3.setAttribute('aria-pressed', 'false'); b3.textContent = '3D view unavailable'; });
    });
  }
  /* test hook for tools/probe_*.html: read-only state */
  ex.sushruta = { state: () => ({ t: E.t, w: E.w, line: E.line, playing: E.playing, order: E.order, lastMs: E.lastMs, total: E.P ? E.P.total : 0, dur: E.d ? E.d.dur : 0 }), pace: () => E.P,
    seek: t => { if (E.playing) pause(); setT(t); } };
});
})();
