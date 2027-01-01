"""Map calibrated HAND v2 sensor telemetry to Thunder Fighter controls and gestures.

Includes automatic plug-and-play adaptation for:
1. Full 5-finger calibrated mode (FingerCalibration + stereo XYZ + dorsal IMU).
2. Uncalibrated single-channel board preview mode (board_stream.py default `(0,0,mid,0,0)`).
3. Camera-less IMU-attitude steering fallback when stereo vision (`--vision-json`) is omitted.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import math

import numpy as np


class _OneEuroFilter:
    """Adaptive low-pass filter + hysteresis deadband: rock-still at rest, fast in motion."""

    def __init__(
        self,
        min_cutoff: float = 0.45,
        beta: float = 0.70,
        d_cutoff: float = 1.0,
        deadband: float = 0.022,
        snap_ends: bool = True,
    ) -> None:
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.deadband = deadband
        self.snap_ends = snap_ends
        self._x_prev: float | None = None
        self._dx_prev: float = 0.0
        self._out_prev: float = 0.0

    def reset(self) -> None:
        self._x_prev = None
        self._dx_prev = 0.0
        self._out_prev = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * max(cutoff, 1e-4))
        return 1.0 / (1.0 + tau / max(dt, 1e-4))

    def filter(self, x: float, dt: float) -> float:
        if self._x_prev is None:
            self._x_prev = x
            self._dx_prev = 0.0
            self._out_prev = x
            return x
        dx = (x - self._x_prev) / max(dt, 1e-4)
        a_d = self._alpha(self.d_cutoff, dt)
        dx_hat = a_d * dx + (1.0 - a_d) * self._dx_prev
        cutoff = self.min_cutoff + self.beta * abs(dx_hat)
        a = self._alpha(cutoff, dt)
        x_hat = a * x + (1.0 - a) * self._x_prev
        self._x_prev = x_hat
        self._dx_prev = dx_hat

        if self.snap_ends:
            if x_hat <= 0.025:
                self._out_prev = 0.0
                return 0.0
            if x_hat >= 0.975:
                self._out_prev = 1.0
                return 1.0
        diff = x_hat - self._out_prev
        if abs(diff) > self.deadband:
            self._out_prev = x_hat - math.copysign(self.deadband, diff)
        return self._out_prev

from protocol import SensorSample


# Proven physical glove mounting frame from simulation/virtual_hand/live_hand_udp.py
PALM_DOWN_QUATERNION = np.array((2**-0.5, 2**-0.5, 0.0, 0.0), dtype=float)
IMU_TO_HAND_QUATERNION = np.array((0.0, 2**-0.5, 2**-0.5, 0.0), dtype=float)
MANO_TO_HAND_FRAME = np.array(
    (
        (0.0, 0.0, 1.0),
        (0.0, 1.0, 0.0),
        (-1.0, 0.0, 0.0),
    ),
    dtype=float,
)


def _quat_mul(left: np.ndarray, right: np.ndarray) -> np.ndarray:
    lw, lx, ly, lz = left
    rw, rx, ry, rz = right
    return np.array(
        (
            lw * rw - lx * rx - ly * ry - lz * rz,
            lw * rx + lx * rw + ly * rz - lz * ry,
            lw * ry - lx * rz + ly * rw + lz * rx,
            lw * rz + lx * ry - ly * rx + lz * rw,
        ),
        dtype=float,
    )


def _quat_conj(q: np.ndarray) -> np.ndarray:
    return np.array((q[0], -q[1], -q[2], -q[3]), dtype=float)


def _quat_to_mat(q: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(q))
    if norm < 1e-8:
        return np.eye(3, dtype=float)
    w, x, y, z = q / norm
    return np.array(
        (
            (1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - w * z), 2.0 * (x * z + w * y)),
            (2.0 * (x * y + w * z), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - w * x)),
            (2.0 * (x * z - w * y), 2.0 * (y * z + w * x), 1.0 - 2.0 * (x * x + y * y)),
        ),
        dtype=float,
    )


MANO_NEUTRAL_ROTATION = _quat_to_mat(PALM_DOWN_QUATERNION) @ MANO_TO_HAND_FRAME


def _board_palm_rpy_deg(current_q: np.ndarray, reference_q: np.ndarray) -> tuple[float, float, float]:
    """Exact dorsal-glove RPY extraction matching so101_twin/mano_reference.py."""
    rel = _quat_mul(current_q, _quat_conj(reference_q))
    corrected = _quat_mul(_quat_mul(IMU_TO_HAND_QUATERNION, rel), _quat_conj(IMU_TO_HAND_QUATERNION))
    local_mat = MANO_NEUTRAL_ROTATION.T @ _quat_to_mat(corrected) @ MANO_NEUTRAL_ROTATION
    pitch = math.asin(max(-1.0, min(1.0, float(-local_mat[2, 0]))))
    roll = math.atan2(float(local_mat[2, 1]), float(local_mat[2, 2]))
    yaw = math.atan2(float(local_mat[1, 0]), float(local_mat[0, 0]))
    return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)


def _quat_to_rpy_deg(q: np.ndarray) -> tuple[float, float, float]:
    norm = float(np.linalg.norm(q))
    if norm < 1e-8:
        return 0.0, 0.0, 0.0
    w, x, y, z = q / norm
    roll = math.atan2(2.0 * (w * x + y * z), 1.0 - 2.0 * (x * x + y * y))
    pitch = math.asin(max(-1.0, min(1.0, 2.0 * (w * y - z * x))))
    yaw = math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))
    return math.degrees(roll), math.degrees(pitch), math.degrees(yaw)


@dataclass(slots=True)
class ControlState:
    """Processed frame-ready gameplay commands and HUD display telemetry."""

    target_x: float = 0.0
    target_y: float = 0.25

    rel_xyz_mm: np.ndarray = field(default_factory=lambda: np.array((0.0, 0.0, 465.0), dtype=float))
    abs_z_mm: float = 465.0

    roll_deg: float = 0.0
    pitch_deg: float = 0.0
    yaw_deg: float = 0.0

    bends: np.ndarray = field(default_factory=lambda: np.zeros(5, dtype=float))

    camera_valid: bool = True
    imu_valid: bool = True
    occlusion_hold_active: bool = False
    imu_steer_fallback: bool = False
    single_channel_strain: bool = False
    occlusion_duration_s: float = 0.0

    fire_primary: bool = False
    fire_missile: bool = False
    shield_active: bool = False
    ultimate_trigger: bool = False
    fist_holding: bool = False

    bullet_angle_deg: float = 0.0


class GestureMapper:
    """Stateful mapper with zero-point calibration, occlusion hold, and cold-start fallbacks."""

    def __init__(
        self,
        range_x_m: float = 0.11,
        range_y_m: float = 0.08,
        mirror_x: bool = False,
        invert_y: bool = False,
        use_board_mount_frame: bool = False,
    ) -> None:
        self.range_x_m = range_x_m
        self.range_y_m = range_y_m
        self.mirror_x = mirror_x
        self.invert_y = invert_y
        self.use_board_mount_frame = use_board_mount_frame
        self.tilt_move_fallback = True

        self.origin_xyz: np.ndarray | None = None
        self.reference_quat: np.ndarray | None = None

        self._filtered_xy = np.array((0.0, 0.25), dtype=float)
        self._last_velocity_xy = np.zeros(2, dtype=float)
        self._filtered_rpy = np.zeros(3, dtype=float)
        self._filtered_bends = np.zeros(5, dtype=float)
        self._vga_target_bends = np.zeros(5, dtype=float)
        self._vga_bend_init = [False, False, False, False, False]
        self._bend_windows = [deque(maxlen=3) for _ in range(5)]
        self._bend_filters = [_OneEuroFilter(min_cutoff=0.55, beta=1.4, deadband=0.032, snap_ends=True) for _ in range(5)]
        self._xy_filters = [
            _OneEuroFilter(min_cutoff=0.55, beta=0.9, deadband=0.015, snap_ends=False),
            _OneEuroFilter(min_cutoff=0.55, beta=0.9, deadband=0.015, snap_ends=False),
        ]
        self._vga_target_xy = np.array((0.0, 0.25), dtype=float)
        self._vga_xy_init = False
        self._last_vga_seq: int | None = None
        self._last_xy_seq: int | None = None
        self._xy_dt: float = 0.0
        self._finger_dt = [0.0, 0.0, 0.0, 0.0, 0.0]
        self._vga_both_missing_s: float = 0.0
        self._knuckle_offset_m = np.array((0.020, 0.0, 0.0), dtype=float)
        self._vga_ref_fwd: np.ndarray | None = None
        self._vga_ref_across: np.ndarray | None = None
        self._vga_ref_fwd_n: int = 0
        self._vga_ref_across_n: int = 0
        self._vga_rpy_windows = [deque(maxlen=5) for _ in range(3)]
        self._vga_rpy_filters = [
            _OneEuroFilter(min_cutoff=0.35, beta=0.35, deadband=2.2, snap_ends=False),
            _OneEuroFilter(min_cutoff=0.35, beta=0.35, deadband=2.2, snap_ends=False),
            _OneEuroFilter(min_cutoff=0.35, beta=0.35, deadband=2.2, snap_ends=False),
        ]
        self._vga_target_rpy = np.zeros(3, dtype=float)
        self._last_rpy_seq: int | None = None
        self._rpy_dt: float = 0.0
        self._vga_shield_on: bool = False
        self._rel_xyz_mm = np.array((0.0, 0.0, 465.0), dtype=float)
        self._abs_z_mm = 465.0

        self._multi_finger_detected = False
        self._index_firing = False
        self._middle_firing = False
        self._open_palm_timer = 0.0
        self._fist_timer = 0.0
        self._fist_latched = False
        self._occlusion_timer = 0.0
        self.simulated_occlusion = False

    def reset_origin(self) -> None:
        self.origin_xyz = None
        self.reference_quat = None
        self._vga_ref_fwd = None
        self._vga_ref_across = None
        self._vga_ref_fwd_n = 0
        self._vga_ref_across_n = 0
        self._vga_target_rpy[:] = 0.0
        for w in self._vga_rpy_windows:
            w.clear()
        for f in self._vga_rpy_filters:
            f.reset()
        self._last_velocity_xy[:] = 0.0

    def reset_all(self) -> None:
        """Full state reset when switching input sources (clears stale demo bends/pose)."""
        self.reset_origin()
        self._filtered_xy = np.array((0.0, 0.25), dtype=float)
        self._filtered_rpy[:] = 0.0
        self._filtered_bends[:] = 0.0
        self._vga_target_bends[:] = 0.0
        self._vga_bend_init = [False, False, False, False, False]
        for w in self._bend_windows:
            w.clear()
        for f in self._bend_filters:
            f.reset()
        for f in self._xy_filters:
            f.reset()
        self._vga_target_xy = np.array((0.0, 0.25), dtype=float)
        self._vga_xy_init = False
        self._last_vga_seq = None
        self._last_xy_seq = None
        self._xy_dt = 0.0
        self._finger_dt = [0.0, 0.0, 0.0, 0.0, 0.0]
        self._vga_both_missing_s = 0.0
        self._knuckle_offset_m = np.array((0.020, 0.0, 0.0), dtype=float)
        self._vga_ref_fwd = None
        self._vga_ref_across = None
        self._vga_ref_fwd_n = 0
        self._vga_ref_across_n = 0
        self._vga_target_rpy[:] = 0.0
        for w in self._vga_rpy_windows:
            w.clear()
        for f in self._vga_rpy_filters:
            f.reset()
        self._last_rpy_seq = None
        self._rpy_dt = 0.0
        self._vga_shield_on = False
        self._rel_xyz_mm = np.array((0.0, 0.0, 0.0), dtype=float)
        self._abs_z_mm = 0.0
        self._multi_finger_detected = False
        self._index_firing = False
        self._middle_firing = False
        self._open_palm_timer = 0.0
        self._fist_timer = 0.0
        self._fist_latched = False
        self._occlusion_timer = 0.0

    def adjust_sensitivity(self, factor: float) -> None:
        self.range_x_m = float(np.clip(self.range_x_m * factor, 0.04, 0.30))
        self.range_y_m = float(np.clip(self.range_y_m * factor, 0.03, 0.22))

    def update(self, sample: SensorSample, dt: float) -> ControlState:
        dt = float(np.clip(dt, 1e-4, 0.2))
        if sample.reset:
            self.reset_origin()

        cam_ok = bool(sample.camera_valid) and (not self.simulated_occlusion)

        # 1. Smooth 5-finger bend values & detect 5-finger vs dual-finger (vga60) vs 1-finger preview mode
        target_bends = np.clip(np.asarray(sample.bend, dtype=float), 0.0, 1.0)
        if sample.source_kind == "vga60_joints":
            self._finger_dt[1] += dt
            self._finger_dt[2] += dt
            self._xy_dt += dt
            is_new_pkt = (sample.packet_seq < 0) or (sample.packet_seq != self._last_vga_seq)
            idx_ok, mid_ok = sample.finger_valid
            if is_new_pkt:
                self._last_vga_seq = sample.packet_seq
                for idx, ok in ((1, idx_ok), (2, mid_ok)):
                    if ok:
                        f_dt = float(np.clip(self._finger_dt[idx], 1e-3, 0.35))
                        self._finger_dt[idx] = 0.0
                        self._bend_windows[idx].append(float(target_bends[idx]))
                        med = float(np.median(self._bend_windows[idx]))
                        val = self._bend_filters[idx].filter(med, f_dt)
                        self._vga_target_bends[idx] = val
                        if not self._vga_bend_init[idx]:
                            self._filtered_bends[idx] = val
                            self._vga_bend_init[idx] = True

            # Smooth 60 FPS visual interpolation toward target bend (eliminates 15-20Hz stepping)
            glide = 1.0 - math.exp(-dt / 0.045)
            for idx in (1, 2):
                self._filtered_bends[idx] += glide * (self._vga_target_bends[idx] - self._filtered_bends[idx])
            for idx in (0, 3, 4):
                self._filtered_bends[idx] = 0.0
        else:
            if max(float(target_bends[0]), float(target_bends[1]), float(target_bends[3]), float(target_bends[4])) > 0.03:
                self._multi_finger_detected = True
            bend_alpha = min(1.0, dt * 22.0)
            self._filtered_bends += bend_alpha * (target_bends - self._filtered_bends)

        # 2. Wrist orientation (Roll / Pitch / Yaw) — IMU quaternion OR 3D stereo marker geometry in vga60 mode
        if sample.imu_valid:
            q = np.asarray(sample.wrist_quaternion_wxyz, dtype=float)
            q_norm = float(np.linalg.norm(q))
            if q_norm > 1e-6:
                q = q / q_norm
                if self.reference_quat is None:
                    self.reference_quat = q.copy()
                if self.use_board_mount_frame:
                    roll, pitch, yaw = _board_palm_rpy_deg(q, self.reference_quat)
                else:
                    rel_q = _quat_mul(q, _quat_conj(self.reference_quat))
                    roll, pitch, yaw = _quat_to_rpy_deg(rel_q)
                imu_alpha = min(1.0, dt * 16.0)
                self._filtered_rpy += imu_alpha * (np.array((roll, pitch, yaw), dtype=float) - self._filtered_rpy)
        elif sample.source_kind == "vga60_joints":
            self._rpy_dt += dt
            ic, mc = sample.finger_chains_m
            # Pure 2D (X, Y) image-plane wrist tilt (excludes noisy stereo depth Z completely!)
            if (
                ic is not None
                and mc is not None
                and len(ic) >= 3
                and len(mc) >= 3
                and (sample.packet_seq < 0 or sample.packet_seq != self._last_rpy_seq)
            ):
                self._last_rpy_seq = sample.packet_seq
                r_dt = float(np.clip(self._rpy_dt, 1e-3, 0.35))
                self._rpy_dt = 0.0

                sgn_x = -1.0 if self.mirror_x else 1.0
                # 1) Full-finger 2D (X, Y) vector (root P0 -> tip P2) when fingers are not deeply curled
                vf_xy = 0.5 * ((ic[2, :2] - ic[0, :2]) + (mc[2, :2] - mc[0, :2]))
                vf_xy_scr = np.array((vf_xy[0] * sgn_x, vf_xy[1]), dtype=float)
                len_f2d = float(np.linalg.norm(vf_xy_scr))

                # 2) Inter-knuckle 2D (X, Y) vector (M0 -> I0)
                vr_xy = ic[0, :2] - mc[0, :2]
                vr_xy_scr = np.array((vr_xy[0] * sgn_x, vr_xy[1]), dtype=float)
                if vr_xy_scr[0] < 0.0:
                    vr_xy_scr = -vr_xy_scr
                len_r2d = float(np.linalg.norm(vr_xy_scr))

                deg_f: float | None = None
                deg_r: float | None = None
                if len_f2d >= 0.028 and float(self._filtered_bends[1]) < 0.45 and float(self._filtered_bends[2]) < 0.45:
                    ef2 = vf_xy_scr / len_f2d
                    if self._vga_ref_fwd is None:
                        self._vga_ref_fwd = ef2.copy()
                        self._vga_ref_fwd_n = 1
                    elif self._vga_ref_fwd_n < 6:
                        n = self._vga_ref_fwd_n
                        avg = (self._vga_ref_fwd * n + ef2) / (n + 1)
                        self._vga_ref_fwd = avg / max(float(np.linalg.norm(avg)), 1e-6)
                        self._vga_ref_fwd_n = n + 1
                    cross_f = float(self._vga_ref_fwd[0] * ef2[1] - self._vga_ref_fwd[1] * ef2[0])
                    dot_f = float(np.clip(np.dot(self._vga_ref_fwd, ef2), -1.0, 1.0))
                    deg_f = math.degrees(math.atan2(cross_f, dot_f))

                if len_r2d >= 0.018:
                    er2 = vr_xy_scr / len_r2d
                    if self._vga_ref_across is None:
                        self._vga_ref_across = er2.copy()
                        self._vga_ref_across_n = 1
                    elif self._vga_ref_across_n < 6:
                        n = self._vga_ref_across_n
                        avg = (self._vga_ref_across * n + er2) / (n + 1)
                        self._vga_ref_across = avg / max(float(np.linalg.norm(avg)), 1e-6)
                        self._vga_ref_across_n = n + 1
                    cross_r = float(self._vga_ref_across[0] * er2[1] - self._vga_ref_across[1] * er2[0])
                    dot_r = float(np.clip(np.dot(self._vga_ref_across, er2), -1.0, 1.0))
                    deg_r = math.degrees(math.atan2(cross_r, dot_r))

                best_deg: float | None = None
                if deg_f is not None and deg_r is not None:
                    best_deg = 0.70 * deg_f + 0.30 * deg_r
                elif deg_f is not None:
                    best_deg = deg_f
                elif deg_r is not None:
                    best_deg = deg_r * 0.85

                if best_deg is not None:
                    # Compensate human right-wrist radial (left) vs ulnar (right) range asymmetry
                    if best_deg >= 0.0:
                        knee, gain = 8.5, 0.72
                    else:
                        knee, gain = 6.0, 1.15
                    dz_deg = 0.0 if abs(best_deg) <= knee else math.copysign((abs(best_deg) - knee) * gain, best_deg)
                    roll_clamped = float(np.clip(dz_deg, -30.0, 30.0))
                    self._vga_rpy_windows[0].append(roll_clamped)
                    med_r = float(np.median(self._vga_rpy_windows[0]))
                    self._vga_target_rpy[0] = self._vga_rpy_filters[0].filter(med_r, r_dt)
                    self._vga_target_rpy[1] = 0.0
                    self._vga_target_rpy[2] = 0.0

            rpy_glide = 1.0 - math.exp(-dt / 0.12)
            step_rpy = rpy_glide * (self._vga_target_rpy - self._filtered_rpy)
            max_step = 75.0 * dt
            self._filtered_rpy += np.clip(step_rpy, -max_step, max_step)
            if abs(self._vga_target_rpy[0]) < 0.5 and abs(self._filtered_rpy[0]) < 0.6:
                self._filtered_rpy[0] = 0.0

        roll_deg, pitch_deg, yaw_deg = (
            float(self._filtered_rpy[0]),
            float(self._filtered_rpy[1]),
            float(self._filtered_rpy[2]),
        )

        # 3. 3D Palm XYZ -> 2D Arena Position + Occlusion Protection + Camera-less IMU Steering
        imu_steer_mode = False
        occlusion_hold = False

        if cam_ok:
            self._occlusion_timer = 0.0
            xyz = np.asarray(sample.wrist_xyz, dtype=float)
            if sample.source_kind == "vga60_joints":
                ib, mb = sample.finger_bases_m
                if ib is not None and mb is not None:
                    self._knuckle_offset_m += 0.15 * ((ib - mb) - self._knuckle_offset_m)
                    xyz = 0.5 * (ib + mb)
                elif ib is not None:
                    xyz = ib - 0.5 * self._knuckle_offset_m
                elif mb is not None:
                    xyz = mb + 0.5 * self._knuckle_offset_m
            if self.origin_xyz is None:
                self.origin_xyz = xyz.copy()
            delta = xyz - self.origin_xyz
            dx = -delta[0] if self.mirror_x else delta[0]
            dy = -delta[1] if self.invert_y else delta[1]

            self._rel_xyz_mm = np.array((dx * 1000.0, dy * 1000.0, xyz[2] * 1000.0), dtype=float)
            self._abs_z_mm = float(xyz[2] * 1000.0) if abs(xyz[2]) > 1e-3 else 465.0

            target_xy = np.array(
                (float(np.clip(dx / self.range_x_m, -1.0, 1.0)), float(np.clip(dy / self.range_y_m, -1.0, 1.0))),
                dtype=float,
            )
            prev_xy = self._filtered_xy.copy()
            if sample.source_kind == "vga60_joints":
                if (sample.packet_seq < 0) or (sample.packet_seq != self._last_xy_seq):
                    self._last_xy_seq = sample.packet_seq
                    xy_dt = float(np.clip(self._xy_dt, 1e-3, 0.35))
                    self._xy_dt = 0.0
                    tx = self._xy_filters[0].filter(float(target_xy[0]), xy_dt)
                    ty = self._xy_filters[1].filter(float(target_xy[1]), xy_dt)
                    self._vga_target_xy[:] = (tx, ty)
                    if not self._vga_xy_init:
                        self._filtered_xy[:] = (tx, ty)
                        self._vga_xy_init = True
                xy_glide = 1.0 - math.exp(-dt / 0.045)
                self._filtered_xy += xy_glide * (self._vga_target_xy - self._filtered_xy)
                self._last_velocity_xy[:] = 0.0
            else:
                self._filtered_xy += min(1.0, dt * 14.0) * (target_xy - self._filtered_xy)
                inst_vel = (self._filtered_xy - prev_xy) / dt
                self._last_velocity_xy = 0.7 * self._last_velocity_xy + 0.3 * np.clip(inst_vel, -2.5, 2.5)
        elif self.origin_xyz is None and self.tilt_move_fallback and sample.imu_valid:
            # Camera not connected/enabled at startup (board_stream.py without --vision-json):
            # Immediately steer smoothly with wrist Roll (left/right) and Pitch (up/down)!
            imu_steer_mode = True
            tx = float(np.clip(roll_deg / 25.0, -1.0, 1.0))
            ty = float(np.clip(0.20 + pitch_deg / 22.0, -1.0, 1.0))
            self._filtered_xy += min(1.0, dt * 10.0) * (np.array((tx, ty)) - self._filtered_xy)
            self._rel_xyz_mm = np.array((self._filtered_xy[0] * 100.0, self._filtered_xy[1] * 75.0, 465.0))
        else:
            self._occlusion_timer += dt
            if sample.source_kind == "vga60_joints":
                # Normal inter-detection frames at 15-25 Hz are NOT occlusion: glide smoothly without velocity kick!
                xy_glide = 1.0 - math.exp(-dt / 0.045)
                self._filtered_xy += xy_glide * (self._vga_target_xy - self._filtered_xy)
                occlusion_hold = self._occlusion_timer >= 0.30
            else:
                # Stereo camera WAS active and temporarily lost markers -> 100ms predict + 300ms hold!
                occlusion_hold = True
                if self._occlusion_timer <= 0.10:
                    self._filtered_xy = np.clip(self._filtered_xy + self._last_velocity_xy * dt, -1.0, 1.0)
                elif self._occlusion_timer <= 0.30:
                    decay = max(0.0, 1.0 - (self._occlusion_timer - 0.10) / 0.20)
                    self._filtered_xy = np.clip(self._filtered_xy + self._last_velocity_xy * decay * dt, -1.0, 1.0)
                elif self.tilt_move_fallback and self._occlusion_timer > 1.5 and sample.imu_valid:
                    if abs(roll_deg) > 4.0 or abs(pitch_deg) > 4.0:
                        tilt_v = np.array((np.clip(roll_deg / 28.0, -1.0, 1.0), np.clip(pitch_deg / 24.0, -1.0, 1.0))) * 0.9
                        self._filtered_xy = np.clip(self._filtered_xy + tilt_v * dt, -1.0, 1.0)

        # 4. Gesture Classification (vga60 dual-finger vs Full 5-Finger vs Single-Channel Preview)
        b = self._filtered_bends
        is_vga_dual = sample.source_kind == "vga60_joints"
        single_ch = (not self._multi_finger_detected) and (not is_vga_dual)

        if is_vga_dual:
            # Dual-finger stereo vision mode (index + middle degrees normalized to 0..1 over 0..90 deg)
            dual_mean = 0.5 * (float(b[1]) + float(b[2]))
            is_fist_now = b[1] >= 0.78 and b[2] >= 0.78
            ultimate_trigger = False
            if is_fist_now:
                self._fist_timer += dt
                if self._fist_timer >= 0.12 and not self._fist_latched:
                    ultimate_trigger = True
                    self._fist_latched = True
            else:
                self._fist_timer = 0.0
                if dual_mean < 0.45:
                    self._fist_latched = False

            tracked_dual = (self._vga_bend_init[1] and self._vga_bend_init[2]) and (self._occlusion_timer < 0.35)
            if self._vga_shield_on:
                if b[1] >= 0.22 or b[2] >= 0.24 or self._occlusion_timer >= 0.45:
                    self._vga_shield_on = False
                    self._open_palm_timer = 0.0
            else:
                if tracked_dual and b[1] <= 0.14 and b[2] <= 0.14:
                    self._open_palm_timer += dt
                    if self._open_palm_timer >= 0.18:
                        self._vga_shield_on = True
                else:
                    self._open_palm_timer = max(0.0, self._open_palm_timer - dt * 1.5)
            shield_active = self._vga_shield_on

            if self._index_firing:
                if b[1] < 0.22:
                    self._index_firing = False
            elif b[1] >= 0.34:
                self._index_firing = True

            if self._middle_firing:
                if b[2] < 0.19:
                    self._middle_firing = False
            elif b[2] >= 0.29:
                self._middle_firing = True

            fire_primary = self._index_firing and (not shield_active)
            fire_missile = self._middle_firing and (not shield_active)
        elif single_ch:
            # Uncalibrated board_stream.py preview mode sends (0, 0, mid, 0, 0)
            mid_v = float(b[2])
            shield_active = False
            fire_primary = mid_v >= 0.25
            fire_missile = mid_v >= 0.62
            is_fist_now = mid_v >= 0.88
            ultimate_trigger = False
            if is_fist_now:
                self._fist_timer += dt
                if self._fist_timer >= 0.32 and not self._fist_latched:
                    ultimate_trigger = True
                    self._fist_latched = True
            else:
                self._fist_timer = 0.0
                if mid_v < 0.65:
                    self._fist_latched = False
        else:
            four_finger_mean = float(np.mean(b[1:5]))
            bent_count = int(np.sum(b >= 0.66))
            is_fist_now = (four_finger_mean >= 0.72 and bent_count >= 4) or float(np.mean(b)) >= 0.75

            ultimate_trigger = False
            if is_fist_now:
                self._fist_timer += dt
                if self._fist_timer >= 0.10 and not self._fist_latched:
                    ultimate_trigger = True
                    self._fist_latched = True
            else:
                self._fist_timer = 0.0
                if four_finger_mean < 0.52:
                    self._fist_latched = False

            is_open_palm = bool(np.all(b <= 0.30)) and float(np.mean(b)) <= 0.24
            if is_open_palm and not is_fist_now:
                self._open_palm_timer = min(0.5, self._open_palm_timer + dt)
            else:
                self._open_palm_timer = max(0.0, self._open_palm_timer - dt * 2.5)
            shield_active = self._open_palm_timer >= 0.10

            if self._index_firing:
                if b[1] < 0.42:
                    self._index_firing = False
            elif b[1] >= 0.55:
                self._index_firing = True

            if self._middle_firing:
                if b[2] < 0.45:
                    self._middle_firing = False
            elif b[2] >= 0.60:
                self._middle_firing = True

            fire_primary = self._index_firing and (not shield_active)
            fire_missile = self._middle_firing and (not shield_active)

        bullet_angle_deg = float(np.clip(roll_deg * 0.75, -28.0, 28.0))
        if abs(bullet_angle_deg) < 2.0:
            bullet_angle_deg = 0.0

        return ControlState(
            target_x=float(self._filtered_xy[0]),
            target_y=float(self._filtered_xy[1]),
            rel_xyz_mm=self._rel_xyz_mm.copy(),
            abs_z_mm=self._abs_z_mm,
            roll_deg=roll_deg,
            pitch_deg=pitch_deg,
            yaw_deg=yaw_deg,
            bends=b.copy(),
            camera_valid=cam_ok,
            imu_valid=bool(sample.imu_valid),
            occlusion_hold_active=occlusion_hold,
            imu_steer_fallback=imu_steer_mode,
            single_channel_strain=single_ch,
            occlusion_duration_s=self._occlusion_timer,
            fire_primary=fire_primary,
            fire_missile=fire_missile,
            shield_active=shield_active,
            ultimate_trigger=ultimate_trigger,
            fist_holding=is_fist_now,
            bullet_angle_deg=bullet_angle_deg,
        )
