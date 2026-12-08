#!/usr/bin/env bash
# Build the workspace and run all five orders headless; prints the referee reports.
#   bash ~/hcc_ws/src/sushruta_hcc/test/run_headless_demo.sh ["['CLEAN_OR']"]
set -e
source /opt/ros/jazzy/setup.bash
cd ~/hcc_ws
rosdep install --from-paths src -y --ignore-src -r || true
colcon build --symlink-install
source install/setup.bash
SEQ="${1:-}"
ARGS="use_rviz:=false demo:=true"
[ -n "$SEQ" ] && ARGS="$ARGS sequence:=$SEQ"
mkdir -p ~/hcc_reports
timeout 3600 ros2 launch sushruta_hcc sushruta.launch.py $ARGS 2>&1 | tee ~/hcc_reports/last_run.log &
LP=$!
# stop once the demo runner has printed its summary
while kill -0 $LP 2>/dev/null; do
  if grep -q "Reports: ~/hcc_reports" ~/hcc_reports/last_run.log 2>/dev/null; then
    sleep 3; pkill -INT -f "ros2 launch sushruta_hcc" || true
    # ros2 launch sometimes hangs at exit after all nodes have stopped;
    # a second SIGINT ends it
    for _ in $(seq 1 20); do pgrep -f "ros2 launch sushruta_hcc" >/dev/null || break; sleep 1; done
    pkill -INT -f "ros2 launch sushruta_hcc" || true
    break
  fi
  sleep 5
done
wait $LP 2>/dev/null || true
ls -t ~/hcc_reports/*.md | head -5
