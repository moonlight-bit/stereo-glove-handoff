"""Build a J6 RPS-only package from a full source checkout on the PC."""

import argparse
import json
import sys
import tempfile
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FILES = [
    "arena.py",
    "audit.py",
    "benchmark.py",
    "camera.py",
    "duel.py",
    "enroll.py",
    "extract.c",
    "index.html",
    "learn.py",
    "test_rps.py",
    "vision.py",
    "README.md",
]
DRIVER = "modules/vision/vivado/vga60/runtime/vga_driver.py"


def checked_model(path):
    # Repack just the arrays, never blindly distribute an arbitrary NPZ.
    from io import BytesIO

    import numpy as np

    with np.load(path, allow_pickle=False) as m:
        if (
            set(m.files) != {"bhn", "examples", "radius", "version", "spread"}
            or bool(m["bhn"])
            or int(m["version"]) != 2
        ):
            raise ValueError("require a J6 template file")
        x = m["examples"]
        d = m["radius"]
        if (
            x.dtype != np.float32
            or x.shape not in ((2, 3, 15, 325), (2, 3, 30, 325))
            or not 0 < float(m["spread"]) < 9600
            or d.shape != (3,)
            or not np.isfinite(x).all()
            or not np.isfinite(d).all()
            or (d <= 0).any()
        ):
            raise ValueError("template format mismatch")
        blob = BytesIO()
        np.savez(
            blob, examples=x, radius=d, bhn=False, version=2, spread=float(m["spread"])
        )
        return blob.getvalue()


def verify_hw(build, sim):
    """Check matching stage, ingress test, PCLK, route hierarchy. stage_j6
    separately validates post-route timing, addresses and the bit/HWH pair.
    """
    sys.path.insert(0, str(HERE / "pl"))
    from prepare_rps import prepare

    if sim is None:
        raise ValueError("supply --rps1-sim with --rps1-build")
    with tempfile.TemporaryDirectory() as tmp:
        ref = Path(tmp) / "staged"
        prepare(ref)
        for file in ref.iterdir():
            if file.read_text() != (build / file.name).read_text():
                raise ValueError("Build input changed: " + file.name)
        for file in ("rps_mask.v", "marker_ingress_control_v2.v"):
            if (sim / file).read_text() != (ref / file).read_text():
                raise ValueError("Stale simulated RTL: " + file)
        if (sim / "tb_ingress.sv").read_text() != (
            HERE / "pl/tb_ingress.sv"
        ).read_text() or (sim / "marker_ddr_eye_reader_fifo.sv").read_text() != (
            HERE.parent / "vision/vivado/vga60/marker_ddr_eye_reader_fifo.sv"
        ).read_text():
            raise ValueError("Stale RPS1 simulation")
    checks = (sim / "xsim.log").read_text(errors="replace").splitlines()
    if (
        "RPS_INGRESS_SIM_PASS" not in checks
        or any("Fatal:" in s for s in checks)
        or sum(line.startswith("PASS ingress source ") for line in checks) != 4
    ):
        raise ValueError("Incomplete ingress simulation")
    lines = (build / "vivado.log").read_text(errors="replace").splitlines()
    if not {"DOUBLEBUFFER_BUILD_PASS", "PCLK_INPUTS_PASS"}.issubset(lines):
        raise ValueError("Missing implementation gates")
    ios = [s.split() for s in lines if s.startswith("IO_TIMING ")]
    expected = {
        (str(eye), port, kind)
        for eye in (1, 2)
        for kind in ("max", "min")
        for port in [f"camera{eye}_href"] + [f"camera{eye}_data[{i}]" for i in range(8)]
    }
    if (
        {(s[1], s[2], s[4]) for s in ios} != expected
        or len(ios) != 36
        or not all(s[3].startswith("ILOGIC") and float(s[-1]) >= 0 for s in ios)
    ):
        raise ValueError("Missing or negative PCLK paths")
    release = build / "project/release"
    if not any(
        "mask_tap" in s and "rps_mask" in s
        for s in (release / "hierarchy.rpt").read_text(errors="replace").splitlines()
    ):
        raise ValueError("RPS1 missing from final hierarchy")
    return release


def build(output, model=None, rps1_build=None, rps1_sim=None):
    sys.path.insert(0, str(ROOT / "modules/piano"))
    from stage_j6 import ARCHIVE, include

    release = {"README.txt": b"J6"}
    if rps1_sim and not rps1_build:
        raise ValueError("Missing RPS1 build")
    include(release, verify_hw(rps1_build, rps1_sim) if rps1_build else ARCHIVE)
    data = {
        "field1/" + key: val
        for key, val in release.items()
        if key.startswith("board/")
        or key in (DRIVER, "handoff/calibration/glove_pclk5.json")
    }
    for name in (
        "board/boot.py",
        DRIVER,
        "board/j6_pair.json",
        "handoff/calibration/glove_pclk5.json",
    ):
        if "field1/" + name not in data:
            raise ValueError("missing " + name)
    data.update({"modules/rps/" + name: (HERE / name).read_bytes() for name in FILES})
    for name in ("sender.py", "sample.c", "wire.py"):
        data["modules/barehand/" + name] = (
            HERE.parent / "barehand" / name
        ).read_bytes()
    data["contracts/rps_live.md"] = (ROOT / "contracts/rps_live.md").read_bytes()
    data["README.md"] = data["modules/rps/README.md"]
    if rps1_build:
        signature = {
            "signature": "RPS1",
            "pair": json.loads(release["board/j6_pair.json"]),
            "mask_sha256": sha256((HERE / "pl/rps_mask.v").read_bytes()).hexdigest(),
        }
        data["field1/board/rps1.json"] = json.dumps(signature, indent=2).encode()
        for name in (
            "modules/piano/j6.py",
            "modules/vision/software/ps/hdmi_helper.py",
        ):
            data["field1/" + name] = (ROOT / name).read_bytes()
        for name in ("board_run.py", "README.md", "warm_display.py", "rps_mask.v"):
            data["modules/rps/pl/" + name] = (HERE / "pl" / name).read_bytes()
        data["README.md"] = data["modules/rps/pl/README.md"]
    if model is not None:
        data["modules/rps/model.npz"] = checked_model(model)
    data["SHA256SUMS"] = "".join(
        sha256(data[key]).hexdigest() + "  " + key + "\n" for key in sorted(data)
    ).encode()
    with ZipFile(output, "x", ZIP_DEFLATED, compresslevel=8) as z:
        for key in sorted(data):
            z.writestr(key, data[key])
    with ZipFile(output) as z:
        if (
            z.testzip()
            or set(z.namelist()) != set(data)
            or any(z.read(f) != data[f] for f in data)
        ):
            raise ValueError("archive verification failed")
    print("verified", output, len(data), sha256(output.read_bytes()).hexdigest())
    print("staged driver", sha256(data["field1/" + DRIVER]).hexdigest())


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("output", type=Path)
    args.add_argument(
        "--model",
        type=Path,
        help="explicit opt-in for a personal calibration, local use only",
    )
    args.add_argument(
        "--rps1-build",
        type=Path,
        help="RPS1 staged project directory after full implementation",
    )
    args.add_argument("--rps1-sim", type=Path, help="Tested RPS1 simulation directory")
    a = args.parse_args()
    build(a.output, a.model, a.rps1_build, a.rps1_sim)
