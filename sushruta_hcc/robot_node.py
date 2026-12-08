# SPDX-License-Identifier: GPL-3.0-or-later
"""Sushruta robot: autonomous mission server for the Healthcare Challenge
Hospital Controller.

* Serves /hospital/<id>/ward/execute_task (hospital_interfaces/ExecuteTask).
* Publishes /hospital/<id>/pose (PoseStamped, 20 Hz, latched) and
  /hospital/<id>/intent (std_msgs/String, 1 Hz) as required by the rules.
* Moves only by integrating velocity commands (no teleporting), plans
  collision-free paths on the official arena geometry, and operates all
  building devices exclusively through the Hospital Controller interfaces.
* Physical manipulation / perception that this kinematic simulation cannot
  model are executed as explicitly labelled SIMULATED steps.
"""
from __future__ import annotations

import array
import json
import math
import multiprocessing
import os
import re
import signal
import threading
import time
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import rclpy
import yaml
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import PoseStamped, TransformStamped, Twist
from nav_msgs.msg import OccupancyGrid, Odometry, Path
from rclpy.action import ActionServer, CancelResponse, GoalResponse
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.clock import Clock, ClockType
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor, SingleThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String
from tf2_ros import TransformBroadcaster
from visualization_msgs.msg import Marker, MarkerArray

from hospital_interfaces.action import ExecuteTask

from . import geometry as G
from .config import load_assumptions
from . import sim_core as S
from .hc_client import Cancelled, HospitalController

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)
RELIABLE = QoSProfile(depth=200, reliability=ReliabilityPolicy.RELIABLE)

TASK_NAMES = {ExecuteTask.Goal.CLEAN_OR: 'CLEAN_OR', ExecuteTask.Goal.COLLECT_LAB: 'COLLECT_LAB',
              ExecuteTask.Goal.GUIDE_CT: 'GUIDE_CT', ExecuteTask.Goal.HEART_ATTACK: 'HEART_ATTACK',
              ExecuteTask.Goal.SURGICAL_ASSIST: 'SURGICAL_ASSIST'}


PH = ExecuteTask.Goal      # PHASE_* constants are declared in the goal section


class MissionFailed(Exception):
    pass


def _yaw_quat(yaw):
    return 0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0)


def _ignore_sigint():
    signal.signal(signal.SIGINT, signal.SIG_IGN)     # the robot node handles Ctrl-C


class SushrutaRobot(Node):
    plan_pool = None                     # None: plan in this process (offline test)

    def __init__(self):
        super().__init__('sushruta_robot')
        share = get_package_share_directory('sushruta_hcc')
        self.declare_parameter('assumptions_file', os.path.join(share, 'config', 'assumptions.yaml'))
        self.declare_parameter('doors_file', os.path.join(share, 'config', 'doors.yaml'))
        self.declare_parameter('mesh_dir', os.path.join(
            get_package_share_directory('hospital_description'), 'meshes', 'collision'))
        # 'ideal': built-in motion model. 'gazebo': send /<id>/cmd_vel to a simulated
        # (or real) base and take the pose from its odometry.
        self.declare_parameter('backend', 'ideal')
        self.backend = self.get_parameter('backend').value
        self.A = load_assumptions(self.get_parameter('assumptions_file').value)
        with open(self.get_parameter('doors_file').value, encoding='utf-8') as fh:
            door_cfg = yaml.safe_load(fh)['doors']
        R = self.A['robot']
        self.rid = R['id']
        self.get_logger().info('Scenario overlay: ' + (self.A['_private_overlay'] or
                                                        'none (public placeholder scenario)'))
        self.radius = R['radius']

        self.get_logger().info('Building arena map from the official collision meshes ...')
        self.world = G.World.from_meshes(self.get_parameter('mesh_dir').value, door_cfg)
        self.patient_only = np.zeros((G.NY, G.NX), bool)
        for poly in self.A['pathways']['patient_only'].values():
            self.patient_only |= G.polygon_mask(poly)
        self.staff_only = np.zeros((G.NY, G.NX), bool)
        for poly in self.A['pathways']['staff_only'].values():
            self.staff_only |= G.polygon_mask(poly)
        self.or_mask = G.polygon_mask(self.A['rooms']['intervention_or'])
        self.sterile_mask = G.polygon_mask(self.A['task4']['sterile_zone'])
        self.sterile_active = False
        self.no_go_extra = None              # e.g. cleaned floor zone after Task 3
        self.coverage = None
        self.tool_on = False

        px, py, pyaw = R['parking']
        self.dd = S.DiffDrive(S.Pose2D(px, py, pyaw), v_max=R['v_max'], a_max=R['a_max'],
                              w_max=R['w_max'])
        self.trail = S.Trail()
        self.trail.push(px, py)
        t2 = self.A['task2']
        tx, ty, tyaw = t2['trolley_start']
        self.trolley = S.Follower(S.Pose2D(tx, ty, tyaw), gap=t2['hitch_length'], v_max=2.0)
        self.trolley_attached = False
        self.trolley_items = []
        self.carried = []
        self.mode = 'alone'
        self.patient_xy = None
        self.lock = threading.RLock()
        self.intent_text = 'Idle at parking position, waiting for an order.'
        self.current_task = None
        self.busy = False
        self.cancel_flag = False
        self.goal_handle = None
        self.heard = []                      # (t, speaker, text)
        self.safety_stops = 0
        self.door_token = {}
        self.ms_log = []
        self.safety_hit = False
        self._occ_key = None
        self.last_viz = 0.0
        self.path_msg = None

        # --- ROS interfaces
        self.cb = ReentrantCallbackGroup()
        ns = f'/hospital/{self.rid}'
        self.pose_pub = self.create_publisher(PoseStamped, f'{ns}/pose', LATCHED)
        self.intent_pub = self.create_publisher(String, f'{ns}/intent', 10)
        self.say_pub = self.create_publisher(String, f'{ns}/say', 10)
        self.event_pub = self.create_publisher(String, f'{ns}/events', RELIABLE)
        self.marker_pub = self.create_publisher(MarkerArray, '/hospital/robot_markers', LATCHED)
        self.viz_pub = self.create_publisher(MarkerArray, f'{ns}/viz', 10)
        self.path_pub = self.create_publisher(Path, f'{ns}/path', LATCHED)
        self.map_pub = self.create_publisher(OccupancyGrid, f'{ns}/map', LATCHED)
        self.tf = TransformBroadcaster(self)
        self.create_subscription(String, f'{ns}/hear', self._on_hear, 50, callback_group=self.cb)
        self.create_subscription(PoseStamped, '/hospital/actors/patient/pose', self._on_patient,
                                 10, callback_group=self.cb)
        self.hc = HospitalController(self, self.cb, self.report, lambda: self.cancel_flag)
        # The control path (20 Hz step, odometry) lives on a second node that main() spins
        # on its own single-threaded executor. In the 8-thread executor a 20 Hz timer missed
        # about 1 tick in 5 and ran up to 300 ms late (test: timer + 50 Hz topic, no other load).
        # use_global_arguments=False: the launch file's name remap must not rename this node too
        self.ctl = rclpy.create_node('sushruta_robot_control', use_global_arguments=False)
        # A* runs in a worker process. In this process it held the GIL for 100 ms and more,
        # and the 20 Hz control step ran up to 250 ms late (test: 20 Hz timer beside the planner).
        self.plan_pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context('spawn'),
                                             initializer=_ignore_sigint)
        self.plan_pool.submit(int)       # start the worker now, not at the first plan
        self.base_pose = None                # latest (x, y, yaw) from the base's odometry
        self.base_fresh = False              # a new odometry message arrived since the last step
        self.base_last_t = None              # steady time of the last fresh step (gap log)
        if self.backend == 'gazebo':
            self.dd.lag_tolerant = True
            self.cmd_pub = self.create_publisher(Twist, f'/{self.rid}/cmd_vel', 10)
            self.ctl.create_subscription(Odometry, f'/{self.rid}/ground_truth', self._on_odom, 10)
            self.get_logger().info(f'Backend: gazebo (/{self.rid}/cmd_vel, /{self.rid}/ground_truth)')

        dt = 1.0 / R['pose_rate']
        self.dt = dt
        # Steady clock: if NTP steps the system clock back, timers on the default
        # clock pause, and the pose and intent rates drop.
        steady = Clock(clock_type=ClockType.STEADY_TIME)
        self.ctl.create_timer(dt, self._sim_step, clock=steady)
        self.create_timer(1.0 / R['intent_rate'], self._pub_intent, callback_group=self.cb,
                          clock=steady)
        self.create_timer(1.0, self._pub_map, callback_group=self.cb, clock=steady)
        self._occ_raw = self.world.occupancy()
        self._fp_offsets = G.disc_offsets(self.radius - 0.03)

        self.server = ActionServer(
            self, ExecuteTask, f'{ns}/ward/execute_task', execute_callback=self._execute,
            goal_callback=self._goal_cb, cancel_callback=self._cancel_cb, callback_group=self.cb)
        self.get_logger().info(f'{self.rid} ready: mission server {ns}/ward/execute_task')

    # ================================================================ events
    def report(self, kind, **data):
        data.update(type=kind, t=time.time(), task=self.current_task, robot=self.rid)
        self.event_pub.publish(String(data=json.dumps(data, default=str)))

    def milestone(self, mid, status, cap, note=''):
        """status: achieved | simulated | failed | skipped"""
        self.ms_log.append((mid, status))
        self.report('milestone', id=mid, status=status, capability=cap, note=note)
        self.get_logger().info(f'[{self.current_task}] {mid}: {status.upper()}  {note}')

    def set_intent(self, text):
        self.intent_text = text
        self._pub_intent()

    def _pub_intent(self):
        self.intent_pub.publish(String(data=self.intent_text))

    def set_mode(self, mode):
        self.mode = mode
        self.report('mode', mode=mode)

    def set_sterile(self, active):
        self.sterile_active = active
        self.report('zone', zone='sterile', active=active)

    # ============================================================= callbacks
    def _on_hear(self, msg):
        txt = msg.data.strip()
        speaker = None
        m = re.match(r'^(\w+)\s*[|:]\s*(.*)$', txt)
        if m and m.group(1).lower() in ('patient', 'operator', 'physician', 'staff'):
            speaker, txt = m.group(1).lower(), m.group(2)
        with self.lock:
            self.heard.append((time.monotonic(), speaker, txt))   # the WSL wall clock jumps by seconds
        self.report('heard', speaker=speaker, text=txt)

    def _on_patient(self, msg):
        self.patient_xy = (msg.pose.position.x, msg.pose.position.y)

    def _on_odom(self, msg):
        q = msg.pose.pose.orientation
        yaw = math.atan2(2.0 * (q.w * q.z + q.x * q.y), 1.0 - 2.0 * (q.y * q.y + q.z * q.z))
        self.base_pose = (msg.pose.pose.position.x, msg.pose.pose.position.y, yaw)
        self.base_fresh = True

    def _drive_base(self):
        """Gazebo backend: send this step's (v, w) command and take the pose from odometry."""
        self.dd.apply_command(self.dt)
        cmd = Twist()
        cmd.linear.x, cmd.angular.z = float(self.dd.v), float(self.dd.w)
        self.cmd_pub.publish(cmd)
        if self.base_pose is None or not self.base_fresh:
            return False                     # no new measurement: do not republish an old pose
        self.base_fresh = False
        now = time.monotonic()
        if self.base_last_t is not None and now - self.base_last_t > 0.15:
            self.get_logger().warn(f'odometry gap {now - self.base_last_t:.2f} s')
        self.base_last_t = now
        x, y, yaw = self.base_pose
        p = self.dd.pose
        self.dd.odom += math.hypot(x - p.x, y - p.y)
        p.x, p.y, p.yaw = x, y, yaw
        return True

    def stop_base(self):
        if self.backend == 'gazebo':
            self.cmd_pub.publish(Twist())

    # ============================================================ simulation
    def _collides(self, x, y) -> bool:
        cx, cy = G.w2g(x, y)
        occ = self._occ_raw
        for dx, dy in self._fp_offsets:
            ix, iy = cx + dx, cy + dy
            if G.in_grid(ix, iy) and occ[iy, ix]:
                return True
        return False

    def _sim_step(self):
        with self.lock:
            # keep the obstacle layer in sync with the live door states
            for did in self.world.doors:
                self.world.door_open[did] = self.hc.door_pct(did)
            key = (tuple(round(v, 1) for v in self.world.door_open.values()),
                   self.trolley_attached, round(self.trolley.pose.x, 2), round(self.trolley.pose.y, 2))
            if key != self._occ_key:       # recompute only when something changed
                self._occ_key = key
                self.world.extra = None if self.trolley_attached else self._trolley_layer()
                self._occ_raw = self.world.occupancy()
            # safety stop: predict the next pose; never drive into an obstacle
            p = self.dd.pose
            nx = p.x + self.dd.v * math.cos(p.yaw) * self.dt * 3
            ny = p.y + self.dd.v * math.sin(p.yaw) * self.dt * 3
            if abs(self.dd.v) > 0.01 and self._collides(nx, ny) and not self._collides(p.x, p.y):
                self.dd.v = 0.0
                self.dd.clear()
                self.safety_hit = True
                self.safety_stops += 1
                self.report('safety_stop', x=p.x, y=p.y)
            fresh = True
            if self.backend == 'gazebo':
                fresh = self._drive_base()
            else:
                self.dd.step(self.dt)
            self.trail.push(self.dd.pose.x, self.dd.pose.y)
            if self.trolley_attached:
                self.trolley.step(self.trail, self.dt)
            if self.coverage is not None:
                v = self.coverage.update(self.dd.pose.x, self.dd.pose.y, self.dd.pose.yaw,
                                         self.tool_on, self.A['task3']['tool_width'],
                                         self.A['task3']['tool_length'])
                if v:
                    self.report('reentry_cleaned', cells=v, x=self.dd.pose.x, y=self.dd.pose.y)
        if fresh:
            self._publish_pose()
        if time.monotonic() - self.last_viz > 0.2:
            self.last_viz = time.monotonic()
            self._publish_markers()

    def _trolley_layer(self):
        g = np.zeros((G.NY, G.NX), np.uint8)
        t = self.trolley.pose
        c, s = math.cos(t.yaw), math.sin(t.yaw)
        hx, hy = self.A['task2'].get('trolley_half_size', [0.30, 0.18])
        for a in np.arange(-hx, hx + 1e-6, 0.04):
            for b in np.arange(-hy, hy + 1e-6, 0.04):
                ix, iy = G.w2g(t.x + a * c - b * s, t.y + a * s + b * c)
                if G.in_grid(ix, iy):
                    g[iy, ix] = 1
        return g

    def _publish_pose(self):
        now = self.get_clock().now().to_msg()
        p = self.dd.pose
        ps = PoseStamped()
        ps.header.stamp = now
        ps.header.frame_id = 'world'
        ps.pose.position.x, ps.pose.position.y = float(p.x), float(p.y)
        q = _yaw_quat(float(p.yaw))
        (ps.pose.orientation.x, ps.pose.orientation.y,
         ps.pose.orientation.z, ps.pose.orientation.w) = q
        self.pose_pub.publish(ps)
        tf = TransformStamped()
        tf.header = ps.header
        tf.child_frame_id = f'{self.rid}_base_link'
        tf.transform.translation.x, tf.transform.translation.y = float(p.x), float(p.y)
        (tf.transform.rotation.x, tf.transform.rotation.y,
         tf.transform.rotation.z, tf.transform.rotation.w) = q
        self.tf.sendTransform(tf)

    def _marker(self, ns, mid, mtype, xyz, scale, rgba, yaw=0.0, text=''):
        m = Marker()
        m.header.frame_id = 'world'
        m.header.stamp = self.get_clock().now().to_msg()
        m.ns, m.id, m.type, m.action = ns, mid, mtype, Marker.ADD
        # Jazzy message fields must be Python floats (ints/numpy abort in C)
        m.pose.position.x, m.pose.position.y, m.pose.position.z = (float(v) for v in xyz)
        q = _yaw_quat(float(yaw))
        m.pose.orientation.x, m.pose.orientation.y, m.pose.orientation.z, m.pose.orientation.w = q
        m.scale.x, m.scale.y, m.scale.z = (float(v) for v in scale)
        m.color.r, m.color.g, m.color.b, m.color.a = (float(v) for v in rgba)
        m.text = text
        return m

    def _publish_markers(self):
        p = self.dd.pose
        ma = MarkerArray()
        ma.markers.append(self._marker(self.rid, 0, Marker.CYLINDER, (p.x, p.y, 0.6),
                                       (2 * self.radius, 2 * self.radius, 1.2), (0.0, 0.55, 0.6, 0.9)))
        ma.markers.append(self._marker(self.rid, 1, Marker.ARROW, (p.x, p.y, 1.25),
                                       (0.5, 0.08, 0.08), (1.0, 1.0, 1.0, 1.0), yaw=p.yaw))
        ma.markers.append(self._marker(self.rid, 2, Marker.TEXT_VIEW_FACING, (p.x, p.y, 1.6),
                                       (0.0, 0.0, 0.25), (1.0, 1.0, 1.0, 1.0),
                                       text=f'{self.rid} [{self.mode}]'))
        t = self.trolley.pose
        ma.markers.append(self._marker(self.rid, 3, Marker.CUBE, (t.x, t.y, 0.45),
                                       (0.59, 0.36, 0.9), (1.0, 0.55, 0.0, 0.85), yaw=t.yaw))
        for k, item in enumerate((self.trolley_items + [None] * 4)[:4]):
            a = 1.0 if item else 0.0
            ma.markers.append(self._marker(self.rid, 10 + k, Marker.SPHERE,
                                           (t.x - 0.12 + 0.08 * k, t.y, 0.95), (0.06, 0.06, 0.06),
                                           (0.8, 0.0, 0.0, a)))
        for k, item in enumerate((self.carried + [None] * 3)[:3]):
            a = 1.0 if item else 0.0
            ma.markers.append(self._marker(self.rid, 20 + k, Marker.CUBE,
                                           (p.x, p.y, 1.25 + 0.1 * k), (0.15, 0.1, 0.05),
                                           (0.9, 0.9, 0.2, a)))
        self.marker_pub.publish(ma)
        # extra viz: zones + cleaned cells
        viz = MarkerArray()
        if self.coverage is not None:
            cl = self._marker('cleaned', 0, Marker.CUBE_LIST, (0, 0, 0.01),
                              (G.RES, G.RES, 0.01), (0.2, 0.8, 0.2, 0.5))
            ys, xs = np.nonzero(self.coverage.cleaned)
            from geometry_msgs.msg import Point
            cl.points = [Point(x=float((x + 0.5) * G.RES), y=float((y + 0.5) * G.RES), z=0.0)
                         for x, y in zip(xs[::2], ys[::2])]
            viz.markers.append(cl)
        if self.sterile_active:
            from geometry_msgs.msg import Point
            z = self.A['task4']['sterile_zone']
            ls = self._marker('sterile', 0, Marker.LINE_STRIP, (0, 0, 0.02), (0.05, 0, 0),
                              (1.0, 0.1, 0.1, 1.0))
            ls.points = [Point(x=float(a), y=float(b), z=0.0) for a, b in z + [z[0]]]
            viz.markers.append(ls)
        if viz.markers:
            self.viz_pub.publish(viz)

    def _pub_map(self):
        occ = self._occ_raw
        m = OccupancyGrid()
        m.header.frame_id = 'world'
        m.header.stamp = self.get_clock().now().to_msg()
        m.info.resolution = G.RES
        m.info.width, m.info.height = G.NX, G.NY
        # array('b') serialises in about 0 ms; a Python list held the GIL for about 180 ms,
        # which delayed the 20 Hz control step and the odometry callback
        m.data = array.array('b', (occ.astype(np.int8) * 100).tobytes())
        self.map_pub.publish(m)

    # ============================================================ primitives
    def check_cancel(self):
        if self.cancel_flag:
            raise Cancelled()

    def sleep(self, sec):
        t0 = time.monotonic()
        while time.monotonic() - t0 < sec:
            self.check_cancel()
            time.sleep(0.05)

    def say(self, text):
        self.say_pub.publish(String(data=text))
        self.report('say', text=text)
        self.get_logger().info(f'SAY: {text}')

    def ask(self, text, expect, speaker=None, timeout=45.0, retries=1):
        """Say `text`, wait for a reply matching regex `expect` (case-insensitive).
        Returns the reply text, or None on timeout after retries."""
        for attempt in range(retries + 1):
            t_ask = time.monotonic()
            self.say(text if attempt == 0 else 'Sorry, I did not understand. ' + text)
            t0 = time.monotonic()
            while time.monotonic() - t0 < timeout:
                self.check_cancel()
                with self.lock:
                    for (t, spk, txt) in self.heard:
                        if t >= t_ask and (speaker is None or spk in (None, speaker)) and \
                                re.search(expect, txt, re.I):
                            return txt
                time.sleep(0.05)
        return None

    def wait_for(self, pred, timeout, what=''):
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            self.check_cancel()
            if pred():
                return True
            time.sleep(0.05)
        self.report('timeout', what=what)
        return False

    def simulated(self, mid, cap, what, duration):
        """A physical step this kinematic simulation cannot model (grasp, wipe,
        open packaging, ...). It is timed and logged as SIMULATED, never as achieved."""
        self.set_intent(f'{self.current_task}: {what} (simulated physical action)')
        self.report('simulated_action', id=mid, what=what, duration=duration)
        self.sleep(duration)
        self.milestone(mid, 'simulated', cap, what)

    # ------------------------------------------------------------ navigation
    def _forbidden(self, mode, goal_xy):
        f = np.zeros((G.NY, G.NX), bool)
        if mode in ('alone', 'tow'):
            f |= self.patient_only
        else:
            f |= self.staff_only
        if self.sterile_active:
            # robot radius + 0.10 m margin: path following may cut corners slightly
            f |= G.dilate(self.sterile_mask.astype(np.uint8), self.radius + 0.10)
        if self.no_go_extra is not None:
            f |= self.no_go_extra
        gx, gy = G.w2g(*goal_xy)
        goal_in_or = G.in_grid(gx, gy) and bool(self.or_mask[gy, gx])
        sx, sy = G.w2g(*self.dd.pose.xy())
        start_in_or = G.in_grid(sx, sy) and bool(self.or_mask[sy, sx])
        if not (goal_in_or or start_in_or) and self.hc.or_state is not None                 and self.hc.or_state.xray_active:
            f |= self.or_mask               # never route through a radiating OR
        return f

    def plan_path(self, goal_xy, mode):
        r = self.A['robot']['tow_plan_radius'] if mode == 'tow' else self.A['robot']['plan_radius']
        with self.lock:
            occ = self.world.occupancy(assume_open=set(self.world.doors))
            if not self.trolley_attached:
                occ = occ | self._trolley_layer()
            start = self.dd.pose.xy()
        req = G.PlanRequest(start, tuple(goal_xy), r, forbidden=self._forbidden(mode, goal_xy))
        if self.plan_pool is None:
            return G.plan(occ, req)
        return self.plan_pool.submit(G.plan, occ, req).result()

    def _publish_path(self, pts):
        path = Path()
        path.header.frame_id = 'world'
        path.header.stamp = self.get_clock().now().to_msg()
        for x, y in pts:
            ps = PoseStamped()
            ps.header = path.header
            ps.pose.position.x, ps.pose.position.y = float(x), float(y)
            ps.pose.orientation.w = 1.0
            path.poses.append(ps)
        self.path_pub.publish(path)

    def _drive(self, pts, speed, goal_yaw=None, strict=False, timeout=300.0):
        if strict and len(pts) > 2:
            # exact path following: one straight segment at a time (collinear
            # points merged), turning on the spot in between
            keep = [pts[0]]
            for k in range(1, len(pts) - 1):
                a1 = math.atan2(pts[k][1] - keep[-1][1], pts[k][0] - keep[-1][0])
                a2 = math.atan2(pts[k + 1][1] - pts[k][1], pts[k + 1][0] - pts[k][0])
                if abs(S.wrap(a2 - a1)) > 0.03:
                    keep.append(pts[k])
            keep.append(pts[-1])
            for k in range(len(keep) - 1):
                last = k == len(keep) - 2
                if not self._drive([keep[k], keep[k + 1]], speed, goal_yaw if last else None,
                                   True, timeout):
                    return False
            return True
        with self.lock:
            self.dd.paused = False
            self.safety_hit = False
            self.dd.set_path(pts, goal_yaw=goal_yaw, speed=speed, strict=strict)
        t0 = time.monotonic()
        while True:
            self.check_cancel()
            with self.lock:
                if self.safety_hit:
                    return False               # safety stop: caller re-plans
                if self.dd.done(pos_tol=0.05 if strict else 0.10):
                    return True
                # escort: keep an appropriate distance to the patient
                if self.mode == 'escort' and self.patient_xy is not None:
                    gap = math.dist(self.patient_xy, self.dd.pose.xy())
                    if gap > 2.2 and not self.dd.paused:
                        self.dd.paused = True
                        self.report('wait_patient', gap=gap)
                    elif gap < 1.6 and self.dd.paused:
                        self.dd.paused = False
            if time.monotonic() - t0 > timeout:
                return False
            time.sleep(0.05)

    def navigate(self, goal, mode='alone', label='', yaw=None, attempts=3):
        """Plan and drive to `goal` ([x, y] or [x, y, yaw]) with door handling."""
        goal_xy = tuple(goal[:2])
        yaw = yaw if yaw is not None else (goal[2] if len(goal) > 2 else None)
        self.set_mode(mode)
        speed = {'alone': self.A['robot']['v_max'], 'escort': self.A['robot']['v_escort'],
                 'tow': self.A['robot']['v_tow']}[mode]
        for attempt in range(attempts):
            pts = self.plan_path(goal_xy, mode)
            if pts is None:
                self.report('plan_failed', goal=goal_xy, mode=mode)
                self.sleep(2.0)
                continue
            self._publish_path(pts)
            self.report('plan', goal=goal_xy, mode=mode, length=G.path_length(pts), label=label)
            crossings = G.doors_on_path(pts, self.world.doors, self.radius)
            # after a safety stop: follow the new plan exactly (turn on the spot at
            # every vertex, no pure-pursuit corner cutting) and slower
            strict = attempt > 0
            ok = self._execute_path(pts, crossings, speed * (0.6 if strict else 1.0), label, mode,
                                    strict)
            if ok:
                if yaw is not None:
                    with self.lock:
                        self.dd.rotate_to(yaw)
                    self.wait_for(lambda: self.dd.done(), 15.0, 'rotate')
                return True
            self.report('replan', attempt=attempt)
        raise MissionFailed(f'navigation to {label or goal_xy} failed')

    def _split_at(self, pts, idx, back):
        """Index of the path point `back` metres before point idx."""
        acc = 0.0
        j = idx
        while j > 0 and acc < back:
            acc += math.dist(pts[j], pts[j - 1])
            j -= 1
        return j

    def _execute_path(self, pts, crossings, speed, label, mode, strict=False):
        D = self.A['doors']
        cur = 0
        for (idx, did) in crossings:
            pre = self._split_at(pts, idx, D['stand_off'])
            if pre > cur:
                self.set_intent(f'{self.current_task}: moving to door {did} ({label})')
                if not self._drive(pts[cur:pre + 1], speed, strict=strict):
                    return False
                cur = pre
            # ---- door: opened through the Hospital Controller (smart-building path)
            self.set_intent(f'{self.current_task}: requesting door {did} OPEN via Hospital Controller')
            self.door_token[did] = self.door_token.get(did, 0) + 1   # cancels older close-behinds
            ok = self.hc.door_command(did, True)
            if not ok or self.hc.door_pct(did) < 99.5:
                self.report('door_failed', door=did)
                if not self.hc.door_command(did, True):
                    return False
            self.report('door_passage', door=did, method='hospital_controller', phase='opened')
            # drive through to a point clear of the door
            post = idx + 1
            acc = 0.0
            while post < len(pts) - 1 and acc < D['clear_distance']:
                acc += math.dist(pts[post], pts[post + 1])
                post += 1
            self.set_intent(f'{self.current_task}: passing door {did}')
            if not self._drive(pts[cur:post + 1], speed, strict=strict):
                return False
            cur = post
            self.report('door_passage', door=did, method='hospital_controller', phase='passed')
            if D['close_behind']:
                threading.Thread(target=self._close_when_clear,
                                 args=(did, mode, self.door_token[did]), daemon=True).start()
        self.set_intent(f'{self.current_task}: driving to {label}')
        return self._drive(pts[cur:], speed, strict=strict)

    def _close_when_clear(self, did, mode, token):
        """Close a door behind us once everyone we brought is through it: robot,
        patient and trolley all on the exit side and clear of the leaf. Cancelled
        if the door is requested open again (a newer token)."""
        door = self.world.doors[did]
        c = door.centre
        n = door.normal()

        def side(p):
            return (p[0] - c[0]) * n[0] + (p[1] - c[1]) * n[1]
        exit_sign = 1.0 if side(self.dd.pose.xy()) > 0 else -1.0
        t0 = time.monotonic()
        while time.monotonic() - t0 < 120.0:
            if self.door_token.get(did) != token:
                return
            rp = self.dd.pose.xy()
            robot_clear = side(rp) * exit_sign > 0 and math.dist(rp, c) > 1.1
            patient_clear = True
            if mode == 'escort' and self.patient_xy is not None:
                patient_clear = side(self.patient_xy) * exit_sign > 0 and                     math.dist(self.patient_xy, c) > 1.1
            trolley_clear = (not self.trolley_attached or
                             (side(self.trolley.pose.xy()) * exit_sign > 0 and
                              math.dist(self.trolley.pose.xy(), c) > 1.0))
            if robot_clear and patient_clear and trolley_clear:
                self.hc.door_command(did, False, wait=False)
                return
            time.sleep(0.2)

    def drive_straight(self, pts, speed=0.25, strict=True):
        """Precise straight segments (cleaning lanes); no door handling."""
        for a, b in zip(pts, pts[1:]):
            if not self._drive([a, b], speed, strict=strict):
                raise MissionFailed('precise motion interrupted')

    def face(self, yaw):
        with self.lock:
            self.dd.rotate_to(yaw)
        self.wait_for(lambda: self.dd.done(), 15.0, 'rotate')

    # ------------------------------------------------------------- trolley
    def attach_trolley(self):
        with self.lock:
            self.trail.seed(self.trolley.pose.xy(), self.dd.pose.xy())
            self.trolley_attached = True
        self.report('object', what='trolley', action='attached')

    def release_trolley(self):
        with self.lock:
            self.trolley_attached = False
        self.report('object', what='trolley', action='released', x=self.trolley.pose.x,
                    y=self.trolley.pose.y, yaw=self.trolley.pose.yaw)

    def park(self):
        self.set_intent(f'{self.current_task}: returning to the parking position (staff pathway)')
        self.navigate(self.A['robot']['parking'], 'alone', 'parking')
        p = self.A['robot']['parking']
        err = math.dist(self.dd.pose.xy(), p[:2])
        self.report('parked', error=err)
        return err < 0.15

    # ================================================================ server
    def _goal_cb(self, goal):
        if goal.value not in TASK_NAMES:
            self.get_logger().warn(f'Rejecting unknown order type {goal.value}')
            return GoalResponse.REJECT
        if self.busy:
            self.get_logger().warn('Rejecting order: a mission is already running')
            return GoalResponse.REJECT
        self.busy = True
        return GoalResponse.ACCEPT

    def _cancel_cb(self, _):
        self.cancel_flag = True
        return CancelResponse.ACCEPT

    def feedback(self, phase, progress):
        if self.goal_handle is not None:
            fb = ExecuteTask.Feedback(current_phase=phase, progress=float(progress),
                                      task_id=self.goal_handle.request.task_id)
            self.goal_handle.publish_feedback(fb)

    def _execute(self, goal_handle):
        from . import missions
        self.goal_handle = goal_handle
        name = TASK_NAMES[goal_handle.request.value]
        self.current_task = name
        self.cancel_flag = False
        self.ms_log = []
        self.report('mission_start', task_id=goal_handle.request.task_id,
                    target=goal_handle.request.target_location)
        self.feedback(PH.PHASE_QUEUED, 0.0)
        result = ExecuteTask.Result()
        t0 = time.monotonic()
        try:
            ok, msg = getattr(missions, name.lower())(self)
            failed = [m for m, st in self.ms_log if st == 'failed']
            cnt = {s: sum(st == s for _, st in self.ms_log) for s in ('achieved', 'simulated')}
            ok = bool(ok) and not failed
            msg = (f'{msg}; ' if ok else f'{name} finished with failed milestones {failed}; ') + \
                f'{cnt["achieved"]} achieved, {cnt["simulated"]} simulated'
            result.success, result.message = ok, msg
            self.report('mission_end', success=bool(ok), message=msg, duration=time.monotonic() - t0)
            goal_handle.succeed()
        except Cancelled:
            self.report('mission_end', success=False, message='cancelled', duration=time.monotonic() - t0)
            self.cancel_flag = False
            self.tool_on = False
            try:
                self.park()
            except Exception:  # noqa: BLE001
                pass
            result.success, result.message = False, 'cancelled; robot returned to parking'
            goal_handle.canceled()
        except Exception as exc:  # noqa: BLE001
            self.get_logger().error(f'Mission {name} failed: {exc}')
            self.report('mission_end', success=False, message=str(exc), duration=time.monotonic() - t0)
            self.tool_on = False
            result.success, result.message = False, f'failed: {exc}'
            goal_handle.abort()
        finally:
            self.busy = False
            self.goal_handle = None
            self.current_task = None
            self.set_mode('alone')
            self.set_sterile(False)
            self.coverage = None
            self.no_go_extra = None
            self.set_intent('Idle at parking position, waiting for an order.')
        return result


def main():
    rclpy.init()
    node = SushrutaRobot()
    ex = MultiThreadedExecutor(num_threads=8)
    ex.add_node(node)
    ctl_ex = SingleThreadedExecutor()
    ctl_ex.add_node(node.ctl)

    def spin_control():
        try:
            ctl_ex.spin()
        except (KeyboardInterrupt, ExternalShutdownException):
            pass
        except Exception:
            if rclpy.ok():
                raise                    # a real error; after Ctrl-C the context is gone
    threading.Thread(target=spin_control, daemon=True).start()
    try:
        ex.spin()
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        # On Ctrl-C both the terminal and ros2 launch send SIGINT. Ignore the
        # second one so cleanup finishes and the process exits with code 0.
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            node.stop_base()             # a base keeps its last velocity command
        except Exception:                # context may already be shut down
            pass
        ctl_ex.shutdown(timeout_sec=1.0)
        node.ctl.destroy_node()
        if node.plan_pool is not None:
            node.plan_pool.shutdown(wait=False, cancel_futures=True)
        node.destroy_node()
        rclpy.try_shutdown()


if __name__ == '__main__':
    main()
