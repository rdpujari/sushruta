---
name: verify
description: Check a change to the Sushruta robot software - planning, missions, cleaning and the lab layout without ROS, then the full headless run where ROS 2 is installed. Use after any change to sushruta_hcc/, config/ or test/, and before a commit or pull request.
---

# Verify

## 1. Always: the tests without ROS

```sh
bash test/run_offline.sh
```

Needs Python with `numpy` and `PyYAML`, about three minutes. It checks the lab layout, runs all five orders against a fake
controller, and checks that a silent patient stops the scan. Done means `RESULT: all offline tests passed`.

## 2. When nodes, launch files, topics or the referee changed

On Ubuntu 24.04 (WSL is fine) with ROS 2 Jazzy and the Hospital Controller in `~/hcc_ws/src`:

```sh
bash ~/hcc_ws/src/sushruta_hcc/test/run_headless_demo.sh
```

Read each report it lists: result, violations and failed milestones. For a referee change also run
`test/referee_negative_test.py` as its header describes. For Gazebo changes, launch with `sim:=gazebo`.

## 3. When `website/` changed

Serve the folder and run the `tools/qa.py` tests listed in `website/README.md`. Look at the page at 1440 and 390 px.

## 4. Report

Give the RESULT line, the orders that ran and on which backend, and anything that did not run. Without ROS, say that
step 2 was not run.
