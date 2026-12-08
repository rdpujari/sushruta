# SPDX-License-Identifier: GPL-3.0-or-later
"""Full software demo: official Hospital Controller + Sushruta robot.

    ros2 launch sushruta_hcc sushruta.launch.py                 # interactive (RViz panel dispatch)
    ros2 launch sushruta_hcc sushruta.launch.py demo:=true      # runs all five orders
    ros2 launch sushruta_hcc sushruta.launch.py demo:=true sequence:="['CLEAN_OR']"
    ros2 launch sushruta_hcc sushruta.launch.py use_rviz:=false demo:=true   # headless

What is started
  * hospital_bringup (official): controllers, activity logger - with the
    official example robot DISABLED (use_robots:=false); our roster
    robot_ids:=[sushruta_1] is injected into a copy of the official params, so
    the RViz panel and the logger address our robot.
  * RViz with the official panel + displays for our map, path and actors.
  * sushruta_robot, scenario_actors, sushruta_referee (+ demo runner).
"""
import os

import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (DeclareLaunchArgument, ExecuteProcess, IncludeLaunchDescription,
                            OpaqueFunction)
from launch.conditions import IfCondition
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

EXTRA_DISPLAYS = [
    {'Class': 'rviz_default_plugins/Map', 'Enabled': True, 'Name': 'Sushruta map', 'Alpha': 0.35,
     'Color Scheme': 'map', 'Draw Behind': True,
     'Topic': {'Value': '/hospital/sushruta_1/map', 'Durability Policy': 'Transient Local',
               'Reliability Policy': 'Reliable', 'History Policy': 'Keep Last', 'Depth': 1},
     'Update Topic': {'Value': '/hospital/sushruta_1/map_updates'}, 'Value': True},
    {'Class': 'rviz_default_plugins/Path', 'Enabled': True, 'Name': 'Sushruta path',
     'Color': '0; 255; 127', 'Line Style': 'Lines', 'Line Width': 0.05,
     'Topic': {'Value': '/hospital/sushruta_1/path', 'Durability Policy': 'Transient Local',
               'Reliability Policy': 'Reliable', 'History Policy': 'Keep Last', 'Depth': 1},
     'Value': True},
    {'Class': 'rviz_default_plugins/MarkerArray', 'Enabled': True, 'Name': 'Sushruta zones',
     'Topic': {'Value': '/hospital/sushruta_1/viz', 'Durability Policy': 'Volatile',
               'Reliability Policy': 'Reliable', 'History Policy': 'Keep Last', 'Depth': 5},
     'Value': True},
    {'Class': 'rviz_default_plugins/MarkerArray', 'Enabled': True, 'Name': 'Scenario actors',
     'Topic': {'Value': '/hospital/actors/markers', 'Durability Policy': 'Transient Local',
               'Reliability Policy': 'Reliable', 'History Policy': 'Keep Last', 'Depth': 5},
     'Value': True},
]


def _setup(context):
    share = get_package_share_directory('sushruta_hcc')
    with open(os.path.join(share, 'config', 'assumptions.yaml'), encoding='utf-8') as fh:
        rid = yaml.safe_load(fh)['robot']['id']
    out_dir = os.path.expanduser('~/.ros/sushruta_hcc')
    os.makedirs(out_dir, exist_ok=True)

    # 1) official params with our robot in the roster
    up_params = os.path.join(get_package_share_directory('hospital_bringup'), 'config',
                             'hospital_params.yaml')
    with open(up_params, encoding='utf-8') as fh:
        params = yaml.safe_load(fh)
    params['robot_server_node']['ros__parameters']['robot_ids'] = [rid]
    params_file = os.path.join(out_dir, 'hospital_params.yaml')
    with open(params_file, 'w', encoding='utf-8') as fh:
        yaml.safe_dump(params, fh, sort_keys=False)

    # 2) official RViz config + our displays
    rviz_up = os.path.join(get_package_share_directory('hospital_rviz_panel'), 'rviz', 'hospital.rviz')
    with open(rviz_up, encoding='utf-8') as fh:
        rv = yaml.safe_load(fh)
    disp = rv['Visualization Manager']['Displays']
    for d in EXTRA_DISPLAYS:
        d = yaml.safe_load(yaml.safe_dump(d).replace('sushruta_1', rid))
        disp.append(d)
    rviz_file = os.path.join(out_dir, 'hospital_sushruta.rviz')
    with open(rviz_file, 'w', encoding='utf-8') as fh:
        yaml.safe_dump(rv, fh, sort_keys=False)

    # Read now: the bringup include below sets use_rviz:=false (for its own RViz),
    # and include arguments leak into this scope.
    use_rviz = IfCondition(LaunchConfiguration('use_rviz').perform(context))
    sim = LaunchConfiguration('sim').perform(context)
    seq = LaunchConfiguration('sequence').perform(context)
    seq_list = yaml.safe_load(seq) if seq else None
    pkg = lambda p, *f: os.path.join(get_package_share_directory(p), *f)  # noqa: E731

    actions = [
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(pkg('hospital_bringup', 'launch', 'bringup.launch.py')),
            launch_arguments={'params_file': params_file, 'use_robots': 'false',
                              'use_rviz': 'false', 'use_logging': 'true', 'use_sim': 'true'}.items()),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(pkg('hospital_rviz_panel', 'launch', 'rviz.launch.py')),
            launch_arguments={'params_file': params_file, 'rviz_config': rviz_file}.items(),
            condition=use_rviz),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(pkg('hospital_arena', 'launch', 'viz_bridge.launch.py')),
            launch_arguments={'params_file': params_file,
                              'description_package': 'hospital_description'}.items(),
            condition=use_rviz),
        Node(package='sushruta_hcc', executable='robot', name='sushruta_robot', output='screen',
             parameters=[{'backend': 'gazebo' if sim == 'gazebo' else 'ideal'}]),
        Node(package='sushruta_hcc', executable='actors', name='scenario_actors', output='screen',
             parameters=[{'patient': True, 'physician': True, 'operator': True, 'organiser': True}]),
        Node(package='sushruta_hcc', executable='referee', name='sushruta_referee', output='screen'),
        Node(package='sushruta_hcc', executable='demo', name='sushruta_demo', output='screen',
             parameters=[{'robot_id': rid}] + ([{'sequence': seq_list}] if seq_list else []),
             condition=IfCondition(LaunchConfiguration('demo'))),
    ]
    if sim == 'gazebo':
        actions += _gazebo(context, rid, out_dir)
    return actions


def _gazebo(context, rid, out_dir):
    """Gazebo world from the official meshes + the bridge + door/trolley sync."""
    from sushruta_hcc import gz_world
    from sushruta_hcc.config import load_assumptions
    share = get_package_share_directory('sushruta_hcc')
    px, py, pyaw = load_assumptions(os.path.join(share, 'config', 'assumptions.yaml'))['robot']['parking']
    world = os.path.join(out_dir, 'hospital_world.sdf')
    gz_world.build(world, rid, (px, py, pyaw))
    gui = LaunchConfiguration('gz_gui').perform(context).lower() == 'true'
    cmd = ['gz', 'sim', '-r', world] if gui else ['gz', 'sim', '-r', '-s', '--headless-rendering', world]
    bridge = [f'/{rid}/cmd_vel@geometry_msgs/msg/Twist]gz.msgs.Twist',
              f'/{rid}/ground_truth@nav_msgs/msg/Odometry[gz.msgs.Odometry',
              f'/{rid}/odom@nav_msgs/msg/Odometry[gz.msgs.Odometry',
              f'/{rid}/scan@sensor_msgs/msg/LaserScan[gz.msgs.LaserScan',
              f'/{rid}/camera/image@sensor_msgs/msg/Image[gz.msgs.Image',
              f'/{rid}/camera/depth_image@sensor_msgs/msg/Image[gz.msgs.Image',
              f'/{rid}/camera/camera_info@sensor_msgs/msg/CameraInfo[gz.msgs.CameraInfo',
              f'/world/{gz_world.WORLD}/set_pose@ros_gz_interfaces/srv/SetEntityPose']
    return [
        ExecuteProcess(cmd=cmd, output='log'),
        Node(package='ros_gz_bridge', executable='parameter_bridge', name='gz_bridge',
             arguments=bridge, output='log'),
        # also publishes the static laser and camera frames
        Node(package='sushruta_hcc', executable='gz_sync', name='gz_sync', output='screen',
             parameters=[{'robot_id': rid}]),
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('use_rviz', default_value='true'),
        DeclareLaunchArgument('demo', default_value='false',
                              description='Run the demo runner (dispatches the orders).'),
        DeclareLaunchArgument('sequence', default_value='',
                              description="Orders for the demo, e.g. \"['GUIDE_CT','CLEAN_OR']\"."),
        DeclareLaunchArgument('sim', default_value='ideal',
                              description="'ideal' (built-in motion model) or 'gazebo'."),
        DeclareLaunchArgument('gz_gui', default_value='false',
                              description='With sim:=gazebo, also open the Gazebo window.'),
        OpaqueFunction(function=_setup),
    ])
