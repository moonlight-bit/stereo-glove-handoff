"""Optional instrumented cold start. Run once from the staged board directory.
Uses the original cold.py with its device/ownership checks, plus extra settling.
"""

import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path

run_cold = """import sys, runpy, time
from pathlib import Path
def trace(frame,event,arg):
    if event=='line':
        code=lines[frame.f_lineno-1].strip()
        if code.startswith(('assert not Path(PL.bitfile_name)','s=MMIO','Bitstream(', 'time.sleep(3)', 'print(PL.bitfile_name')):
            print('COLD',frame.f_lineno,code,flush=True)
            if code.startswith('Bitstream('):time.sleep(2)
            if code.startswith('print(PL.bitfile_name'):
                print('fpga_manager operating; settling before first control read',flush=True)
                time.sleep(6)
    return trace
def filt(frame,event,arg):
    if frame.f_code.co_filename.endswith('cold.py') and frame.f_code.co_name=='<module>':return trace
lines=Path('cold.py').read_text().splitlines()
sys.settrace(filt)
runpy.run_path('cold.py',run_name='__main__')
"""


def boot():
    up = float(Path("/proc/uptime").read_text().split()[0])
    print("uptime", up, flush=True)
    time.sleep(max(0, 90 - up))
    subprocess.check_call(["sha256sum", "--quiet", "-c", "SHA256SUMS"], cwd="..")
    print("hashes OK. Starting unmodified cold.py", flush=True)
    subprocess.check_call([sys.executable, "-B", "-u", "-c", run_cold])
    print("COLD_SUCCESS", flush=True)
    from check_resets import check_idle, measure
    from pynq import MMIO, PL
    from start_capture import qualify, select

    if Path(PL.bitfile_name).resolve() != Path("pl_stereo_native60.bit").resolve():
        raise RuntimeError("PYNQ overlay mismatch")
    c, g, v = [MMIO(addr, 4096) for addr in (0x43C60000, 0x41200000, 0x43000000)]
    for attempt in range(3):
        print("checking ingress and capture VDMA idle", flush=True)
        check_idle(c, v)
        print("switching both sensors to 5", flush=True)
        select(5)
        report = measure(c, g, v, 5, 16)
        print(json.dumps(report), flush=True)
        if report["inputs_ok"] and qualify(c, g, 5, 3):
            check_idle(c, v)
            print("READY 5; VDMA halted", flush=True)
            break
    else:
        raise SystemExit("Profile 5 unstable, capture not started")


if __name__ == "__main__":
    if not __debug__ or Path.cwd().name != "board":
        raise RuntimeError("Run without -O from the staged board directory")
    sys.path.insert(0, str(Path.cwd()))
    with open("/run/lock/vga60-markers.lock", "a") as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        boot()
