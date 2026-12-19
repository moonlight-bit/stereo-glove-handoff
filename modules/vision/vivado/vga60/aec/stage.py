"""Assemble an isolated AEC preview deployment from one approved bit/HWH pair."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
VGA = HERE.parent
PAIR = ("pl_stereo_native60.bit", "pl_stereo_native60.hwh")


def checked(path, expected):
    data = path.read_bytes()
    if sha256(data).hexdigest() != expected:
        raise ValueError(f"Checksum mismatch in {path}")
    return data


def stage(dst, pclk=False):
    if dst.exists():
        raise FileExistsError(f"Use a new directory for the AEC build: {dst}")
    original = json.loads((VGA / "board/verified.json").read_text())["files"]
    image = VGA / "pclk" if pclk else HERE
    aec = json.loads((image / "verified.json").read_text())["files"]
    if set(aec) != set(original) or aec[PAIR[0]] == original[PAIR[0]]:
        raise ValueError("Expected a distinct AEC bitstream and all driver checksums")
    files = {}
    for name, digest in aec.items():
        if Path(name).name != name or (name not in PAIR and digest != original[name]):
            raise ValueError(f"Unexpected driver change: {name}")
        src = image if name in PAIR else VGA / "board"
        files["board/" + name] = checked(src / name, digest)
    files["board/verified.json"] = (image / "verified.json").read_bytes()
    if pclk:
        for name in ("check_resets.py", "boot.py"):
            files["board/" + name] = (image / name).read_bytes()
    files["board/qualify_aec.py"] = (HERE / "qualify_aec.py").read_bytes()
    files["calibration/grab_preview.py"] = (HERE / "grab_preview.py").read_bytes()
    dst.mkdir(parents=True)
    for name, data in files.items():
        path = dst / name
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as f:
            f.write(data)
    print("AEC capture only", dst, aec[PAIR[0]])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--pclk", action="store_true", help="Use the 120 MHz IOB-aligned release")
    args = parser.parse_args()
    stage(args.output, pclk=args.pclk)
