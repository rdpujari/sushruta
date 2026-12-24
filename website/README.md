# Sushruta website

This folder (`website/` in [rdpujari/sushruta](https://github.com/rdpujari/sushruta)) is the source of the project site. Run every command below from this folder.

The source of the Sushruta site: a static page that replays five recorded simulation runs of the Sushruta mission
software (ROS 2 Jazzy) for the Healthcare Challenge @ RoboCup 2027. It is an independent project. It has not qualified
or been accepted, the runs are not official results, and no physical robot has run this code. The scenarios are
simulated; nothing here is clinically validated.

**[Live site](https://sushruta-robotics.vercel.app)** · [Mission software](../README.md) · [Run it locally](#run-it-locally) · [Licence](#licence)

There is no build step and no framework, and the page makes no third-party requests. The page is `index.html`,
`styles.css` and `app.js`. The recorded runs load on demand from `data/`, and the fonts are local subsets in `fonts/`.

## Run it locally

Any static file server works:

    python -m http.server 8000

then open http://localhost:8000/. The security headers in `vercel.json` (a strict Content-Security-Policy with no
inline styles or scripts) apply only when a server sends them. If you change the page, test with a server that sends
them. Useful query strings:
- `?order=HEART_ATTACK` opens a run in the Explorer, and `&xt=486.8` seeks it to a recorded time.
- `?t=486.8` holds the hero on a recorded time inside its excerpt (458 to 541 s).
- `?pace=fixed` plays at a fixed 24x instead of reading pace.

## Replay and diagrams

The [Explorer](https://sushruta-robotics.vercel.app/#explorer) opens a recorded simulation at a chosen milestone. The [system diagram](https://sushruta-robotics.vercel.app/#system) traces seven message paths. [Results](https://sushruta-robotics.vercel.app/#results) compares times, distances and milestones. These interactions are in `lab.js` and `lab.css`. Smaller screens use `routes.js` for the mission thumbnails. Phones start paused.

## Wide screens

`wide.js` and `wide.css` hold what only screens from 1100 px get: the opening that plays as you scroll, the route drawing on each
mission card and the large result figures. `app.js` loads `wide.js` there and nowhere else. The opening shows recorded time 458 to
541 s of the heart-attack run; the seconds it counts are the recorded robot line (486.8 s) to the recorded message "X-ray OFF"
(519.0 s). It needs a mouse, WebGL 2 and a window at least 640 px high; with reduced motion, data saving, `?t=` or `?pace=fixed`
the page keeps the replay with its buttons. `python tools/make_cards.py` writes the routes in `data/cards.json` from the replay files.

## Rebuild the floor model (corresponding source)

The footer links to the current source. The model notices pin the original mesh sources and packing tools to commit 8d12737.

For the V2 Blender artwork, run these commands from this directory in a clean checkout with Blender 4.3 and FFmpeg.

    mkdir -p frames
    blender -b -P tools/render.py -- floor
    blender -b -P tools/render.py -- mark
    ffmpeg -i floor.png -quality 90 cutaway.webp
    ffmpeg -framerate 24 -i frames/%03d.png -c:v libwebp_anim -loop 1 turn.webp
    ffmpeg -framerate 24 -i frames/%03d.png -vf scale=260:260:flags=lanczos -c:v libwebp_anim -quality 76 -loop 1 turn-small.webp
    gzip -9nc 3d/hospital.glb > 3d/hospital.glb.gz

The compressed model and original binary contain the same scene. Older browsers can load the original directly.

The raised floor model in the page is derived from the Hospital Controller collision meshes. Those meshes are in
`upstream/meshes/`, unmodified, as published at commit bf678d5, with the upstream LICENSE and NOTICE files (see
`upstream/meshes/README.txt`). To rebuild:

    pip install numpy contourpy        # tested with numpy 2.3.3 and contourpy 1.3.3
    python tools/make_plan_layers.py upstream/meshes plan-layers.json
    python -c "import json,sys; sys.path.insert(0,'tools'); from make_model import model; open('model-h.svg.txt','w',encoding='utf-8').write(model(json.load(open('plan-layers.json',encoding='utf-8')),'h')[0])"
    python -c "h=open('index.html',encoding='utf-8').read(); b=h.split('<!-- DATA:BEGIN model-h -->')[1].split('<!-- DATA:END model-h -->')[0].strip(chr(10)); print('same as the page:', b==open('model-h.svg.txt',encoding='utf-8').read())"

`model-h.svg.txt` is the same markup as the block between `<!-- DATA:BEGIN model-h -->` and
`<!-- DATA:END model-h -->` in `index.html`, character for character. The Explorer clones that block when the page
starts. `tools/build_data.py` writes it into the page in the same way. `og.png` is a screenshot of the page's own
model and route, made by `tools/make_og.py`.

## Rebuild the 3D model (corresponding source)

The optional 3D view in the Mission Explorer loads `3d/hospital.glb`. It is packed from the Hospital Controller
visual meshes in `upstream/visual/`, unmodified, as published at commit bf678d5 (see `upstream/visual/README.txt`
and `licenses/3d-model.txt`). To rebuild it and compare:

    python tools/pack_public.py upstream/visual rebuilt
    python -c "print('same as the page:', open('rebuilt/hospital.glb','rb').read()==open('3d/hospital.glb','rb').read())"

The view is drawn with three.js r187 (MIT, `3d/three/LICENSE`). On screens at least 960 px wide, with a mouse and
WebGL, the opening map becomes the 3D view once the page has loaded (not with Save-Data on), and the Mission Explorer
offers it through its "3D view" button. Its code and model are not part of the first view; the flat drawing is shown
first and stays as the fallback.

## What cannot be rebuilt from this repository

- **The recorded routes** (`data/*.json`). `tools/build_data.py` makes them from the simulation recordings, which are
  not published. They hold private test material, and lab values spoken during a run are withheld (`tools/redact.py`
  shows how). The files in `data/` are the published result.
- **The result numbers in the page.** `tools/fill.py` writes them from the run reports in JSON form, which are not
  published. The same reports in Markdown, from the same runs, are in the mission-software repository at a pinned
  revision. Every evidence link in the page points at that revision.

## Checks

    python tools/check.py IDEAL_DIR GAZEBO_DIR PHASE_B_DIR PREVIOUS_INDEX   # static checks: numbers, claims, links, privacy, page weight
    python tools/qa.py sweep|picker|touch|loadrace|agree|firstvisit|focusvis|reflow|targets|contrast|net http://localhost:8000 index.html
    python tools/qa.py perf  http://localhost:8000 index.html [OUT.json]

`check.py` needs the private run directories. `qa.py` needs Playwright for Python. Its tests drive a real browser:
- `agree`: the data, the drawing, the timeline and the transcript agree for every run;
- `loadrace`: switching runs while one loads;
- `firstvisit`: the first visit loads one run, lazily;
- `focusvis` and `reflow`: focus, zoom and text spacing;
- `targets`: pointer target size;
- `contrast`: the marks on the floor model keep 3:1 against both floor tones;
- `net`: headers on every response, no other origin, no CSP violation.

## Licence

The page, its scripts and the tools are under GPL-3.0-or-later (`licenses/GPL-3.0.txt`). The floor model is derived
from the Hospital Controller collision meshes, Copyright (c) 2026 Siemens Healthineers AG, GPL-3.0-or-later (see
`licenses/floor-model.txt` and `upstream/meshes/`), and so is the 3D model (`licenses/3d-model.txt` and
`upstream/visual/`). three.js is under the MIT licence (`licenses/three.js.txt`). The fonts are under the SIL Open Font License 1.1 (see
`fonts/LICENSES.txt`). The licence covers copyright only. It grants no rights in the project name or its visual
identity.
