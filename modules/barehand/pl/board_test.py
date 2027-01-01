"""J6 + BHN1 validation. Run in the staged root after successful cold boot."""

import argparse
import ctypes as ct
import json
import sys
import time
from pathlib import Path

import numpy as np
from net import patches, predict

HERE = Path(__file__).resolve().parent


def unpack(words):
    """Hardware word 0 bit 0 corresponds to the upper left R tile."""
    bits = np.unpackbits(np.ascontiguousarray(words, dtype="<u4").view(np.uint8))
    return bits.reshape(-1, 8)[:, ::-1].reshape(60, 160).astype(bool)


def counts(mask):
    return int(mask[:, :80].sum()) | (int(mask[:, 80:].sum()) << 16)


def raw_pixels(hw, token, v):
    off = token["base"] - v.BASE
    return (
        np.frombuffer(hw.mem, dtype="<u2", offset=off, count=480 * 1280)
        .reshape(480, 1280)[::2, ::2]
        .copy()
    )


def make_reader(c):
    if c.read(0x80) != 0x42484E31:
        raise RuntimeError("BHN1 signature missing")
    # PYNQ 2.4 MMIO exposes a NumPy mapping. Python fallback is slower but exact.
    libpath = HERE / "bhn_read.so"
    array = getattr(c, "array", None)
    if (
        libpath.exists()
        and isinstance(array, np.ndarray)
        and array.dtype == np.uint32
        and array.nbytes >= 148
    ):
        lib = ct.CDLL(str(libpath))
        f = lib.bhn_read
        f.argtypes = [ct.c_void_p, ct.c_void_p]
        f.restype = None

        def read_into(dst):
            f(array.ctypes.data, dst.ctypes.data)

        return read_into, "native"

    def slow(dst):
        for j in range(300):
            c.write(0x8C, j)
            dst[j] = c.read(0x90)

    return slow, "python"


def fetch(hw, token, read, words):
    c = hw.control
    tag = c.read(0x84)
    if token["frame_id"] != tag:
        raise RuntimeError("neural result tag does not match camera token")
    count = c.read(0x88)
    read(words)
    if c.read(0x84) != tag:
        raise RuntimeError("neural result overwritten")
    return count


def run(a):
    sys.path.insert(0, str(Path.cwd() / "modules/vision/vivado/vga60/runtime"))
    import vga_driver as v

    cfg = json.loads(Path("handoff/calibration/glove_pclk5.json").read_text())
    weights = [
        np.asarray(z, dtype=np.int32)
        for z in json.loads((HERE / "weights.json").read_text())
    ]
    words = np.zeros(300, dtype=np.uint32)
    rows = []
    compared = 0
    clock = time.monotonic
    hw = v.open_hardware(cfg, pclk=True, hold_sof=False)
    try:
        if hw.control.read(0x58) != 10:
            raise RuntimeError("expected camera profile 5")
        read, method = make_reader(hw.control)
        for i in range(a.verify):
            hw.start_capture(v.SLOTS[i % len(v.SLOTS)])
            token = hw.acquire_pair()
            count = fetch(hw, token, read, words)
            image = raw_pixels(hw, token, v)
            hw.release_pair()
            actual = unpack(words)
            reference = predict(patches(image), weights)
            wrong = int(np.count_nonzero(actual != reference))
            print(
                "compare",
                i,
                token["frame_id"],
                count & 65535,
                count >> 16,
                "wrong",
                wrong,
                flush=True,
            )
            if wrong or counts(actual) != count:
                raise RuntimeError("CNN/reference mismatch")
            compared += actual.size
        start = clock()
        hw.start_capture(v.SLOTS[0])
        for i in range(a.frames):
            token = hw.acquire_pair()
            t = clock()
            count = fetch(hw, token, read, words)
            dt = clock() - t
            if i + 1 < a.frames:
                hw.start_capture(v.SLOTS[(i + 1) % len(v.SLOTS)])
            hw.release_pair()
            mask = unpack(words)
            if counts(mask) != count:
                raise RuntimeError("mask/population mismatch")
            rows.append(
                [
                    token["frame_id"],
                    token["timestamp_us"],
                    clock() - start,
                    1000 * dt,
                    count & 65535,
                    count >> 16,
                ]
            )
            if i and i % 500 == 0:
                print("frames", i, flush=True)
        if a.snapshot:
            # Standalone snapshot outside the throughput window. No inference re-use.
            hw.start_capture(v.SLOTS[0])
            token = hw.acquire_pair()
            count = fetch(hw, token, read, words)
            image = raw_pixels(hw, token, v)
            hw.release_pair()
            np.savez(
                a.snapshot,
                image=image,
                board_mask=unpack(words),
                frame_id=token["frame_id"],
            )
    finally:
        hw.close()
    gaps = 0
    for x, y in zip(rows, rows[1:]):  # noqa: RUF007 - PYNQ runs Python 3.6
        jump = (y[0] - x[0]) & 0xFFFFFFFF
        if not 0 < jump < 0x80000000 or y[1] <= x[1]:
            raise RuntimeError("bad frame order")
        gaps += jump - 1
    data = np.asarray(rows)
    result = {
        "frames": len(rows),
        "gaps": gaps,
        "eye_cells": 4800,
        "verify_bits": compared,
        "reader": method,
        "rx_hz": (len(rows) - 1) / (rows[-1][2] - rows[0][2]),
        "board_hz": (len(rows) - 1) * 1e6 / (rows[-1][1] - rows[0][1]),
        "read_ms_p50_p95": np.percentile(data[:, 3], [50, 95]).tolist(),
        "R_L_cells_p05_p50_p95": np.percentile(
            data[:, 4:], [5, 50, 95], axis=0
        ).tolist(),
    }
    print("BHN1_COMPLETE", json.dumps(result), flush=True)
    if a.output:
        Path(a.output).write_text(json.dumps({"result": result, "rows": rows}))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--frames", type=int, default=1200)
    p.add_argument("--verify", type=int, default=5)
    p.add_argument("--output")
    p.add_argument("--snapshot")
    args = p.parse_args()
    if args.frames < 2 or args.verify < 0:
        p.error("invalid frame count")
    run(args)
