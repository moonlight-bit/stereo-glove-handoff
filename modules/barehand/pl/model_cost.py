"""Count Conv2D, DWConv2D and dense MACs on the local TFLite graphs."""

import argparse
from collections import Counter
from zipfile import ZipFile

import numpy as np
import tflite as tf


def inspect(binary):
    m = tf.Model.GetRootAsModel(binary, 0)
    if m.SubgraphsLength() != 1:
        raise ValueError("expected one graph")
    g = m.Subgraphs(0)
    counts = Counter()
    work = Counter()
    codes = {v: k for k, v in vars(tf.BuiltinOperator).items() if isinstance(v, int)}

    def shape(i):
        return g.Tensors(i).ShapeAsNumpy().tolist()

    for i in range(g.OperatorsLength()):
        op = g.Operators(i)
        name = codes[m.OperatorCodes(op.OpcodeIndex()).BuiltinCode()]
        counts[name] += 1
        if name in ["CONV_2D", "DEPTHWISE_CONV_2D", "FULLY_CONNECTED"]:
            w = shape(op.Inputs(1))
            out = shape(op.Outputs(0))
            taps = w[1:3] if name == "DEPTHWISE_CONV_2D" else w[1:]
            work[name] += int(np.prod(out) * np.prod(taps))
    print(shape(g.Inputs(0)), counts, work)
    print(
        "MAC/inference",
        sum(work.values()),
        "GMAC/s at 2 views x 60 Hz",
        sum(work.values()) * 120 / 1e9,
    )


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("task")
    with ZipFile(p.parse_args().task) as z:
        for n in z.namelist():
            if n.endswith(".tflite"):
                print(n)
                inspect(z.read(n))
