"""Offline protocol regression. No PYNQ or /dev/mem access."""
import hashlib
import json
from pathlib import Path
import unittest
from unittest.mock import patch

if __package__:
    from . import vga_driver as v
else:
    import vga_driver as v


class Registers(dict):
    def __init__(self, values=()):
        super().__init__(values)
        self.log = []

    def read(self, addr):
        return self.get(addr, 0)

    def write(self, addr, value):
        self.log.append((addr, value))
        self[addr] = value


class VDMA(Registers):
    def write(self, addr, value):
        super().write(addr, value)
        if addr == 0x30:
            self[addr] &= ~4
            self[0x34] = int(not value & 1)
        if addr == 0x34:
            self[addr] = 1


class Memory:
    def __init__(self):
        self.reads = []
        self.result = b''
        self.closed = False

    def __getitem__(self, key):
        self.reads.append(key)
        if key.start == v.OUTPUT:
            return self.result
        return bytes(key.stop - key.start)

    def close(self):
        self.closed = True


class Ingress(Registers):
    def __init__(self):
        super().__init__({0: 0x4d495632, 4: 0x630b, 0x14: 2560, 0x58: 10, 0x24: 4})
        self.vdma, self.ip, self.dma = VDMA({0x34: 1}), Registers(), VDMA()
        self.memory = Memory()

    def write(self, addr, value):
        super().write(addr, value)
        if addr == 0x34:  # Frame arrives immediately for the test.
            self[0xc] = self.read(0xc) | 0x400
            self[0x3c] = 614400
        if addr == 8 and value == 16:
            if not self.vdma.read(0x34) & 1 or self.read(0xc) & 0xf01 != 0x400:
                raise AssertionError('Lease before VDMA halt or gate completion')
            self[0xc] = 0x800
            self[0x28] = self[0x10]
            self[0x1c] = self.read(0x1c) + 1
            self[0x20] = self[0x1c] * 15588
        if addr == 8 and value == 8:
            self[0xc] &= ~0x800
        if addr == 8 and value == 1:
            if self[0x38] != 1 or self[0xc] & 0x801 != 0x800:
                raise AssertionError('Reader started before enable or without lease')
            tag = self.ip[0x40], self.ip[0x48], self.ip[0x4c]
            eye = self[0x18]
            self.memory.result = (v.PACKET.pack(256 + eye * 512, 100, 1500, 2500, 10 | 20 << 16,
                                                20 | 30 << 16, *tag, 0) +
                                  v.PACKET.pack(1, 11, 1, 1, 0, 0, *tag, 1))
            self.dma[0x58] = len(self.memory.result)
            self.dma[0x34] = 0x1002
            self[0xc] |= 2
            self[0x30] = 307200
            self.ip[0] = 4


class TestDriver(unittest.TestCase):
    def setUp(self):
        cfg = {eye: {color: dict(h_min=160, h_max=10, s_min=80, v_min=70)
                     for color in v.COLORS} for eye in ('R', 'L')}
        cfg['R']['green']['s_min'] = 55
        cfg.update(min_area=28, max_area=2000)
        self.c = c = Ingress()
        self.camera = Registers({0: 0xc0000000, 8: 65535})
        self.hw = v.VgaHardware(cfg, c, c.vdma, self.camera, c.dma, c.ip, c.memory)
        self.hw._enable()

    def test_release_alignment(self):
        board = Path(__file__).resolve().parents[1] / 'board'
        manifest = json.loads((board / 'verified.json').read_text())['files']
        for ext, sha in [('bit', v.BIT_SHA), ('hwh', v.HWH_SHA)]:
            name = 'pl_stereo_native60.' + ext
            self.assertEqual(manifest[name], sha)
            self.assertEqual(hashlib.sha256((board / name).read_bytes()).hexdigest(), sha)
        for slot in v.SLOTS:
            self.assertLessEqual(slot + v.STRIDE * v.HEIGHT, v.BASE + v.OUTPUT)
        self.assertLessEqual(v.OUTPUT + v.RX_BYTES, v.SPAN)

    def test_pclk_pair_is_opt_in_and_cannot_be_mixed(self):
        base = Path(__file__).resolve().parents[1]
        pclk = base / 'pclk' / 'pl_stereo_native60.bit'
        self.assertEqual(hashlib.sha256(pclk.read_bytes()).hexdigest(), v.PCLK_SHA)
        self.assertEqual(hashlib.sha256(pclk.with_suffix('.hwh').read_bytes()).hexdigest(),
                         v.VERIFIED[v.PCLK_SHA])
        with self.assertRaisesRegex(RuntimeError, 'bit/HWH'):
            v._verify_deployment(pclk)
        with self.assertRaisesRegex(RuntimeError, 'bit/HWH'):
            v._verify_deployment(base / 'board' / pclk.name, pclk=True)

    def test_preflight(self):
        self.hw.close()
        def tick(_):
            self.camera[8] = 6
        with patch.object(v.time, 'sleep', tick):
            v._preflight(self.c, self.c.vdma, self.camera)
        for addr, bad in [(0xc, 0x800), (4, 0x20b), (0x54, 1), (0x38, 1), (0x58, 0)]:
            with patch.dict(self.c, {addr: bad}), self.assertRaises(RuntimeError):
                v._preflight(self.c, self.c.vdma, self.camera)

    def test_pipeline(self):
        h, c = self.hw, self.c
        h.start_capture(v.SLOTS[0])
        for i in range(3):
            token = h.acquire_pair()
            self.assertEqual(token['frame_id'], i + 1)
            if i != 2:
                h.start_capture(v.SLOTS[i + 1])
            self.assertEqual(c[0x54], 0)
            result = h.eyes(token)
            for eye, color in [('R', 'red'), ('L', 'green')]:
                rows, info = result[eye]
                self.assertEqual(rows[0]['label'], color + '1')
                self.assertEqual(rows[0]['bbox'], [10, 20, 11, 11])
                self.assertEqual((rows[0]['u'], rows[0]['v']), (15, 25))
                self.assertEqual(info['errors'], 0)
            h.release_pair()
        h.close()
        self.assertEqual(c.ip[0x20], 640)
        self.assertEqual(c.ip[0x28], 480)
        self.assertEqual(c.vdma[0xa0], 480)
        self.assertEqual(c.vdma[0xa8], 2560)
        self.assertEqual(sum(addr == 0x40 for addr, _ in c.ip.log), 3)
        self.assertEqual(sum(addr == 0x10 for addr, _ in c.ip.log), 1)
        self.assertEqual(sum(addr == 0x18 for addr, _ in c.ip.log), 6)
        self.assertEqual(c.dma.log.count((0x30, 4)), 1)
        self.assertEqual(c.memory.reads, [slice(v.OUTPUT, v.OUTPUT + 80)] * 6)
        self.assertEqual(c[0x38], 0)

    def test_free_running_rearm_never_holds_camera(self):
        h, c = self.hw, self.c
        h.hold_sof = False
        for slot in v.SLOTS:
            h.start_capture(slot)
            token = h.acquire_pair()
            self.assertEqual(token['base'], slot)
            h.eyes(token)
            h.release_pair()
        h.close()
        self.assertFalse(any(addr == 0x54 for addr, _ in c.log))
        self.assertEqual(c.log.count((0x34, 1)), len(v.SLOTS))
        self.assertEqual(c[0x38], 0)

    def test_single_eye_and_snapshot(self):
        h = self.hw
        h.start_capture(v.SLOTS[2])
        token = h.acquire_pair()
        rows, _ = h.eye(token, 'L')
        self.assertEqual(rows[0]['color'], 'green')
        self.assertEqual(h.snapshot(token).shape, (480, 1280))
        h.release_pair()
        with self.assertRaises(ValueError):
            h.snapshot(token)
        h.close()

    def test_interrupt_between_calls_drains_lease_and_pending_slot(self):
        h = self.hw
        h.start_capture(v.SLOTS[0])
        h.acquire_pair()
        h.start_capture(v.SLOTS[1])
        h.close()
        h.close()
        self.assertEqual(self.c.log.count((8, 8)), 2)
        self.assertEqual(self.c[0xc] & 0x1f05, 0)
        self.assertEqual(self.c[0x38], 0)
        self.assertTrue(self.c.memory.closed)

    def test_bad_vdma_preserves_failed_capture(self):
        self.hw.start_capture(v.SLOTS[1])
        self.c.vdma[0x34] |= 0x8000
        with self.assertRaises(RuntimeError):
            self.hw.acquire_pair()
        self.hw.close()
        self.assertNotIn((8, 16), self.c.log)
        self.assertNotIn((0x38, 0), self.c.log)

    def test_wrong_slot_rejected(self):
        with self.assertRaises(ValueError):
            self.hw.start_capture(v.BASE + v.OUTPUT)
        self.assertFalse(self.c.vdma.log)

    def test_overflow_not_reused(self):
        self.hw.start_capture(v.SLOTS[1])
        self.camera[0] |= 0x20000000
        with self.assertRaises(RuntimeError):
            self.hw.acquire_pair()
        self.hw.close()
        self.assertNotIn((8, 16), self.c.log)

    def test_dma_result_timeout_no_false_release(self):
        self.hw.start_capture(v.SLOTS[0])
        token = self.hw.acquire_pair()
        with patch.object(self.c.dma, 'read', return_value=2), \
             patch.object(v.time, 'monotonic', side_effect=[0., 0., 0., 3.]), \
             self.assertRaisesRegex(RuntimeError, 'timeout'):
            self.hw.eye(token, 'R')
        self.hw.close()
        self.assertNotIn((8, 8), self.c.log)
        self.assertNotIn((0x38, 0), self.c.log)

    def test_tag_mismatch_never_releases_lease(self):
        self.hw.start_capture(v.SLOTS[0])
        token = self.hw.acquire_pair()
        self.c.ip.write = lambda addr, value: dict.__setitem__(self.c.ip, addr, 0 if addr == 0x40 else value)
        with self.assertRaisesRegex(RuntimeError, 'tag'):
            self.hw.eyes(token)
        self.hw.close()
        self.assertNotIn((8, 8), self.c.log)
        self.assertEqual(self.c[0x38], 1)

    def test_packet_validation(self):
        token = dict(frame_id=8, timestamp_us=2)
        overflow = v.PACKET.pack(0x40001, 100, 10, 2047, 0, 0, 8, 2, 0, 0)
        self.assertEqual(v._decode(overflow, token, 0, 1)[1]['errors'], 4)
        summary = v.PACKET.pack(1, 100, 10, 1, 0, 0, 8, 2, 0, 1)
        for data in (b'', summary[:-1], summary, overflow + summary,
                     v.PACKET.pack(256, 5, 25, 25, 0, 10 | 480 << 16, 8, 2, 0, 0) + summary,
                     v.PACKET.pack(256, 5, 25, 25, 0, 10 | 10 << 16, 7, 2, 0, 0) + summary):
            with self.assertRaises(RuntimeError):
                v._decode(data, token, 0, 1)

    def test_invalid_hue_cannot_hang_hls(self):
        self.hw.cfg['R']['red']['h_min'] = 180
        with self.assertRaises(ValueError):
            v._thresholds(self.hw.cfg)


if __name__ == '__main__':
    unittest.main()
