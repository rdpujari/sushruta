# SPDX-License-Identifier: GPL-3.0-or-later
"""Check the laboratory poses in config/assumptions.yaml against the real map.

The lab is small and has one door, and a towed trolley always ends up behind the
robot. So the drop pose and the analyser stand are only safe if the plans still
exist when the trolley comes to rest a little differently. For each hitch angle
error and position error below, with the trolley left where it was dropped:

  * tow-in: parking -> pre-drop point (towing inflation), then the straight run
  * leave:  drop -> analyser stand -> parking
  * return: parking -> analyser stand (a later order, trolley still in the lab)

    python test/lab_layout_check.py <mesh_dir>
"""
import math
import os
import sys

import numpy as np
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from sushruta_hcc import geometry as G  # noqa: E402
from sushruta_hcc.config import load_assumptions  # noqa: E402

HITCH = (-0.25, -0.12, 0.0, 0.12, 0.25)                                  # rad
SHIFT = ((0, 0), (0.05, 0), (-0.05, 0), (0, 0.05), (0, -0.05))          # m


def trolley_layer(x, y, yaw, half):
    g = np.zeros((G.NY, G.NX), np.uint8)
    c, s = math.cos(yaw), math.sin(yaw)
    for a in np.arange(-half[0], half[0] + 1e-6, 0.04):
        for b in np.arange(-half[1], half[1] + 1e-6, 0.04):
            ix, iy = G.w2g(x + a * c - b * s, y + a * s + b * c)
            if G.in_grid(ix, iy):
                g[iy, ix] = 1
    return g


def main(mesh_dir):
    cfg = os.path.join(ROOT, 'config')
    A = load_assumptions(os.path.join(cfg, 'assumptions.yaml'))
    doors = yaml.safe_load(open(os.path.join(cfg, 'doors.yaml'), encoding='utf-8'))['doors']
    occ = G.World.from_meshes(mesh_dir, doors).occupancy(assume_open=set(doors))
    R, T = A['robot'], A['task2']
    park = tuple(R['parking'][:2])
    drop, lead = T['trolley_drop_robot_pose'], T.get('trolley_drop_lead', 0.0)
    stand = tuple(T['analyser_pose'][:2])
    half, hitch = T.get('trolley_half_size', [0.30, 0.18]), T['hitch_length']
    D = tuple(drop[:2])
    pre = (D[0] - lead * math.cos(drop[2]), D[1] - lead * math.sin(drop[2]))
    failures = 0
    if not G.plan(occ, G.PlanRequest(park, pre, R['tow_plan_radius'])):
        print('FAIL tow-in: no path from parking to the pre-drop point', pre)
        failures += 1
    for h in HITCH:
        for dx, dy in SHIFT:
            yaw = drop[2] + h
            tx = D[0] - hitch * math.cos(yaw) + dx
            ty = D[1] - hitch * math.sin(yaw) + dy
            o = occ | trolley_layer(tx, ty, yaw, half)
            r = R['plan_radius']
            leave = (G.plan(o, G.PlanRequest(D, stand, r)) is not None
                     and G.plan(o, G.PlanRequest(stand, park, r)) is not None)
            back = G.plan(o, G.PlanRequest(park, stand, r)) is not None
            if not (leave and back):
                failures += 1
                print(f'FAIL hitch {h:+.2f} rad, shift ({dx:+.2f}, {dy:+.2f}) m: '
                      f'leave={leave} return={back}')
    n = 1 + len(HITCH) * len(SHIFT)
    print(f'lab layout: {n - failures}/{n} checks pass')
    return failures == 0


if __name__ == '__main__':
    sys.exit(0 if main(sys.argv[1]) else 1)
