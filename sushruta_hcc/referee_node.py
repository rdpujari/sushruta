# SPDX-License-Identifier: GPL-3.0-or-later
"""Independent rule monitor ("referee") and self-assessment report writer.

It never commands the robot. It only observes:
  /hospital/<id>/pose, /hospital/<id>/intent   interface requirements (rates)
  /hospital/<id>/events                        milestones, modes, HC commands
  /hospital/doors/states, /hospital/operating_room/state
and checks, while a mission runs:
  * pose and intent publication rates (limits from the private overlay's
    `interface_limits`; without it the rates are only reported)
  * no teleporting (implausible speed between consecutive poses)
  * no collision of the robot footprint with walls, furniture or closed doors
  * no entry into the intervention room while X-ray is active
  * no entry into the sterile zone while it is active
  * pathway discipline (patient-only areas not used alone, staff-only areas
    not used while escorting)
  * no re-entry into already cleaned floor
  * every Hospital Controller command accepted / succeeded

At mission end it writes ~/hcc_reports/<time>_<order>.json and .md.
Milestones count as: achieved (strict score), achieved + simulated (projected
score). All scores are a SELF-ASSESSMENT, not an official result; the quality
factors (technical/medical) are judged by the jury and are not estimated here.
Sub-task weights are read from the `scoring` section of the team's private
overlay (see config.py; never shipped). Without it only milestone tables are
reported.
"""
from __future__ import annotations

import json
import math
import os
import signal
import time
from collections import deque

import numpy as np
import rclpy
from rclpy.clock import Clock, ClockType
import yaml
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import PoseStamped
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

from hospital_interfaces.msg import DoorStateArray, OperatingRoomState

from . import geometry as G
from .config import load_assumptions

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)
RELIABLE = QoSProfile(depth=200, reliability=ReliabilityPolicy.RELIABLE)
TELEPORT_SPEED = 1.5          # m/s; robot v_max is 0.6
DEBOUNCE = 2.0                # s between two reports of the same violation kind


class Referee(Node):
    def __init__(self):
        super().__init__('sushruta_referee')
        share = get_package_share_directory('sushruta_hcc')
        self.declare_parameter('assumptions_file', os.path.join(share, 'config', 'assumptions.yaml'))
        self.declare_parameter('doors_file', os.path.join(share, 'config', 'doors.yaml'))
        self.declare_parameter('report_dir', os.path.expanduser('~/hcc_reports'))
        self.declare_parameter('mesh_dir', os.path.join(
            get_package_share_directory('hospital_description'), 'meshes', 'collision'))
        self.A = load_assumptions(self.get_parameter('assumptions_file').value)
        with open(self.get_parameter('doors_file').value, encoding='utf-8') as fh:
            door_cfg = yaml.safe_load(fh)['doors']
        self.S = self.A.get('scoring')
        self.limits = self.A.get('interface_limits')
        self.report_dir = self.get_parameter('report_dir').value
        os.makedirs(self.report_dir, exist_ok=True)

        self.rid = self.A['robot']['id']
        self.radius = self.A['robot']['radius']
        self.world = G.World.from_meshes(self.get_parameter('mesh_dir').value, door_cfg)
        self.offsets = G.disc_offsets(self.radius - 0.04)     # 4 cm grid tolerance
        self.zones = {
            'patient_only': [G.polygon_mask(p) for p in self.A['pathways']['patient_only'].values()],
            'staff_only': [G.polygon_mask(p) for p in self.A['pathways']['staff_only'].values()],
        }
        self.or_mask = G.polygon_mask(self.A['rooms']['intervention_or'])
        self.sterile_mask = G.polygon_mask(self.A['task4']['sterile_zone'])
        self.occ = self.world.occupancy()

        self.pose_t = deque(maxlen=400)
        self.intent_t = deque(maxlen=50)
        self.last_pose = None
        self.mode = 'alone'
        self.sterile = False
        self.xray = False
        self.in_or = False
        self.run = None
        self.last_flag = {}

        ns = f'/hospital/{self.rid}'
        self.create_subscription(PoseStamped, f'{ns}/pose', self._on_pose, LATCHED)
        self.create_subscription(String, f'{ns}/intent', self._on_intent, 10)
        self.create_subscription(String, f'{ns}/events', self._on_event, RELIABLE)
        self.create_subscription(DoorStateArray, '/hospital/doors/states', self._on_doors, LATCHED)
        self.create_subscription(OperatingRoomState, '/hospital/operating_room/state',
                                 self._on_or, LATCHED)
        self.create_timer(5.0, self._check_rates, clock=Clock(clock_type=ClockType.STEADY_TIME))
        self.get_logger().info(f'Referee watching {self.rid}; reports -> {self.report_dir}'
                               + ('' if self.S else ' (no private scoring overlay: milestones only)'))

    # ------------------------------------------------------------ helpers
    def violation(self, kind, **data):
        now = time.monotonic()
        if now - self.last_flag.get(kind, 0.0) < DEBOUNCE:
            return
        self.last_flag[kind] = now
        self.get_logger().warn(f'RULE CHECK: {kind} {data}')
        if self.run is not None:
            self.run['violations'].append(dict(kind=kind, t=now - self.run['t0m'], **data))

    def _footprint_hits(self, x, y, mask) -> bool:
        cx, cy = G.w2g(x, y)
        for dx, dy in self.offsets:
            ix, iy = cx + dx, cy + dy
            if G.in_grid(ix, iy) and mask[iy, ix]:
                return True
        return False

    # ---------------------------------------------------------- callbacks
    def _on_doors(self, msg):
        for d in msg.doors:
            if d.device_id in self.world.door_open:
                self.world.door_open[d.device_id] = float(d.percentage_open)
        self.occ = self.world.occupancy()

    def _on_or(self, msg):
        self.xray = bool(msg.xray_active)

    def _on_intent(self, _):
        self.intent_t.append(time.monotonic())

    def _on_pose(self, msg):
        now = time.monotonic()
        self.pose_t.append(now)
        x, y = msg.pose.position.x, msg.pose.position.y
        stamp = msg.header.stamp.sec + 1e-9 * msg.header.stamp.nanosec
        if self.last_pose is not None:
            t0, s0, x0, y0 = self.last_pose
            # Speed over the longer of two intervals: receipt times (a stall in the robot)
            # and header stamps (a stall in this referee delivers an old and a new pose back
            # to back). A real jump is fast by both. A stamp interval that is negative or
            # over 1 s is a clock step, so then only the receipt interval counts.
            ds = stamp - s0
            dt = max(now - t0, ds if 0.0 < ds < 1.0 else 0.0)
            if dt > 1e-3 and math.hypot(x - x0, y - y0) / dt > TELEPORT_SPEED and \
                    math.hypot(x - x0, y - y0) > 0.15:
                self.violation('teleport', x=x, y=y, jump=math.hypot(x - x0, y - y0))
        self.last_pose = (now, stamp, x, y)
        if self.run is None:
            return
        self.run['path_len'] += 0.0 if self.run['last_xy'] is None else \
            math.dist(self.run['last_xy'], (x, y))
        self.run['last_xy'] = (x, y)
        if self._footprint_hits(x, y, self.occ):
            self.violation('collision', x=round(x, 2), y=round(y, 2))
        cx, cy = G.w2g(x, y)
        inside = G.in_grid(cx, cy) and bool(self.or_mask[cy, cx])
        if inside and not self.in_or and self.xray:
            self.violation('entered_or_during_xray', x=x, y=y)
        self.in_or = inside
        if self.sterile and self._footprint_hits(x, y, self.sterile_mask):
            self.violation('sterile_zone_entered', x=round(x, 2), y=round(y, 2))
        if self.mode in ('alone', 'tow') and \
                any(G.in_grid(cx, cy) and m[cy, cx] for m in self.zones['patient_only']):
            self.violation('patient_pathway_used_without_patient', x=x, y=y)
        if self.mode == 'escort' and \
                any(G.in_grid(cx, cy) and m[cy, cx] for m in self.zones['staff_only']):
            self.violation('staff_pathway_used_with_patient', x=x, y=y)

    def _check_rates(self):
        if self.run is None:
            return
        now = time.monotonic()
        p = [t for t in self.pose_t if now - t <= 5.0]
        i = [t for t in self.intent_t if now - t <= 5.0]
        pr, ir = len(p) / 5.0, len(i) / 5.0
        self.run['rates'].append((round(pr, 1), round(ir, 1)))
        if self.limits:
            lo, hi = self.limits['pose_hz']
            if not lo <= pr <= hi:
                self.violation('pose_rate', hz=pr)
            lo, hi = self.limits['intent_hz']
            if not lo - 0.2 <= ir <= hi + 0.2:     # measurement tolerance over 5 s windows
                self.violation('intent_rate', hz=ir)

    def _on_event(self, msg):
        ev = json.loads(msg.data)
        k = ev.get('type')
        if k == 'mission_start':
            self.run = dict(task=ev.get('task'), t0=time.time(), t0m=time.monotonic(), task_id=ev.get('task_id'),
                            milestones={}, violations=[], hc=[], simulated=[], rates=[],
                            path_len=0.0, last_xy=None, notes=[], say=[])
            self.get_logger().info(f'=== referee: {ev.get("task")} started ===')
            return
        if self.run is None:
            return
        if k == 'mode':
            self.mode = ev['mode']
        elif k == 'zone' and ev.get('zone') == 'sterile':
            self.sterile = bool(ev['active'])
        # Times are taken on receipt with the monotonic clock, like the duration and the
        # violations. The event's own 't' is wall-clock time, and the WSL wall clock drifts.
        elif k == 'milestone':
            self.run['milestones'][ev['id']] = dict(status=ev['status'], cap=ev['capability'],
                                                    note=ev.get('note', ''),
                                                    t=round(time.monotonic() - self.run['t0m'], 1))
        elif k == 'reentry_cleaned':
            self.violation('reentry_cleaned_area', cells=ev.get('cells'))
        elif k == 'hc_outcome':
            self.run['hc'].append(ev)
            if not ev.get('accepted', True) or ev.get('status') not in ('SUCCEEDED', 'ASYNC', 'SERVICE', None):
                self.violation('hc_command_not_successful', device=ev.get('device'),
                               status=ev.get('status'))
        elif k == 'simulated_action':
            self.run['simulated'].append(ev.get('what'))
        elif k == 'say':
            self.run['say'].append(round(time.monotonic() - self.run['t0m'], 1))
        elif k == 'mission_end':
            self.run.update(success=ev.get('success'), message=ev.get('message'),
                            duration=ev.get('duration'))
            self._write_report()
            self.run = None
            self.mode, self.sterile = 'alone', False

    # ------------------------------------------------------------- scoring
    def _score(self, run):
        """Weighted sum over sub-tasks of the fraction of milestones met.
        Strict: achieved only. Projected: achieved + simulated."""
        if not self.S or run['task'] not in self.S.get('tasks', {}):
            return None
        spec = self.S['tasks'][run['task']]
        rows, strict, proj = [], 0.0, 0.0
        for sub, cfg in spec['subtasks'].items():
            ms = {k: v for k, v in run['milestones'].items()
                  if any(k.startswith(p) for p in cfg['prefixes']) and v['status'] != 'skipped'}
            n = max(len(ms), 1)
            a = sum(v['status'] == 'achieved' for v in ms.values())
            s = sum(v['status'] == 'simulated' for v in ms.values())
            w = float(cfg['weight'] or 0.0)
            qs, qp = (a / n if ms else 0.0), ((a + s) / n if ms else 0.0)
            strict += w * qs
            proj += w * qp
            rows.append(dict(subtask=sub, weight=w, milestones=len(ms), achieved=a, simulated=s,
                             q_strict=round(qs, 3), q_projected=round(qp, 3)))
        core = float(spec.get('core_points', 100))
        tl = self.A.get('time_limits_s', {}).get(run['task'])
        return dict(rows=rows, C_strict=round(core * strict, 1), C_projected=round(core * proj, 1),
                    core_points=core, time_limit_assumed=tl,
                    note='Self-assessment. Medical/technical quality factors, bonuses and penalties '
                         'are judged by the jury and are not included.')

    def _write_report(self):
        run = self.run
        stamp = time.strftime('%Y%m%d_%H%M%S', time.localtime(run['t0']))
        base = os.path.join(self.report_dir, f'{stamp}_{run["task"]}')
        ms = run['milestones']
        counts = {s: sum(v['status'] == s for v in ms.values())
                  for s in ('achieved', 'simulated', 'failed', 'skipped')}
        score = self._score(run)
        rates = run['rates']
        out = dict(robot=self.rid, task=run['task'], task_id=run['task_id'], success=run.get('success'),
                   message=run.get('message'), duration_s=round(run.get('duration') or 0, 1),
                   distance_m=round(run['path_len'], 1), milestone_counts=counts, milestones=ms,
                   rule_violations=run['violations'],
                   hospital_controller_commands=len(run['hc']),
                   simulated_actions=run['simulated'],
                   pose_rate_hz=[r[0] for r in rates], intent_rate_hz=[r[1] for r in rates],
                   self_assessed_score=score)
        with open(base + '.json', 'w', encoding='utf-8') as fh:
            json.dump(out, fh, indent=2, default=str)
        L = [f'# {run["task"]} - run report ({stamp})', '',
             '> Self-assessment generated by the Sushruta referee node. Not an official score.', '',
             f'* Result: **{"SUCCESS" if run.get("success") else "NOT COMPLETED"}** - {run.get("message")}',
             f'* Duration: {out["duration_s"]} s, distance driven: {out["distance_m"]} m',
             f'* Milestones: {counts["achieved"]} achieved, {counts["simulated"]} simulated, '
             f'{counts["failed"]} failed',
             f'* Hospital Controller commands: {len(run["hc"])}',
             f'* Rule-check violations: **{len(run["violations"])}**']
        if rates:
            pr = [r[0] for r in rates]
            ir = [r[1] for r in rates]
            L.append(f'* Pose rate {min(pr)}-{max(pr)} Hz, intent rate {min(ir)}-{max(ir)} Hz')
        L += ['', '## Milestones', '', '| id | status | capability | t [s] | note |', '|---|---|---|---|---|']
        for k, v in ms.items():
            L.append(f'| {k} | {v["status"]} | {v["cap"]} | {v["t"]} | {v["note"]} |')
        L += ['', '## Rule checks', '']
        if run['violations']:
            L += [f'* {v["kind"]} at t={v["t"]:.1f}s {({k: x for k, x in v.items() if k not in ("kind", "t")})}'
                  for v in run['violations']]
        else:
            L.append('No violations detected (collision, teleport, X-ray, sterile zone, pathways, '
                     'cleaned-area re-entry, ' + ('interface rates, ' if self.limits else '') +
                     'Hospital Controller outcomes).')
            if not self.limits:
                L.append('Interface rates are reported above but not checked: no limits are configured.')
        if score:
            L += ['', '## Self-assessed core score', '',
                  '| sub-task | weight | milestones | achieved | simulated | q strict | q projected |',
                  '|---|---|---|---|---|---|---|']
            for r in score['rows']:
                L.append(f'| {r["subtask"]} | {r["weight"]} | {r["milestones"]} | {r["achieved"]} | '
                         f'{r["simulated"]} | {r["q_strict"]} | {r["q_projected"]} |')
            L += ['', f'**C strict = {score["C_strict"]} / {score["core_points"]}**, '
                      f'C projected (if every simulated physical step works on hardware) = '
                      f'{score["C_projected"]} / {score["core_points"]}', '', score['note']]
        with open(base + '.md', 'w', encoding='utf-8') as fh:
            fh.write('\n'.join(L) + '\n')
        self.get_logger().info(f'=== referee: {run["task"]} report written: {base}.md  '
                               f'violations={len(run["violations"])}'
                               + (f' C_strict={score["C_strict"]} C_proj={score["C_projected"]}'
                                  if score else ''))


def main():
    rclpy.init()
    node = Referee()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        # On Ctrl-C both the terminal and ros2 launch send SIGINT. Ignore the
        # second one so cleanup finishes and the process exits with code 0.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
