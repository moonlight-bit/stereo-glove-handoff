"""Single-client J6 capture, no hot load. Run from staged release root."""

import argparse
import ctypes as ct
import json
import socket
import struct
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path.cwd() / "modules/vision/vivado/vga60/runtime"))
import vga_driver as v


def serve(a):
    step = a.step
    lib = ct.CDLL(str(Path(__file__).resolve().with_name("sample.so")))
    lib.extract565.argtypes = [ct.c_void_p, ct.c_void_p, ct.c_int]
    lib.extract565.restype = None
    data = bytearray(1280 * 480 * 2 // step**2)
    dest = ct.addressof(ct.c_char.from_buffer(data))
    cfg = json.loads(Path("handoff/calibration/glove_pclk5.json").read_text())
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind((a.bind, a.port))
        listener.listen(1)
        listener.settimeout(40)
        print("LISTEN", a.bind, a.port, flush=True)
        conn, addr = listener.accept()
    with conn:
        if addr[0] != a.peer:
            raise ValueError("unexpected peer")
        conn.settimeout(3)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        hw = v.open_hardware(cfg, pclk=True, hold_sof=False)
        n = gaps = 0
        copy = send = 0.0
        first = prev = last = None
        try:
            if hw.control.read(0x58) != 10:
                raise RuntimeError("expected camera profile 5")
            if a.cnn:
                import numpy as np
                from board_test import fetch, make_reader

                reader, method = make_reader(hw.control)
                words = np.empty(300, dtype="<u4")
                print("BHN1", method, flush=True)
            base = ct.addressof(ct.c_char.from_buffer(hw.mem))
            hw.start_capture(v.SLOTS[0])
            end = time.monotonic() + a.seconds
            while time.monotonic() < end:
                tok = hw.acquire_pair()
                seq, us = tok["frame_id"], tok["timestamp_us"]
                if prev is not None:
                    delta = (seq - prev) & 0xFFFFFFFF
                    if not 0 < delta < 2**31 or us <= last:
                        raise RuntimeError("source order")
                    gaps += delta - 1
                if first is None:
                    first = us
                prev, last = seq, us
                # Read the single-buffered map before arming another frame.
                if a.cnn:
                    count = fetch(hw, tok, reader, words)
                hw.start_capture(v.SLOTS[(n + 1) % len(v.SLOTS)])
                t = time.perf_counter()
                lib.extract565(base + tok["base"] - v.BASE, dest, step)
                copy += time.perf_counter() - t
                hw.release_pair()
                t = time.perf_counter()
                if a.cnn:
                    conn.sendall(
                        struct.pack("<4sIQII", b"BN01", seq, us, step, count)
                        + words.tobytes()
                    )
                else:
                    conn.sendall(struct.pack("<4sIQI", b"BH01", seq, us, step))
                conn.sendall(data)
                send += time.perf_counter() - t
                n += 1
                if a.frames and n >= a.frames:
                    break
        except (BrokenPipeError, ConnectionResetError, socket.timeout):  # noqa: UP041 - board Python 3.8
            print("peer closed")
        finally:
            hw.close()
            if n > 1:
                print(
                    "CLOSED",
                    n,
                    gaps,
                    "source delivered Hz",
                    round((n - 1) * 1e6 / (last - first), 2),
                    "copy/send ms",
                    round(copy * 1000 / n, 2),
                    round(send * 1000 / n, 2),
                    flush=True,
                )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--bind", default="192.168.137.99")
    p.add_argument("--peer", default="192.168.137.100")
    p.add_argument("--port", type=int, default=47128)
    p.add_argument("--frames", type=int, default=0)
    p.add_argument("--seconds", type=int, default=600)
    p.add_argument("--step", type=int, choices=(1, 2), default=2)
    p.add_argument(
        "--cnn", action="store_true", help="BHN1 overlay only, append the FPGA mask"
    )
    serve(p.parse_args())
