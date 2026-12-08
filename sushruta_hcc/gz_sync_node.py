# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep the Gazebo world in step with the Hospital Controller.

The Hospital Controller owns the door states; Sushruta owns the trolley pose.
This node moves the matching Gazebo models (door_<id>, trolly) through the
bridged /world/hospital/set_pose service, so the laser and camera see open and
closed doors and the towed trolley where they really are.
"""
import math
import os
import signal
import subprocess

import rclpy
from ament_index_python.packages import get_package_share_directory
from rclpy.executors import ExternalShutdownException
from rclpy.node import Node
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
from geometry_msgs.msg import TransformStamped
from ros_gz_interfaces.srv import SetEntityPose
from tf2_ros import StaticTransformBroadcaster
from visualization_msgs.msg import MarkerArray

from hospital_interfaces.msg import DoorStateArray

from . import gz_world as W

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)


class GzSync(Node):
    def __init__(self):
        super().__init__('gz_sync')
        self.declare_parameter('robot_id', 'sushruta_1')
        self.rid = self.get_parameter('robot_id').value
        xacro = os.path.join(get_package_share_directory('hospital_description'), 'urdf',
                             'hospital.urdf.xacro')
        urdf = subprocess.run(['xacro', xacro], check=True, capture_output=True, text=True).stdout
        self.links = W.load_links(urdf)
        self.cli = self.create_client(SetEntityPose, f'/world/{W.WORLD}/set_pose')
        self.last = {}              # entity -> (x, y, yaw) last sent
        self.create_subscription(DoorStateArray, '/hospital/doors/states', self._on_doors, LATCHED)
        self.create_subscription(MarkerArray, '/hospital/robot_markers', self._on_markers, LATCHED)
        # fixed sensor frames on the robot (base_link is on the floor, under the wheel axis)
        self.tf_static = StaticTransformBroadcaster(self)
        self.tf_static.sendTransform([self._frame('laser', 0.2, 0.40, 0.0),
                                      self._frame('camera', 0.1, 1.35, 0.35)])
        self.get_logger().info('gz_sync: doors and trolley follow the Hospital Controller')

    def _frame(self, child, x, z, pitch):
        t = TransformStamped()
        t.header.stamp = self.get_clock().now().to_msg()
        t.header.frame_id, t.child_frame_id = f'{self.rid}_base_link', f'{self.rid}_{child}'
        t.transform.translation.x, t.transform.translation.z = x, z
        t.transform.rotation.y, t.transform.rotation.w = math.sin(pitch / 2), math.cos(pitch / 2)
        return t

    def _set(self, name, x, y, z, yaw):
        prev = self.last.get(name)
        if prev and math.hypot(x - prev[0], y - prev[1]) < 0.005 and abs(yaw - prev[2]) < 0.005:
            return
        if not self.cli.service_is_ready():
            return
        self.last[name] = (x, y, yaw)
        req = SetEntityPose.Request()
        req.entity.name = name
        req.pose.position.x, req.pose.position.y, req.pose.position.z = x, y, z
        req.pose.orientation.z, req.pose.orientation.w = math.sin(yaw / 2), math.cos(yaw / 2)
        self.cli.call_async(req)

    def _on_doors(self, msg):
        for d in msg.doors:
            if d.device_id in W.DOORS and d.device_id in self.links:
                x, y, z, yaw = W.door_pose(self.links[d.device_id], d.device_id, d.percentage_open)
                self._set(f'door_{d.device_id}', x, y, z, yaw)

    def _on_markers(self, msg):
        for m in msg.markers:
            if m.ns == self.rid and m.id == 3:            # trolley cube (robot_node)
                q = m.pose.orientation
                yaw = math.atan2(2 * (q.w * q.z + q.x * q.y), 1 - 2 * (q.y * q.y + q.z * q.z))
                self._set('trolly', m.pose.position.x, m.pose.position.y, 0.0, yaw)


def main():
    rclpy.init()
    node = GzSync()
    try:
        rclpy.spin(node)
    except (KeyboardInterrupt, ExternalShutdownException):
        pass
    finally:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        node.destroy_node()
        rclpy.try_shutdown()
