# SPDX-License-Identifier: GPL-3.0-or-later
"""Strict client for the official Hospital Controller (ROS 2).

Follows the interface contract of the controller documentation:
  * a rejected goal is NOT a completed operation -> read device state;
  * an accepted goal is judged by its terminal status (SUCCEEDED/CANCELED/
    ABORTED) *and* the result's success flag;
  * an interrupted RunScan returns success=true -> the status code and the
    procedure state must be checked as well;
  * lab markers are only read when result_valid is true.
Every command and outcome is reported through `report(kind, **data)` so the
referee monitor can count wrong/repeated device commands.
"""
from __future__ import annotations

import threading
import time

from action_msgs.msg import GoalStatus
from rclpy.action import ActionClient
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy

from hospital_interfaces.action import AnalyzeBlood, MoveTable, OperateDoor, RunScan
from hospital_interfaces.msg import (CtScannerState, CtScanProcedureState, CtTableState,
                                     DoorState, DoorStateArray, LabState, OperatingRoomState)
from hospital_interfaces.srv import GetDoorStates, GetOperatingRoomState, SetCleanliness

LATCHED = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                     reliability=ReliabilityPolicy.RELIABLE)

STATUS = {GoalStatus.STATUS_SUCCEEDED: 'SUCCEEDED', GoalStatus.STATUS_CANCELED: 'CANCELED',
          GoalStatus.STATUS_ABORTED: 'ABORTED'}


class Cancelled(Exception):
    pass


class HospitalController:
    def __init__(self, node, cb_group, report, is_cancelled=lambda: False):
        self.node = node
        self.report = report
        self.is_cancelled = is_cancelled
        self.lock = threading.Lock()
        self.doors = {}            # device_id -> DoorState
        self.table = None
        self.scanner = None
        self.procedure = None
        self.lab = None
        self.or_state = None
        mk = node.create_subscription
        mk(DoorStateArray, '/hospital/doors/states', self._on_doors, LATCHED, callback_group=cb_group)
        mk(CtTableState, '/hospital/ct/table/state', lambda m: setattr(self, 'table', m), LATCHED, callback_group=cb_group)
        mk(CtScannerState, '/hospital/ct/scan/state', lambda m: setattr(self, 'scanner', m), LATCHED, callback_group=cb_group)
        mk(CtScanProcedureState, '/hospital/ct/scan/procedure_state', lambda m: setattr(self, 'procedure', m), LATCHED, callback_group=cb_group)
        mk(LabState, '/hospital/lab/state', lambda m: setattr(self, 'lab', m), LATCHED, callback_group=cb_group)
        mk(OperatingRoomState, '/hospital/operating_room/state', lambda m: setattr(self, 'or_state', m), LATCHED, callback_group=cb_group)
        self.door_ac = ActionClient(node, OperateDoor, '/hospital/doors/operate', callback_group=cb_group)
        self.lab_ac = ActionClient(node, AnalyzeBlood, '/hospital/lab/analyze', callback_group=cb_group)
        self.table_ac = ActionClient(node, MoveTable, '/hospital/ct/table/move', callback_group=cb_group)
        self.scan_ac = ActionClient(node, RunScan, '/hospital/ct/scan/run', callback_group=cb_group)
        self.get_doors_cli = node.create_client(GetDoorStates, '/hospital/doors/get_states', callback_group=cb_group)
        self.get_or_cli = node.create_client(GetOperatingRoomState, '/hospital/operating_room/get_state', callback_group=cb_group)
        self.set_clean_cli = node.create_client(SetCleanliness, '/hospital/operating_room/set_cleanliness', callback_group=cb_group)

    # ----------------------------------------------------------------- helpers
    def _on_doors(self, msg):
        with self.lock:
            for d in msg.doors:
                self.doors[d.device_id] = d

    def _wait(self, fut, timeout):
        t0 = time.monotonic()
        while not fut.done():
            if self.is_cancelled():
                raise Cancelled()
            if time.monotonic() - t0 > timeout:
                return False
            time.sleep(0.02)
        return True

    def wait_ready(self, timeout=30.0) -> bool:
        ok = True
        for ac in (self.door_ac, self.lab_ac, self.table_ac, self.scan_ac):
            ok &= ac.wait_for_server(timeout_sec=timeout)
        for cli in (self.get_doors_cli, self.get_or_cli, self.set_clean_cli):
            ok &= cli.wait_for_service(timeout_sec=timeout)
        if ok:   # trigger a full door snapshot on the aggregated topic
            self._wait(self.get_doors_cli.call_async(GetDoorStates.Request()), 5.0)
        return ok

    def _action(self, client, goal, name, timeout, feedback=None):
        """Send goal; return (accepted, status_name, result)."""
        self.report('hc_command', device=name, goal=str(goal))
        fut = client.send_goal_async(goal, feedback_callback=feedback)
        if not self._wait(fut, 10.0):
            self.report('hc_outcome', device=name, accepted=False, status='NO_RESPONSE')
            return False, 'NO_RESPONSE', None
        gh = fut.result()
        if not gh.accepted:
            self.report('hc_outcome', device=name, accepted=False, status='REJECTED')
            return False, 'REJECTED', None
        rfut = gh.get_result_async()
        if not self._wait(rfut, timeout):
            gh.cancel_goal_async()
            self.report('hc_outcome', device=name, accepted=True, status='TIMEOUT')
            return True, 'TIMEOUT', None
        res = rfut.result()
        st = STATUS.get(res.status, str(res.status))
        self.report('hc_outcome', device=name, accepted=True, status=st,
                    success=bool(getattr(res.result, 'success', False)),
                    message=getattr(res.result, 'message', ''))
        return True, st, res.result

    # ------------------------------------------------------------------ doors
    def door_pct(self, door_id) -> float:
        d = self.doors.get(door_id)
        return float(d.percentage_open) if d else 0.0

    def door_state(self, door_id):
        d = self.doors.get(door_id)
        return d.state if d else None

    def door_command(self, door_id, open_: bool, wait=True, timeout=40.0) -> bool:
        want = DoorState.OPEN if open_ else DoorState.CLOSED
        # the controller rejects any goal while the door is moving: let it settle first
        t0 = time.monotonic()
        while self.door_state(door_id) in (DoorState.OPENING, DoorState.CLOSING) and                 time.monotonic() - t0 < 20.0:
            if self.is_cancelled():
                raise Cancelled()
            time.sleep(0.1)
        if self.door_state(door_id) == want:
            return True          # already in the requested end state: do not send a goal
        goal = OperateDoor.Goal(device_id=door_id,
                                command=OperateDoor.Goal.COMMAND_OPEN if open_ else OperateDoor.Goal.COMMAND_CLOSE)
        if not wait:
            fut = self.door_ac.send_goal_async(goal)
            self.report('hc_command', device='door:' + door_id, goal='close (async)')
            fut.add_done_callback(lambda f: self.report(
                'hc_outcome', device='door:' + door_id,
                accepted=bool(f.result() and f.result().accepted), status='ASYNC'))
            return True
        acc, st, res = self._action(self.door_ac, goal, 'door:' + door_id, timeout)
        if acc and st == 'SUCCEEDED' and res.success:
            return True
        # rejected/failed: the device state decides, not the goal response
        time.sleep(0.3)
        return self.door_state(door_id) == want

    # --------------------------------------------------------------------- CT
    def ct_available(self) -> bool:
        return (self.scanner is not None and self.scanner.state == CtScannerState.IDLE and
                self.table is not None and self.table.state in (CtTableState.BOTTOM, CtTableState.TOP))

    def table_move(self, up: bool, timeout=40.0) -> bool:
        want = CtTableState.TOP if up else CtTableState.BOTTOM
        t0 = time.monotonic()
        while self.table is not None and self.table.state in (
                CtTableState.MOVING_UP, CtTableState.MOVING_DOWN) and time.monotonic() - t0 < 20.0:
            if self.is_cancelled():
                raise Cancelled()
            time.sleep(0.1)
        if self.table is not None and self.table.state == want:
            return True
        goal = MoveTable.Goal(command=MoveTable.Goal.COMMAND_UP if up else MoveTable.Goal.COMMAND_DOWN)
        acc, st, res = self._action(self.table_ac, goal, 'ct_table', timeout)
        return acc and st == 'SUCCEEDED' and res.success and self.table.state == want

    def scan_start_async(self):
        """Start RunScan and return a handle; check with scan_finished()."""
        goal = RunScan.Goal(command=RunScan.Goal.COMMAND_START)
        self.report('hc_command', device='ct_scan', goal='START')
        fut = self.scan_ac.send_goal_async(goal)
        h = {'goal_fut': fut, 'result_fut': None, 'gh': None}

        # request the result as soon as the goal is accepted: action servers keep a
        # finished goal's result only for a short time (ROS 2 default)
        def _accepted(f):
            gh = f.result()
            h['gh'] = gh
            if gh is not None and gh.accepted:
                h['result_fut'] = gh.get_result_async()
        fut.add_done_callback(_accepted)
        return h

    def scan_poll(self, h):
        """Returns None while running, else (ok, status_name)."""
        if not h['goal_fut'].done() or h['gh'] is None:
            return None
        if not h['gh'].accepted:
            self.report('hc_outcome', device='ct_scan', accepted=False, status='REJECTED')
            return False, 'REJECTED'
        if h['result_fut'] is None or not h['result_fut'].done():
            return None
        res = h['result_fut'].result()
        st = STATUS.get(res.status, str(res.status))
        completed = (self.procedure is not None and
                     self.procedure.phase == CtScanProcedureState.PHASE_COMPLETED)
        ok = st == 'SUCCEEDED' and res.result.success and completed
        self.report('hc_outcome', device='ct_scan', accepted=True, status=st,
                    success=bool(res.result.success), procedure_completed=completed)
        return ok, st

    def run_scan(self, timeout=120.0) -> bool:
        h = self.scan_start_async()
        t0 = time.monotonic()
        while True:
            r = self.scan_poll(h)
            if r is not None:
                return r[0]
            if self.is_cancelled():
                raise Cancelled()
            if time.monotonic() - t0 > timeout:
                return False
            time.sleep(0.05)

    def tabletop_out(self) -> bool:
        return self.scanner is not None and self.scanner.state == CtScannerState.IDLE and \
            self.scanner.percentage_done in (0.0, 100.0)

    # -------------------------------------------------------------------- lab
    def analyse_blood(self, timeout=120.0):
        """Returns dict(valid, ctnt, ctni, ck_mb, abnormal) or None."""
        goal = AnalyzeBlood.Goal(command='START_BLOODTEST')
        acc, st, res = self._action(self.lab_ac, goal, 'lab', timeout)
        if not (acc and st == 'SUCCEEDED' and res.success):
            return None
        time.sleep(0.3)
        lab = self.lab
        if lab is None or not lab.result_valid:
            return {'valid': False}
        abnormal = lab.ctnt > 14.0 or lab.ctni > 20.0 or lab.ck_mb > 5.0
        return {'valid': True, 'ctnt': lab.ctnt, 'ctni': lab.ctni, 'ck_mb': lab.ck_mb,
                'abnormal': abnormal}

    # --------------------------------------------------------- operating room
    def or_query(self):
        fut = self.get_or_cli.call_async(GetOperatingRoomState.Request())
        if not self._wait(fut, 5.0):
            return None
        return fut.result().state

    def xray_active(self) -> bool:
        st = self.or_query() or self.or_state
        return bool(st and st.xray_active)

    def set_clean(self) -> bool:
        self.report('hc_command', device='operating_room', goal='SET CLEAN')
        fut = self.set_clean_cli.call_async(SetCleanliness.Request(target_state=OperatingRoomState.CLEAN))
        ok = self._wait(fut, 5.0) and fut.result().accepted
        self.report('hc_outcome', device='operating_room', accepted=bool(ok), status='SERVICE')
        return bool(ok)
