"""J6 single-owner camera. Read PL support before arming the next pair."""

import ctypes as ct
import json
import sys
import time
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
        # Keep the GIL during this bounded MMIO burst (about 0.35 ms).
        # Waking a web thread here can cost the next frame boundary.
        fn = ct.PyDLL(str(Path(__file__).resolve().with_name("extract.so"))).read_rps1
        fn.argtypes = [ct.c_void_p, ct.c_void_p]
        fn.restype = None

        registers = array.ctypes.data

        def read(dst):
            fn(registers, dst.ctypes.data)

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


class MaskDecoder:
    """Words and mask live for one camera stream. Decode after rearm."""

    def __init__(self, words, library=None):
        if (
            words.dtype != np.uint32
            or words.shape != (300,)
            or not words.flags.c_contiguous
        ):
            raise ValueError("expected 300 consecutive uint32 words")
        self.words = words
        self.mask = np.empty((60, 160), np.bool_)
        self.decode = ct.CDLL(
            str(library or Path(__file__).resolve().with_name("extract.so"))
        ).unpack_rps1
        self.decode.argtypes = [ct.c_void_p, ct.c_void_p]
        self.decode.restype = ct.c_uint32
        self.inputs = words.ctypes.data, self.mask.ctypes.data

    def __call__(self, counts):
        if self.decode(*self.inputs) != counts:
            raise RuntimeError("RPS1 population mismatch")
        return self.mask


def verify_image(root):
    """Reject an unmatched release before opening the PL control mapping."""
    import hashlib

    from pynq import PL

    marker = json.loads((root / "board/rps1.json").read_text())
    bit = Path(PL.bitfile_name).resolve()
    if (
        marker.get("signature") != "RPS1"
        or bit != root / "board/pl_stereo_native60.bit"
    ):
        raise RuntimeError("Boot this RPS1 release from cold first")
    if [
        hashlib.sha256(p.read_bytes()).hexdigest()
        for p in (bit, bit.with_suffix(".hwh"))
    ] != marker["pair"]:
        raise RuntimeError("RPS1 pair mismatch")


@contextmanager
def camera(bhn=False, rps1=False, *, timing=None, lazy=False):
    if bhn and rps1:
        raise ValueError("BHN1 and RPS1 require different images")
    if lazy and not rps1:
        raise ValueError("Lazy preview requires RPS1")
    root = Path.cwd()
    if rps1:
        verify_image(root)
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
    decode = MaskDecoder(words) if rps1 else None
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

        def preview_loader(token):
            # The capture slot remains leased until the generator advances.
            # The next capture runs concurrently into a distinct slot.
            def pixels():
                if hw.closed or hw.token != token:
                    raise RuntimeError("Expired preview lease")
                load(base + token["base"] - v.BASE, buf.ctypes.data)
                return buf

            return pixels

        def pairs():
            n = 0
            armed = time.monotonic()
            hw.start_capture(v.SLOTS[0])
            while True:
                tok = hw.acquire_pair()
                acquired = time.monotonic()
                if bhn:
                    count = fetch(hw, tok, read, words)
                elif rps1:
                    count = read_checked(hw.control, tok["frame_id"], read, words)
                fetched = time.monotonic()
                n += 1
                hw.start_capture(v.SLOTS[n % len(v.SLOTS)])
                rearmed = time.monotonic()
                if not lazy:
                    load(base + tok["base"] - v.BASE, buf.ctypes.data)
                    hw.release_pair()
                mask = unpack(words) if bhn else None
                if rps1:
                    mask = decode(count)
                if bhn and count != int(mask[:, :80].sum()) + (
                    int(mask[:, 80:].sum()) << 16
                ):
                    raise RuntimeError("inconsistent PL mask")
                if timing is not None:
                    timing.update(
                        acquired=acquired,
                        capture_wait_ms=(acquired - armed) * 1000,
                        read_ms=(fetched - acquired) * 1000,
                        rearm_ms=(rearmed - acquired) * 1000,
                    )
                # fetched precedes start_capture of the NEXT buffer. The
                # actual accepted SOF falls between armed and acquired.
                armed = fetched
                pixels = preview_loader(tok) if lazy else buf
                yield tok["frame_id"], tok["timestamp_us"], pixels, mask
                if lazy:
                    hw.release_pair()

        yield pairs()
    finally:
        hw.close()
