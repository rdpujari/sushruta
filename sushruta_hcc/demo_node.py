# SPDX-License-Identifier: GPL-3.0-or-later
"""Demo runner: plays the organiser role for a full software demonstration.

For each order in `sequence` it
  1. prepares the scenario like the organisers would (OR set DIRTY before a
     cleaning order, X-ray off),
  2. dispatches the order to the robot through the official ExecuteTask action
     (exactly what the RViz panel's Mission dispatch does),
  3. forwards START/END TaskEvents to the official activity logger.
Activity recording is switched on for the whole demo.

    ros2 run sushruta_hcc demo --ros-args -p sequence:="['GUIDE_CT']"
"""
from __future__ import annotations

import signal
import time
import uuid

import rclpy
from builtin_interfaces.msg import Time
from rcl_interfaces.msg import Parameter, ParameterType, ParameterValue
from rcl_interfaces.srv import SetParameters
from rclpy.action import ActionClient
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from std_srvs.srv import SetBool

from hospital_interfaces.action import ExecuteTask
from hospital_interfaces.msg import TaskEvent
from hospital_interfaces.srv import SetCleanliness

ORDERS = {'CLEAN_OR': ExecuteTask.Goal.CLEAN_OR, 'COLLECT_LAB': ExecuteTask.Goal.COLLECT_LAB,
          'GUIDE_CT': ExecuteTask.Goal.GUIDE_CT, 'HEART_ATTACK': ExecuteTask.Goal.HEART_ATTACK,
          'SURGICAL_ASSIST': ExecuteTask.Goal.SURGICAL_ASSIST}
LABELS = {'GUIDE_CT': 'Task 1 - Patient guidance to CT', 'COLLECT_LAB': 'Task 2 - Object transport to lab',
          'CLEAN_OR': 'Task 3 - Room preparation and cleaning',
          'SURGICAL_ASSIST': 'Task 4 - Surgical assistance', 'HEART_ATTACK': 'Final - Heart attack patient'}
TARGETS = {'GUIDE_CT': 'scanning_room', 'COLLECT_LAB': 'laboratory', 'CLEAN_OR': 'intervention_or',
           'SURGICAL_ASSIST': 'intervention_or', 'HEART_ATTACK': 'entrance_and_waiting_area'}


class Demo(Node):
    def __init__(self):
        super().__init__('sushruta_demo')
        self.declare_parameter('robot_id', 'sushruta_1')
        self.declare_parameter('sequence', ['GUIDE_CT', 'COLLECT_LAB', 'CLEAN_OR',
                                            'SURGICAL_ASSIST', 'HEART_ATTACK'])
        self.declare_parameter('pause_between', 5.0)
        rid = self.get_parameter('robot_id').value
        self.rid = rid
        self.ac = ActionClient(self, ExecuteTask, f'/hospital/{rid}/ward/execute_task')
        self.ev_pub = self.create_publisher(TaskEvent, '/hospital/task_events', 10)
        self.rec = self.create_client(SetBool, '/hospital/logging/set_recording')
        self.clean = self.create_client(SetCleanliness, '/hospital/operating_room/set_cleanliness')
        self.orparam = self.create_client(SetParameters,
                                          '/operating_room_controller_node/set_parameters')

    def call(self, cli, req, timeout=5.0):
        if not cli.wait_for_service(timeout_sec=timeout):
            self.get_logger().warn(f'service {cli.srv_name} not available')
            return None
        fut = cli.call_async(req)
        rclpy.spin_until_future_complete(self, fut, timeout_sec=timeout)
        return fut.result()

    def event(self, kind, label, task_id, success=False, elapsed=0.0):
        now = self.get_clock().now().to_msg()
        self.ev_pub.publish(TaskEvent(kind=kind, robot_id=self.rid, task_label=label, task_id=task_id,
                                      stamp=Time(sec=now.sec, nanosec=now.nanosec),
                                      success=success, elapsed_seconds=float(elapsed)))

    def organiser_setup(self, order):
        p = Parameter(name='xray_active', value=ParameterValue(type=ParameterType.PARAMETER_BOOL,
                                                                bool_value=False))
        self.call(self.orparam, SetParameters.Request(parameters=[p]))
        if order in ('CLEAN_OR', 'HEART_ATTACK'):
            self.call(self.clean, SetCleanliness.Request(target_state=0))      # DIRTY
            self.get_logger().info('Organiser: intervention room set DIRTY')

    def run_order(self, order):
        self.organiser_setup(order)
        task_id = f'{order.lower()}-{uuid.uuid4().hex[:6]}'
        goal = ExecuteTask.Goal(value=ORDERS[order], target_location=TARGETS[order], task_id=task_id)
        self.get_logger().info(f'>>> dispatching {order} ({LABELS[order]})')
        fut = self.ac.send_goal_async(goal)
        rclpy.spin_until_future_complete(self, fut)
        gh = fut.result()
        if not gh.accepted:
            self.get_logger().error(f'{order} rejected by the robot')
            return False, 'rejected', 0.0
        t0 = time.monotonic()
        self.event(TaskEvent.START, LABELS[order], task_id)
        rfut = gh.get_result_async()
        rclpy.spin_until_future_complete(self, rfut)
        res = rfut.result().result
        el = time.monotonic() - t0
        self.event(TaskEvent.END, LABELS[order], task_id, res.success, el)
        self.get_logger().info(f'<<< {order}: success={res.success} "{res.message}" in {el:.0f} s')
        return res.success, res.message, el

    def run(self):
        if not self.ac.wait_for_server(timeout_sec=60.0):
            self.get_logger().error('robot action server not available')
            return
        # the referee and the actors load the arena meshes before subscribing;
        # /events and /say are volatile, so wait until they listen
        t0 = time.monotonic()
        ev, say = f'/hospital/{self.rid}/events', f'/hospital/{self.rid}/say'
        while time.monotonic() - t0 < 120.0 and (self.count_subscribers(ev) < 2 or
                                            self.count_subscribers(say) < 1):
            rclpy.spin_once(self, timeout_sec=0.5)
        self.get_logger().info(f'listeners: events={self.count_subscribers(ev)} '
                               f'say={self.count_subscribers(say)}')
        self.call(self.rec, SetBool.Request(data=True))
        summary = []
        seq = list(self.get_parameter('sequence').value)
        for k, order in enumerate(seq):
            summary.append((order,) + self.run_order(order))
            if k < len(seq) - 1:
                time.sleep(self.get_parameter('pause_between').value)
        self.call(self.rec, SetBool.Request(data=False))
        self.get_logger().info('=========== demo summary ===========')
        for order, ok, msg, el in summary:
            self.get_logger().info(f'{order:16s} {"OK  " if ok else "FAIL"} {el:6.0f} s  {msg}')
        self.get_logger().info('Reports: ~/hcc_reports  (referee self-assessment)')


def main():
    rclpy.init()
    node = Demo()
    try:
        node.run()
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
