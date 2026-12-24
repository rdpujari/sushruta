/* What only wide screens get: the opening that plays as you scroll, the route drawing on each mission card, and the result
   figures set large. app.js loads this file; phones and tablets never do. Everything shown comes from the recorded run and the
   page's own words. No library: the camera path is a table, the easing one line. */

const mix = (a, b, k) => a + (b - a) * k, ease = k => k * k * (3 - 2 * k), clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
const between = (x, a, b) => ease(clamp((x - a) / (b - a)));

/* the first outline of a floor and its holes, from the drawing's path (M, relative l, z) */
function outlines(d) {
  const out = []; let x = 0, y = 0, c = '';
  for (const m of d.matchAll(/([MmLlZz])|(-?[\d.]+)[ ,]*(-?[\d.]+)/g)) {
    if (m[1]) { c = m[1]; continue; }
    if (c === 'M') { x = +m[2]; y = +m[3]; out.push([[x, y]]); c = 'l'; } else { x += +m[2]; y += +m[3]; out[out.length - 1].push([x, y]); }
  }
  return out;
}

/* ------------------------------------------------------------------ the opening */
export function film(sec, svg, F, view3d, R) {
  const frame = sec.querySelector('.hero-in'), fig = svg.parentNode;
  sec.append(sec.querySelector('.hero-tl'));   /* the caption and the report link follow the film instead of covering it */

  /* the wait, from the recording: the robot's line, then the message that the X-ray is off */
  const line = R.d.d.find(l => l[0] >= R.from && l[1] === 'robot'), off = R.d.d.find(l => /X-ray OFF/i.test(l[2]) && l[0] > line[0]);
  const W0 = line[0], W1 = off[0];
  const beats = [...sec.querySelectorAll('.beats li[data-t0]')], OPEN = +beats[3].dataset.t1;
  const wait = document.createElement('p'); wait.className = 'wait'; wait.setAttribute('aria-hidden', 'true');
  const num = document.createElement('b'), unit = document.createElement('span'); unit.textContent = 'seconds waiting, recorded'; wait.append(num, unit); frame.append(wait);

  /* where in the scroll (0 to 1) each recorded second falls: the approach, the wait, the door, the way in */
  const TIME = [[0, R.from], [0.07, R.from], [0.21, +beats[1].dataset.t0], [0.31, W0], [0.58, W1], [0.68, OPEN], [0.86, R.to], [1, R.to]];
  const at = (table, p) => { let i = 1; while (i < table.length - 1 && p > table[i][0]) i++; const a = table[i - 1], b = table[i]; return [a, b, clamp((p - a[0]) / (b[0] - a[0]))]; };
  const tOf = p => { const [a, b, k] = at(TIME, p); return mix(a[1], b[1], k); };
  const pOf = t => { for (let i = 2; i < TIME.length; i++) if (t <= TIME[i][1]) return mix(TIME[i - 1][0], TIME[i][0], (t - TIME[i - 1][1]) / (TIME[i][1] - TIME[i - 1][1])); return 0.9; };
  /* camera table: scroll, how far it follows the robot, metres in the frame, lens, direction, height, place in the frame */
  let CAM = null;
  const camera = s => {
    const wide = { follow: 0, span: s.span, fov: 8, az: 120, el: 36.9, sx: s.sx, sy: s.sy };
    return [
      [0, wide], [0.05, wide],
      [0.31, { follow: 1, span: 6.4, fov: 34, az: 48, el: 38, sx: 0.66, sy: 0.5 }],
      [0.58, { follow: 1, span: 4.8, fov: 40, az: 41, el: 37, sx: 0.66, sy: 0.54 }],
      [0.68, { follow: 1, span: 5.2, fov: 38, az: 48, el: 42, sx: 0.66, sy: 0.54 }],
      [0.76, { follow: 1, span: 5.6, fov: 34, az: 74, el: 55, sx: 0.66, sy: 0.5 }],
      [0.86, { follow: 1, span: 6, fov: 32, az: 96, el: 46, sx: 0.66, sy: 0.46 }],
      [1, { ...wide, az: 128, el: 50, span: s.span * 0.98 }]];
  };
  const look = p => {
    const [a, b, k] = at(CAM, p), e = ease(k), v = {};
    for (const q in a[1]) v[q] = q === 'fov' || q === 'span' ? Math.exp(mix(Math.log(a[1][q]), Math.log(b[1][q]), e)) : mix(a[1][q], b[1][q], e);
    return v;
  };

  let v3 = null, p = -1, want = 0, raf = 0, last = 0, act = '';
  const target = () => clamp(-sec.getBoundingClientRect().top / run());
  const run = () => Math.max(1, sec.clientHeight - parseFloat(getComputedStyle(sec).paddingBottom) - frame.clientHeight);
  const measure = () => { if (v3) CAM = camera(v3.start()); };
  function paint() {
    const t = tOf(p);
    R.seek(t);
    const now = p < 0.085 ? 'title' : p < 0.885 ? 'run' : 'end';
    if (now !== act) { act = now; sec.dataset.act = now; }
    sec.classList.toggle('xray-hold', t >= W0 && t < W1);
    const w = t>=W1?(W1-W0).toFixed(1):Math.floor(clamp(t-W0,0,W1-W0));
    if (num.textContent !== String(w)) num.textContent = w;
    sec.classList.toggle('waiting', act === 'run' && t >= W0 && t < +beats[3].dataset.t1 - 1e-6);
    if (v3 && CAM) { v3.view(look(p)); v3.mood(t<W1?between(p, 0.15, 0.24):0, between(p, 0.12, 0.2) * (1 - between(p, 0.9, 0.97))); }
  }
  /* the picture follows the scroll with a short glide, so a mouse wheel's steps do not show */
  function step(now) {
    raf = 0; const dt = Math.min(0.1, (now - last) / 1000); last = now;
    const d = want - p; p = Math.abs(d) < 0.0004 ? want : p + d * (1 - Math.exp(-dt * 9));
    paint(); F.syncGuide?.(); if (p !== want) raf = requestAnimationFrame(step);
  }
  /* out of view nothing is drawn: a jump past the film goes straight to its end, and the picture is made when it is seen again */
  let unseen = false;
  const kick = () => {
    want = target(); const b = frame.getBoundingClientRect();
    if (b.bottom < 0 || b.top > innerHeight) { cancelAnimationFrame(raf); raf = 0; if (want !== p) { p = want; unseen = true; } return; }
    if (unseen) { unseen = false; paint(); }
    if (want !== p && !raf) { last = performance.now(); raf = requestAnimationFrame(step); }
  };
  F.go = t => { const y = sec.getBoundingClientRect().top + scrollY + (pOf(t) + 0.004) * run(); scrollTo({ top: y, behavior: 'smooth' }); };
  F.said = el => el.animate([{ opacity: 0, transform: 'translateY(14px)' }, { opacity: 1, transform: 'none' }], { duration: 380, easing: 'cubic-bezier(.2,.7,.2,1)' });
  sec.querySelector('.hero-copy').addEventListener('focusin', () => { if (act !== 'title') scrollTo({ top: 0 }); });

  measure(); want = p = target(); paint();
  const stop = new AbortController(), on = { passive: true, signal: stop.signal };
  // The guided view uses the same scroll position, camera and log as manual scrubbing.
  const jump = sec.querySelector('.jump');
  let guided = false, release = () => {};
  if (jump) {
    const ctl = sec.querySelector('.story-ctl .ctl');
    const toggle = document.createElement('button');
    toggle.type = 'button';
    toggle.className = 'guide';
    ctl.prepend(toggle);
    const cue = sec.querySelector('.scrollcue');
    const original = jump.innerHTML;
    const label = jump.childNodes[1];
    label.textContent = ' Watch the X-ray wait ';
    jump.hidden = false;
    sec.classList.add('guided');
    // [presentation seconds, scroll fraction]. Slow down around the recorded door request.
    const path = [[0,0],[1,.09],[3.6,.21],[5.6,.31],[12,.58],[15,.68],[19,.86],[21,.97]];
    let id=0, elapsed=0, prev=0, origin=0, span=1, expected=0;
    function updateControl() {
      const action = guided ? 'Pause' : p >= .965 ? 'Replay' : p > .08 ? 'Resume' : 'Play';
      const hint = guided ? 'Scroll to take over' : p >= .965 ? 'Replay complete' : 'Play or scroll';
      if(toggle.textContent!==action)toggle.textContent=action;
      if(cue.textContent!==hint)cue.textContent=hint;
    }
    const position = () => {
      expected = Math.round(origin + span*p);
      scrollTo({top:expected, behavior:'instant'});
      want = p;
      paint();
    };
    function pause() {
      if (!guided) return;
      guided=false;
      cancelAnimationFrame(id);
      updateControl();
    }
    function advance(now) {
      if (!guided) return;
      elapsed += clamp((now-prev)/1000,0,.1);
      prev=now;
      const [a,b,k]=at(path,elapsed);
      p=mix(a[1],b[1],k);
      position();
      if (elapsed>=21) pause();
      else id=requestAnimationFrame(advance);
    }
    function start(from) {
      pause(); cancelAnimationFrame(raf); raf=0;
      origin=sec.getBoundingClientRect().top + scrollY;
      span=run(); unseen=false;
      p=from;
      const [a,b,k]=at(path.map(([time,pos])=>[pos,time]),p);
      elapsed=mix(a[1],b[1],k);
      guided=true; prev=performance.now();
      position(); updateControl();
      id=requestAnimationFrame(advance);
    }
    F.playWait=()=>{ toggle.focus({preventScroll:true}); start(.21); };
    toggle.addEventListener('click',()=>guided ? pause() : start(p>=.965 ? 0 : p),on);
    const seek=F.go;
    F.go=t=>{pause();seek(t);};
    addEventListener('wheel',pause,on);
    addEventListener('touchstart',pause,on);
    addEventListener('pointerdown',e=>{if(e.target!==toggle) pause();},on);
    addEventListener('keydown',e=>{
      if(['Tab','Escape','PageUp','PageDown','ArrowUp','ArrowDown','Home','End'].includes(e.key) || (e.key===' ' && e.target!==toggle)) pause();
    },on);
    document.addEventListener('visibilitychange',()=>{if(document.hidden)pause();},on);
    addEventListener('resize',pause,on);
    addEventListener('scroll',()=>{
      if(guided && Math.abs(scrollY-expected)>2) pause();
      if(!guided) updateControl();
    },on);
    F.syncGuide=updateControl;
    updateControl();
    release=()=>{pause();toggle.remove();jump.innerHTML=original;sec.classList.remove('guided','xray-hold');};
  }
  addEventListener('scroll', () => { if (F.on && !guided) kick(); }, on);
  addEventListener('resize', () => { if (F.on) { measure(); want = target(); p = want; paint(); } }, on);
  const quit = () => { if (!F.on) return; const inside = p < 1 && scrollY > 0; release(); stop.abort(); cancelAnimationFrame(raf); wait.remove(); frame.append(sec.querySelector('.hero-tl')); fig.classList.remove('v3on'); delete sec.dataset.act; sec.classList.remove('waiting'); R.off(); if (inside) scrollTo(0, 0); };
  matchMedia('(min-width:1100px) and (min-height:560px)').addEventListener('change', e => { if (!e.matches) quit(); }, { signal: stop.signal });

  matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change',e=>{if(e.matches)quit();},on);
  const go = () => F.on && view3d().then(m => m.mount(fig, true, true)).then(v => {
    if (!F.on) return;
    v.zone(outlines(svg.querySelector('[data-name="Operating room"]').getAttribute('d')));
    v.show(true); v3 = v; measure(); R.use(v); paint();
  }).catch(() => {});   /* without the model the drawing plays the same film, from one fixed angle */
  if(new URLSearchParams(location.search).get('replay')==='plan') return;
  const idle = () => 'requestIdleCallback' in window ? requestIdleCallback(go, { timeout: 1500 }) : setTimeout(go, 200);
  const ready=()=>{
    if(!window.IntersectionObserver)return idle();
    const observer=new IntersectionObserver(entries=>{
      if(entries.some(e=>e.isIntersecting)){observer.disconnect();idle()}
    });
    observer.observe(sec);stop.signal.addEventListener('abort',()=>observer.disconnect());
  };
  if(document.readyState==='complete')ready();else addEventListener('load',ready,{once:true,signal:stop.signal});
}

/* ------------------------------------------------------------------ mission cards */
const NS = 'http://www.w3.org/2000/svg';
const el = (n, a, p) => { const e = document.createElementNS(NS, n); for (const k in a) e.setAttribute(k, a[k]); if (p) p.append(e); return e; };
export function cards(radios, base) {
  const src = document.getElementById('h-svg'); if (!src) return;
  const box = document.querySelector('.picker');
  const draw = () => fetch(base + 'cards.json', { credentials: 'same-origin' }).then(r => r.json()).then(routes => {
    radios.forEach(r => {
      const s = el('svg', { class: 'art', viewBox: '40 -470 1850 1120', 'aria-hidden': 'true', focusable: 'false' });
      const g = el('g', { transform: 'scale(1 .6) rotate(-30)' }, s);
      src.querySelectorAll('.m-floor').forEach(f => el('path', { class: 'fl', d: f.getAttribute('d') }, g));
      el('path', { class: 'rt', d: routes[r.value], pathLength: 1 }, g);
      const e = routes[r.value].split('L').pop().split(' '); el('rect', { class: 'en', x: e[0] - 26, y: e[1] - 26, width: 52, height: 52 }, g);
      document.querySelector('label[for="' + r.id + '"]').prepend(s);
    });
    box.classList.add('drawn');
  }).catch(() => {});
  new IntersectionObserver((es, o) => { if (es.some(e => e.isIntersecting)) { o.disconnect(); draw(); } }, { rootMargin: '400px 0px' }).observe(box);
}

/* ------------------------------------------------------------------ result figures */
export function figures() {
  const f = document.querySelector('.results .figs-wrap'), top = document.querySelector('.results .res-top');
  if (f && top) { f.classList.add('big'); top.before(f); f.append(document.querySelector('.results .assessed')); }   /* the same generated block, out of the fold and set large, with the line that says who assessed the runs */
}
