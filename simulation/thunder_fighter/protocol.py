"""HAND v2 84-byte UDP sensor protocol receiver, encoder, and sequence loader."""

from __future__ import annotations

import json
import math
import socket
import struct
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np


MAGIC = 0x444E4148  # 'HAND' little-endian
VERSION = 2
SENSOR_TYPE = 1
DEFAULT_PORT = 47000
VGA_JOINTS_PORT = 47001
PACKET_STRUCT = struct.Struct("<IHHIIBBBB13f5HH")


@dataclass(slots=True)
class SensorSample:
    """Normalized single frame of hand telemetry."""

    timestamp_us: int
    camera_valid: bool
    imu_valid: bool
    reset: bool
    wrist_xyz: np.ndarray  # metres, shape (3,)
    wrist_quaternion_wxyz: np.ndarray  # WXYZ, shape (4,)
    bend: np.ndarray  # normalized [0.0, 1.0] for (thumb, index, middle, ring, little)
    flex_raw: np.ndarray = field(default_factory=lambda: np.zeros(5, dtype=np.uint16))
    linear_acceleration: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=float))
    angular_velocity: np.ndarray = field(default_factory=lambda: np.zeros(3, dtype=float))
    source_kind: str = "hand_v2"  # "hand_v2" or "vga60_joints"
    finger_valid: tuple[bool, bool] = (True, True)  # (index_valid, middle_valid) for vga60.joints.v1
    packet_seq: int = -1
    finger_bases_m: tuple[np.ndarray | None, np.ndarray | None] = (None, None)
    finger_chains_m: tuple[np.ndarray | None, np.ndarray | None] = (None, None)


def rpy_to_quaternion_wxyz(roll_rad: float, pitch_rad: float, yaw_rad: float) -> np.ndarray:
    """Convert intrinsic roll/pitch/yaw (radians) to a unit WXYZ quaternion."""
    cr, sr = math.cos(roll_rad * 0.5), math.sin(roll_rad * 0.5)
    cp, sp = math.cos(pitch_rad * 0.5), math.sin(pitch_rad * 0.5)
    cy, sy = math.cos(yaw_rad * 0.5), math.sin(yaw_rad * 0.5)
    q = np.array(
        (
            cr * cp * cy + sr * sp * sy,
            sr * cp * cy - cr * sp * sy,
            cr * sp * cy + sr * cp * sy,
            cr * cp * sy - sr * sp * cy,
        ),
        dtype=float,
    )
    return q / max(float(np.linalg.norm(q)), 1e-12)


def decode_packet(payload: bytes) -> tuple[int, SensorSample]:
    """Decode one 84-byte little-endian HAND v2 sensor UDP datagram."""
    if len(payload) != PACKET_STRUCT.size:
        raise ValueError(f"expected {PACKET_STRUCT.size} bytes, got {len(payload)}")
    values = PACKET_STRUCT.unpack(payload)
    if values[:3] != (MAGIC, VERSION, SENSOR_TYPE):
        raise ValueError("invalid HAND v2 packet header")

    flex_raw = np.asarray(values[22:27], dtype=np.uint16)
    bend = np.clip(flex_raw.astype(float) / 4095.0, 0.0, 1.0)
    sample = SensorSample(
        timestamp_us=int(values[4]),
        reset=bool(values[5]),
        camera_valid=bool(values[6]),
        imu_valid=bool(values[7]),
        wrist_xyz=np.asarray(values[9:12], dtype=float),
        wrist_quaternion_wxyz=np.asarray(values[12:16], dtype=float),
        linear_acceleration=np.asarray(values[16:19], dtype=float),
        angular_velocity=np.asarray(values[19:22], dtype=float),
        bend=bend,
        flex_raw=flex_raw,
    )
    return int(values[3]), sample


def encode_packet(sequence: int, sample: SensorSample) -> bytes:
    """Encode a SensorSample into an 84-byte HAND v2 UDP datagram."""
    bend_clamped = np.clip(np.asarray(sample.bend, dtype=float), 0.0, 1.0)
    raw = np.rint(bend_clamped * 4095.0).astype(np.uint16)
    xyz = np.asarray(sample.wrist_xyz, dtype=float)
    quat = np.asarray(sample.wrist_quaternion_wxyz, dtype=float)
    acc = np.asarray(sample.linear_acceleration, dtype=float)
    gyro = np.asarray(sample.angular_velocity, dtype=float)
    return PACKET_STRUCT.pack(
        MAGIC,
        VERSION,
        SENSOR_TYPE,
        sequence & 0xFFFFFFFF,
        int(sample.timestamp_us) & 0xFFFFFFFF,
        int(bool(sample.reset)),
        int(bool(sample.camera_valid)),
        int(bool(sample.imu_valid)),
        0,
        float(xyz[0]),
        float(xyz[1]),
        float(xyz[2]),
        float(quat[0]),
        float(quat[1]),
        float(quat[2]),
        float(quat[3]),
        float(acc[0]),
        float(acc[1]),
        float(acc[2]),
        float(gyro[0]),
        float(gyro[1]),
        float(gyro[2]),
        int(raw[0]),
        int(raw[1]),
        int(raw[2]),
        int(raw[3]),
        int(raw[4]),
        0,
    )


def _is_newer(sequence: int, previous: int) -> bool:
    delta = (sequence - previous) & 0xFFFFFFFF
    return 0 < delta < 0x80000000


def decode_vga_joints_packet(payload: bytes | str) -> tuple[int, SensorSample]:
    """Decode one UTF-8 vga60.joints.v1 JSON datagram into a SensorSample."""
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8")
    pkt = json.loads(payload)
    if not isinstance(pkt, dict) or pkt.get("kind") != "vga60.joints.v1":
        raise ValueError("not a vga60.joints.v1 packet")

    seq = int(pkt["seq"])
    ts_us = int(pkt.get("capture_boundary_timestamp_us", 0)) & 0xFFFFFFFF

    degrees = pkt.get("degrees") or {}
    filtered = pkt.get("filtered_degrees") or {}

    index_valid = "index" in degrees or "index" in filtered
    middle_valid = "middle" in degrees or "middle" in filtered

    idx_deg = float(filtered.get("index", degrees.get("index", 0.0))) if index_valid else 0.0
    mid_deg = float(filtered.get("middle", degrees.get("middle", 0.0))) if middle_valid else 0.0

    bend = np.zeros(5, dtype=float)
    bend[1] = min(1.0, max(0.0, (idx_deg - 7.0) / 60.0))
    bend[2] = min(1.0, max(0.0, (mid_deg - 7.0) / 55.0))
    flex_raw = np.rint(bend * 4095.0).astype(np.uint16)

    xyz_mm = pkt.get("xyz_mm") or {}
    pts: list[list[float]] = []
    idx_base: np.ndarray | None = None
    mid_base: np.ndarray | None = None
    idx_chain: np.ndarray | None = None
    mid_chain: np.ndarray | None = None
    idx_arr = xyz_mm.get("index")
    if isinstance(idx_arr, list) and idx_arr:
        pts.append(idx_arr[0])
        idx_base = np.asarray(idx_arr[0], dtype=float) / 1000.0
        if len(idx_arr) >= 2:
            idx_chain = np.asarray(idx_arr, dtype=float) / 1000.0
    mid_arr = xyz_mm.get("middle")
    if isinstance(mid_arr, list) and mid_arr:
        pts.append(mid_arr[0])
        mid_base = np.asarray(mid_arr[0], dtype=float) / 1000.0
        if len(mid_arr) >= 2:
            mid_chain = np.asarray(mid_arr, dtype=float) / 1000.0
    if pts:
        wrist_xyz = np.mean(np.asarray(pts, dtype=float), axis=0) / 1000.0
        cam_valid = True
    else:
        wrist_xyz = np.array((0.0, 0.0, 0.45), dtype=float)
        cam_valid = False

    sample = SensorSample(
        timestamp_us=ts_us,
        camera_valid=cam_valid,
        imu_valid=False,
        reset=(seq == 0),
        wrist_xyz=wrist_xyz,
        wrist_quaternion_wxyz=np.array((1.0, 0.0, 0.0, 0.0), dtype=float),
        bend=bend,
        flex_raw=flex_raw,
        source_kind="vga60_joints",
        finger_valid=(index_valid, middle_valid),
        packet_seq=seq,
        finger_bases_m=(idx_base, mid_base),
        finger_chains_m=(idx_chain, mid_chain),
    )
    return seq, sample


class VgaJointsReceiver:
    """Non-blocking UDP receiver for vga60.joints.v1 JSON packets (default port 47001)."""

    def __init__(self, host: str = "0.0.0.0", port: int = VGA_JOINTS_PORT) -> None:
        self.host = host
        self.port = port
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind((host, port))
        self.socket.setblocking(False)

        self.last_sequence: int | None = None
        self.received: int = 0
        self.dropped: int = 0
        self.rejected: int = 0
        self.last_packet_time: float = 0.0
        self.rate_hz: float = 0.0
        self._rate_window_start: float = time.monotonic()
        self._rate_window_count: int = 0

    def close(self) -> None:
        try:
            self.socket.close()
        except OSError:
            pass

    def poll(self) -> SensorSample | None:
        newest: SensorSample | None = None
        now = time.monotonic()
        while True:
            try:
                payload, _ = self.socket.recvfrom(4096)
            except (BlockingIOError, OSError):
                break
            try:
                seq, sample = decode_vga_joints_packet(payload)
            except (ValueError, KeyError, TypeError, json.JSONDecodeError):
                self.rejected += 1
                continue

            if self.last_sequence is not None and seq != 0:
                if not _is_newer(seq, self.last_sequence):
                    self.rejected += 1
                    continue
                gap = ((seq - self.last_sequence) & 0xFFFFFFFF) - 1
                self.dropped += max(0, gap)

            self.last_sequence = seq
            self.received += 1
            self._rate_window_count += 1
            self.last_packet_time = now
            newest = sample

        elapsed = now - self._rate_window_start
        if elapsed >= 0.5:
            inst_rate = self._rate_window_count / elapsed
            self.rate_hz = inst_rate if self.rate_hz == 0.0 else (0.6 * inst_rate + 0.4 * self.rate_hz)
            self._rate_window_start = now
            self._rate_window_count = 0
        elif self.last_packet_time > 0 and (now - self.last_packet_time) > 1.5:
            self.rate_hz = 0.0

        return newest


class UdpHandReceiver:
    """Non-blocking UDP receiver for HAND v2 packets with rate estimation."""

    def __init__(self, host: str = "0.0.0.0", port: int = DEFAULT_PORT) -> None:
        self.host = host
        self.port = port
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.socket.bind((host, port))
        self.socket.setblocking(False)

        self.last_sequence: int | None = None
        self.received: int = 0
        self.dropped: int = 0
        self.rejected: int = 0
        self.last_packet_time: float = 0.0
        self.rate_hz: float = 0.0
        self._rate_window_start: float = time.monotonic()
        self._rate_window_count: int = 0
        self.source_address: tuple[str, int] | None = None

    def close(self) -> None:
        try:
            self.socket.close()
        except OSError:
            pass

    def poll(self) -> SensorSample | None:
        """Drain socket queue and return the newest valid SensorSample, if any."""
        newest: SensorSample | None = None
        now = time.monotonic()
        while True:
            try:
                payload, addr = self.socket.recvfrom(2048)
            except (BlockingIOError, OSError):
                break
            try:
                sequence, sample = decode_packet(payload)
            except ValueError:
                self.rejected += 1
                continue

            if self.last_sequence is not None and not sample.reset:
                if not _is_newer(sequence, self.last_sequence):
                    self.rejected += 1
                    continue
                gap = ((sequence - self.last_sequence) & 0xFFFFFFFF) - 1
                self.dropped += max(0, gap)

            self.last_sequence = sequence
            self.received += 1
            self._rate_window_count += 1
            self.last_packet_time = now
            self.source_address = addr
            newest = sample

        elapsed = now - self._rate_window_start
        if elapsed >= 0.5:
            inst_rate = self._rate_window_count / elapsed
            self.rate_hz = inst_rate if self.rate_hz == 0.0 else (0.6 * inst_rate + 0.4 * self.rate_hz)
            self._rate_window_start = now
            self._rate_window_count = 0
        elif self.last_packet_time > 0 and (now - self.last_packet_time) > 1.5:
            self.rate_hz = 0.0

        return newest


def load_npz_sequence(path: Path) -> list[SensorSample]:
    """Load a recorded .npz sequence compatible with virtual_hand / so101_twin."""
    with np.load(path) as data:
        count = len(data["timestamp_us"])
        flex = data["flex_raw"] if "flex_raw" in data else np.zeros((count, 5), dtype=np.uint16)
        samples: list[SensorSample] = []
        for i in range(count):
            raw_i = np.asarray(flex[i], dtype=np.uint16)
            samples.append(
                SensorSample(
                    timestamp_us=int(data["timestamp_us"][i]),
                    camera_valid=bool(data["camera_valid"][i]),
                    imu_valid=True,
                    reset=(i == 0),
                    wrist_xyz=np.asarray(data["wrist_xyz"][i], dtype=float),
                    wrist_quaternion_wxyz=np.asarray(data["wrist_quaternion_wxyz"][i], dtype=float),
                    bend=np.clip(raw_i.astype(float) / 4095.0, 0.0, 1.0),
                    flex_raw=raw_i,
                )
            )
        return samples


def build_showcase_sample(t: float, reset: bool = False) -> SensorSample:
    """Generate a smooth, choreographed demo SensorSample showcasing all 4 gestures."""
    phase = t % 20.0
    # Smooth figure-8 weaving in camera space (+/- 95 mm X, +/- 65 mm Y, ~460 mm Z)
    x_m = 0.095 * math.sin(0.85 * t)
    y_m = 0.062 * math.sin(1.35 * t + 0.6)
    z_m = 0.465 + 0.025 * math.cos(0.5 * t)

    # Wrist roll tilts left/right to sweep bullet spread; gentle pitch
    roll_rad = math.radians(22.0 * math.sin(1.1 * t))
    pitch_rad = math.radians(-8.0 + 10.0 * math.cos(0.7 * t))
    yaw_rad = math.radians(6.0 * math.sin(0.4 * t))
    quat = rpy_to_quaternion_wxyz(roll_rad, pitch_rad, yaw_rad)

    # Choreograph finger gestures across a 20-second loop:
    #   0..7s:   Index bent (rapid primary fire) + periodic middle bend (homing missiles)
    #   7..10.5s: All 5 fingers open (deploy energy shield!)
    #   10.5..16.5s: Index + middle tactical combat
    #   16.5..18.5s: Camera occlusion + full fist (EMP ultimate works under occlusion!)
    #   18.5..20s: Recovery & primary fire
    camera_valid = True
    if 0.0 <= phase < 7.0:
        missile_pulse = 0.85 if (int(phase * 1.5) % 3 == 1) else 0.20
        bend = np.array([0.22, 0.88, missile_pulse, 0.20, 0.22], dtype=float)
    elif 7.0 <= phase < 10.5:
        # Open palm -> Shield ON
        bend = np.array([0.10, 0.12, 0.10, 0.11, 0.12], dtype=float)
    elif 10.5 <= phase < 16.5:
        missile_pulse = 0.82 if (int((phase - 10.5) * 1.8) % 2 == 0) else 0.18
        bend = np.array([0.24, 0.86, missile_pulse, 0.18, 0.20], dtype=float)
    elif 16.5 <= phase < 18.3:
        # Simulated self-occlusion during fist clench -> Ultimate skill!
        camera_valid = False
        bend = np.array([0.88, 0.94, 0.95, 0.92, 0.91], dtype=float)
    else:
        bend = np.array([0.20, 0.84, 0.22, 0.19, 0.21], dtype=float)

    raw = np.rint(np.clip(bend, 0.0, 1.0) * 4095.0).astype(np.uint16)
    return SensorSample(
        timestamp_us=int(t * 1_000_000) & 0xFFFFFFFF,
        camera_valid=camera_valid,
        imu_valid=True,
        reset=reset,
        wrist_xyz=np.array((x_m, y_m, z_m), dtype=float),
        wrist_quaternion_wxyz=quat,
        bend=bend,
        flex_raw=raw,
    )
