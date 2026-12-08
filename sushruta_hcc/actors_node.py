# SPDX-License-Identifier: GPL-3.0-or-later
"""Scenario actors: simulated patient, physician and operator (surgeon), plus
the organiser actions of the final (toggling the simulated X-ray).

These are *scenario actors*, not robot control: they only react to what the
robot says (/hospital/<id>/say) and answer on /hospital/<id>/hear, exactly
like the human actors in a real run. Any of them can be replaced by a person:
    ros2 topic pub --once /hospital/sushruta_1/hear std_msgs/String "data: 'operator|Type B'"
Start with `-p patient:=false` (etc.) to disable a simulated actor.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import signal
import time

import numpy as np
import rclpy
from rclpy.clock import Clock, ClockType
import yaml
from ament_index_python.packages import get_package_share_directory
from geometry_msgs.msg import PoseStamped
from rcl_interfaces.msg import Parameter, ParameterType, ParameterValue
from rcl_interfaces.srv import SetParameters
from rclpy.callback_groups import ReentrantCallbackGroup
from rclpy.executors import ExternalShutdownException, MultiThreadedExecutor
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String
from visualization_msgs.msg import Marker, MarkerArray

from . import geometry as G
from .config import load_assumptions
from . import sim_core as S

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)
OUTSIDE = (15.6, 0.6)


class Actors(Node):
    def __init__(self):
        super().__init__('scenario_actors')
        share = get_package_share_directory('sushruta_hcc')
        self.declare_parameter('assumptions_file', os.path.join(share, 'config', 'assumptions.yaml'))
        self.declare_parameter('doors_file', os.path.join(share, 'config', 'doors.yaml'))
        self.declare_parameter('mesh_dir', os.path.join(
            get_package_share_directory('hospital_description'), 'meshes', 'collision'))
        for name in ('patient', 'physician', 'operator', 'organiser'):
            self.declare_parameter(name, True)
        self.A = load_assumptions(self.get_parameter('assumptions_file').value)
        with open(self.get_parameter('doors_file').value, encoding='utf-8') as fh:
            door_cfg = yaml.safe_load(fh)['doors']
        self.world = G.World.from_meshes(self.get_parameter('mesh_dir').value, door_cfg)
        self.rid = self.A['robot']['id']
        cb = ReentrantCallbackGroup()
        ns = f'/hospital/{self.rid}'
        self.hear_pub = self.create_publisher(String, f'{ns}/hear', 50)
        self.pose_pub = self.create_publisher(PoseStamped, '/hospital/actors/patient/pose', 10)
        self.marker_pub = self.create_publisher(MarkerArray, '/hospital/actors/markers', LATCHED)
        self.create_subscription(String, f'{ns}/say', self._on_say, 50, callback_group=cb)
        self.create_subscription(String, f'{ns}/events', self._on_event, 200, callback_group=cb)
        self.create_subscription(PoseStamped, f'{ns}/pose', self._on_robot, LATCHED, callback_group=cb)
        self.xray_cli = self.create_client(SetParameters, '/operating_room_controller_node/set_parameters',
                                           callback_group=cb)
        self.lock = threading.Lock()
        self.task = None
        self.trail = S.Trail()
        self.patient = S.Follower(S.Pose2D(*OUTSIDE), gap=1.0, v_max=0.8)
        self.following = False
        self.goto_path = []
        self.patient_visible = False
        self.operator_pos = (4.55, 4.05)
        self.physician_pos = (14.2, 10.6)
        # steady clock: the system clock can jump by seconds and would freeze the actors
        self.create_timer(0.05, self._step, callback_group=cb, clock=Clock(clock_type=ClockType.STEADY_TIME))

    # ------------------------------------------------------------- helpers
    def enabled(self, who):
        return bool(self.get_parameter(who).value)

    def reply(self, who, text, delay=1.5):
        if not self.enabled(who):
            return

        def _send():
            time.sleep(delay)
            self.hear_pub.publish(String(data=f'{who}|{text}'))
            self.get_logger().info(f'{who.upper()}: {text}')
        threading.Thread(target=_send, daemon=True).start()

    def later(self, delay, fn):
        threading.Thread(target=lambda: (time.sleep(delay), fn()), daemon=True).start()

    def walk_to(self, xy):
        occ = self.world.occupancy(assume_open=set(self.world.doors))
        pts = G.plan(occ, G.PlanRequest(self.patient.pose.xy(), tuple(xy), 0.20)) or [tuple(xy)]
        with self.lock:
            self.following = False
            self.goto_path = list(pts)

    def place(self, xy):
        with self.lock:
            self.following = False
            self.goto_path = []
            self.patient.pose.x, self.patient.pose.y = xy[0], xy[1]

    def arrived(self):
        with self.lock:
            return not self.goto_path

    def set_xray(self, on):
        if not self.enabled('organiser'):
            return
        if not self.xray_cli.wait_for_service(timeout_sec=2.0):
            self.get_logger().warn('X-ray parameter service not available')
            return
        p = Parameter(name='xray_active', value=ParameterValue(type=ParameterType.PARAMETER_BOOL,
                                                                bool_value=on))
        self.xray_cli.call_async(SetParameters.Request(parameters=[p]))
        self.get_logger().info(f'ORGANISER: X-ray {"ON" if on else "OFF"}')

    # ------------------------------------------------------------ callbacks
    def _on_robot(self, msg):
        self.trail.push(msg.pose.position.x, msg.pose.position.y)

    def _on_event(self, msg):
        ev = json.loads(msg.data)
        if ev.get('type') != 'mission_start':
            return
        self.task = ev.get('task')
        start = self.A['task1']['patient_start']
        if self.task in ('GUIDE_CT', 'HEART_ATTACK'):
            self.place(start[:2])
            self.patient_visible = True
        else:
            self.place(OUTSIDE)
            self.patient_visible = False
        self.get_logger().info(f'Scenario reset for {self.task}')

    def _on_say(self, msg):
        s = msg.data
        T1, F = self.A['task1'], self.A['final']
        final = self.task == 'HEART_ATTACK'
        # ------------------------------ patient
        if re.search(r'your (full )?name', s, re.I):
            if final:
                self.reply('patient', f'I am {F["patient_name"]}. My chest and my left arm hurt a lot.')
            else:
                self.reply('patient', f'My name is {T1["patient_name"]}. I have an appointment: '
                                      f'{T1["appointment"]}.')
        elif re.search(r'is that correct\?', s, re.I):
            self.reply('patient', 'Yes, that is correct.')
        elif re.search(r'follow me', s, re.I):
            with self.lock:
                self.following, self.goto_path = True, []
            self.reply('patient', 'Okay, I am following you.' if 'able' not in s else 'Yes, I can follow you.')
        elif re.search(r'take off your', s, re.I):
            self.reply('patient', 'Done, my ' + ' and '.join(T1['preparation_items']) + ' are off.',
                       delay=5.0)
        elif re.search(r'can you confirm', s, re.I):
            self.reply('patient', f'Yes, I confirm. Nothing metal on my {T1["body_part"]}.')
        elif re.search(r'lie down on the table', s, re.I):
            self.walk_to(T1['patient_table_side'])

            def on_table():
                self.place(T1['patient_on_table'])
                self.reply('patient', 'I am lying on the table, ready.', delay=1.0)
            self._after_arrival(on_table, extra=3.0)
        elif re.search(r'get up carefully', s, re.I):
            self.place(T1['patient_table_side'])
            self.reply('patient', 'I am ready.', delay=6.0)
        elif re.search(r'take a seat', s, re.I):
            self.walk_to(F['phlebotomy_patient_seat'])
            self._after_arrival(lambda: self.reply('patient', 'I am sitting on the chair.', 0.5))
        elif re.search(r'goodbye', s, re.I):
            self.walk_to(T1['patient_exit'])
            self.reply('patient', 'Thank you, goodbye!', delay=2.0)
        # ------------------------------ physician
        if re.search(r'physician, the patient is ready', s, re.I):
            self.reply('physician', 'Blood sample taken, the tube is in the rack.', delay=10.0)
        # ------------------------------ operator
        if re.search(r'how can i assist', s, re.I):
            self.reply('operator', self.A['task4']['operator_request'], delay=2.5)
        elif re.search(r'which one do you need', s, re.I):
            self.reply('operator', 'Type B, please.')
        elif re.search(r'shall i proceed', s, re.I):
            self.reply('operator', 'Yes, go ahead.')
        elif re.search(r'please take it from the opened package', s, re.I):
            self.reply('operator', 'Got it, thank you.', delay=2.0)
            if self.task == 'SURGICAL_ASSIST' and self.A['task4'].get('reprocessing_event'):
                self.reply('operator', f'Oh no, the {self.A["task4"]["dropped_item"]} has fallen '
                                       'on the floor.', delay=5.0)
        # ------------------------------ organiser + staff in the final
        if final and re.search(r'operating room is ready for the intervention', s, re.I):
            self.later(3.0, lambda: self.place((4.55, 3.3)))        # staff brings the patient in
            if F.get('xray_during_intervention'):
                self.later(10.0, lambda: self.set_xray(True))
            item = F['requested_item'].replace('_', ' ')
            self.reply('operator', f'This is the wrong type. Sushruta, please bring {item}.',
                       delay=25.0)
            if F.get('xray_during_intervention'):
                self.later(110.0, lambda: self.set_xray(False))    # fluoroscopy paused for handover

    def _after_arrival(self, fn, extra=0.0):
        def wait():
            t0 = time.monotonic()
            while not self.arrived() and time.monotonic() - t0 < 60:
                time.sleep(0.1)
            time.sleep(extra)
            fn()
        threading.Thread(target=wait, daemon=True).start()

    # ---------------------------------------------------------------- step
    def _step(self):
        dt = 0.05
        with self.lock:
            if self.following:
                self.patient.step(self.trail, dt)
            elif self.goto_path:
                tx, ty = self.goto_path[0]
                p = self.patient.pose
                d = math.hypot(tx - p.x, ty - p.y)
                s = 0.6 * dt
                if d <= s:
                    p.x, p.y = tx, ty
                    self.goto_path.pop(0)
                else:
                    p.x += (tx - p.x) / d * s
                    p.y += (ty - p.y) / d * s
                    p.yaw = math.atan2(ty - p.y, tx - p.x)
            px, py = self.patient.pose.x, self.patient.pose.y
        ps = PoseStamped()
        ps.header.frame_id = 'world'
        ps.header.stamp = self.get_clock().now().to_msg()
        ps.pose.position.x, ps.pose.position.y = float(px), float(py)
        ps.pose.orientation.w = 1.0
        if self.patient_visible:
            self.pose_pub.publish(ps)
        self._markers(px, py)

    def _person(self, mid, xy, rgba, label, visible=True):
        out = []
        for k, (mt, z, sc) in enumerate(((Marker.CYLINDER, 0.75, (0.45, 0.45, 1.5)),
                                         (Marker.TEXT_VIEW_FACING, 1.85, (0.0, 0.0, 0.22)))):
            m = Marker()
            m.header.frame_id = 'world'
            m.ns, m.id, m.type = 'actors', mid * 10 + k, mt
            m.action = Marker.ADD if visible else Marker.DELETE
            m.pose.position.x, m.pose.position.y, m.pose.position.z = float(xy[0]), float(xy[1]), float(z)
            m.pose.orientation.w = 1.0
            m.scale.x, m.scale.y, m.scale.z = (float(v) for v in sc)
            m.color.r, m.color.g, m.color.b, m.color.a =                 (float(v) for v in (rgba if k == 0 else (1.0, 1.0, 1.0, 1.0)))
            m.text = label
            out.append(m)
        return out

    def _markers(self, px, py):
        ma = MarkerArray()
        name = self.A['final']['patient_name'] if self.task == 'HEART_ATTACK' else \
            self.A['task1']['patient_name']
        ma.markers += self._person(1, (px, py), (0.2, 0.4, 1.0, 0.9), f'patient: {name}',
                                   self.patient_visible)
        ma.markers += self._person(2, self.operator_pos, (0.1, 0.7, 0.2, 0.9), 'operator',
                                   self.task in ('SURGICAL_ASSIST', 'HEART_ATTACK'))
        ma.markers += self._person(3, self.physician_pos, (0.95, 0.95, 0.95, 0.9), 'physician',
                                   self.task == 'HEART_ATTACK')
        self.marker_pub.publish(ma)


def main():
    rclpy.init()
    node = Actors()
    ex = MultiThreadedExecutor(num_threads=4)
    ex.add_node(node)
    try:
        ex.spin()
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
