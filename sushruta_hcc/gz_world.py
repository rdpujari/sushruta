# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a Gazebo (gz sim) world from the official hospital model.

Every link of hospital.urdf.xacro becomes one static model at its joint origin,
with the official collision mesh and, if wanted, the visual mesh. Doors, the
trolley and the CT table are separate models, so gz_sync_node can move them.
The robot is a 0.60 m differential-drive base with a 2D laser and an RGB-D
camera. It takes /<id>/cmd_vel and publishes odometry, like a real base.
"""
from __future__ import annotations

import math
import os
import subprocess
import xml.etree.ElementTree as ET

from ament_index_python.packages import get_package_share_directory

WORLD = 'hospital'

# Door joints as in hospital_arena/src/joint_bridge_node.cpp: joint value at
# 'closed' and at 'open'. Swing door meshes are baked OPEN (0 = open).
DOORS = {
    'clinical_corridor_3': ('hinge', -math.pi / 2, 0.0),
    'clinical_corridor_2': ('hinge', -math.pi / 2, 0.0),
    'clinical_corridor_1': ('hinge', math.pi / 2, 0.0),
    'phlebotomy_room': ('hinge', math.pi / 2, 0.0),
    'changing_room': ('hinge', -math.pi / 2, 0.0),
    'intervention_or_2': ('hinge', math.pi / 2, 0.0),
    'scanning_room_2': ('hinge', -math.pi / 2, 0.0),
    'laboratory': ('hinge', math.pi / 2, 0.0),
    'entry_l': ('hinge', math.pi / 2, 0.0),
    'entry_r': ('hinge', -math.pi / 2, 0.0),
    'intervention_or_1': ('slide', 0.0, 1.2588),
    'scanning_room_1': ('slide', 0.0, 1.71951),
}


def _f(s, n=3):
    return [float(v) for v in (s or ' '.join(['0'] * n)).split()]


def load_links(urdf_xml: str):
    """Return {link: dict(origin=(x,y,z), axis, meshes=[(kind, file, xyz, rpy)])}."""
    root = ET.fromstring(urdf_xml)
    share = os.path.dirname(get_package_share_directory('hospital_description'))
    joints = {j.find('child').get('link'): j for j in root.findall('joint')}
    out = {}
    for link in root.findall('link'):
        name = link.get('name')
        j = joints.get(name)
        o = j.find('origin') if j is not None else None
        a = j.find('axis') if j is not None else None
        meshes = []
        for kind in ('visual', 'collision'):
            for el in link.findall(kind):
                m = el.find('geometry/mesh')
                if m is None:
                    continue
                fn = m.get('filename').replace('package://', share + '/')
                eo = el.find('origin')
                meshes.append((kind, fn, _f(eo.get('xyz') if eo is not None else None),
                               _f(eo.get('rpy') if eo is not None else None)))
        out[name] = dict(
            parent=j.find('parent').get('link') if j is not None else 'world',
            origin=_f(o.get('xyz') if o is not None else None),
            axis=_f(a.get('xyz') if a is not None else None),
            meshes=meshes)
    return out


def door_pose(link, did, pct):
    """World pose (x, y, z, yaw) of a door model at a given opening percentage."""
    kind, closed, opened = DOORS[did]
    q = closed + max(0.0, min(1.0, pct / 100.0)) * (opened - closed)
    x, y, z = link['origin']
    if kind == 'hinge':
        return x, y, z, q
    ax = link['axis']
    return x + ax[0] * q, y + ax[1] * q, z + ax[2] * q, 0.0


def _pose(x, y, z, roll=0.0, pitch=0.0, yaw=0.0):
    return f'<pose>{x:.4f} {y:.4f} {z:.4f} {roll:.4f} {pitch:.4f} {yaw:.4f}</pose>'


def _link_model(name, link, pose, visuals=True, collide=True):
    parts = []
    for i, (kind, fn, xyz, rpy) in enumerate(link['meshes']):
        if kind == 'visual' and not visuals:
            continue
        if kind == 'collision' and not collide:
            continue
        parts.append(f'<{kind} name="{kind}_{i}">{_pose(*xyz, *rpy)}'
                     f'<geometry><mesh><uri>file://{fn}</uri></mesh></geometry></{kind}>')
    if not visuals:      # the laser and camera need something to see: reuse the collision mesh
        for i, (kind, fn, xyz, rpy) in enumerate(link['meshes']):
            if kind == 'collision':
                parts.append(f'<visual name="cv_{i}">{_pose(*xyz, *rpy)}'
                             f'<geometry><mesh><uri>file://{fn}</uri></mesh></geometry></visual>')
    return (f'<model name="{name}"><static>true</static>{pose}<link name="link">'
            + ''.join(parts) + '</link></model>')


def robot_sdf(rid, x, y, yaw, radius=0.30):
    """Differential-drive base: two driven wheels, two casters, laser, RGB-D camera."""
    wheel_r, wheel_sep, h = 0.08, 2 * radius - 0.08, 0.25
    def wheel(nm, side):
        return f"""
      <link name="{nm}"><pose>0 {side * wheel_sep / 2:.3f} {wheel_r:.3f} {-math.pi / 2:.4f} 0 0</pose>
        <inertial><mass>1.0</mass><inertia><ixx>0.002</ixx><iyy>0.002</iyy><izz>0.003</izz></inertia></inertial>
        <collision name="c"><geometry><cylinder><radius>{wheel_r}</radius><length>0.04</length></cylinder></geometry>
          <surface><friction><ode><mu>1.0</mu><mu2>1.0</mu2></ode></friction></surface></collision>
        <visual name="v"><geometry><cylinder><radius>{wheel_r}</radius><length>0.04</length></cylinder></geometry></visual>
      </link>
      <joint name="{nm}_joint" type="revolute"><parent>base</parent><child>{nm}</child>
        <axis><xyz>0 0 1</xyz></axis></joint>"""
    def caster(nm, dx):
        return f"""
      <link name="{nm}"><pose>{dx:.3f} 0 0.04 0 0 0</pose>
        <inertial><mass>0.2</mass><inertia><ixx>0.0001</ixx><iyy>0.0001</iyy><izz>0.0001</izz></inertia></inertial>
        <collision name="c"><geometry><sphere><radius>0.04</radius></sphere></geometry>
          <surface><friction><ode><mu>0.0</mu><mu2>0.0</mu2></ode></friction></surface></collision>
      </link>
      <joint name="{nm}_joint" type="ball"><parent>base</parent><child>{nm}</child></joint>"""
    return f"""
    <model name="{rid}">{_pose(x, y, 0.0, yaw=yaw)}
      <link name="base"><pose>0 0 {wheel_r + 0.02:.3f} 0 0 0</pose>
        <inertial><mass>25.0</mass><inertia><ixx>0.6</ixx><iyy>0.6</iyy><izz>1.1</izz></inertia></inertial>
        <collision name="c"><pose>0 0 {h / 2:.3f} 0 0 0</pose><geometry><cylinder><radius>{radius}</radius><length>{h}</length></cylinder></geometry></collision>
        <visual name="v"><pose>0 0 {h / 2:.3f} 0 0 0</pose><geometry><cylinder><radius>{radius}</radius><length>{h}</length></cylinder></geometry>
          <material><ambient>0 0.55 0.6 1</ambient><diffuse>0 0.55 0.6 1</diffuse></material></visual>
        <visual name="mast"><pose>0.05 0 0.75 0 0 0</pose><geometry><box><size>0.12 0.3 1.0</size></box></geometry></visual>
        <sensor name="laser" type="gpu_lidar"><pose>0.2 0 {h + 0.05:.3f} 0 0 0</pose>
          <topic>/{rid}/scan</topic><gz_frame_id>{rid}_laser</gz_frame_id><update_rate>10</update_rate>
          <lidar><scan><horizontal><samples>360</samples><min_angle>-3.14159</min_angle><max_angle>3.14159</max_angle></horizontal></scan>
            <range><min>0.12</min><max>12.0</max></range>
            <noise><type>gaussian</type><mean>0</mean><stddev>0.01</stddev></noise></lidar>
          <always_on>1</always_on></sensor>
        <sensor name="camera" type="rgbd_camera"><pose>0.1 0 1.25 0 0.35 0</pose>
          <topic>/{rid}/camera</topic><gz_frame_id>{rid}_camera</gz_frame_id><update_rate>10</update_rate>
          <camera><horizontal_fov>1.2</horizontal_fov><image><width>640</width><height>480</height></image>
            <clip><near>0.1</near><far>10</far></clip></camera>
          <always_on>1</always_on></sensor>
      </link>{wheel('left_wheel', 1)}{wheel('right_wheel', -1)}{caster('caster_front', radius - 0.08)}{caster('caster_back', -radius + 0.08)}
      <plugin filename="gz-sim-diff-drive-system" name="gz::sim::systems::DiffDrive">
        <left_joint>left_wheel_joint</left_joint><right_joint>right_wheel_joint</right_joint>
        <wheel_separation>{wheel_sep:.3f}</wheel_separation><wheel_radius>{wheel_r}</wheel_radius>
        <max_linear_acceleration>1.0</max_linear_acceleration>
        <topic>/{rid}/cmd_vel</topic><odom_topic>/{rid}/odom</odom_topic>
        <frame_id>{rid}_odom</frame_id><child_frame_id>{rid}_base_footprint</child_frame_id>
        <odom_publish_frequency>50</odom_publish_frequency>
      </plugin>
      <plugin filename="gz-sim-odometry-publisher-system" name="gz::sim::systems::OdometryPublisher">
        <odom_frame>world</odom_frame><robot_base_frame>{rid}_base_footprint</robot_base_frame>
        <odom_topic>/{rid}/ground_truth</odom_topic><odom_publish_frequency>50</odom_publish_frequency>
        <dimensions>2</dimensions>
      </plugin>
      <plugin filename="gz-sim-joint-state-publisher-system" name="gz::sim::systems::JointStatePublisher"/>
    </model>"""


def build(out_path, rid, start, visuals=False):
    """Write the world SDF and return {'links': ..., 'path': out_path}."""
    xacro = os.path.join(get_package_share_directory('hospital_description'), 'urdf',
                         'hospital.urdf.xacro')
    urdf = subprocess.run(['xacro', xacro], check=True, capture_output=True, text=True).stdout
    links = load_links(urdf)
    models = []
    for name, link in links.items():
        if not link['meshes']:
            continue
        if name in DOORS:
            x, y, z, yaw = door_pose(link, name, 0.0)        # start closed
            models.append(_link_model(f'door_{name}', link, _pose(x, y, z, yaw=yaw), visuals))
        elif name == 'trolly':
            # The towed trolley is moved kinematically (set_pose). As a solid it would
            # shove the robot; sensors still see it, planner and referee use its footprint.
            x, y, z = link['origin']
            models.append(_link_model(name, link, _pose(x, y, z), visuals, collide=False))
        elif link['parent'] == 'world':
            x, y, z = link['origin']
            models.append(_link_model(name, link, _pose(x, y, z), visuals))
        else:      # CT sub-parts hang off other links; place at the parent origin
            models.append(_link_model(name, link, _pose(0, 0, 0), visuals))
    x, y, yaw = start
    sdf = f"""<?xml version="1.0"?>
<sdf version="1.9"><world name="{WORLD}">
  <physics name="4ms" type="ignored"><max_step_size>0.004</max_step_size><real_time_factor>1.0</real_time_factor></physics>
  <plugin filename="gz-sim-physics-system" name="gz::sim::systems::Physics"/>
  <plugin filename="gz-sim-user-commands-system" name="gz::sim::systems::UserCommands"/>
  <plugin filename="gz-sim-scene-broadcaster-system" name="gz::sim::systems::SceneBroadcaster"/>
  <plugin filename="gz-sim-sensors-system" name="gz::sim::systems::Sensors"><render_engine>ogre2</render_engine></plugin>
  <scene><ambient>0.6 0.6 0.6 1</ambient><background>0.8 0.85 0.9 1</background></scene>
  <light type="directional" name="sun"><cast_shadows>false</cast_shadows><direction>-0.4 0.2 -0.9</direction></light>
  <model name="floor"><static>true</static><link name="l">
    <collision name="c"><geometry><plane><normal>0 0 1</normal><size>40 40</size></plane></geometry></collision>
    <visual name="v"><geometry><plane><normal>0 0 1</normal><size>40 40</size></plane></geometry></visual></link></model>
  {''.join(models)}
  {robot_sdf(rid, x, y, yaw)}
</world></sdf>
"""
    with open(out_path, 'w', encoding='utf-8') as fh:
        fh.write(sdf)
    return dict(links=links, path=out_path)
