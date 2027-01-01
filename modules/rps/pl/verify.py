"""Compare all camera frames with a raw RPS1 mask + software post-filter.
The mask comes from the independent OpenCV reference here, not the FPGA.
"""

import argparse
import sys
from pathlib import Path

import numpy as np
from simdata import reference


def compare(take, model, lib=None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from camera import unpack_rps
    from learn import entry_take, frames, load
    from vision import Model, Segment

    if not entry_take(take):
        raise ValueError("Use a recording collected with --entry")
    rows, pixels, masks = load(take)
    sw = Model(model)
    hw = Model(model)
    if sw.version != 2 or masks is not None or sw.bhn:
        raise ValueError("Requires a J6 entry model and J6 recording")
    if lib:
        hw.native = Segment(lib.resolve())
    check = (rows[:, 3] >= 9) & frames(rows, True)
    labels = []
    for i, buf in enumerate(pixels):
        sw_label, sw_score, _, expected = sw.detect(buf)
        words = reference(buf)
        raw = unpack_rps(words[1:], int(words[0]))
        hw_label, hw_score, _, actual = hw.from_pl(raw)
        if (
            sw_label != hw_label
            or abs(sw_score - hw_score) > 1e-4
            or not np.array_equal(expected, actual)
        ):
            raise ValueError(
                "post-filter or classification mismatch at index " + str(i)
            )
        if lib:
            label, score, _, mask = hw.detect(buf)
            if (
                label != sw_label
                or abs(score - sw_score) > 1e-4
                or not np.array_equal(expected, mask)
            ):
                raise ValueError("native J6 mismatch at index " + str(i))
        labels.append(sw_label)
    print(
        "reference + PS matched",
        len(labels),
        "pairs. Held-out stable frames:",
        np.count_nonzero(np.array(labels)[check] == rows[check, 4]),
        "/",
        int(check.sum()),
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("take", type=Path)
    p.add_argument("model", type=Path)
    p.add_argument(
        "--lib", type=Path, help="Desktop shared library built from extract.c"
    )
    args = p.parse_args()
    compare(args.take, args.model, args.lib)
