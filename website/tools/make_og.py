#!/usr/bin/env python3
"""Make og.png (1200 x 630): the page's own floor model with the whole recorded HEART_ATTACK route on it.
usage: python tools/make_og.py BASE     (the site served at BASE, e.g. http://127.0.0.1:8000; needs Playwright)
The card is composed in a page opened from BASE, so it uses the site's own styles.css, fonts and model markup.
Nothing is drawn by hand: the route is data/HEART_ATTACK.json as recorded, the model is the hero's DATA:model-h block.
The PNG is written without text chunks or other metadata."""
import io
import os
import sys

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
base = sys.argv[1].rstrip("/")
COMPOSE = r"""async () => {
  const d = await (await fetch('data/HEART_ATTACK.json')).json();
  const src = document.getElementById('h-svg');
  const ns = 'http://www.w3.org/2000/svg';
  const sv = document.createElementNS(ns, 'svg');
  sv.setAttribute('viewBox', src.getAttribute('viewBox'));
  sv.setAttribute('class', 'stagesvg model');
  src.querySelectorAll(':scope > .m-floors, :scope > [id$="-rot"], :scope > .m-body, :scope > .m-labels').forEach(n => {
    const c = n.cloneNode(true);
    if (c.id) { c.id = 'og-rot'; c.replaceChildren(); }
    sv.appendChild(c);
  });
  const r = d.r, pts = [];
  for (let i = 0; i < r.length; i += 2) pts.push(r[i] + ' ' + r[i + 1]);
  const p = document.createElementNS(ns, 'path');
  p.setAttribute('class', 'trail'); p.setAttribute('d', 'M' + pts.join('L'));
  sv.querySelector('#og-rot').appendChild(p);
  sv.querySelectorAll('.here, .yield, .crowd').forEach(e => e.classList.remove('here', 'yield', 'crowd'));  /* no live state */
  sv.querySelectorAll('.m-lab').forEach(l => l.setAttribute('font-size', Math.max(+l.getAttribute('font-size') || 0, 30)));
  sv.querySelectorAll('.m-elab').forEach(l => l.setAttribute('font-size', 26));
  document.body.replaceChildren();
  document.body.className = 'og';
  const card = document.createElement('div'); card.className = 'og-card';
  card.innerHTML = '<div class="og-t"><h1>Five hospital missions. Every move on record.</h1>'
    + '<p>Mission software for an autonomous hospital robot, tested only in simulation. No physical robot yet.</p></div>'
    + '<div class="og-m hero-stage"></div>'
    + '<p class="og-c">Recorded route of one simulation run (Gazebo). Floor plan from the official collision meshes; heights illustrative. Not an official score.</p>';
  card.querySelector('.og-m').appendChild(sv);
  document.body.appendChild(card);
  const st = document.createElement('style');
  st.textContent = 'html,body{margin:0;width:1200px;height:630px;overflow:hidden;background:#111320;color:#F7F6F2}'
    + '.og-card{position:relative;width:1200px;height:630px}'
    + '.og-t{position:absolute;left:56px;top:56px;width:440px}.og-t h1{font-size:60px;line-height:1.02;margin:0}.og-t::before{content:"";display:block;width:14px;height:14px;background:#8E93DE;margin-bottom:18px}'
    + '.og-t p{font-size:21px;line-height:1.35;margin:22px 0 0;color:#DBDAD8;max-width:400px}'
    + '.og-m{position:absolute;left:470px;top:0;width:730px;height:560px}.og-m svg{width:100%;height:100%;display:block}'
    + '.og-c{position:absolute;left:56px;right:56px;bottom:24px;margin:0;font-size:14px;color:#9D9EA0}';
  document.head.appendChild(st);
  await document.fonts.ready;
  return pts.length;
}"""

with sync_playwright() as pw:
    b = pw.chromium.launch()
    c = b.new_context(viewport={"width": 1200, "height": 630}, device_scale_factor=1, bypass_csp=True, reduced_motion="reduce")
    p = c.new_page()
    p.goto(base + "/index.html")
    p.wait_for_timeout(800)
    n = p.evaluate(COMPOSE)
    p.wait_for_timeout(500)
    png = p.screenshot(clip={"x": 0, "y": 0, "width": 1200, "height": 630})
    b.close()
im = Image.open(io.BytesIO(png)).convert("RGB")
out = os.path.join(ROOT, "og.png")
im.save(out, "PNG", optimize=True)  # PIL writes no text chunks unless asked
print(out, os.path.getsize(out), "route points:", n)
