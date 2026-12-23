#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-3.0-or-later
# The tests that need no ROS: only Python, numpy and PyYAML. Run from anywhere:
#   bash test/run_offline.sh [collision mesh folder]
# Without an argument it uses the official collision meshes kept in website/upstream/meshes.
set -u
cd "$(dirname "$0")/.."
MESH="${1:-website/upstream/meshes}"
PY="${PYTHON:-python3}"
fail=0

echo "== lab layout"
"$PY" -B test/lab_layout_check.py "$MESH" || { echo "FAILED: lab layout"; fail=1; }

# The simulation prints its verdict and always exits with 0, so read the verdict.
echo "== five orders"
out=$("$PY" -B test/offline_mission_sim.py "$MESH" 2>&1); echo "$out"
grep -qx "ALL PASS" <<<"$out" || { echo "FAILED: five orders"; fail=1; }

echo "== silent patient (GUIDE_CT must not succeed)"
out=$("$PY" -B test/offline_mission_sim.py "$MESH" GUIDE_CT --silent-patient 2>&1); echo "$out" | tail -3
grep -qxF "ISSUES: ['GUIDE_CT']" <<<"$out" || { echo "FAILED: the silent patient did not stop the scan"; fail=1; }

[ "$fail" -eq 0 ] && echo "RESULT: all offline tests passed" || echo "RESULT: offline tests FAILED"
exit "$fail"
