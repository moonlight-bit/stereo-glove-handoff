"""J6 single-owner camera. Read PL support before arming the next pair."""

import ctypes as ct
import json
import sys
from contextlib import contextmanager
from pathlib import Path

import numpy as np


def rps_reader(control):
    # Call only after cold booting the matching RPS1 image. Never search
    # for devices or read the optional register bank on the ordinary J6.
    if control.read(0x80) != 0x52505331:
        raise RuntimeError("RPS1 signature missing")
    array = getattr(control, "array", None)
    if (
        isinstance(array, np.ndarray)
        and array.dtype == np.uint32
        and array.flags.c_contiguous
        and array.nbytes >= 148
    ):
        fn = ct.CDLL(str(Path(__file__).resolve().with_name("extract.so"))).read_rps1
        fn.argtypes = [ct.c_void_p, ct.c_void_p]
        fn.restype = None

        def read(dst):
            fn(array.ctypes.data, dst.ctypes.data)

        return read

    def slow(dst):
        for i in range(300):
            control.write(0x8C, i)
            dst[i] = control.read(0x90)

    return slow


def read_checked(control, frame_id, read, words):
    if (
        words.dtype != np.uint32
        or words.shape != (300,)
        or not words.flags.c_contiguous
        or not words.flags.writeable
    ):
        raise ValueError("expected writable 300-word RPS1 buffer")
    if control.read(0x84) != frame_id:
        raise RuntimeError("RPS1 frame ID mismatch")
    counts = control.read(0x88)
    read(words)
    if control.read(0x84) != frame_id:
        raise RuntimeError("RPS1 frame changed")
    return counts


def unpack_rps(words, counts):
    # NumPy on the board predates the bitorder option.
    bits = np.unpackbits(np.ascontiguousarray(words, dtype="<u4").view(np.uint8))
    mask = bits.reshape(-1, 8)[:, ::-1].reshape(60, 160).astype(bool)
    if counts != int(mask[:, :80].sum()) + (int(mask[:, 80:].sum()) << 16):
        raise RuntimeError("RPS1 population mismatch")
    return mask


@contextmanager
def camera(bhn=False, rps1=False):
    if bhn and rps1:
        raise ValueError("BHN1 and RPS1 require different images")
    root = Path.cwd()
    sys.path.insert(0, str(root / "modules/vision/vivado/vga60/runtime"))
    sys.path.insert(0, str(root / "bhn1"))
    if bhn:
        from board_test import fetch, make_reader, unpack
    import vga_driver as v

    cfg = json.loads((root / "handoff/calibration/glove_pclk5.json").read_text())
    load = ct.CDLL(str(Path(__file__).resolve().with_name("extract.so"))).decimate
    load.argtypes = [ct.c_void_p, ct.c_void_p]
    load.restype = None
    buf = np.empty((120, 320), np.uint16)
    words = np.empty(300, dtype=np.uint32)
    hw = v.open_hardware(cfg, pclk=True, hold_sof=False)
    try:
        if hw.control.read(0x58) != 10:
            raise RuntimeError("Require profile 5")
        if bhn:
            read, kind = make_reader(hw.control)
        elif rps1:
            read = rps_reader(hw.control)
            kind = "RPS1"
        else:
            kind = "J6"
        base = ct.addressof(ct.c_char.from_buffer(hw.mem))
        print("Camera", kind, flush=True)

        def pairs():
            n = 0
            hw.start_capture(v.SLOTS[0])
            while True:
                tok = hw.acquire_pair()
                if bhn:
                    count = fetch(hw, tok, read, words)
                elif rps1:
                    count = read_checked(hw.control, tok["frame_id"], read, words)
                n += 1
                hw.start_capture(v.SLOTS[n % len(v.SLOTS)])
                load(base + tok["base"] - v.BASE, buf.ctypes.data)
                hw.release_pair()
                mask = unpack(words) if bhn else None
                if rps1:
                    mask = unpack_rps(words, count)
                if bhn and count != int(mask[:, :80].sum()) + (
                    int(mask[:, 80:].sum()) << 16
                ):
                    raise RuntimeError("inconsistent PL mask")
                yield tok["frame_id"], tok["timestamp_us"], buf, mask

        yield pairs()
    finally:
        hw.close()
