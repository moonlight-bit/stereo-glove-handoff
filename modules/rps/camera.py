"""J6 single-owner camera. Read PL support before arming the next pair."""

import ctypes as ct
import json
import sys
from contextlib import contextmanager
from pathlib import Path

import numpy as np


@contextmanager
def camera(bhn=False):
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
                n += 1
                hw.start_capture(v.SLOTS[n % len(v.SLOTS)])
                load(base + tok["base"] - v.BASE, buf.ctypes.data)
                hw.release_pair()
                mask = unpack(words) if bhn else None
                if bhn and count != int(mask[:, :80].sum()) + (
                    int(mask[:, 80:].sum()) << 16
                ):
                    raise RuntimeError("inconsistent PL mask")
                yield tok["frame_id"], tok["timestamp_us"], buf, mask

        yield pairs()
    finally:
        hw.close()
