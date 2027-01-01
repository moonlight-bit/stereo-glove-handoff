"""Make a standalone, timing-checked J6 + BHN1 board tree without editing J6."""

import argparse
import json
import sys
import tempfile
from hashlib import sha256
from pathlib import Path

import numpy as np
from net import write_rtl
from prepare import prepare

SRC = Path(__file__).resolve().parent
ROOT = SRC.parents[2]
sys.path.insert(0, str(ROOT / "modules/piano"))
from stage_j6 import include


def package(build, sim, out, bus):
    release = build / "project/release"
    for log, flags in [
        (build / "vivado.log", ["PCLK_INPUTS_PASS", "DOUBLEBUFFER_BUILD_PASS"]),
        (sim / "xsim.log", ["BH_CNN_SIM_PASS"]),
        (bus / "xsim.log", ["BH_INGRESS_SIM_PASS"]),
    ]:
        s = log.read_text(errors="replace")
        if not all(f in s for f in flags) or "Fatal:" in s:
            raise ValueError("incomplete checks in " + str(log))
    params = [
        np.array(x, dtype=np.int32)
        for x in json.loads((SRC / "weights.json").read_text())
    ]
    with tempfile.TemporaryDirectory() as d:
        generated = Path(d) / "clean"
        prepare(generated)
        for file in generated.iterdir():
            if file.read_text() != (build / file.name).read_text():
                raise ValueError("stale build input " + file.name)
        tmp = Path(d) / "params.vh"
        write_rtl(params, tmp)
        if tmp.read_text() != (SRC / "bh_weights.vh").read_text():
            raise ValueError("constant mismatch")
        design = (
            (SRC / "bh_cnn.v")
            .read_text()
            .replace('`include "bh_weights.vh"', tmp.read_text())
        )
        if design != (build / "bh_cnn.v").read_text():
            raise ValueError("wrong training revision")
    data = {"README.txt": b"J6 + BHN1, experiment only. Cold boot required.\n"}
    include(data, release)
    for name in ("net.py", "board_test.py", "weights.json", "bhn_read.c"):
        data["bhn1/" + name] = (SRC / name).read_bytes()
    data["bhn1/sender.py"] = (SRC.parent / "sender.py").read_bytes()
    data["bhn1/sample.c"] = (SRC.parent / "sample.c").read_bytes()
    out.mkdir(parents=True, exist_ok=False)
    for name, b in data.items():
        dest = out / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b)
    (out / "SHA256SUMS").write_bytes(
        "".join(f"{sha256(data[n]).hexdigest()}  {n}\n" for n in sorted(data)).encode()
    )
    print("files", len(data), "J6/BHN1 pair", data["board/j6_pair.json"].decode())


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("build", type=Path)
    p.add_argument("sim", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--bus", required=True, type=Path)
    a = p.parse_args()
    package(a.build, a.sim, a.out, a.bus)
