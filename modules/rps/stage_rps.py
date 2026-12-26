"""Build a J6 RPS-only package from a full source checkout on the PC."""

import argparse
import sys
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


def build(output, model=None):
    sys.path.insert(0, str(ROOT / "modules/piano"))
    from stage_j6 import ARCHIVE, include

    release = {"README.txt": b"J6"}
    include(release, ARCHIVE)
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
    a = args.parse_args()
    build(a.output, a.model)
