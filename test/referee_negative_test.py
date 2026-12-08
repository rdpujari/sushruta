# SPDX-License-Identifier: GPL-3.0-or-later
"""Negative test for the referee: feed it a fake mission in which the robot
jumps into a wall. The referee must report `teleport` and `collision`.

Run on an isolated ROS domain while the referee is running:
    ROS_DOMAIN_ID=42 ros2 run sushruta_hcc referee --ros-args -p report_dir:=/tmp/negtest &
    ROS_DOMAIN_ID=42 python3 test/referee_negative_test.py
"""
import json
import time

import rclpy
from geometry_msgs.msg import PoseStamped
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from std_msgs.msg import String

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)


def main():
    rclpy.init()
    n = rclpy.create_node('referee_negative_test')
    ev = n.create_publisher(String, '/hospital/sushruta_1/events',
                            QoSProfile(depth=200, reliability=ReliabilityPolicy.RELIABLE))
    pose = n.create_publisher(PoseStamped, '/hospital/sushruta_1/pose', LATCHED)
    intent = n.create_publisher(String, '/hospital/sushruta_1/intent', 10)
    t0 = time.time()
    while n.count_subscribers('/hospital/sushruta_1/events') < 1 and time.time() - t0 < 60:
        time.sleep(0.2)

    def event(kind, **d):
        d.update(type=kind, t=time.time(), task='GUIDE_CT', robot='sushruta_1')
        ev.publish(String(data=json.dumps(d)))

    def send(x, y):
        p = PoseStamped()
        p.header.frame_id = 'world'
        p.header.stamp = n.get_clock().now().to_msg()
        p.pose.position.x, p.pose.position.y = float(x), float(y)
        p.pose.orientation.w = 1.0
        pose.publish(p)

    event('mission_start', task_id='negative-test')
    time.sleep(0.5)
    for k in range(60):                       # 3 s of normal motion at parking (20 Hz)
        send(12.678, 8.30)
        if k % 20 == 0:
            intent.publish(String(data='negative test'))
        time.sleep(0.05)
    for _ in range(10):                       # sudden jump INTO a wall (10.45, 7.5)
        send(10.45, 7.50)
        time.sleep(0.05)
    time.sleep(0.5)
    event('mission_end', success=True, message='negative test', duration=time.time() - t0)
    time.sleep(2.0)
    n.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
