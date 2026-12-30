"""Unit tests for HAND v2 UDP protocol, gesture state machine, and game engine."""

from __future__ import annotations

import math
import unittest

import numpy as np

from engine import Bullet, ThunderFighterEngine
from gesture_mapper import GestureMapper
from protocol import (
    PACKET_STRUCT,
    SensorSample,
    UdpHandReceiver,
    build_showcase_sample,
    decode_packet,
    decode_vga_joints_packet,
    encode_packet,
    rpy_to_quaternion_wxyz,
)


class TestThunderFighter(unittest.TestCase):
    def test_packet_encode_decode_roundtrip(self) -> None:
        sample = build_showcase_sample(1.25, reset=True)
        payload = encode_packet(42, sample)
        self.assertEqual(len(payload), 84)
        self.assertEqual(len(payload), PACKET_STRUCT.size)

        seq, decoded = decode_packet(payload)
        self.assertEqual(seq, 42)
        self.assertTrue(decoded.reset)
        self.assertTrue(decoded.camera_valid)
        self.assertTrue(decoded.imu_valid)
        np.testing.assert_allclose(decoded.wrist_xyz, sample.wrist_xyz, atol=1e-5)
        np.testing.assert_allclose(decoded.bend, sample.bend, atol=1e-3)

    def test_udp_loopback_rejects_out_of_order(self) -> None:
        rx = UdpHandReceiver(host="127.0.0.1", port=0)
        port = rx.socket.getsockname()[1]
        import socket

        tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            tx.sendto(encode_packet(10, build_showcase_sample(0.1)), ("127.0.0.1", port))
            tx.sendto(encode_packet(9, build_showcase_sample(0.2)), ("127.0.0.1", port))  # stale
            tx.sendto(encode_packet(12, build_showcase_sample(0.3)), ("127.0.0.1", port))  # gap of 1
            latest = rx.poll()
            self.assertIsNotNone(latest)
            self.assertEqual(rx.received, 2)
            self.assertEqual(rx.rejected, 1)
            self.assertEqual(rx.dropped, 1)
        finally:
            tx.close()
            rx.close()

    def test_gestures_and_occlusion_fist_ultimate(self) -> None:
        mapper = GestureMapper()
        neutral_q = rpy_to_quaternion_wxyz(0.0, 0.0, 0.0)

        # 1. Establish zero origin
        s0 = SensorSample(
            timestamp_us=0,
            camera_valid=True,
            imu_valid=True,
            reset=True,
            wrist_xyz=np.array((0.0, 0.0, 0.45)),
            wrist_quaternion_wxyz=neutral_q,
            bend=np.array((0.2, 0.2, 0.2, 0.2, 0.2)),
        )
        mapper.update(s0, 0.02)

        # 2. Index + Middle bend + right roll -> primary fire, missile fire, deflected angle
        tilted_q = rpy_to_quaternion_wxyz(math.radians(20.0), 0.0, 0.0)
        s_attack = SensorSample(
            timestamp_us=100_000,
            camera_valid=True,
            imu_valid=True,
            reset=False,
            wrist_xyz=np.array((0.08, -0.03, 0.45)),
            wrist_quaternion_wxyz=tilted_q,
            bend=np.array((0.2, 0.90, 0.88, 0.2, 0.2)),
        )
        ctrl = s_attack
        for _ in range(10):
            out = mapper.update(s_attack, 0.02)
        self.assertTrue(out.fire_primary)
        self.assertTrue(out.fire_missile)
        self.assertFalse(out.shield_active)
        self.assertGreater(out.target_x, 0.35)
        self.assertGreater(out.bullet_angle_deg, 5.0)

        # 3. All 5 fingers open -> Shield active, weapons suppressed
        s_open = SensorSample(
            timestamp_us=300_000,
            camera_valid=True,
            imu_valid=True,
            reset=False,
            wrist_xyz=np.array((0.08, -0.03, 0.45)),
            wrist_quaternion_wxyz=neutral_q,
            bend=np.array((0.05, 0.05, 0.05, 0.05, 0.05)),
        )
        for _ in range(12):
            out = mapper.update(s_open, 0.02)
        self.assertTrue(out.shield_active)
        self.assertFalse(out.fire_primary)

        # 4. Camera lost (self-occlusion!) + 5-finger fist -> position held & ultimate triggers!
        held_x = out.target_x
        s_fist_occluded = SensorSample(
            timestamp_us=600_000,
            camera_valid=False,
            imu_valid=True,
            reset=False,
            wrist_xyz=np.array((-0.99, -0.99, 0.0)),  # bogus coordinates ignored when camera_valid=False
            wrist_quaternion_wxyz=neutral_q,
            bend=np.array((0.92, 0.95, 0.96, 0.94, 0.93)),
        )
        triggered = False
        for _ in range(12):
            out = mapper.update(s_fist_occluded, 0.02)
            if out.ultimate_trigger:
                triggered = True
        self.assertTrue(triggered)
        self.assertTrue(out.occlusion_hold_active)
        self.assertAlmostEqual(out.target_x, held_x, delta=0.15)

    def test_engine_combat_and_ultimate_clear(self) -> None:
        eng = ThunderFighterEngine(seed=7)
        mapper = GestureMapper()

        # Spawn enemy bullets and verify ultimate clears them all
        eng.bullets.append(Bullet(120.0, 200.0, 0.0, 150.0, friendly=False))
        eng.bullets.append(Bullet(240.0, 250.0, 0.0, 150.0, friendly=False))
        self.assertEqual(sum(1 for b in eng.bullets if not b.friendly), 2)

        ok = eng.trigger_ultimate(occluded=True)
        self.assertTrue(ok)
        self.assertEqual(sum(1 for b in eng.bullets if not b.friendly), 0)
        self.assertEqual(eng.bullets_cleared_by_ult, 2)

        # Run 120 simulation frames with showcase stream without errors
        for i in range(120):
            sample = build_showcase_sample(i / 60.0, reset=(i == 0))
            ctrl = mapper.update(sample, 1.0 / 60.0)
            eng.step(ctrl, 1.0 / 60.0)
        self.assertGreater(eng.time_s, 1.5)

    def test_real_board_stream_packet_compatibility(self) -> None:
        """Verify byte-for-byte compatibility with integration/software/ps/board_stream.py."""
        from pathlib import Path
        import sys

        root = Path(__file__).resolve().parents[2]
        sys.path.insert(0, str(root / "integration" / "software" / "ps"))
        import board_stream

        # Case 1: Cold-start uncalibrated board (camera_valid=False, single middle-finger channel)
        mapper = GestureMapper(use_board_mount_frame=True)
        raw_pkt_idle = board_stream.packet(
            sequence=0,
            timestamp_us=10_000,
            quaternion=(1.0, 0.0, 0.0, 0.0),
            bend=(0, 0, 0, 0, 0),
            position=(0.0, 0.0, 0.31),
            reset=True,
            camera_valid=False,
        )
        seq0, sample0 = decode_packet(raw_pkt_idle)
        self.assertEqual(seq0, 0)
        ctrl0 = mapper.update(sample0, 0.02)
        self.assertTrue(ctrl0.imu_steer_fallback)
        self.assertTrue(ctrl0.single_channel_strain)
        self.assertFalse(ctrl0.shield_active)  # Must NOT falsely drain shield in 1-finger mode!

        # Bend single finger on uncalibrated board -> fires primary + missile cleanly!
        raw_pkt_bend = board_stream.packet(
            sequence=1,
            timestamp_us=30_000,
            quaternion=(0.9848, 0.1736, 0.0, 0.0),
            bend=(0, 0, 3200, 0, 0),
            position=(0.0, 0.0, 0.31),
            reset=False,
            camera_valid=False,
        )
        _, sample1 = decode_packet(raw_pkt_bend)
        for _ in range(10):
            ctrl1 = mapper.update(sample1, 0.02)
        self.assertTrue(ctrl1.fire_primary)
        self.assertTrue(ctrl1.fire_missile)
        self.assertGreater(abs(ctrl1.target_x), 0.1)

    def test_vga60_joints_v1_json_protocol(self) -> None:
        """Verify compatibility with stereo-glove-handoff contracts/vga60_joints.md."""
        import json

        pkt_json = json.dumps({
            "kind": "vga60.joints.v1",
            "mode": "dual",
            "detector": "pl_rl",
            "seq": 10,
            "source_frame_id": 500,
            "capture_boundary_timestamp_us": 987654321,
            "status": "both",
            "degrees": {"index": 62.0, "middle": 75.0},
            "filtered_degrees": {"index": 60.0, "middle": 72.0},
            "xyz_mm": {
                "index": [[45.0, -20.0, 420.0], [46.0, -10.0, 415.0], [48.0, 0.0, 410.0]],
                "middle": [[25.0, -22.0, 422.0], [26.0, -12.0, 418.0], [28.0, -2.0, 412.0]],
            },
        })
        seq, sample = decode_vga_joints_packet(pkt_json)
        self.assertEqual(seq, 10)
        self.assertEqual(sample.source_kind, "vga60_joints")
        self.assertTrue(sample.camera_valid)
        self.assertAlmostEqual(float(sample.wrist_xyz[0]), 0.035, places=4)

        mapper = GestureMapper()
        for _ in range(10):
            ctrl = mapper.update(sample, 0.02)
        self.assertTrue(ctrl.fire_primary)
        self.assertTrue(ctrl.fire_missile)


if __name__ == "__main__":
    unittest.main()
