
const NS = 'http://www.w3.org/2000/svg';
const el = (n, a, p) => { const e = document.createElementNS(NS, n); for (const k in a) e.setAttribute(k, a[k]); if (p) p.append(e); return e; };
function cards(radios, base) {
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

cards(document.querySelectorAll(".picker input"),"data/");