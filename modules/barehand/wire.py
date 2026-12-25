"""Network framing. One message per complete stereo pair, R | L."""

import socket
import struct
import time

import numpy as np

HEADER = struct.Struct("<4sIQI")


def readn(sock, count):
    buf = bytearray(count)
    view = memoryview(buf)
    while view:
        k = sock.recv_into(view)
        if not k:
            raise EOFError("sender stopped")
        view = view[k:]
    return buf


def receive(sock):
    magic, seq, us, step = HEADER.unpack(readn(sock, HEADER.size))
    if magic != b"BH01" or step not in (1, 2):
        raise ValueError("wrong stream")
    data = readn(sock, 1280 * 480 * 2 // (step * step))
    return (
        seq,
        us,
        step,
        np.frombuffer(data, np.uint8).reshape(480 // step, 1280 // step, 2),
    )


if __name__ == "__main__":
    import sys

    import cv2

    with socket.create_connection((sys.argv[1], 47128), timeout=15) as s:
        for i in range(int(sys.argv[2])):
            seq, us, step, buf = receive(s)
            if not i:
                first = seq
                start = us
                t = time.perf_counter()
        print(
            "rx",
            i + 1,
            "step",
            step,
            "gaps",
            seq - first - i,
            "capture Hz",
            i * 1e6 / (us - start),
            "rx Hz",
            i / (time.perf_counter() - t),
        )
        from pathlib import Path

        Path(sys.argv[3]).write_bytes(
            cv2.imencode(".png", cv2.cvtColor(buf, cv2.COLOR_BGR5652BGR))[1].tobytes()
        )
