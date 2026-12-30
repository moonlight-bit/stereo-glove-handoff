"""Send live 100 Hz HAND v2 UDP packets showcasing all 4 Thunder Fighter gestures."""

from __future__ import annotations

import argparse
import socket
import time

from protocol import DEFAULT_PORT, build_showcase_sample, encode_packet


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1", help="目标主机 IP (默认: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"目标 UDP 端口 (默认: {DEFAULT_PORT})")
    parser.add_argument("--rate", type=float, default=100.0, help="发送帧率 Hz (默认: 100.0)")
    parser.add_argument("--seconds", type=float, default=30.0, help="发送时长秒数 (默认: 30.0)")
    args = parser.parse_args()

    if args.rate <= 0 or args.seconds <= 0:
        parser.error("rate and seconds must be positive")

    total = round(args.rate * args.seconds)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    start = time.perf_counter()
    deadline = start
    try:
        for seq in range(total):
            t = seq / args.rate
            sample = build_showcase_sample(t, reset=(seq == 0))
            payload = encode_packet(seq, sample)
            sock.sendto(payload, (args.host, args.port))
            deadline += 1.0 / args.rate
            sleep_s = deadline - time.perf_counter()
            if sleep_s > 0:
                time.sleep(sleep_s)
    finally:
        sock.close()

    actual = time.perf_counter() - start
    print(f"Sent {total} HAND v2 packets to {args.host}:{args.port} ({total / max(actual, 1e-6):.1f} Hz)")


if __name__ == "__main__":
    main()
