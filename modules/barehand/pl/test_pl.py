"""Offline checks for the optional PL path. No PYNQ, cameras or hand data required."""

import ast
import io
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from audit import run as audit
from board_test import counts, fetch, make_reader, unpack
from net import patches, predict, write_rtl
from prepare import prepare
from probe import probe

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from wire import HEADER, receive


class Partial(io.BytesIO):
    def recv_into(self, buf):
        return self.readinto(buf[:213])


class Registers:
    def __init__(self, words):
        self.words = words
        self.index = 0
        self.tag = 37
        self.signature = 0x42484E31

    def read(self, addr):
        return {
            0x80: self.signature,
            0x84: self.tag,
            0x88: counts(unpack(self.words)),
            0x90: self.words[self.index],
        }[addr]

    def write(self, addr, index):
        assert addr == 0x8C
        self.index = index


class TestPL(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.params = [
            np.asarray(a, np.int32)
            for a in json.loads((HERE / "weights.json").read_text())
        ]
        cls.pixels = np.random.default_rng(35).integers(
            0, 65536, size=(240, 640), dtype="<u2"
        )
        cls.bits = predict(patches(cls.pixels), cls.params)
        cls.words = np.packbits(cls.bits.ravel(), bitorder="little").view("<u4")

    def test_build_inputs(self):
        self.assertEqual(sum(x.size for x in self.params), 601)
        with tempfile.TemporaryDirectory() as dirname:
            root = Path(dirname)
            vh = root / "gen.vh"
            write_rtl(self.params, vh)
            self.assertEqual(vh.read_text(), (HERE / "bh_weights.vh").read_text())
            staged = root / "build"
            prepare(staged)
            self.assertIn(vh.read_text(), (staged / "bh_cnn.v").read_text())
            self.assertIn(
                "bh_cnn neural(", (staged / "marker_ingress_control_v2.v").read_text()
            )
            self.assertIn("report_inputs.tcl", (staged / "finish.tcl").read_text())

    def test_patch_layout(self):
        image = np.zeros((4, 8), dtype=np.uint16)
        image[0, 0] = 0xF800
        image[0, 4] = 0x07E0
        image[3, 7] = 31
        z = patches(image)
        self.assertEqual(z.shape, (1, 2, 48))
        np.testing.assert_array_equal(z[0, 0, :3], [30, -32, -32])
        np.testing.assert_array_equal(z[0, 1, :3], [-32, 31, -32])
        np.testing.assert_array_equal(z[0, 1, -3:], [-32, -32, 30])

    def test_word_layout(self):
        w = np.zeros(300, np.uint32)
        w[0], w[2], w[-1] = 1, 1 << 16, 1 << 31
        m = unpack(w)
        self.assertEqual(counts(m), 0x20001)
        self.assertTrue(m[0, 0] and m[0, 80] and m[-1, -1])
        np.testing.assert_array_equal(unpack(self.words), self.bits)

    def test_read_guard(self):
        c = Registers(self.words)
        hw = SimpleNamespace(control=c)
        dest = np.empty(300, dtype=np.uint32)
        read, kind = make_reader(c)
        self.assertEqual(kind, "python")
        cfg = {"frame_id": 37}
        self.assertEqual(fetch(hw, cfg, read, dest), counts(self.bits))
        np.testing.assert_array_equal(dest, self.words)
        with self.assertRaisesRegex(RuntimeError, "tag"):
            fetch(hw, {"frame_id": 36}, read, dest)
        with self.assertRaisesRegex(RuntimeError, "overwritten"):
            fetch(hw, cfg, lambda _: setattr(c, "tag", 38), dest)
        c.signature = 0
        with self.assertRaisesRegex(RuntimeError, "signature"):
            make_reader(c)

    def test_wire(self):
        header = HEADER.pack(b"BN01", 921, 123456789, 2)
        raw = self.pixels.tobytes()
        packet = (
            header + struct.pack("<I", counts(self.bits)) + self.words.tobytes() + raw
        )
        src = Partial(packet + b"BH01" + header[4:] + raw)
        pair, mask = receive(src, cnn=True)
        self.assertEqual(pair[:3], (921, 123456789, 2))
        self.assertEqual(pair[3].tobytes(), raw)
        np.testing.assert_array_equal(mask, self.bits)
        self.assertEqual(receive(src)[3].tobytes(), raw)
        with self.assertRaisesRegex(ValueError, "wrong stream"):
            receive(Partial(packet))
        with self.assertRaisesRegex(ValueError, "population"):
            receive(
                Partial(
                    header + struct.pack("<I", counts(self.bits) ^ 1) + packet[24:]
                ),
                cnn=True,
            )
        with self.assertRaises(EOFError):
            receive(Partial(packet[:-1]), cnn=True)

    def test_probe(self):
        binary = (
            struct.pack("<I", counts(self.bits))
            + self.words.tobytes()
            + self.pixels.tobytes()
        )
        stream = b"".join(
            HEADER.pack(b"BN01", seq, 120000 + i * 15625, 2) + binary
            for i, seq in enumerate([0xFFFFFFFF, 0, 2])
        )
        result = probe(Partial(stream), 3, 2)
        self.assertEqual(result["gaps"], 1)
        self.assertEqual(result["board_hz"], 64.0)
        self.assertEqual(result["verify_bits"], 19200)

    def test_sidecar(self):
        with tempfile.TemporaryDirectory() as root:
            raw = Path(root) / "record.raw"
            bhn = raw.with_suffix(".bhn")
            raw.write_bytes(
                b"".join(
                    HEADER.pack(b"BH01", i, i * 15625, 2) + self.pixels.tobytes()
                    for i in range(2)
                )
            )
            maps = b"".join(
                HEADER.pack(b"BM01", i, i * 15625, 2) + self.words.tobytes()
                for i in range(2)
            )
            bhn.write_bytes(maps)
            self.assertEqual(audit(raw, None)["verify_bits"], 19200)
            bhn.write_bytes(maps[:-1] + bytes([maps[-1] ^ 1]))
            with self.assertRaisesRegex(ValueError, "PL differs"):
                audit(raw, None)
            bhn.write_bytes(b"BM01" + bytes([1]) + maps[5:])
            with self.assertRaisesRegex(ValueError, "mismatched"):
                audit(raw, None)

    def test_board_syntax(self):
        for p in [
            HERE / "net.py",
            HERE / "board_test.py",
            HERE.parent / "sender.py",
            HERE / "diagnose_boot.py",
        ]:
            ast.parse(p.read_text(), feature_version=(3, 6))


if __name__ == "__main__":
    unittest.main()
