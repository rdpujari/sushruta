# SPDX-License-Identifier: GPL-3.0-or-later
"""ROS-free smoke test of all five missions.

ROS modules are stubbed, the Hospital Controller is replaced by an in-process
fake (doors/CT/lab/OR succeed after the official durations scaled down), the
patient follows the robot, and every question gets a canned answer. The real
robot code (planning, door handling, motion integration, cleaning coverage,
mission scripts) runs unchanged, 10x faster than real time.

    python test/offline_mission_sim.py <mesh_dir> [ORDER ...]
"""
import math
import os
import sys
import threading
import time
import types
from unittest.mock import MagicMock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
SPEED = 10.0


class _Any(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith('__'):
            raise AttributeError(name)
        m = MagicMock(name=f'{self.__name__}.{name}')
        setattr(self, name, m)
        return m


class _Node:
    def __init__(self, *a, **k):
        pass


class _Goal:
    CLEAN_OR, COLLECT_LAB, GUIDE_CT, HEART_ATTACK, SURGICAL_ASSIST = range(5)
    PHASE_QUEUED, PHASE_NAVIGATING, PHASE_EXECUTING, PHASE_DONE = 5, 6, 7, 8


for mod in ['rclpy', 'rclpy.action', 'rclpy.callback_groups', 'rclpy.clock', 'rclpy.executors', 'rclpy.node',
            'rclpy.qos', 'ament_index_python', 'ament_index_python.packages', 'geometry_msgs',
            'geometry_msgs.msg', 'nav_msgs', 'nav_msgs.msg', 'std_msgs', 'std_msgs.msg', 'tf2_ros',
            'visualization_msgs', 'visualization_msgs.msg', 'hospital_interfaces',
            'hospital_interfaces.action', 'hospital_interfaces.msg', 'hospital_interfaces.srv',
            'action_msgs', 'action_msgs.msg']:
    sys.modules[mod] = _Any(mod)
sys.modules['rclpy.node'].Node = _Node
sys.modules['hospital_interfaces.action'].ExecuteTask = types.SimpleNamespace(Goal=_Goal)

import numpy as np  # noqa: E402
import yaml  # noqa: E402

from sushruta_hcc import geometry as G  # noqa: E402
from sushruta_hcc import missions  # noqa: E402
from sushruta_hcc import robot_node as RN  # noqa: E402
from sushruta_hcc import sim_core as S  # noqa: E402


class FakeHC:
    """Behaves like the official controllers: actions take time, doors move."""
    def __init__(self, r, door_ids):
        self.r = r
        self.pct = {d: 0.0 for d in door_ids}
        self.moving = {d: False for d in door_ids}
        self.table_up = False
        self.or_state = types.SimpleNamespace(cleanliness=0, xray_active=False)
        self.calls = []

    def _t(self, sec):
        self.r.sleep(sec / SPEED * SPEED)      # r.sleep is already scaled

    def wait_ready(self, timeout=30.0):
        return True

    def door_pct(self, d):
        return self.pct[d]

    def door_state(self, d):
        if self.moving[d]:
            return 1 if self.pct[d] < 50 else 3          # OPENING / CLOSING
        return 2 if self.pct[d] >= 100 else 0

    def door_command(self, d, open_, wait=True, timeout=40.0):
        self.calls.append(('door', d, open_))
        if os.environ.get('DOORLOG') and d == os.environ['DOORLOG']:
            p = self.r.dd.pose
            print(f'    DOOR {d} {"OPEN" if open_ else "CLOSE"} wait={wait} pct={self.pct[d]} '
                  f'robot=({p.x:.2f},{p.y:.2f}) patient={self.r.patient_xy} t={time.monotonic():.1f}')
        want = 100.0 if open_ else 0.0
        while self.moving[d]:                 # like hc_client: wait until the door settles
            time.sleep(0.01)
        if self.pct[d] == want:
            return True
        self.moving[d] = True                 # the real controller rejects goals meanwhile

        def move():
            time.sleep(5.0 / SPEED)
            self.pct[d] = want
            self.moving[d] = False
        if wait:
            move()
        else:
            threading.Thread(target=move, daemon=True).start()
        return True

    def tabletop_out(self):
        return True

    def table_move(self, up, timeout=40.0):
        self.calls.append(('table', up))
        if self.table_up != up:
            time.sleep(5.0 / SPEED)
        self.table_up = up
        return True

    def run_scan(self, timeout=120.0):
        self.calls.append(('scan',))
        time.sleep(20.0 / SPEED)
        self.table_up = True
        return True

    def scan_start_async(self):
        self.calls.append(('scan_async',))
        return time.monotonic()

    def scan_poll(self, h):
        if time.monotonic() - h < 20.0 / SPEED:
            return None
        self.table_up = True
        return True, 'SUCCEEDED/COMPLETED'

    def analyse_blood(self, timeout=120.0):
        self.calls.append(('lab',))
        time.sleep(10.0 / SPEED)
        return dict(valid=True, ctnt=52.0, ctni=80.0, ck_mb=9.0, abnormal=True)

    def or_query(self):
        return self.or_state

    def xray_active(self):
        return self.or_state.xray_active

    def set_clean(self):
        self.calls.append(('or_clean',))
        self.or_state.cleanliness = 1
        return True


SILENT_PATIENT = '--silent-patient' in sys.argv


def canned(A):
    return (f'Yes, my name is {A["task1"]["patient_name"]} / {A["final"]["patient_name"]}, CT '
            'appointment. Done, I am ready, lying, okay I follow, sitting. Blood sample taken, tube '
            'in the rack. Got it, thank you. Go ahead.')


def make_robot(mesh_dir):
    cfg = os.path.join(ROOT, 'config')
    from sushruta_hcc.config import load_assumptions
    A = load_assumptions(os.path.join(cfg, 'assumptions.yaml'))
    print('scenario overlay:', A['_private_overlay'] or 'none (public placeholders)')
    door_cfg = yaml.safe_load(open(os.path.join(cfg, 'doors.yaml'), encoding='utf-8'))['doors']
    r = RN.SushrutaRobot.__new__(RN.SushrutaRobot)
    R = A['robot']
    r.A, r.rid, r.radius = A, R['id'], R['radius']
    r.world = G.World.from_meshes(mesh_dir, door_cfg)
    r.patient_only = np.zeros((G.NY, G.NX), bool)
    for p in A['pathways']['patient_only'].values():
        r.patient_only |= G.polygon_mask(p)
    r.staff_only = np.zeros((G.NY, G.NX), bool)
    for p in A['pathways']['staff_only'].values():
        r.staff_only |= G.polygon_mask(p)
    r.or_mask = G.polygon_mask(A['rooms']['intervention_or'])
    r.sterile_mask = G.polygon_mask(A['task4']['sterile_zone'])
    r.sterile_active, r.no_go_extra, r.coverage, r.tool_on = False, None, None, False
    px, py, pyaw = R['parking']
    r.dd = S.DiffDrive(S.Pose2D(px, py, pyaw), v_max=R['v_max'], a_max=R['a_max'], w_max=R['w_max'])
    r.trail = S.Trail()
    r.trail.push(px, py)
    t2 = A['task2']
    r.trolley = S.Follower(S.Pose2D(*t2['trolley_start']), gap=t2['hitch_length'], v_max=2.0)
    r.trolley_attached, r.trolley_items, r.carried = False, [], []
    r.mode, r.patient_xy = 'alone', None
    r.lock = threading.RLock()
    r.intent_text, r.current_task, r.busy, r.cancel_flag, r.goal_handle = '', None, False, False, None
    r.heard, r.safety_stops, r.safety_hit, r._occ_key = [], 0, False, None
    r.ms_log = []
    r.door_token = {}
    r.backend, r.base_pose = 'ideal', None
    r.dt = 1.0 / R['pose_rate']
    r.last_viz = time.monotonic() + 1e9
    r.hc = FakeHC(r, list(r.world.doors))
    r._occ_raw = r.world.occupancy()
    r._fp_offsets = G.disc_offsets(r.radius - 0.03)
    for name in ('pose_pub', 'intent_pub', 'say_pub', 'event_pub', 'marker_pub', 'viz_pub',
                 'path_pub', 'map_pub', 'tf'):
        setattr(r, name, MagicMock())
    r.get_clock = MagicMock()
    r.get_logger = lambda: types.SimpleNamespace(info=lambda *a: None, warn=print, error=print)
    r._publish_pose = lambda: None
    r._publish_path = lambda pts: None
    r.events = []
    r.report = lambda kind, **d: r.events.append(dict(d, type=kind, t=time.monotonic()))

    real_sleep = time.sleep

    def sleep(sec):
        t0 = time.monotonic()
        while time.monotonic() - t0 < sec / SPEED:
            r.check_cancel()
            real_sleep(0.005)
    r.sleep = sleep

    def ask(text, expect, speaker=None, timeout=45.0, retries=1):
        r.events.append(dict(type='say', text=text, t=time.monotonic()))
        real_sleep(0.05)
        if speaker == 'patient' and SILENT_PATIENT:
            real_sleep(0.2)
            return None
        if 'which one' in text.lower():
            return 'Type B, please.'
        if 'take it from the opened package' in text.lower() and r.current_task == 'SURGICAL_ASSIST':
            r.heard.append((time.monotonic(), 'operator',
                            f'Oh no, the {A["task4"]["dropped_item"]} has fallen on the floor.'))
        if 'how can i assist' in text.lower():
            return A['task4']['operator_request']
        return canned(A)
    r.ask = ask
    r.leaving = False
    r._was_in_or = False

    def say(text):
        r.events.append(dict(type='say', text=text, t=time.monotonic()))
        if 'goodbye' in text.lower():
            r.leaving = True
        if 'operating room is ready for the intervention' in text.lower():
            def xray():                # organiser: fluoroscopy on, later off
                time.sleep(1.0)
                r.hc.or_state.xray_active = True
                time.sleep(1.5)
                item = A['final']['requested_item'].replace('_', ' ')
                r.heard.append((time.monotonic(), 'operator',
                                f'This is the wrong type. Please bring {item}.'))
                r.events.append(dict(type='xray', on=True, t=time.monotonic()))
                time.sleep(3.0)
                r.hc.or_state.xray_active = False
                r.events.append(dict(type='xray', on=False, t=time.monotonic()))
            threading.Thread(target=xray, daemon=True).start()
    r.say = say
    return r


def run(mesh_dir, orders):
    r = make_robot(mesh_dir)
    patient = S.Follower(S.Pose2D(15.6, 0.6, 0.0), gap=1.0, v_max=0.8)
    stop = threading.Event()
    collisions = []

    def sim():
        while not stop.is_set():
            r._sim_step()
            if r.leaving:
                ex = r.A['task1']['patient_exit']
                d = math.dist(patient.pose.xy(), ex)
                if d > 0.03:
                    patient.pose.x += (ex[0] - patient.pose.x) / d * 0.03
                    patient.pose.y += (ex[1] - patient.pose.y) / d * 0.03
            elif r.mode == 'escort':
                patient.step(r.trail, r.dt)
            r.patient_xy = patient.pose.xy() if r.current_task in ('GUIDE_CT', 'HEART_ATTACK') else None
            # independent collision check against static map + current doors (closed parts)
            if r.safety_stops != getattr(r, '_ss_seen', 0):
                r._ss_seen = r.safety_stops
                p = r.dd.pose
                hits = []
                nx, ny = p.x + 0.15 * math.cos(p.yaw), p.y + 0.15 * math.sin(p.yaw)
                cx, cy = G.w2g(nx, ny)
                for dx, dy in r._fp_offsets:
                    if G.in_grid(cx + dx, cy + dy) and r._occ_raw[cy + dy, cx + dx]:
                        hits.append(G.g2w(cx + dx, cy + dy))
                print('    SAFETY STOP', round(p.x, 2), round(p.y, 2), 'yaw', round(p.yaw, 2),
                      'intent:', r.intent_text, '| hit cells', [tuple(round(v, 2) for v in h) for h in hits[:3]],
                      '| open doors', {d: v for d, v in r.hc.pct.items() if v > 0})
            if r._collides(r.dd.pose.x, r.dd.pose.y):
                collisions.append((round(r.dd.pose.x, 2), round(r.dd.pose.y, 2)))
            if r.sterile_active:      # same check as the referee (radius - 4 cm)
                cx, cy = G.w2g(r.dd.pose.x, r.dd.pose.y)
                for dx, dy in G.disc_offsets(r.radius - 0.04):
                    if G.in_grid(cx + dx, cy + dy) and r.sterile_mask[cy + dy, cx + dx]:
                        collisions.append(('STERILE', round(r.dd.pose.x, 2), round(r.dd.pose.y, 2)))
                        break
            ix, iy = G.w2g(r.dd.pose.x, r.dd.pose.y)
            inside = bool(r.or_mask[iy, ix])
            if inside and not r._was_in_or and r.hc.or_state.xray_active:
                collisions.append(('ENTERED_OR_DURING_XRAY', round(r.dd.pose.x, 2)))
            r._was_in_or = inside
            if r.trolley_attached:     # towed trolley footprint vs walls / closed doors
                t = r.trolley.pose
                c, s_ = math.cos(t.yaw), math.sin(t.yaw)
                for a_ in (-0.26, 0.0, 0.26):
                    for b_ in (-0.14, 0.14):
                        ix, iy = G.w2g(t.x + a_ * c - b_ * s_, t.y + a_ * s_ + b_ * c)
                        if G.in_grid(ix, iy) and r._occ_raw[iy, ix]:
                            collisions.append(('trolley', round(t.x, 2), round(t.y, 2)))
            time.sleep(r.dt / SPEED)
    threading.Thread(target=sim, daemon=True).start()
    summary = []
    for order in orders:
        r.current_task = order
        r.leaving = False
        r.events.clear()
        collisions.clear()
        if order in ('GUIDE_CT', 'HEART_ATTACK'):
            st = r.A['task1']['patient_start']
            patient.pose.x, patient.pose.y = st[0], st[1]
            r.patient_xy = (st[0], st[1])
        if order in ('CLEAN_OR', 'HEART_ATTACK'):
            r.hc.or_state.cleanliness = 0
        t0 = time.monotonic()
        try:
            ok, msg = getattr(missions, order.lower())(r)
        except Exception as exc:  # noqa: BLE001
            import traceback
            traceback.print_exc()
            ok, msg = False, f'EXCEPTION {exc!r}'
        el = (time.monotonic() - t0) * SPEED
        ms = [e for e in r.events if e['type'] == 'milestone']
        cnt = {s: sum(m['status'] == s for m in ms) for s in ('achieved', 'simulated', 'failed')}
        failed = [m['id'] for m in ms if m['status'] == 'failed']
        reent = [e for e in r.events if e['type'] == 'reentry_cleaned']
        stops = [e for e in r.events if e['type'] == 'safety_stop']
        cleaning = [e for e in r.events if e['type'] == 'cleaning_done']
        print(f'\n=== {order}: ok={ok} "{msg}"  ~{el:.0f} s sim time')
        print(f'    milestones {cnt}  failed={failed}')
        print(f'    collisions(samples)={len(collisions)} {collisions[:3]}  safety_stops={len(stops)}  '
              f'reentry_events={len(reent)}  cleaning={cleaning[:1]}')
        if stops:
            print('    safety stops at', [(round(e['x'], 2), round(e['y'], 2)) for e in stops])
        evs = [(e['type'], e.get('what') or e.get('label') or e.get('on'))
               for e in r.events if e['type'] in ('xray', 'timeout', 'replan', 'plan_failed')]
        if evs:
            print('    events', evs)
        print(f'    final pose ({r.dd.pose.x:.2f},{r.dd.pose.y:.2f})  trolley '
              f'({r.trolley.pose.x:.2f},{r.trolley.pose.y:.2f})')
        summary.append((order, ok, cnt, failed, len(collisions)))
        r.coverage, r.no_go_extra, r.sterile_active = None, None, False
        r.set_mode('alone') if hasattr(r, 'set_mode') else None
    stop.set()
    return summary


if __name__ == '__main__':
    mesh = sys.argv[1]
    orders = [a for a in sys.argv[2:] if not a.startswith('--')] or ['GUIDE_CT', 'COLLECT_LAB', 'CLEAN_OR', 'SURGICAL_ASSIST', 'HEART_ATTACK']
    res = run(mesh, orders)
    bad = [o for o in res if not o[1] or o[3] or o[4]]
    print('\nALL PASS' if not bad else f'\nISSUES: {[b[0] for b in bad]}')
