"""ACZ7015 RPS1. Measure a live camera without storing images or touching
the bitstream. Run only from a verified deployment after a successful cold boot.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent


def quantiles(values):
    return [round(float(x), 3) for x in np.percentile(values, (50, 95, 100))]


def run(frames, mode, model_path):
    sys.path.insert(0, str(HERE.parent))
    from camera import camera, verify_image
    from vision import MaskComparator, Model, evidence

    verify_image(Path.cwd())
    verify = mode == "verify"
    pl = mode != "cpu"
    timing = {}
    model = Model(model_path, native=True)
    if model.bhn or model.version != 2:
        raise ValueError("Expected a J6 v2 template file")
    check = MaskComparator() if verify else None
    counts = [0] * 4
    durations = []
    total = []
    read = []
    capture_wait = []
    rearm = []
    intervals = []
    io = []
    first = first_host = last = last_stamp = None
    drops = 0
    with camera(rps1=pl, lazy=pl and not verify, timing=timing) as pairs:
        for i, (seq, stamp, pixels, mask) in enumerate(pairs):
            start = time.monotonic()
            if first is None:
                first = stamp
                first_host = timing["acquired"]
            else:
                step = (seq - last) & 0xFFFFFFFF
                if not 0 < step < 2**31 or stamp <= last_stamp:
                    raise RuntimeError("Camera ID or timestamp moved backwards")
                drops += step - 1
                intervals.append((stamp - last_stamp) / 1000)
            last = seq
            last_stamp = stamp
            if verify:
                check.verify(pixels, mask)
            label, score, boxes, binary = (
                model.from_pl(mask) if pl else model.detect(pixels)
            )
            evidence(boxes, binary)
            end = time.monotonic()
            if verify:
                cpu = model.detect(pixels)
                if (
                    label != cpu[0]
                    or abs(score - cpu[1]) > 0.0001
                    or not np.array_equal(binary, cpu[3])
                ):
                    raise RuntimeError(
                        f"RPS1 and CPU recognition disagree on frame {seq}"
                    )
            counts[label + 1] += 1
            read.append(timing["read_ms"])
            capture_wait.append(timing["capture_wait_ms"])
            rearm.append(timing["rearm_ms"])
            io.append((start - timing["acquired"]) * 1000)
            durations.append((end - start) * 1000)
            total.append((end - timing["acquired"]) * 1000)
            if i == 0:
                print(
                    "FIRST_PAIR", seq, stamp, "mask" if pl else "software", flush=True
                )
            if i + 1 >= frames:
                break
    result = {
        "mode": mode,
        "frames": frames,
        "source_gaps": drops,
        "pairs_hz": round((frames - 1) * 1e6 / (stamp - first), 3),
        "host_hz": round((frames - 1) / (end - first_host), 3),
        "span_s": round((stamp - first) / 1e6, 4),
        "labels": counts,
        "raw_bits_checked": 9600 * frames if verify else 0,
        "period_ms": quantiles(intervals),
        "read_ms": quantiles(read),
        "capture_wait_ms": quantiles(capture_wait),
        "rearm_ms": quantiles(rearm),
        "io_ms": quantiles(io),
        "vision_ms": quantiles(durations),
        "pipeline_ms": quantiles(total),
    }
    print("RESULT", json.dumps(result), flush=True)
    return result


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--frames", type=int, default=1200)
    p.add_argument("--mode", choices=("cpu", "pl", "verify"), required=True)
    p.add_argument("--model", type=Path, default=HERE.parent / "model.npz")
    args = p.parse_args()
    if args.frames < 2:
        p.error("at least two frames")
    run(args.frames, args.mode, args.model)
