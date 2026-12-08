# sushruta_hcc

Sushruta is a ROS 2 Jazzy package for the Healthcare Challenge at RoboCup 2027,
written by Rohit Pujari. A mobile robot does all four tasks and the final. It works
against the official
[Hospital Controller](https://github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER)
software, without hardware.

This is an independent student project. The organisers and Siemens Healthineers
do not endorse or maintain it.

## Results

One run of all five orders against the official Hospital Controller, with the
placeholder scenario in this repository (8 December 2026):

| Order | Result | Milestones achieved / simulated / failed | Time | Distance | Rule violations |
|---|---|---|---|---|---|
| `GUIDE_CT` | success | 17 / 1 / 0 | 184 s | 26.9 m | 0 |
| `COLLECT_LAB` | success | 4 / 6 / 0 | 109 s | 19.1 m | 0 |
| `CLEAN_OR` | success | 2 / 5 / 0 | 218 s | 44.7 m | 0 |
| `SURGICAL_ASSIST` | success | 6 / 11 / 0 | 192 s | 53.2 m | 0 |
| `HEART_ATTACK` | success | 16 / 12 / 0 (1 skipped) | 553 s | 99.6 m | 0 |

The robot published its pose at 18.0 to 20.2 Hz and its intent at 1.0 to 1.6 Hz.
In the final, the X-ray came on before the robot entered the operating room. The
robot waited outside until the X-ray was off. The full referee
reports are in [`docs/example_reports/`](docs/example_reports/).

"Simulated" milestones need an arm, a camera or a microphone, which this
simulation does not have. See
[What is real and what is simulated](#what-is-real-and-what-is-simulated).

## What the robot does

The robot accepts the five official orders on the `ExecuteTask` action:

| Order | Competition task |
|---|---|
| `GUIDE_CT` | Task 1: meet a patient and guide them to the CT scan |
| `COLLECT_LAB` | Task 2: collect blood samples and tow a trolley to the lab |
| `CLEAN_OR` | Task 3: clean the operating room and set out the instruments |
| `SURGICAL_ASSIST` | Task 4: bring an item to the surgeon and handle the waste |
| `HEART_ATTACK` | Final: one heart-attack patient, all phases in one run |

There is no dedicated order for Task 2. `COLLECT_LAB` has the same workflow, so
the robot uses it.

## How it fits together

```mermaid
flowchart LR
  subgraph official["Official Hospital Controller (unchanged)"]
    HC["Device controllers<br/>doors, CT, lab, OR"]
    PANEL["RViz panel"]
    LOG["Activity logger"]
  end
  subgraph ours["sushruta_hcc"]
    ROBOT["robot<br/>planner, motion, missions"]
    ACT["actors<br/>patient, staff, X-ray switch"]
    REF["referee<br/>rule checks, reports"]
    DEMO["demo<br/>dispatches orders"]
  end
  PANEL -- ExecuteTask --> ROBOT
  DEMO -- ExecuteTask --> ROBOT
  ROBOT -- "door, scan, blood, clean" --> HC
  HC -- "door and room states" --> ROBOT
  ROBOT -- "/say" --> ACT
  ACT -- "/hear" --> ROBOT
  ROBOT -- "pose 20 Hz, intent 1 Hz" --> REF
  ROBOT -- pose --> LOG
  HC -- states --> REF
```

The official example robot is switched off (`use_robots:=false`). Our robot,
`sushruta_1`, uses the same interfaces. The official RViz panel can send orders to
it, and the official activity logger records the rooms it visits.

| Node | Job |
|---|---|
| `robot` | Runs the mission server `/hospital/sushruta_1/ward/execute_task`. It plans paths, drives, and calls the Hospital Controller. |
| `actors` | Plays the patient, the staff and the organiser who switches the X-ray. They react only to what the robot says on `/say` and answer on `/hear`. A human can take any role with `ros2 topic pub`. |
| `referee` | Checks the rules independently of the robot. It writes a report for each order to `~/hcc_reports/`. |
| `demo` | Plays the organiser. It resets the operating room, sends the orders and starts the recording. |

## What is real and what is simulated

Each milestone in a report has one status:

| Status | Meaning | Examples |
|---|---|---|
| achieved | This software did it completely. | Path planning on the official map. Doors, CT, lab and operating room through the Hospital Controller. Dialogue decisions. Parking. |
| simulated | It needs an arm, a camera or a microphone. This simulation has none, so the step is timed and logged but not counted as done. | Grasping tubes and instruments. Wiping contact. Opening a sterile pouch. Detecting the patient with a camera. Speech: dialogue goes as text on `/say` and `/hear`. |
| failed | The robot tried and did not succeed. | |
| skipped | The step does not apply in this run. It is not scored. | |

The referee gives two scores. The **strict** score counts achieved milestones
only. The **projected** score also counts simulated ones. Both are our own
estimates, not official results. The jury also judges technical and medical
quality, and this software does not estimate that.

### How close is this to a real robot?

The robot model is idealised and is not a 1:1 copy of a real robot. These
results do not predict what a physical robot would score:

* It is a 2D kinematic model, not a physics simulation.
* It knows its position exactly. It has no sensors, no sensor noise and no
  wheel slip.
* The patient and the staff follow a script.
* Speed, size, arm reach and hitch length are assumptions in
  [`config/assumptions.yaml`](config/assumptions.yaml). The team has not chosen
  its hardware yet.

The organisers' example robot waits a fixed time and then jumps to the next
room. Our robot drives every path with speed and acceleration limits.

## Robot behaviour

* Drive: Differential drive, 0.60 m wide. The motion model updates at 20 Hz
  with limits on speed (0.60 m/s), acceleration and turn rate.
* Map: The robot builds a 5 cm grid from the official collision meshes at
  start-up. Doors are obstacles that open and close with `/hospital/doors/states`.
* Path planning: A* with a clearance cost, then line-of-sight smoothing.
* Pathways: The robot does not use the patient pathway without a patient. It
  does not use the staff-only door while it guides a patient.
* Doors: The robot stops 1.3 m before a closed door. It sends OPEN and waits
  until the door is fully open. It goes through and closes the door when the
  robot, the patient and the trolley are clear.
* Guiding: The robot slows to 0.35 m/s. It waits if the patient is more than
  2.2 m behind.
* Towing: The trolley follows the robot's track on a 0.65 m hitch.
* Cleaning: Parallel lanes cover 100 % of the marked floor. The lanes run
  towards the exit door, so the robot never drives on floor it has cleaned.
* X-ray: The robot does not enter the operating room while X-ray is on. It
  waits outside.
* Sterile zone: The planner keeps the robot body at least 10 cm from the
  sterile field.
* Safety stop: The robot checks its path ahead and stops before contact.
  Then it plans again and follows the new path exactly.

Known limit: if X-ray switches on while the robot is already in the operating
room, the robot stays and continues its work.

## Build and run

You need Ubuntu 24.04 and ROS 2 Jazzy.

```bash
mkdir -p ~/hcc_ws/src && cd ~/hcc_ws/src
git clone https://github.com/Siemens-Healthineers/HOSPITAL-CONTROLLER.git
git clone https://github.com/rdpujari/sushruta-hcc.git sushruta_hcc
cd ~/hcc_ws
rosdep install --from-paths src -y --ignore-src
colcon build --symlink-install
source install/setup.bash
```

Run it:

```bash
# RViz with the official panel (not yet tested end to end, see below).
ros2 launch sushruta_hcc sushruta.launch.py

# All five orders, one after the other.
ros2 launch sushruta_hcc sushruta.launch.py demo:=true

# One order only, without RViz.
ros2 launch sushruta_hcc sushruta.launch.py use_rviz:=false demo:=true sequence:="['CLEAN_OR']"
```

The reports go to `~/hcc_reports/`. The official logger writes to
`~/hospital_logs/`.

All results above come from headless runs (`use_rviz:=false`). The RViz launch
is not yet tested end to end, and neither is sending orders from the RViz panel.

### Test without ROS

This test runs the real mission code ten times faster against a fake controller.
The fake doors take time to move and refuse commands while they move.

```bash
python3 test/offline_mission_sim.py <path>/hospital_description/meshes/collision
python3 test/offline_mission_sim.py <path>/hospital_description/meshes/collision GUIDE_CT --silent-patient
```

The second command checks a safety gate: the patient does not answer, so the
robot must not start the scan. The expected result is `ISSUES: ['GUIDE_CT']`,
with `T1.SCN.start` among the failed milestones.

`test/referee_negative_test.py` checks the referee itself. It sends a fake robot
that jumps into a wall. The referee must report a jump and a collision.

## Assumptions and the private overlay

The public material does not give every value. We put each missing value in
[`config/assumptions.yaml`](config/assumptions.yaml), with a comment. Examples:
robot size and speed, stand-off distances, object positions, the cleaning zone
and the sterile zone. Door hinge positions in
[`config/doors.yaml`](config/doors.yaml) come from the official meshes. The
trolley start pose comes from the official model.

The scenario data in that file are placeholders: names, appointment,
instruments, inventory and spoken lines. A team can keep its real competition
values in a private file outside the repository:

```
~/.config/sushruta_hcc/scenario_private.yaml    # or the path in $SUSHRUTA_PRIVATE
```

The robot merges this file at start-up (see `sushruta_hcc/config.py`). The file can
also hold a `scoring` section and `interface_limits`. Without it, the robot runs
the placeholder scenario. The referee then reports milestones and publish rates,
but no score.

## What is not in this repository

* The competition rulebook, its text, its scoring numbers and the real scenario
  data.
* The licensed 3D arena model (`*.glb`).

The task flows follow the team's reading of the competition rules.

## License

GPL-3.0-or-later, the same as the Hospital Controller. See [`LICENSE`](LICENSE).
