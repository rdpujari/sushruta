# sushruta_hcc

A ROS 2 Jazzy package that runs the five orders of the Healthcare Challenge @ RoboCup 2027 against the unmodified official Hospital Controller, in an ideal 2D model or in Gazebo Harmonic. It has run only in simulation. The launch file passes the official parameters with this package's robot id added and the official example robot off.

**[Website](https://sushruta-robotics.vercel.app)** ([source](website/)) · [Results](#results) · [Quick start](#quick-start) · [How it works](#how-it-works) · [Limits and status](#limits-and-status)

![license](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)
![ROS 2](https://img.shields.io/badge/ROS%202-Jazzy-22314E)
![Ubuntu](https://img.shields.io/badge/Ubuntu-24.04-E95420)

![Floor plan with the recorded Gazebo route of each order](docs/media/routes.svg)

Recorded Gazebo route of each order on the floor plan, built from the official collision meshes. Every route starts and ends at the parking spot.

The [project website](https://sushruta-robotics.vercel.app) replays every recorded run in its Mission Explorer: where the robot drove, where it waited and what it said, with the referee verdict and the report for each run.

Sushruta is an independent project by one developer, Rohit Pujari. The organisers and Siemens Healthineers do not endorse or maintain it. The next step is to run it on a physical robot, with a team or hardware developer who has one, for the Healthcare Challenge @ RoboCup 2027 or for research. Contact is through GitHub only.

## Results

All five orders, on both backends, against the official Hospital Controller with the placeholder scenario in this repository. Run date: <!-- RESULTS:RUNDATE:BEGIN -->8 December 2026<!-- RESULTS:RUNDATE:END -->.

<!-- RESULTS:TABLE:BEGIN -->
| Backend | Order | Result | Time | Distance | Violations | Milestones achieved / simulated / failed |
|---|---|---|---|---|---|---|
| ideal | `GUIDE_CT` | success | 193 s | 27.0 m | 0 | 17 / 1 / 0 |
| ideal | `COLLECT_LAB` | success | 119 s | 18.6 m | 0 | 4 / 6 / 0 |
| ideal | `CLEAN_OR` | success | 234 s | 44.8 m | 0 | 2 / 5 / 0 |
| ideal | `SURGICAL_ASSIST` | success | 208 s | 53.2 m | 0 | 6 / 11 / 0 |
| ideal | `HEART_ATTACK` | success | 595 s | 99.5 m | 0 | 16 / 12 / 0 (1 skipped) |
| gazebo | `GUIDE_CT` | success | 189 s | 27.3 m | 0 | 17 / 1 / 0 |
| gazebo | `COLLECT_LAB` | success | 119 s | 18.9 m | 0 | 4 / 6 / 0 |
| gazebo | `CLEAN_OR` | success | 243 s | 45.9 m | 0 | 2 / 5 / 0 |
| gazebo | `SURGICAL_ASSIST` | success | 209 s | 54.0 m | 0 | 6 / 11 / 0 |
| gazebo | `HEART_ATTACK` | success | 606 s | 102.0 m | 0 | 16 / 12 / 0 (1 skipped) |

<!-- RESULTS:TABLE:END -->

Each row is one run, taken from the referee report. The runs used Gazebo Harmonic on ROS 2 Jazzy and Ubuntu 24.04 under WSL. Time runs from the start to the end of the order. Violations are counted by the referee, the package's automated rule checker. The results are a self-assessment, not official scoring. Message rates are not part of that count, because the rate checks need limits from the private overlay (see below).

Floor coverage in CLEAN_OR and HEART_ATTACK is <!-- RESULTS:COVERAGE_GAZEBO:BEGIN -->99.2<!-- RESULTS:COVERAGE_GAZEBO:END --> % of the marked floor in Gazebo and <!-- RESULTS:COVERAGE_IDEAL:BEGIN -->100.0<!-- RESULTS:COVERAGE_IDEAL:END --> % in the ideal run. The robot published its pose at <!-- RESULTS:POSE_RATE_IDEAL:BEGIN -->17.4 to 20.2<!-- RESULTS:POSE_RATE_IDEAL:END --> Hz on the ideal backend and <!-- RESULTS:POSE_RATE_GAZEBO:BEGIN -->14.6 to 20.2<!-- RESULTS:POSE_RATE_GAZEBO:END --> Hz on Gazebo. The five orders together have <!-- RESULTS:MILESTONES_ACHIEVED:BEGIN -->45<!-- RESULTS:MILESTONES_ACHIEVED:END --> achieved, <!-- RESULTS:MILESTONES_SIMULATED:BEGIN -->35<!-- RESULTS:MILESTONES_SIMULATED:END --> simulated and <!-- RESULTS:MILESTONES_FAILED:BEGIN -->0<!-- RESULTS:MILESTONES_FAILED:END --> failed milestones on each backend.

These are one set of runs on one machine. See [Limits and status](#limits-and-status). The reports of these runs are in [`docs/example_reports/ideal/`](docs/example_reports/ideal/) and [`docs/example_reports/gazebo/`](docs/example_reports/gazebo/).

## What it does

The robot node serves the official `ExecuteTask` action. The official RViz panel can send orders to it, and the official activity logger records the rooms it visits. The official example robot is switched off.

```mermaid
flowchart LR
  subgraph official["Official Hospital Controller (unchanged)"]
    HC["Device controllers<br/>doors, CT, lab, OR"]
    PANEL["RViz panel"]
    LOG["Activity logger"]
  end
  subgraph pkg["sushruta_hcc"]
    ROBOT["robot<br/>planner, motion, missions"]
    ACT["actors<br/>patient, staff, X-ray switch"]
    REF["referee<br/>rule checks, reports"]
    DEMO["demo<br/>dispatches orders"]
    GZ["gz_sync<br/>doors and trolley in Gazebo"]
  end
  PANEL -- ExecuteTask --> ROBOT
  DEMO -- ExecuteTask --> ROBOT
  ROBOT -- "door, scan, blood, clean" --> HC
  HC -- "door and room states" --> ROBOT
  ROBOT -- "/say" --> ACT
  ACT -- "/hear" --> ROBOT
  ROBOT -- "pose, intent" --> REF
  ROBOT -- pose --> LOG
  HC -- states --> REF
  HC -- door states --> GZ
  ROBOT -- "trolley pose" --> GZ
  DEMO -- "X-ray, cleanliness, task events" --> HC
  ACT -- "X-ray, cleanliness, task events" --> HC
```

* `robot` plans paths on a map built from the official meshes, drives, and calls the Hospital Controller.
* `actors` plays the patient, the staff and the organiser. They react only to `/say` and answer on `/hear`. A human can answer on `/hear`, for example `ros2 topic pub --once /hospital/sushruta_1/hear std_msgs/String "data: 'operator|Type B'"`. The launch file starts all four scripted roles. To disable one, set the `actors` parameter `patient`, `physician`, `operator` or `organiser` to false.
* `referee` is the automated rule checker. It reads the robot's pose, intent and events and the controller's door and operating-room states, checks the rules, never commands the robot, and writes one report per order.

The five orders:

| Order | Official task | What the order does |
|---|---|---|
| `GUIDE_CT` | Patient Interaction and Guidance | meet a patient and guide them to the CT scan |
| `COLLECT_LAB` | Clinical Object Transportation | collect blood samples and tow a trolley to the lab |
| `CLEAN_OR` | Room Preparation and Cleaning | clean the operating room and set out the instruments |
| `SURGICAL_ASSIST` | Surgical Assistance | bring an item to the surgeon and handle the waste |
| `HEART_ATTACK` | Final: Heart Attack Patient | one heart-attack patient, all phases in one run |

The task names are the organisers' own, from the public pages of the [Healthcare Challenge @ RoboCup 2027](https://2027.robocup.org/hcc) and the [Robotics Institute Germany](https://robotics-institute-germany.de/healthcare-challenge-robocup-2027/). In the software each task is an order with a name in capitals.

`COLLECT_LAB` covers Clinical Object Transportation: the robot has no separate order for that task, because the workflow is the same.

## Quick start

| Requirement | Version |
|---|---|
| OS | Ubuntu 24.04 (tested under WSL) |
| ROS | ROS 2 Jazzy |
| Gazebo | Gazebo Harmonic, only for `sim:=gazebo` |
| Official repository | Hospital Controller, cloned below |

`rosdep` installs `ros_gz_sim`, `ros_gz_bridge`, `ros_gz_interfaces` and `xacro` from `package.xml`. Headless Gazebo uses EGL rendering, so it needs working Mesa or GPU drivers. On a fresh machine, install the tools first:

```bash
sudo apt install git python3-colcon-common-extensions python3-rosdep
sudo rosdep init && rosdep update
```

```bash
mkdir -p ~/hcc_ws/src && cd ~/hcc_ws/src
git clone https://github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER.git
# The folder name must match the package name.
git clone https://github.com/rdpujari/sushruta.git sushruta_hcc
source /opt/ros/jazzy/setup.bash
cd ~/hcc_ws && rosdep install --from-paths src -y --ignore-src
colcon build --symlink-install && source install/setup.bash
ros2 launch sushruta_hcc sushruta.launch.py use_rviz:=false demo:=true
```

It worked when the log prints `Reports: ~/hcc_reports`. One markdown report per order is in that folder. The official logger writes its own logs.

More launch lines:

```bash
# One order, in Gazebo, without a window.
ros2 launch sushruta_hcc sushruta.launch.py sim:=gazebo use_rviz:=false demo:=true sequence:="['CLEAN_OR']"

# RViz with the official panel. Not tested end to end.
ros2 launch sushruta_hcc sushruta.launch.py
```

| Launch argument | Default | Meaning |
|---|---|---|
| `sim` | `ideal` | `ideal` is the built-in 2D model. `gazebo` starts Gazebo Harmonic. |
| `gz_gui` | `false` | With `sim:=gazebo`, also open the Gazebo window. |
| `use_rviz` | `true` | Start RViz with the official panel. |
| `demo` | `false` | Dispatch the orders automatically. |
| `sequence` | all five | Orders for the demo, for example `"['GUIDE_CT','CLEAN_OR']"`. |

## How it works

| Module | Role |
|---|---|
| [`robot_node.py`](sushruta_hcc/robot_node.py) | Mission server, planner calls, motion loop, Hospital Controller calls |
| [`missions.py`](sushruta_hcc/missions.py) | The five mission scripts |
| [`sim_core.py`](sushruta_hcc/sim_core.py) | Ideal 2D motion model |
| [`geometry.py`](sushruta_hcc/geometry.py) | Map from the official meshes, A* planner, cleaning lanes |
| [`hc_client.py`](sushruta_hcc/hc_client.py) | Client for the Hospital Controller actions and topics |
| [`actors_node.py`](sushruta_hcc/actors_node.py) | Scripted patient, staff and X-ray switch |
| [`referee_node.py`](sushruta_hcc/referee_node.py) | Rule checks and reports |
| [`gz_world.py`](sushruta_hcc/gz_world.py) | Builds the Gazebo world from the official meshes |
| [`gz_sync_node.py`](sushruta_hcc/gz_sync_node.py) | Moves doors and the trolley in Gazebo with `set_pose` |
| [`demo_node.py`](sushruta_hcc/demo_node.py) | Plays the organiser and sends the orders |

Robot behaviour:

* Drive: differential drive, 0.60 m wide, 20 Hz motion update, limits on speed (0.60 m/s), acceleration and turn rate.
* Map: a 5 cm grid from the official collision meshes. Doors are obstacles that follow `/hospital/doors/states`.
* Planning: A* with a clearance cost, then line-of-sight smoothing. It runs in a worker process.
* Pathways: the robot avoids patient-only areas without a patient and staff-only areas while guiding a patient. The area shapes in `config/assumptions.yaml` are placeholders.
* Doors: stop 1.3 m before a closed door, send OPEN, wait until it is fully open, close it when the robot, patient and trolley are clear.
* Guiding: 0.35 m/s, and a wait if the patient is more than 2.2 m behind.
* Towing: the trolley follows the robot's track on a 0.65 m hitch.
* Cleaning: parallel lanes run towards the exit door, so the robot avoids cleaned floor. The report counts re-entries.
* X-ray: the robot does not enter the operating room while the X-ray is on. It waits outside.
* Sterile zone: while the zone is active, the planner keeps the robot body 10 cm clear of it. The path follower can cut corners slightly. The referee checks the real pose.
* Obstacle stop: the robot checks the path ahead, stops before contact, plans again and follows the new path. This is simulated behaviour, not a validated safety function.

The referee checks collision, teleport, X-ray, sterile zone and pathways. Message rates are only reported unless the private overlay supplies limits. It computes teleport speed over the longer of the receipt and header-stamp intervals, so a stall in the referee does not look like a jump.

## Limits and status

Tested on ROS 2 Jazzy, Gazebo Harmonic, Ubuntu 24.04 under WSL. Nothing here has run on a physical robot.

Each milestone in a report has one status. `achieved` means this software did it completely. `simulated` means it needs an arm, a camera or a microphone, so the step is timed and logged but not counted as done. `failed` means the robot tried and did not succeed. `skipped` means the step does not apply in that run.

Two `achieved` notes say more than the code checks. `T1.REC.introduce` reports "approached to 1 m", but the robot only reaches a configured greeting pose and does not measure its distance to the patient. `F.LAB.transport` counts the drive to the analyser, and the sample pickup before it is a simulated step.

| Part | Ideal backend | Gazebo backend |
|---|---|---|
| Base | 2D kinematic model, exact pose | Differential-drive base with physics |
| Pose | Exact | Taken from Gazebo ground truth. There is no localisation yet. |
| Lidar, RGB-D camera | None | Published, but the robot node does not use them yet |
| Doors | Hospital Controller states | Moved with `set_pose` to follow the Hospital Controller |
| Trolley | Follows the hitch model | Moved kinematically. It has no collision shape. |
| Perception, grasping | Simulated milestones | Simulated milestones |
| Patient and staff | Scripted | Scripted |

Other limits:

* Speed, size, arm reach and hitch length are assumptions in [`config/assumptions.yaml`](config/assumptions.yaml). No hardware is chosen.
* If the X-ray switches on while the robot is already in the operating room, the robot stays and continues.
* The RViz launch and orders from the RViz panel are not tested end to end. All results come from headless runs.
* With the private overlay, the referee also gives a strict score (achieved milestones only) and a projected score (achieved plus simulated). Both are the project's own estimates, not official scores. Without it, the referee reports milestones and rates but no score.

Engineering findings from running in Gazebo, and their fixes:

* The Gazebo base answers commands one step late, and the robot rocked in place at the trolley dock. Turning is now proportional to the heading error.
* A solid trolley shoved the robot, so the trolley has no collision shape. The planner and referee use its footprint instead.
* The towed trolley ended behind the robot and closed the strip along the lab counter. A search on the real map now picks the lab drop pose and the analyser pose. See `test/lab_layout_check.py`.
* A 1 cm gap between the motion deadband (0.06 m) and the arrival tolerance (0.05 m) stopped HEART_ATTACK at a table wipe position. The deadband is now 0.04 m.
* The `rclpy` MultiThreadedExecutor missed about 1 in 5 ticks of a 20 Hz timer. The control loop now runs on its own single-threaded executor.
* A* now runs in a worker process, and the map message uses `array('b')`, so the main process stays responsive.
* The WSL wall clock jumps by up to 3 s. In-process timing uses the monotonic clock. The jump had caused a repeated question in `SURGICAL_ASSIST`.
* The referee teleport check now uses the longer of two intervals, as described above.
* The referee stamped milestone and speech times with the WSL wall clock, which runs a few percent slow. In a 10 minute order the last milestones showed up to 46 s early. The referee now uses the monotonic clock, and the last milestone in each report falls within 0.1 s of the order duration.

## Reproduce the results

Run one order or all five with the launch lines in [Quick start](#quick-start). The referee writes one report per order to `~/hcc_reports/`. The results table copies the numbers from those reports.

`bash ~/hcc_ws/src/sushruta_hcc/test/run_headless_demo.sh` builds the workspace in `~/hcc_ws` and runs all five orders on the ideal backend only. For Gazebo, use the `sim:=gazebo` launch line in [Quick start](#quick-start).

Tests. Run them from the repository root. `MESH` is the collision mesh folder of the official repository:

```bash
cd ~/hcc_ws/src/sushruta_hcc
MESH=~/hcc_ws/src/HOSPITAL-CONTROLLER/src/hospital_description/meshes/collision

# All five orders without ROS, 10x speed, against a fake controller.
python3 test/offline_mission_sim.py "$MESH"

# Confirmation check: a silent patient must stop the scan. Expected: ISSUES: ['GUIDE_CT']
python3 test/offline_mission_sim.py "$MESH" GUIDE_CT --silent-patient

# Lab layout check against the real map.
python3 test/lab_layout_check.py "$MESH"
```

`test/referee_negative_test.py` feeds the referee a fake robot that jumps into a wall. The referee must report a teleport and a collision. Run it on an isolated domain with `ROS_DOMAIN_ID=42`, as described in the file header.

## Assumptions and the private overlay

The public material does not give every value. Each missing value sits in [`config/assumptions.yaml`](config/assumptions.yaml) with a comment. Door hinges and travel in [`config/doors.yaml`](config/doors.yaml) come from the official URDF and joint bridge source.

The scenario data in the public file are placeholders. Rule-derived scenario data stays out of this repository, in `~/.config/sushruta_hcc/scenario_private.yaml` (or the path in `$SUSHRUTA_PRIVATE`). The robot merges that file at start-up, see `sushruta_hcc/config.py`. Without it, the robot runs the placeholder scenario.

Not in this repository: the competition rulebook and its text, and the separately distributed 3D arena model. The one `.glb` here, `website/3d/hospital.glb`, is packed from the public GPL visual meshes of the Hospital Controller (see `website/licenses/3d-model.txt`). The task flows follow the developer's reading of the rules.

## Repository layout

Main files and folders:

```
sushruta_hcc/    ROS 2 nodes and the Gazebo world builder
launch/          sushruta.launch.py
config/          assumptions.yaml, doors.yaml
test/            offline mission sim, lab layout check, referee test
docs/            example reports, media/routes.svg
website/         the project website (static page, 3D view, its tools and sources); see website/README.md
resource/        ament index marker
package.xml, setup.py, setup.cfg, LICENSE
```

## Citation

```bibtex
@software{pujari2026sushruta,
  author = {Pujari, Rohit},
  title  = {sushruta\_hcc: Healthcare Challenge orders on the Hospital Controller},
  year   = {2026},
  url    = {https://github.com/rdpujari/sushruta}
}
```

## License

GPL-3.0-or-later, the same as the Hospital Controller. See [`LICENSE`](LICENSE).

The floor plan in `docs/media/routes.svg` is drawn from the collision meshes in `hospital_description/meshes/` of the [Hospital Controller](https://github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER), copyright 2026 Siemens Healthineers AG, GPL-3.0-or-later.
