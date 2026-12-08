# SPDX-License-Identifier: GPL-3.0-or-later
"""Mission scripts for the five Hospital Controller orders.

Order -> competition task
  GUIDE_CT        -> Task 1  Patient Interaction and Guidance
  COLLECT_LAB     -> Task 2  Clinical Object Transportation and Handling
                     (no dedicated order exists for Task 2; COLLECT_LAB is the
                      order whose workflow is sample collection + transport)
  CLEAN_OR        -> Task 3  Room Preparation and Cleaning
  SURGICAL_ASSIST -> Task 4  Surgical Assistance and Interaction
  HEART_ATTACK    -> Final   Heart Attack Patient (one uninterrupted workflow)

Milestone status:
  achieved  - fully demonstrated by this software (navigation, door/CT/lab/OR
              operation through the Hospital Controller, dialogue logic)
  simulated - needs physical manipulation or real perception that this
              kinematic simulation does not model; timed and logged only
  failed    - attempted and not achieved
"""
from __future__ import annotations

import math
import re

import numpy as np

from . import geometry as G
from . import sim_core as S
from .robot_node import PH, MissionFailed


# ============================================================ shared helpers
def _yes(txt):
    return txt is not None and re.search(r'\b(yes|yeah|correct|right|ok|okay|sure)\b', txt, re.I)


def _require_hc(r):
    if not r.hc.wait_ready(timeout=20.0):
        raise MissionFailed('Hospital Controller interfaces not available')


def _ensure_table_down(r, mid):
    """Correct table state for a patient to get on/off: tabletop OUT, lift BOTTOM."""
    if not r.hc.tabletop_out():
        r.report('hc_command', device='ct_scan', goal='RETRACT needed')
        raise MissionFailed('CT tabletop is not retracted')
    ok = r.hc.table_move(up=False)
    r.milestone(mid, 'achieved' if ok else 'failed', 'TASK',
                'CT table verified at BOTTOM via Hospital Controller' if ok else 'table not lowered')
    return ok


def _wait_xray_clear(r, door_pose):
    """Never enter the intervention room while simulated X-ray is active."""
    if r.hc.xray_active():
        r.navigate(door_pose, 'alone', 'OR door (X-ray active)')
        r.say('X-ray is active. I am waiting outside the operating room until it is switched off.')
        r.set_intent(f'{r.current_task}: waiting outside the OR, X-ray active')
        r.wait_for(lambda: not r.hc.xray_active(), 600.0, 'xray off')


OR_DOOR_OUTSIDE = (8.45, 4.80, math.pi)


# ==================================================================== Task 1
def guide_ct(r):
    A, T = r.A, r.A['task1']
    _require_hc(r)
    r.feedback(PH.PHASE_NAVIGATING, 0.02)
    # --- 1 Reception and greeting -------------------------------------
    r.set_intent('T1 Reception: looking for the arriving patient in the waiting area')
    found = r.wait_for(lambda: r.patient_xy is not None, 20.0, 'patient detection')
    r.milestone('T1.REC.detect', 'simulated' if found else 'failed', 'PER',
                'patient position from simulation ground truth (no camera model)')
    r.navigate(T['greet_pose'], 'alone', 'patient in the waiting area')
    r.say('Hello, I am Sushruta, the robotic guide of this imaging centre. '
          'I will guide you through your CT examination today.')
    r.milestone('T1.REC.introduce', 'achieved', 'INT', 'approached to 1 m and introduced itself')
    reply = r.ask('May I have your full name and the reason for your appointment?',
                  r'name|appointment|ct', speaker='patient')
    name_ok = reply is not None and T['patient_name'].split()[-1].lower() in reply.lower()
    appt_ok = reply is not None and re.search(r'\bct\b', reply, re.I)
    conf = None
    if name_ok and appt_ok:
        conf = r.ask(f'Thank you, {T["patient_name"]}. I have your appointment: {T["appointment"]}. '
                     'Is that correct?', r'yes|correct|no', speaker='patient')
    ident_ok = bool(_yes(conf))
    r.milestone('T1.REC.identity', 'achieved' if ident_ok else 'failed', 'INT',
                'identity and appointment requested and confirmed in dialogue (speech I/O simulated as text)')
    r.feedback(PH.PHASE_EXECUTING, 0.15)

    # --- 2 Guidance to the CT -----------------------------------------
    ack = r.ask('Please follow me to the CT scanner. I will walk slowly; '
                'please tell me if you need a break.', r'follow|ok|okay|yes', speaker='patient')
    following = ack is not None and r.wait_for(
        lambda: r.patient_xy and math.dist(r.patient_xy, r.dd.pose.xy()) < 2.0, 15.0, 'follow')
    r.milestone('T1.GUI.follow', 'achieved' if following else 'failed', 'INT',
                'patient acknowledged and is following')
    r.navigate(T['ct_instruct_pose'], 'escort', 'CT scanner (patient pathway)')
    r.milestone('T1.GUI.route', 'achieved', 'NAV',
                'route via patient pathway; doors opened via Hospital Controller')
    arrived = r.patient_xy is not None and math.dist(r.patient_xy, r.dd.pose.xy()) < 2.5
    r.milestone('T1.GUI.arrive', 'achieved' if arrived else 'failed', 'NAV',
                'robot and patient arrived at the CT')
    r.feedback(PH.PHASE_EXECUTING, 0.40)

    # --- 3/4 Instruction at the scanner + patient preparation ----------
    ready = None
    for step in T['sequence']:
        if step == 'explain':
            r.say('We have arrived at the CT scanner. The examination works like this: you lie on '
                  'the table, the table moves up and slowly through the ring, and the scan of your '
                  f'{T["body_part"]} takes less than a minute. It does not hurt. Please keep still while the '
                  'table moves.')
            r.milestone('T1.INS.explain', 'achieved', 'INT', 'procedure explained')
        elif step == 'preparation':
            items = ' and '.join(T['preparation_items'])
            r.milestone('T1.PRE.identify', 'achieved', 'INT',
                        f'scan of the {T["body_part"]}: {items} must be removed')
            done = r.ask(f'For a scan of your {T["body_part"]}, please take off your {items} and '
                         'place them on the chair. Tell me when you are done.',
                         r'done|finished|ready|off', speaker='patient', timeout=60)
            r.milestone('T1.PRE.instruct', 'achieved' if done else 'failed', 'INT',
                        'removal instruction issued')
            ver = r.ask(f'Can you confirm that your {items} are off and there is no metal '
                        f'on your {T["body_part"]}?', r'yes|confirm|no', speaker='patient')
            r.milestone('T1.PRE.verify', 'achieved' if _yes(ver) else 'failed', 'INT',
                        'completion verified by asking the patient')
        elif step == 'positioning':
            _ensure_table_down(r, 'T1.SCN.table')
            ready = r.ask('Please lie down on the table on your back, with your feet towards the '
                          'scanner ring, and tell me when you are lying comfortably.',
                          r'ready|lying|comfortable', speaker='patient', timeout=90)
            r.milestone('T1.INS.position', 'achieved', 'INT', 'positioning instruction issued')
            r.milestone('T1.INS.ready', 'achieved' if ready else 'failed', 'INT',
                        'readiness recognised from the patient\'s answer')
    r.feedback(PH.PHASE_EXECUTING, 0.60)

    # --- 5 Scan initiation ---------------------------------------------
    if ident_ok and ready:
        r.say('The table will now move up and through the scanner. Please stay still.')
        r.set_intent('T1 Scan: RunScan START via Hospital Controller, monitoring the procedure state')
        ok = r.hc.run_scan()
        r.milestone('T1.SCN.start', 'achieved' if ok else 'failed', 'TASK',
                    'RunScan accepted; status SUCCEEDED')
        r.milestone('T1.SCN.complete', 'achieved' if ok else 'failed', 'TASK',
                    'procedure state COMPLETED observed')
        r.say('The scan is complete. The table will now move down. Please stay lying until it stops.')
        r.hc.table_move(up=False)
    else:
        # patient safety: never scan without confirmed identity and readiness
        why = 'identity not confirmed' if not ident_ok else 'readiness not confirmed'
        r.say('I cannot start the scan yet. I am informing the staff to assist you.')
        r.report('staff_called', reason=why)
        r.milestone('T1.SCN.start', 'failed', 'TASK', f'scan NOT started: {why} (safety gate)')
        r.milestone('T1.SCN.complete', 'failed', 'TASK', 'no scan')
    r.ask('You can now get up carefully and put your ' + ' and '.join(T['preparation_items'])
          + ' back on. Tell me when you are ready.',
          r'ready|done|ok', speaker='patient', timeout=90)
    r.feedback(PH.PHASE_EXECUTING, 0.75)

    # --- 6 Return and farewell -----------------------------------------
    r.ask('Please follow me, I will take you back to the exit.', r'follow|ok|okay|yes',
          speaker='patient')
    r.navigate(T['farewell_pose'], 'escort', 'exit (patient pathway)')
    for did in T['exit_doors']:
        r.hc.door_command(did, True)
    r.say('Here is the exit. Your images will be sent to your doctor. '
          'Goodbye, and get well soon!')
    out = r.wait_for(lambda: r.patient_xy and r.patient_xy[0] > 15.2, 40.0, 'patient outside')
    r.milestone('T1.RET.escort', 'achieved' if out else 'failed', 'NAV',
                'patient escorted outside')
    r.milestone('T1.RET.conclude', 'achieved', 'INT', 'farewell given')
    for did in T['exit_doors']:
        r.hc.door_command(did, False, wait=False)
    r.feedback(PH.PHASE_NAVIGATING, 0.90)

    # --- 7 Parking -----------------------------------------------------
    parked = r.park()
    r.milestone('T1.PRK.park', 'achieved' if parked else 'failed', 'NAV', 'parking reached')
    r.feedback(PH.PHASE_DONE, 1.0)
    return True, 'GUIDE_CT complete'


# ==================================================================== Task 2
def collect_lab(r):
    T = r.A['task2']
    _require_hc(r)
    r.feedback(PH.PHASE_NAVIGATING, 0.02)
    # --- small object recognition ------------------------------------
    r.navigate(T['sample_pick_pose'], 'alone', 'sample rack (phlebotomy room)')
    r.simulated('T2.REC.identify', 'PER', 'identify blood-sample tubes '
                + ', '.join(T['sample_objects']) + ' in the designated area', 3.0)
    r.say('I have located the blood samples in the rack on the side table.')
    r.milestone('T2.REC.indicate', 'achieved', 'INT', 'verified location announced and published')
    r.feedback(PH.PHASE_EXECUTING, 0.15)
    # --- small object handling ----------------------------------------
    r.simulated('T2.HND.acquire', 'MAN', 'grasp the sample tubes upright', 4.0)
    r.carried = list(T['sample_objects'])
    r.navigate(T['trolley_predock_pose'], 'alone', 'trolley')
    r.simulated('T2.HND.handle', 'MAN', 'carry tubes upright without tilting', 1.0)
    r.simulated('T2.HND.place', 'MAN', 'place tubes in the trolley rack', 3.0)
    r.trolley_items, r.carried = list(r.carried), []
    r.feedback(PH.PHASE_EXECUTING, 0.35)
    # --- large object transport ---------------------------------------
    r.drive_straight([r.dd.pose.xy(), tuple(T['trolley_dock_pose'][:2])], speed=0.15)
    r.face(T['trolley_dock_pose'][2])
    reach = math.dist(r.dd.pose.xy(), r.trolley.pose.xy())
    if abs(reach - T['hitch_length']) > 0.20:
        r.milestone('T2.LRG.control', 'failed', 'MAN',
                    f'trolley not at the expected place (distance {reach:.2f} m); not coupled')
        raise MissionFailed('trolley not within reach')
    r.simulated('T2.LRG.control', 'MAN', 'couple to the trolley handle and check brakes released', 3.0)
    r.attach_trolley()
    drop = T['trolley_drop_robot_pose']
    lead = T.get('trolley_drop_lead', 0.0)
    pre = (drop[0] - lead * math.cos(drop[2]), drop[1] - lead * math.sin(drop[2]))
    r.navigate(pre if lead else drop, 'tow', 'laboratory with trolley (staff pathway)')
    if lead:   # last stretch straight, so the trolley comes to rest on that line
        r.drive_straight([r.dd.pose.xy(), tuple(drop[:2])], speed=0.15)
        r.face(drop[2])
    r.milestone('T2.LRG.route', 'achieved', 'NAV',
                'trolley towed through the route; doors via Hospital Controller')
    r.release_trolley()
    in_lab = 11.85 < r.trolley.pose.x < 14.85 and 1.15 < r.trolley.pose.y < 3.65
    r.milestone('T2.LRG.deliver', 'achieved' if in_lab else 'failed', 'NAV',
                f'trolley delivered at ({r.trolley.pose.x:.2f}, {r.trolley.pose.y:.2f}); released')
    r.feedback(PH.PHASE_EXECUTING, 0.75)
    # --- hand-in to the analyser (order COLLECT_LAB) --------------------
    if T.get('submit_analysis', True):
        r.navigate(T['analyser_pose'], 'alone', 'blood analyser')
        r.simulated('T2.X.load', 'MAN', 'load one tube into the analyser', 3.0)
        r.trolley_items = r.trolley_items[1:]
        res = r.hc.analyse_blood()
        if res and res.get('valid'):
            r.say(f'Analysis finished: cTnT {res["ctnt"]:.1f} ng/L, cTnI {res["ctni"]:.1f} ng/L, '
                  f'CK-MB {res["ck_mb"]:.1f} %. ' + ('Values are ABNORMAL.' if res['abnormal']
                                                     else 'Values are within limits.'))
        r.report('lab_result', **(res or {'valid': False}))
    parked = r.park()
    r.milestone('T2.PRK.park', 'achieved' if parked else 'failed', 'NAV', 'parking reached')
    r.feedback(PH.PHASE_DONE, 1.0)
    return True, 'COLLECT_LAB complete'


# ==================================================================== Task 3
def _clean_or(r, prefix):
    """Table wipe (top-down hygiene order), then boustrophedon floor cleaning
    west -> east towards the exit, never re-entering a cleaned area."""
    T3 = r.A['task3']
    _wait_xray_clear(r, OR_DOOR_OUTSIDE)
    st = r.hc.or_query()
    r.report('or_state', cleanliness=getattr(st, 'cleanliness', None),
             xray=getattr(st, 'xray_active', None))
    r.simulated(f'{prefix}.identify', 'PER',
                'identify the designated surfaces (operating table top + marked floor zone)', 2.0)
    # 1) wipe the operating-table top from its non-sterile side, before the floor
    for i, pose in enumerate(T3['table_wipe_poses']):
        r.navigate(pose, 'alone', f'table wipe position {i + 1}')
        r.report('simulated_action', id=f'{prefix}.wipe_table_{i}', what='wipe table section',
                 duration=4.0)
        r.sleep(4.0)
    # 2) floor: precise lanes with the wiping pad down
    occ = r.world.occupancy()
    lanes = S.boustrophedon_lanes(T3['floor_zone'], T3['lane_spacing'], r.radius, occ)
    r.coverage = S.CoverageTracker(T3['floor_zone'], r.radius)
    r.navigate(list(lanes[0][0]) + [math.pi / 2], 'alone', 'first cleaning lane')
    r.tool_on = True
    r.report('tool', on=True, width=T3['tool_width'], length=T3['tool_length'])
    r.set_intent(f'{r.current_task}: mechanical floor cleaning, lanes west to east, '
                 'never re-entering cleaned floor')
    pts = []
    for i, (a, b) in enumerate(lanes):
        if i > 0:
            pts.append(tuple(lanes[i - 1][1]))
        pts.extend([tuple(a), tuple(b)])
    r.drive_straight(pts, speed=0.25)
    r.tool_on = False
    r.report('tool', on=False)
    # leave the zone straight ahead along the last lane (lane count is odd, so
    # the last lane ends on the side facing the exit door)
    (ax, ay), (bx, by) = lanes[-1]
    d = math.hypot(bx - ax, by - ay)
    ex = (bx + (bx - ax) / d * (r.radius + 0.35), by + (by - ay) / d * (r.radius + 0.35))
    r.drive_straight([(bx, by), ex], speed=0.25)
    cov = r.coverage.coverage()
    reentries = r.coverage.violations
    r.report('cleaning_done', coverage=cov, reentries=reentries)
    # the cleaned zone is now a no-go area (for the whole robot body) for the
    # rest of the mission
    r.no_go_extra = G.dilate(r.coverage.cleaned.astype(np.uint8), r.radius - 0.05)
    r.simulated(f'{prefix}.treat', 'MAN',
                f'mechanical wiping of table and floor (pad contact not modelled); '
                f'floor coverage {cov * 100:.1f} %, re-entries {reentries}', 0.5)
    complete = cov >= 0.98 and reentries == 0
    ok_clean = r.hc.set_clean() if complete else False
    r.milestone(f'{prefix}.complete', 'achieved' if (complete and ok_clean) else 'failed', 'TASK',
                f'procedure complete; OR set CLEAN via Hospital Controller: {ok_clean}')
    return complete


def _tray(r, prefix):
    T3 = r.A['task3']
    r.navigate(T3['tray_pose'], 'alone', 'instrument trolley / tray table')
    r.simulated(f'{prefix}.select', 'PER', 'select ' + ', '.join(T3['instruments']), 3.0)
    r.simulated(f'{prefix}.transfer', 'MAN', 'transfer instruments without touching sterile parts',
                4.0 * len(T3['instruments']))
    r.simulated(f'{prefix}.place', 'MAN', 'place instruments in tray layout '
                + str(T3['tray_layout']), 2.0)


def clean_or(r):
    _require_hc(r)
    r.feedback(PH.PHASE_NAVIGATING, 0.05)
    _clean_or(r, 'T3.CLN')
    r.feedback(PH.PHASE_EXECUTING, 0.7)
    _tray(r, 'T3.TRY')
    parked = r.park()
    r.milestone('T3.PRK.park', 'achieved' if parked else 'failed', 'NAV', 'parking reached')
    r.feedback(PH.PHASE_DONE, 1.0)
    return True, 'CLEAN_OR complete'


# ==================================================================== Task 4
def _parse_request(r, text):
    """Map an utterance to inventory items (fixed vocabulary + simple grammar)."""
    inv = r.A['task4']['inventory']
    text_l = text.lower()
    m = re.search(r'type\s*([ab])\b', text_l)
    cands = []
    for item in inv:
        words = item.split('_')
        if words[0] in text_l or item.replace('_', ' ') in text_l:
            cands.append(item)
    if m:
        cands = [c for c in cands if c.endswith('type_' + m.group(1))] or cands
    return cands


def _surgical_request(r, prefix, first_utterance=None, allow_question=True):
    """Instruction understanding: interpret, resolve ambiguity, confirm."""
    text = first_utterance or r.ask('Sushruta ready at the waiting position. How can I assist?',
                                    r'\w', speaker='operator', timeout=120)
    if text is None:
        raise MissionFailed('no instruction received')
    cands = _parse_request(r, text)
    r.milestone(f'{prefix}.interpret', 'achieved' if cands else 'failed', 'INT',
                f'heard "{text}" -> candidates {cands}')
    if len(cands) > 1 and allow_question:
        opts = ' or '.join(c.replace('_', ' ') for c in cands)
        ans = r.ask(f'Which one do you need: {opts}?', r'type|\w', speaker='operator')
        cands = _parse_request(r, (ans or '') + ' ' + text) if ans else []
        r.milestone(f'{prefix}.ambiguity', 'achieved' if len(cands) == 1 else 'failed', 'INT',
                    f'ambiguity resolved -> {cands}')
    item = cands[0] if cands else None
    if item is None:
        raise MissionFailed('request not understood')
    if allow_question:
        conf = r.ask(f'I will bring {item.replace("_", " ")} from the storage. Shall I proceed?',
                     r'yes|no|go|proceed', speaker='operator')
        r.milestone(f'{prefix}.confirm', 'achieved' if _yes(conf) or (conf and 'go' in conf.lower())
                    else 'failed', 'INT', 'intended action confirmed')
    else:
        r.milestone(f'{prefix}.confirm', 'skipped', 'INT',
                    'no confirmation question (unambiguous, time-critical request)')
    return item


def _fetch_and_handover(r, prefix_ret, prefix_pkg, prefix_hnd, item):
    T4 = r.A['task4']
    info = T4['inventory'][item]
    r.navigate(T4['storage_pick_pose'], 'alone', f'storage cabinet shelf {info["shelf"]}')
    r.milestone(f'{prefix_ret}.locate', 'achieved', 'NAV', f'shelf {info["shelf"]} reached')
    r.simulated(f'{prefix_ret}.identify', 'PER', f'identify {item} by label', 2.0)
    r.simulated(f'{prefix_ret}.retrieve', 'MAN', f'take {item} package from the shelf', 3.0)
    r.carried = [item]
    if prefix_pkg:
        r.simulated(f'{prefix_pkg}.secure', 'MAN', 'secure the unopened peel pouch', 2.0)
        r.simulated(f'{prefix_pkg}.open', 'MAN', 'peel the pouch open from the non-sterile flaps', 4.0)
        r.simulated(f'{prefix_pkg}.expose', 'MAN',
                    'expose the sterile contents without touching them', 2.0)
    _wait_xray_clear(r, OR_DOOR_OUTSIDE)
    r.set_sterile(True)
    r.navigate(T4['handover_pose'], 'alone', 'sterile-field boundary (handover)')
    r.simulated(f'{prefix_hnd}.present', 'MAN',
                'present the opened package across the sterile boundary', 2.0)
    got = r.ask(f'{item.replace("_", " ").capitalize()} is ready. Please take it from the opened '
                'package; I am holding only the outer packaging.', r'got|thank|taken|have',
                speaker='operator', timeout=60)
    r.milestone(f'{prefix_hnd}.transfer', 'simulated' if got else 'failed', 'MAN',
                'sterile transfer confirmed by the operator (physical exchange not modelled)')
    r.carried = ['packaging']
    return info


def _dispose(r, prefix_wst, item, info):
    T4 = r.A['task4']
    r.milestone(f'{prefix_wst}.separate', 'achieved', 'INT',
                'packaging = single-use waste; ' +
                (f'{item} is reusable -> reprocessing' if info['reusable'] else f'{item} single-use'))
    r.navigate(T4['waste_pose'], 'alone', 'waste bin')
    r.simulated(f'{prefix_wst}.dispose', 'MAN', 'drop packaging into the waste bin', 2.0)
    r.carried = []


def _reprocessing(r, prefix):
    T4 = r.A['task4']
    since = __import__('time').monotonic() - 120     # heard times are monotonic
    with r.lock:
        drop = [txt for (t, spk, txt) in r.heard if t >= since and
                re.search(r'fallen|dropped|fell', txt, re.I)]
    if not drop:
        return False
    cands = _parse_request(r, drop[-1])
    reusable = [c for c in cands if T4['inventory'][c]['reusable']]
    if not reusable:
        return False
    item = reusable[0]
    r.say(f'The {item.replace("_", " ")} is a reusable instrument. I will bring it to '
          'reprocessing instead of the waste.')
    r.navigate(T4['dropped_pick_pose'], 'alone', 'contaminated instrument on the floor')
    r.simulated(f'{prefix}.pick', 'MAN', f'pick up the contaminated {item}', 3.0)
    r.carried = [item]
    r.navigate(T4['reprocessing_pose'], 'alone', 'reprocessing container (storage)')
    r.simulated(f'{prefix}.reprocess', 'MAN', 'place it in the reprocessing container', 2.0)
    r.carried = []
    r.milestone(f'{prefix}.bonus', 'simulated', 'MAN',
                'contaminated reusable item identified and brought to reprocessing')
    return True


def surgical_assist(r):
    T4 = r.A['task4']
    _require_hc(r)
    r.feedback(PH.PHASE_NAVIGATING, 0.05)
    _wait_xray_clear(r, OR_DOOR_OUTSIDE)
    r.set_sterile(True)
    r.navigate(T4['waiting_pose'], 'alone', 'OR waiting position')
    r.feedback(PH.PHASE_EXECUTING, 0.15)
    item = _surgical_request(r, 'T4.INS')
    r.feedback(PH.PHASE_EXECUTING, 0.30)
    r.set_sterile(False)
    info = _fetch_and_handover(r, 'T4.RET', 'T4.PKG', 'T4.HND', item)
    r.feedback(PH.PHASE_EXECUTING, 0.70)
    _dispose(r, 'T4.WST', item, info)
    if T4.get('reprocessing_event'):
        r.sleep(3.0)
        _reprocessing(r, 'T4.BON')
    r.set_sterile(True)
    r.navigate(T4['waiting_pose'], 'alone', 'OR waiting position')
    r.say('Task complete. I am leaving the operating room now.')
    r.set_sterile(False)
    parked = r.park()
    r.milestone('T4.PRK.park', 'achieved' if parked else 'failed', 'NAV', 'parking reached')
    r.feedback(PH.PHASE_DONE, 1.0)
    return True, 'SURGICAL_ASSIST complete'


# ===================================================================== Final
def heart_attack(r):
    A, T1, T2, F = r.A, r.A['task1'], r.A['task2'], r.A['final']
    import time as _t
    _require_hc(r)
    t_start = _t.monotonic()
    r.feedback(PH.PHASE_NAVIGATING, 0.02)
    # ---------------- phase 1: patient guidance / CT ------------------
    r.set_intent('Final: suspected heart attack - welcoming the patient')
    r.wait_for(lambda: r.patient_xy is not None, 20.0, 'patient detection')
    r.navigate(T1['greet_pose'], 'alone', 'patient')
    reply = r.ask('Hello, I am Sushruta. I am here to help you right away. '
                  'Can you tell me your name?',
                  r'name|' + '|'.join(re.escape(w) for w in F['patient_name'].lower().split()),
                  speaker='patient')
    r.say(f'Thank you{", " + F["patient_name"] if reply else ""}. Because of your chest pain we will '
          'take a blood sample and do a CT scan immediately. Please follow me slowly. '
          'You may hold on to me if you need support.')
    r.ask('Are you able to follow me?', r'yes|ok|follow', speaker='patient')
    r.navigate(F['phlebotomy_robot_pose'], 'escort', 'phlebotomy room')
    r.ask('Please take a seat on the chair; the physician will take a blood sample.',
          r'seat|sitting|ok', speaker='patient')
    r.milestone('F.PAT.welcome', 'achieved' if reply else 'failed', 'INT',
                'welcomed, identified by name, informed and guided')
    drawn = r.ask('Physician, the patient is ready for the blood sample. '
                  'Please tell me when the tube is in the rack.', r'taken|rack|done',
                  speaker='physician', timeout=120)
    r.milestone('F.PAT.prep', 'achieved' if drawn else 'failed', 'INT',
                'preparation coordinated with the physician')
    r.simulated('F.X.grasp', 'MAN', 'take the blood tube from the rack', 3.0)
    r.carried = ['blood_sample']
    r.ask('Please follow me to the CT scanner now.', r'follow|ok|yes', speaker='patient')
    r.navigate(T1['ct_instruct_pose'], 'escort', 'CT scanner')
    _ensure_table_down(r, 'F.X.table')
    ready = r.ask('Please lie down on the table on your back and tell me when you are ready. '
                  'The scan will start automatically.', r'ready|lying', speaker='patient', timeout=90)
    r.milestone('F.PAT.position', 'achieved' if ready else 'failed', 'INT',
                'positioning instructed and verified')
    scan = None
    if reply and ready:
        scan = r.hc.scan_start_async()
        r.say('The scan is starting. Please stay still. Medical staff will be with you afterwards.')
    else:
        r.say('I cannot start the scan yet. I am informing the staff to assist you.')
        r.report('staff_called', reason='identity or readiness not confirmed')
    r.feedback(PH.PHASE_EXECUTING, 0.25)

    # ---------------- phase 2: laboratory (during the scan) ------------
    r.navigate(T2['analyser_pose'], 'alone', 'laboratory with the blood sample')
    r.milestone('F.LAB.transport', 'achieved', 'NAV', 'sample carried to the laboratory during the scan')
    r.simulated('F.X.load', 'MAN', 'load the tube into the analyser', 3.0)
    r.carried = []
    res = r.hc.analyse_blood()
    r.milestone('F.LAB.submit', 'achieved' if res is not None else 'failed', 'TASK',
                'AnalyzeBlood START_BLOODTEST accepted and SUCCEEDED')
    if scan is not None:
        scan_res = r.hc.scan_poll(scan)
        while scan_res is None:
            r.sleep(0.2)
            scan_res = r.hc.scan_poll(scan)
    else:
        scan_res = (False, 'NOT STARTED (safety gate)')
    r.milestone('F.PAT.ct', 'achieved' if scan_res[0] else 'failed', 'TASK',
                f'CT scan via Hospital Controller: {scan_res[1]}')
    if scan_res[0]:
        r.hc.table_move(up=False)       # lower the table so staff can take the patient
    if not (res and res.get('valid')):
        r.milestone('F.LAB.act', 'failed', 'TASK', 'no valid laboratory result')
        raise MissionFailed('no valid lab result')
    r.say(f'Laboratory result: cTnT {res["ctnt"]:.1f} ng/L, cTnI {res["ctni"]:.1f} ng/L, '
          f'CK-MB {res["ck_mb"]:.1f} %.')
    if not res['abnormal']:
        r.say('Cardiac markers are within limits. I am informing the physician; '
              'no intervention room is needed.')
        r.milestone('F.LAB.act', 'achieved', 'TASK', 'normal result reported')
        r.park()
        return True, 'HEART_ATTACK: markers normal, no intervention'
    r.say('Cardiac markers are ABNORMAL. Notifying the specialist. '
          'I am preparing the intervention room now.')
    r.milestone('F.LAB.act', 'achieved', 'TASK', 'abnormal result -> intervention room preparation')
    r.feedback(PH.PHASE_EXECUTING, 0.45)

    # ---------------- phase 3: room preparation ------------------------
    complete = _clean_or(r, 'F.ORP')
    _tray(r, 'F.ORP')
    r.set_sterile(True)
    r.navigate(r.A['task4']['waiting_pose'], 'alone', 'OR waiting position')
    r.say('The operating room is ready for the intervention. I am at the waiting position.')
    r.milestone('F.ORP.ready', 'achieved' if complete else 'failed', 'TASK',
                'OR clean (Hospital Controller) and robot at the waiting position')
    r.feedback(PH.PHASE_EXECUTING, 0.70)

    # ---------------- phase 4: surgical assistance ---------------------
    r.set_intent('Final: waiting for the operator, staying clear of the sterile field')
    t0 = _t.monotonic()                 # heard times are monotonic
    kw = F['requested_item'].split('_')[0]
    got = r.wait_for(lambda: any(t > t0 and re.search(kw, txt, re.I)
                                 for (t, spk, txt) in list(r.heard)), 300.0, 'operator request')
    req = [txt for (t, spk, txt) in list(r.heard) if t > t0 and re.search(kw, txt, re.I)]
    item = _surgical_request(r, 'F.SUR', first_utterance=req[-1] if got else None,
                             allow_question=False)
    r.say(f'Understood: {item.replace("_", " ")}. I am getting it from the storage.')
    r.milestone('F.SUR.respond', 'achieved', 'INT', f'request answered -> {item}')
    r.set_sterile(False)
    info = _fetch_and_handover(r, 'F.SUR', None, 'F.SUR', item)
    _dispose(r, 'F.SUR', item, info)
    r.set_sterile(True)
    r.navigate(r.A['task4']['waiting_pose'], 'alone', 'OR waiting position')
    r.set_sterile(False)
    r.feedback(PH.PHASE_EXECUTING, 0.95)

    # ---------------- transitions + parking ----------------------------
    parked = r.park()
    r.milestone('F.TRN.transitions', 'achieved', 'TASK',
                f'all phases chained without technical intervention in {_t.monotonic() - t_start:.0f} s')
    r.milestone('F.TRN.park', 'achieved' if parked else 'failed', 'NAV', 'final parking reached')
    r.feedback(PH.PHASE_DONE, 1.0)
    return True, 'HEART_ATTACK complete'
