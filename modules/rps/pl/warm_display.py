"""Start a parked black 720p frame on the board's J6 output.
Only after cold boot of this exact RPS1 pair and before first camera use.
"""

import fcntl
import sys
import time
from pathlib import Path


def warm():
    root = Path.cwd()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    sys.path.insert(0, str(root / "modules/piano"))
    from camera import verify_image
    from j6 import display

    with open("/run/lock/vga60-markers.lock", "a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        verify_image(root)
        with display() as monitor:
            start = monitor.health()
            time.sleep(0.5)
            end = monitor.health()
            if start != end:
                raise RuntimeError("J6 underflow or format error during warmup")
            print("J6_READY", monitor.front, end, flush=True)


if __name__ == "__main__":
    warm()
