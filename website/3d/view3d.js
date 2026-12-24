/* 3D view of the opening map and the Mission Explorer. app.js loads this file after the page has loaded, on desktop
   computers with a mouse and WebGL, and swaps the opening map for it; in the Explorer it is shown on request ("3D view").
   Model: the public visual meshes of the official Hospital Controller (GPL-3.0-or-later, copyright 2026 Siemens Healthineers
   AG), packed by tools/pack_public.py; see licenses/3d-model.txt. three.js r187 (MIT), see 3d/three/LICENSE.
   It draws only recorded data: the robot's pose and heading, its route and its stops. Door leaves are hidden (the replay has
   door requests but no door angles), the trolley and people are left out, and the robot is a neutral disc, not a physical
   robot. The plan drawing stays in the page as the fallback, and the text beside it stays the record.
   Frames: plan units (1 unit = 1 cm) to world metres: x = px / 100 + 0.40, y = 12.60 - py / 100, yaw = -a;
   world (z up) to three.js (y up): (x, z, -y), rotation.y = yaw. */
import * as THREE from './three/three.module.js';
import { GLTFLoader } from './three/addons/loaders/GLTFLoader.js';
import { OrbitControls } from './three/addons/controls/OrbitControls.js';
import { RoomEnvironment } from './three/addons/environments/RoomEnvironment.js';
import { Line2 } from './three/addons/lines/Line2.js';
import { LineGeometry } from './three/addons/lines/LineGeometry.js';
import { LineMaterial } from './three/addons/lines/LineMaterial.js';

const here = n => new URL(n, import.meta.url).href;
const P2W = (px, py) => [px / 100 + 0.40, 12.60 - py / 100];
const W3 = (x, y, z = 0) => new THREE.Vector3(x, z, -y);
const CENTER = W3(8, 6.5);
const C = { dark: 0x111320, paper: 0xF7F6F2, acc: 0x8E93DE, accDeep: 0x4248A1, ahead: 0x8A8B92 };
const TAG = 'Simulation replay, recorded. 3D model from the public Hospital Controller meshes; doors hidden, the robot a neutral disc.';
const HERO_TAG = 'Simulation replay, recorded. 3D model from the public Hospital Controller meshes.';
const still = matchMedia('(prefers-reduced-motion: reduce)');

/* loaded once for both views: the stylesheet, the model (materials prepared once, then the scene is cloned per view;
   geometry and materials are shared) and the room names */
const css = document.createElement('link'); css.rel = 'stylesheet'; css.href = here('view3d.css'); document.head.append(css);
const cut = new THREE.Plane(new THREE.Vector3(0, -1, 0), 1.4);
const TONE = document.documentElement.matches(".index") ? { "Material.002":0x9ebfb9, "Material.003":0x547f7a, "Material.004":0xe2efea, "Material.006":0xeff4ee } : { 'Material.002': 0xD2D1CD, 'Material.004': 0xEFEEEA, 'Material.006': 0xEFEEEA };
let model, rooms;
async function hospital(){
  const loader=new GLTFLoader();
  if(window.DecompressionStream){
    try{
      const response=await fetch(here('hospital.glb.gz'));
      if(!response.ok)throw Error(response.status);
      let bytes=await response.arrayBuffer();
      if(new DataView(bytes).getUint16(0)===0x1f8b){
        const stream=new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
        bytes=await new Response(stream).arrayBuffer();
      }
      return await loader.parseAsync(bytes,here('./'));
    }catch{/* Original binary also works on hosts that exclude gzip files. */}
  }
  return loader.loadAsync(here('hospital.glb'));
}
const getModel = () => model || (model = hospital().then(g => {
  /* geometry as packed; floor and walls re-toned to the site palette, equipment materials as authored. A section cut at
     1.4 m opens the rooms; back faces seen through the cut are drawn dark, so walls read as solid. */
  g.scene.traverse(o => {
    if (!o.isMesh) return;
    o.castShadow = o.receiveShadow = true;
    let m = o.material;
    if (TONE[m.name]) { m = m.clone(); m.color = new THREE.Color(TONE[m.name]); m.map = null; m.roughness = 0.85; m.metalness = 0; o.material = m; }
    m.side = THREE.DoubleSide; m.clippingPlanes = [cut]; m.clipShadows = true;
    m.onBeforeCompile = s => { s.fragmentShader = s.fragmentShader.replace('#include <dithering_fragment>', '#include <dithering_fragment>\nif (!gl_FrontFacing) gl_FragColor = vec4(0.165, 0.17, 0.215, 1.0);'); };
  });
  return g.scene;
}));
const getRooms = () => rooms || (rooms = fetch(here('rooms.json'), { credentials: 'same-origin' }).then(r => r.json()));

/* hero: the opening map, a fixed camera at the angle of the drawing it replaces, laid exactly over it so nothing moves */
/* film: the opening on wide screens (wide.js). The canvas fills the frame and wide.js moves a perspective camera; its first
   picture is laid over the drawing like the hero's, so the change from one to the other does not show. */
export async function mount(fig, hero = false, film = false) {
  const svg = fig.querySelector('svg');
  const canvas = document.createElement('canvas'); canvas.className = hero ? 'v3c v3h' : 'v3c';
  canvas.setAttribute('role', 'img');
  canvas.setAttribute('aria-label', hero ? ((svg.querySelector('title') || {}).textContent || 'The recorded run') + ', in a three-dimensional model. The text beside it gives the same facts.'
    : 'The same recorded run in a three-dimensional model of the hospital floor. The text beside it gives the same facts.');
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: hero });   /* throws without WebGL; app.js then keeps the plan */
  if (!film) renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap; renderer.shadowMap.autoUpdate = false;  /* the building is static: shadows are drawn once */
  renderer.toneMapping = THREE.NeutralToneMapping; renderer.localClippingEnabled = true;

  const scene = new THREE.Scene(); scene.background = hero ? null : new THREE.Color(C.dark);
  scene.environment = new THREE.PMREMGenerator(renderer).fromScene(new RoomEnvironment(), 0.04).texture; scene.environmentIntensity = 0.55;
  const sky = new THREE.HemisphereLight(0xF7F6F2, 0x2D2F3A, 0.9); scene.add(sky);
  const sun = new THREE.DirectionalLight(0xFFF8EE, 2.2);
  sun.position.copy(CENTER).add(new THREE.Vector3(-7, 16, 9)); sun.target.position.copy(CENTER);
  sun.castShadow = true; sun.shadow.mapSize.set(4096, 4096);
  Object.assign(sun.shadow.camera, { left: -12, right: 12, top: 12, bottom: -12, near: 1, far: 50 }); sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.02;
  scene.add(sun, sun.target);
  const plinth = new THREE.Mesh(new THREE.BoxGeometry(16.6, 0.3, 13.6), new THREE.MeshStandardMaterial({ color: 0x2A2B37, roughness: 0.9 }));
  plinth.position.copy(CENTER).add(new THREE.Vector3(0, -0.17, 0)); plinth.receiveShadow = true; scene.add(plinth);

  if (document.documentElement.matches(".index")) {
    const rim = new THREE.DirectionalLight(0x99ecff, .62);
    rim.position.copy(CENTER).add(new THREE.Vector3(8,7,-10));rim.target.position.copy(CENTER);
    scene.add(rim,rim.target);plinth.material.color.setHex(0x163c42);
  }
  const building = (await getModel()).clone(); building.rotation.x = -Math.PI / 2; scene.add(building);
  // Isolate clipping per view. A lower section exposes the path behind room walls.
  const slice = cut.clone();
  let sectionMove = null;
  if (document.documentElement.matches('.index')) building.traverse(o=>{
    if(!o.isMesh)return;
    const source=o.material;
    o.material=source.clone();
    o.material.onBeforeCompile=source.onBeforeCompile;
    o.material.clippingPlanes=[slice];
  });
  renderer.shadowMap.needsUpdate = true;

  /* room names, drawn into the scene at a constant size on screen; two neighbouring labels are anchored apart */
  await document.fonts.ready;
  const label = (name, bg, fg, ax = 0.5, ay = 0.5) => {
    const k = 2, f = 13 * k, c = document.createElement('canvas'), g = c.getContext('2d'), font = '560 ' + f + 'px "Anek Latin", sans-serif';
    g.font = font; c.width = Math.ceil(g.measureText(name).width) + 12 * k; c.height = f + 8 * k;
    g.font = font; g.fillStyle = bg; g.fillRect(0, 0, c.width, c.height);
    g.fillStyle = fg; g.textBaseline = 'middle'; g.fillText(name, 6 * k, c.height / 2 + k);
    const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
    const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: tex, depthTest: false, transparent: true }));
    s.center.set(ax, ay); s.renderOrder = 10; s.userData.px = [c.width / k, c.height / k]; return s;
  };
  const labels = (await getRooms()).map(([name, x, y, ax = 0.5]) => {
    const s = label(name, 'rgba(17,19,32,0.6)', '#F7F6F2', ax); s.position.copy(W3(x, y, 1.6)); scene.add(s); return s;
  });

  /* the robot: a neutral disc 0.60 m wide, like the simulated base, with a heading bar */
  const robot = new THREE.Group(); scene.add(robot);
  const body = new THREE.Mesh(new THREE.CylinderGeometry(0.3, 0.3, 0.2, 48), new THREE.MeshStandardMaterial({ color: 0x1B1C29, roughness: 0.55 }));
  body.position.y = 0.12; robot.add(body);
  const contact = new THREE.Mesh(new THREE.CircleGeometry(0.36, 48), new THREE.MeshBasicMaterial({ color: C.dark, transparent: true, opacity: 0.28, depthWrite: false }));
  contact.rotation.x = -Math.PI / 2; contact.position.y = 0.012; robot.add(contact);   /* contact shadow, so the moving disc needs no shadow redraw */
  const rim = new THREE.Mesh(new THREE.TorusGeometry(0.3, 0.025, 8, 64), new THREE.MeshStandardMaterial({ color: C.paper, roughness: 0.4 }));
  rim.rotation.x = Math.PI / 2; rim.position.y = 0.22; robot.add(rim);
  const head = new THREE.Mesh(new THREE.BoxGeometry(0.34, 0.03, 0.06), new THREE.MeshStandardMaterial({ color: C.acc, emissive: C.accDeep, emissiveIntensity: 0.25 }));
  head.position.set(0.17, 0.235, 0); robot.add(head);
  /* an accent ring on the floor and its name, so the disc reads at a glance, like the callout on the drawing */
  const ring = new THREE.Mesh(new THREE.RingGeometry(0.42, 0.52, 64), new THREE.MeshBasicMaterial({ color: C.acc, transparent: true, opacity: 0.9, depthWrite: false }));
  ring.rotation.x = -Math.PI / 2; ring.position.y = 0.02; robot.add(ring);
  const tagRobot = label('Sushruta', '#8E93DE', '#111320', 0.5, 0); tagRobot.position.set(0, 0.9, 0); robot.add(tagRobot); labels.push(tagRobot);

  /* routes, as on the plan: the rest of the run dotted, the driven part soft indigo, the current leg (since the last stop) thick deep indigo */
  const lm = (color, width, dashed) => new LineMaterial({ color, linewidth: width, dashed, dashSize: 0.06, gapSize: 0.22, worldUnits: false });
  const ahead = new Line2(new LineGeometry(), lm(C.ahead, 2.2, true)), done = new Line2(new LineGeometry(), lm(0x7A7FCF, 3, false)), leg = new Line2(new LineGeometry(), lm(C.accDeep, 6, false));
  scene.add(ahead, done, leg);
  let D = null, T = 0, pts = [], legKey = '';
  function routes() {
    pts = []; for (let i = 0; i < D.r.length; i += 2) { const [x, y] = P2W(D.r[i], D.r[i + 1]); pts.push(x, 0.045, -y); }
    for (const l of [ahead, done]) { l.geometry.dispose(); l.geometry = new LineGeometry(); l.geometry.setPositions(pts); }
    ahead.computeLineDistances(); legKey = '';
  }
  function place() {
    const f = Math.min(T / D.dt, D.r.length / 2 - 1.0001), i = Math.floor(f), u = f - i;
    const px = D.r[2 * i] + (D.r[2 * i + 2] - D.r[2 * i]) * u, py = D.r[2 * i + 1] + (D.r[2 * i + 3] - D.r[2 * i + 1]) * u;
    const [x, y] = P2W(px, py); robot.position.copy(W3(x, y)); robot.rotation.y = -(D.a[i] + (D.a[i + 1] - D.a[i]) * u);
    done.geometry.instanceCount = Math.max(0, i);
    const stop = D.w.find(s => s[0] <= T && T <= s[1]), prev = D.w.filter(s => s[1] <= T).pop();
    const j0 = stop ? i : Math.max(0, Math.floor((prev ? prev[1] : 0) / D.dt)), key = j0 + ':' + i;
    if (key !== legKey) {   /* rebuilt at the data rate, not every frame */
      legKey = key; const p = pts.slice(3 * j0, 3 * (i + 1));
      leg.geometry.dispose(); leg.geometry = new LineGeometry(); leg.geometry.setPositions(p.length >= 6 ? p : [0, -9, 0, 0, -9, 0]);
    }
  }

  /* camera: orthographic like an architect's drawing. Explorer: two views, drag to turn or pan, no wheel zoom, so the page
     still scrolls over the model. Hero: one fixed view at the angle of the drawing it replaces (turned 30 degrees,
     seen from 37 degrees above), no interaction. */
  const cam = film ? new THREE.PerspectiveCamera(8, 1, 1, 300) : new THREE.OrthographicCamera(-10, 10, 10, -10, 0.1, 200);
  const HERO_DIR = new THREE.Vector3(-0.4, 0.6, 0.693);
  let controls = null, tween = null;
  const tag = document.createElement('p'); tag.className = 'stage-tag v3tag'; tag.textContent = hero ? HERO_TAG : TAG;
  svg.after(canvas); (fig.querySelector('.stage-tag') || canvas).after(tag);   /* same order as the plan and its caption */
  if (film) {
    /* placed by view() */
  } else if (hero) {
    cam.position.copy(CENTER).add(HERO_DIR.clone().normalize().multiplyScalar(40)); cam.lookAt(CENTER);
  } else {
    controls = new OrbitControls(cam, canvas);
    controls.enableDamping = true; controls.enableZoom = false; controls.maxPolarAngle = Math.PI * 0.47; controls.target.copy(CENTER);
    const VIEWS = { arch: { dir: new THREE.Vector3(-0.55, 0.72, 0.42), rotate: true, label: 'Angled' }, top: { dir: new THREE.Vector3(0, 1, 0.0001), rotate: false, label: 'From above' } };
    cam.position.copy(CENTER).add(VIEWS.arch.dir.clone().normalize().multiplyScalar(40));
    const bar = document.createElement('div'); bar.className = 'v3views'; bar.setAttribute('role', 'group'); bar.setAttribute('aria-label', 'Camera of the 3D view');
    for (const [k, v] of Object.entries(VIEWS)) {
      const b = document.createElement('button'); b.type = 'button'; b.className = 'tool'; b.textContent = v.label; b.dataset.view = k;
      b.setAttribute('aria-pressed', String(k === 'arch'));
      b.addEventListener('click', () => {
        bar.querySelectorAll('[data-view]').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
        controls.enableRotate = v.rotate;
        const to = CENTER.clone().add(v.dir.clone().normalize().multiplyScalar(40));
        tween = { t0: performance.now(), dur: still.matches ? 0 : 900, p: cam.position.clone(), t: controls.target.clone(), to }; need();
      });
      bar.append(b);
    }
    if(document.documentElement.matches('.index')){
      const lower=document.createElement('button');
      lower.className='tool'; lower.type='button';lower.textContent='Low cut';
      lower.title='Lower the cut through the building and equipment to reveal the route';
      lower.setAttribute('aria-pressed','false');
      lower.onclick=()=>{
        const low=lower.getAttribute('aria-pressed')!=='true';
        lower.setAttribute('aria-pressed',String(low));
        sectionMove={start:performance.now(),from:slice.constant,to:low ? .36 : 1.4};
        need();
      };
      bar.append(lower);
    }
    fig.append(bar);
    controls.addEventListener('change', need);
  }

  /* drawing on demand: frames only while the camera moves or the replay changes */
  let pending = false;
  const V1 = new THREE.Vector3(), V2 = new THREE.Vector3();
  function need() { if (!pending) { pending = true; requestAnimationFrame(frame); } }
  function frame(now) {
    pending = false;
    if (sectionMove) {
      const t=still.matches ? 1 : Math.max(0,Math.min(1,(now-sectionMove.start)/720));
      slice.constant=sectionMove.from+(sectionMove.to-sectionMove.from)*t*t*(3-2*t);
      if(t===1){sectionMove=null; renderer.shadowMap.needsUpdate=true;}
      else need();
    }
    if (tween) {
      const k = tween.dur ? Math.min(1, (now - tween.t0) / tween.dur) : 1, e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
      cam.position.lerpVectors(tween.p, tween.to, e); controls.target.lerpVectors(tween.t, CENTER, e);
      if (k >= 1) tween = null;
    }
    const moving = controls ? controls.update() : false;
    const ch = Math.max(1, canvas.clientHeight);
    for (const s of labels) {
      const upp = film ? 2 * Math.tan(cam.fov * Math.PI / 360) * s.getWorldPosition(V1).sub(cam.position).dot(cam.getWorldDirection(V2)) / ch : (cam.top - cam.bottom) / cam.zoom / ch;
      s.scale.set(s.userData.px[0] * upp, s.userData.px[1] * upp, 1);
    }
    renderer.render(scene, cam);
    if (tween || moving) need();
  }
  function resize() {
    if (hero && !film) {   /* lay the canvas over the drawing's own box */
      const a = svg.getBoundingClientRect(), b = fig.getBoundingClientRect();
      Object.assign(canvas.style, { left: a.left - b.left + 'px', top: a.top - b.top + 'px', width: a.width + 'px', height: a.height + 'px' });
    }
    const w = canvas.clientWidth, h = canvas.clientHeight; if (!w || !h) return;
    if (film) renderer.setPixelRatio(Math.min(devicePixelRatio, 2, Math.sqrt(5e6 / (w * h))));   /* a full window: at most 5 million pixels a frame */
    renderer.setSize(w, h, false);
    for (const l of [ahead, done, leg]) l.material.resolution.set(w * renderer.getPixelRatio(), h * renderer.getPixelRatio());
    if (film) { cam.aspect = w / h; if (F.v) view(F.v); return; }
    const a = w / h, half = hero ? (a > 1.65 ? 6.7 : 11 / a) : (a > 1 ? 7.6 : 10);
    Object.assign(cam, { left: -half * a, right: half * a, top: half, bottom: -half }); cam.updateProjectionMatrix();
    need();
  }
  /* film camera. at: the point looked at (null: the middle of the floor, 'robot': the robot); span: metres of floor from top to
     bottom of the frame at that point; fov: a narrow one from far away looks like the drawing, a wide one from close by like a
     room; az, el: where the camera stands, in degrees; sx, sy: where the point sits in the frame, 0 to 1 */
  const F = { v: null };
  function view(v) {
    F.v = v;
    const w = canvas.clientWidth, h = canvas.clientHeight; if (!w || !h) return;
    const at = V1.copy(CENTER).lerp(robot.position, v.follow), az = v.az * Math.PI / 180, el = v.el * Math.PI / 180;
    const dist = v.span / 2 / Math.tan(v.fov * Math.PI / 360);
    cam.fov = v.fov; cam.near = Math.max(0.2, dist - 30); cam.far = dist + 40;
    cam.position.set(Math.cos(el) * Math.cos(az), Math.sin(el), Math.cos(el) * Math.sin(az)).multiplyScalar(dist).add(at); cam.lookAt(at);
    cam.setViewOffset(w, h, (0.5 - v.sx) * w, (0.5 - v.sy) * h, w, h);
    need();
  }
  /* the metres the drawing shows from top to bottom of a frame as tall as the canvas, and where its middle sits */
  function start() {
    const a = svg.getBoundingClientRect(), b = canvas.getBoundingClientRect(), r = a.width / a.height, half = r > 1.65 ? 6.7 : 11 / r;
    return { span: 2 * half / a.height * b.height, sx: (a.left + a.width / 2 - b.left) / b.width, sy: (a.top + a.height / 2 - b.top) / b.height };
  }
  /* the room with the X-ray: a hatched floor and a warm light while it is on; the rest of the floor goes darker */
  let hatch = null, lamp = null;
  function zone(polys) {
    const sh = polys.map(p => p.map(([x, y]) => new THREE.Vector2(...P2W(x, y)))), s = new THREE.Shape(sh[0]); s.holes = sh.slice(1).map(p => new THREE.Path(p));
    const c = document.createElement('canvas'), g = c.getContext('2d'); c.width = c.height = 128;
    g.fillStyle = 'rgba(229,87,74,.38)'; g.fillRect(0, 0, 128, 128); g.strokeStyle = 'rgba(229,87,74,1)'; g.lineWidth = 34;
    for (const o of [-128, 0, 128]) { g.beginPath(); g.moveTo(o - 20, 148); g.lineTo(o + 148, -20); g.stroke(); }
    const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace; tex.wrapS = tex.wrapT = THREE.RepeatWrapping; tex.repeat.set(1.7, 1.7); tex.anisotropy = 8;
    hatch = new THREE.Mesh(new THREE.ShapeGeometry(s), new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: 0, depthWrite: false }));
    hatch.rotation.x = -Math.PI / 2; hatch.position.y = 0.03; hatch.visible = false;
    const box = new THREE.Box2().setFromPoints(sh[0]), m = box.getCenter(new THREE.Vector2());
    lamp = new THREE.PointLight(0xE5574A, 0, 9, 1.4); lamp.position.copy(W3(m.x, m.y, 1.7));
    scene.add(hatch, lamp);
  }
  function mood(on, close) {
    if (hatch) { hatch.visible = on > 0.01; hatch.material.opacity = 0.8 * on; lamp.intensity = 26 * on; }
    /* close by, the pale floor fills the frame: less light there, and least while the X-ray is on */
    const q = Math.max(on, 0.42 * close);
    sun.intensity = 2.2 - 1.55 * q; sky.intensity = 0.9 - 0.6 * q; scene.environmentIntensity = 0.55 - 0.33 * q;
    for (const l of labels) if (l !== tagRobot) l.material.opacity = 1 - close;
    need();
  }
  new ResizeObserver(resize).observe(hero && !film ? svg : canvas);

  return {
    view, start, zone, mood,
    show(on) { fig.classList.toggle('v3on', on); if (on) resize(); },
    draw(d, t) { if (!fig.classList.contains('v3on')) return; if (d !== D) { D = d; routes(); } T = t; place(); need(); }
  };
}
