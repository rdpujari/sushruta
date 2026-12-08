# SPDX-License-Identifier: GPL-3.0-or-later
"""ROS-free simulation core: robot kinematics + path following, trail
followers (patient actor, towed trolley) and cleaning-coverage bookkeeping."""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from . import geometry as G


def wrap(a: float) -> float:
    return (a + math.pi) % (2 * math.pi) - math.pi


@dataclass
class Pose2D:
    x: float
    y: float
    yaw: float = 0.0

    def xy(self):
        return (self.x, self.y)


@dataclass
class DiffDrive:
    """Unicycle model with velocity/acceleration limits and a pure-pursuit
    follower. No teleporting: the pose only changes by integrating v, w."""
    pose: Pose2D
    v_max: float = 0.6
    a_max: float = 0.5
    w_max: float = 1.0
    lookahead: float = 0.45
    v: float = 0.0
    w: float = 0.0
    path: list = field(default_factory=list)
    idx: int = 0
    goal_yaw: float | None = None
    speed_limit: float = 0.6
    paused: bool = False
    odom: float = 0.0          # travelled distance (for trail followers)
    turn_thresh: float = 0.9   # heading error [rad] above which it turns in place
    # A real or simulated base answers a command one or more steps late. Then an
    # exact "turn by err/dt" overshoots and a 0.04 rad band makes it rock in place.
    # lag_tolerant: proportional turning and a wider band (with hysteresis) to drive.
    lag_tolerant: bool = False
    driving: bool = False

    def set_path(self, pts, goal_yaw=None, speed=None, strict=False):
        self.turn_thresh = 0.04 if strict else 0.9
        self.path = list(pts)
        self.idx = 0
        self.goal_yaw = goal_yaw
        self.speed_limit = min(self.v_max, speed or self.v_max)

    def clear(self):
        self.path, self.idx, self.goal_yaw = [], 0, None

    def rotate_to(self, yaw):
        self.path = [self.pose.xy()]
        self.idx = 0
        self.goal_yaw = yaw

    def done(self, pos_tol=0.08, yaw_tol=0.08) -> bool:
        if not self.path:
            return True
        gx, gy = self.path[-1]
        at = math.hypot(gx - self.pose.x, gy - self.pose.y) < pos_tol
        if not at:
            return False
        if self.goal_yaw is None:
            return abs(self.v) < 0.02
        return abs(wrap(self.goal_yaw - self.pose.yaw)) < yaw_tol and abs(self.w) < 0.05

    def remaining(self) -> float:
        if not self.path:
            return 0.0
        pts = [self.pose.xy()] + self.path[self.idx + 1:]
        return G.path_length(pts)

    def step(self, dt: float):
        """Ideal model: compute the command, then integrate it exactly."""
        self.apply_command(dt)
        self.pose.yaw = wrap(self.pose.yaw + self.w * dt)
        self.pose.x += self.v * math.cos(self.pose.yaw) * dt
        self.pose.y += self.v * math.sin(self.pose.yaw) * dt
        self.odom += abs(self.v) * dt

    def apply_command(self, dt: float):
        """Pure pursuit + acceleration limit. Sets self.v and self.w (the command
        for this step) without moving the pose. A real or simulated base takes
        (v, w) as its velocity command; its odometry then updates the pose."""
        v_cmd, w_cmd = 0.0, 0.0
        if self.path and not self.paused:
            # advance the tracked index
            while self.idx < len(self.path) - 1 and math.dist(
                    self.path[self.idx], self.pose.xy()) < self.lookahead:
                self.idx += 1
            gx, gy = self.path[-1]
            dist_goal = math.hypot(gx - self.pose.x, gy - self.pose.y)
            # below the smallest arrival tolerance (strict 0.05): no stuck band where
            # the robot is too close to steer but too far to count as arrived
            if dist_goal > 0.04:
                tx, ty = self.path[self.idx]
                ang = math.atan2(ty - self.pose.y, tx - self.pose.x)
                err = wrap(ang - self.pose.yaw)
                thresh = self.turn_thresh
                if self.lag_tolerant:
                    thresh = max(thresh, 0.25 if self.driving else 0.12)
                if abs(err) > thresh:                    # turn in place first
                    self.driving = False
                    v_cmd, w_cmd = 0.0, math.copysign(self.w_max, err)
                    if self.lag_tolerant:
                        w_cmd = max(-self.w_max, min(self.w_max, 1.5 * err))
                    elif abs(err) < self.w_max * dt * 1.5:
                        w_cmd = err / dt
                else:
                    self.driving = True
                    stop_v = math.sqrt(max(0.0, 2 * self.a_max * 0.8 * dist_goal))
                    v_cmd = min(self.speed_limit, stop_v) * max(0.2, math.cos(err))
                    w_cmd = max(-self.w_max, min(self.w_max, 2.5 * err))
            elif self.goal_yaw is not None:
                err = wrap(self.goal_yaw - self.pose.yaw)
                w_cmd = max(-self.w_max, min(self.w_max, 2.0 * err))
                if abs(err) < 0.02:
                    w_cmd = 0.0
        # acceleration limit
        dv = max(-self.a_max * dt, min(self.a_max * dt, v_cmd - self.v))
        self.v += dv
        self.w = w_cmd


class Trail:
    """Breadcrumb trail of the robot; followers sit a fixed arc length behind
    (models a person walking behind the robot, or a trolley on a pivot hitch)."""

    def __init__(self, maxlen=4000):
        self.pts = deque(maxlen=maxlen)

    def push(self, x, y):
        if not self.pts or math.dist(self.pts[-1], (x, y)) > 0.02:
            self.pts.append((x, y))

    def seed(self, frm, to):
        self.pts.clear()
        n = max(2, int(math.dist(frm, to) / 0.05))
        for k in range(n + 1):
            t = k / n
            self.pts.append((frm[0] + (to[0] - frm[0]) * t, frm[1] + (to[1] - frm[1]) * t))

    def point_behind(self, dist):
        """Point at arc length `dist` behind the newest point, and heading."""
        if not self.pts:
            return None
        pts = list(self.pts)
        acc = 0.0
        for i in range(len(pts) - 1, 0, -1):
            a, b = pts[i], pts[i - 1]
            seg = math.dist(a, b)
            if acc + seg >= dist:
                t = (dist - acc) / seg
                x = a[0] + (b[0] - a[0]) * t
                y = a[1] + (b[1] - a[1]) * t
                return x, y, math.atan2(a[1] - b[1], a[0] - b[0])
            acc += seg
        x, y = pts[0]
        return x, y, 0.0


@dataclass
class Follower:
    """A walking person or a towed trolley that follows the trail with a
    maximum speed. `gap` is the desired arc-length distance behind the robot."""
    pose: Pose2D
    gap: float = 1.0
    v_max: float = 0.9

    def step(self, trail: Trail, dt: float):
        tgt = trail.point_behind(self.gap)
        if tgt is None:
            return
        x, y, yaw = tgt
        d = math.hypot(x - self.pose.x, y - self.pose.y)
        if d < 1e-3:
            return
        s = min(d, self.v_max * dt)
        self.pose.x += (x - self.pose.x) / d * s
        self.pose.y += (y - self.pose.y) / d * s
        self.pose.yaw = math.atan2(y - self.pose.y, x - self.pose.x) if d > 0.05 else yaw


class CoverageTracker:
    """Cleaning bookkeeping for the 'never hover over / re-enter a cleaned
    area' rule. A cell is CLEANED when the tool passes over it. Once the
    robot's footprint has LEFT a cleaned cell, that cell is SEALED; the
    footprint touching a sealed cell again is a re-entry (contamination)."""

    def __init__(self, zone_poly, robot_radius):
        self.zone = G.polygon_mask(zone_poly)
        self.cleaned = np.zeros_like(self.zone)
        self.sealed = np.zeros_like(self.zone)
        self.under = np.zeros_like(self.zone)
        self.r = robot_radius
        self.violations = 0
        xs = (np.arange(G.NX) + 0.5) * G.RES
        ys = (np.arange(G.NY) + 0.5) * G.RES
        self.X, self.Y = np.meshgrid(xs, ys)

    TOL = 0.05   # one grid cell: sub-centimetre grid artefacts are not a re-entry

    def footprint(self, x, y, shrink=0.0):
        r = self.r - shrink
        return (self.X - x) ** 2 + (self.Y - y) ** 2 < (r - 1e-6) ** 2

    def tool_mask(self, x, y, yaw, width, length):
        c, s = math.cos(yaw), math.sin(yaw)
        dx, dy = self.X - x, self.Y - y
        along = dx * c + dy * s
        across = -dx * s + dy * c
        return (np.abs(along) <= length / 2) & (np.abs(across) <= width / 2)

    def update(self, x, y, yaw, tool_on, width, length) -> int:
        fp = self.footprint(x, y)
        core = self.footprint(x, y, shrink=self.TOL)
        new_viol = int(np.count_nonzero(core & self.sealed & ~self.under))
        if new_viol:
            self.violations += 1
        if tool_on:
            self.cleaned |= self.tool_mask(x, y, yaw, width, length) & self.zone
        # cells the footprint just left become sealed
        self.sealed |= self.under & ~fp & self.cleaned
        self.under = fp & self.cleaned
        return new_viol

    def coverage(self) -> float:
        z = np.count_nonzero(self.zone)
        return 0.0 if z == 0 else np.count_nonzero(self.cleaned & self.zone) / z


def boustrophedon_lanes(zone_poly, spacing, robot_radius, occ):
    """North-south lanes ordered west -> east, alternating direction.
    Returns list of (start_xy, end_xy) for lanes whose centreline is free."""
    xs = [p[0] for p in zone_poly]
    ys = [p[1] for p in zone_poly]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    infl = G.dilate(occ, robot_radius)
    lanes = []
    x = x0 + spacing / 2
    k = 0
    while x <= x1 - spacing / 2 + 1e-6:
        ya, yb = y0 + robot_radius, y1 - robot_radius
        # shrink the lane to free space
        free = [yy for yy in np.arange(ya, yb + 1e-6, G.RES)
                if not infl[G.w2g(x, yy)[1], G.w2g(x, yy)[0]]]
        if free:
            a, b = (x, min(free)), (x, max(free))
            lanes.append((a, b) if k % 2 == 0 else (b, a))
            k += 1
        x += spacing
    return lanes
