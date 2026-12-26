"""Replay all throws through the live decision rules, using the cue clock."""

import argparse
from pathlib import Path

import numpy as np
from duel import Duel
from learn import load
from vision import Model


def analyze(take, model):
    rows, pixels, masks = load(take)
    net = Model(model)
    decisions = [
        net.detect(f, None if masks is None else masks[i])[:2]
        for i, f in enumerate(pixels)
    ]
    for turn in range(12):
        go = 4.5 + 2.6 * turn
        indices = np.flatnonzero((rows[:, 2] >= go - 0.7) & (rows[:, 2] < go + 1.58))
        if not len(indices):
            continue
        target = int(rows[indices[-1], 4])
        game = Duel()
        seq, stamp, sec = rows[indices[0], :3]
        ref = int(stamp + round((go - sec) * 1e6))
        game.prev = (int(seq) - 1, ref - game.GO)
        game.start()
        for i in indices:
            if game.update(int(rows[i, 0]), int(rows[i, 1]), *decisions[i]) == "result":
                break
        r = game.last_result
        if not r:
            print(turn + 1, "incomplete")
            continue
        print(
            turn + 1,
            "holdout" if turn >= 9 else "calibration",
            "cue",
            target,
            "lock",
            r["lock_ms"],
            "pred",
            r["predicted"],
            "read",
            r["human"],
            "outcome",
            r["winner"],
            r["reason"],
        )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("take", type=Path)
    p.add_argument("model", type=Path)
    a = p.parse_args()
    analyze(a.take, a.model)
