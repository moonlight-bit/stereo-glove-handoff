"""Bit-exact NumPy reference. Only this file, weights and NumPy needed on ARM."""

import numpy as np

CHANNELS = 12


def patches(rgb565):
    h, w = rgb565.shape
    r = ((rgb565 >> 11).astype(np.int16) - 16) * 2
    g = ((rgb565 >> 5) & 63).astype(np.int16) - 32
    b = ((rgb565 & 31).astype(np.int16) - 16) * 2
    return (
        np.stack([r, g, b], axis=-1)
        .reshape(h // 4, 4, w // 4, 4, 3)
        .transpose(0, 2, 1, 3, 4)
        .reshape(h // 4, w // 4, 48)
    )


def predict(x, params):
    w, b, v, d = params
    h = np.maximum(0, x.astype(np.int32) @ w + b) >> 4
    return (h @ v + d[0]) >= 0


def write_rtl(params, path):
    w, b, v, d = params
    assert w.shape == (48, CHANNELS) and abs(w).max() <= 127 and abs(v).max() <= 127
    assert (32 * np.abs(w).sum(axis=0) + abs(b)).max() < 2**19
    assert 32767 * np.abs(v).sum() + abs(d[0]) < 2**31

    def lit(row):
        return f"{len(row) * 8}'h{bytes(int(x) & 255 for x in reversed(row)).hex()}"

    text = ["function [287:0] coeff; input [3:0] idx; begin case(idx)"]
    for i, chunk in enumerate(w.reshape(16, 3, CHANNELS)):
        text.append(f"  {i}:coeff={lit(chunk.T.flatten())};")
    text += [
        "endcase end endfunction",
        f"localparam [95:0] HEAD={lit(v)};",
        f"localparam signed [31:0] THRESH=32'h{int(d[0]) & 0xFFFFFFFF:08x};",
        "localparam [239:0] BIAS=240'h"
        + "".join(f"{int(x) & 0xFFFFF:05x}" for x in b[::-1])
        + ";",
    ]
    path.write_text("\n".join(text) + "\n")
