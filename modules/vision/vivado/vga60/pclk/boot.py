"""Cold load only. Verify stable profile 5 with VDMA halted, no hot reconfiguration."""
import fcntl
import json
import subprocess
import sys
import time
from pathlib import Path


def cold_start():
    if not __debug__:
        raise RuntimeError('Run without -O')
    if Path.cwd().resolve() != Path(__file__).resolve().parent:
        raise RuntimeError('Run from the staged board directory')
    # The board lost network during a load started early in Linux boot.
    # Reproduce the successful slower path. This is a conservative start
    # time for this board, not a measured minimum or a guaranteed fix.
    uptime = float(Path('/proc/uptime').read_text().split()[0])
    delay = max(0, 80 - uptime)
    print('uptime %.1f s, waiting %.1f s before cold load' % (uptime, delay), flush=True)
    time.sleep(delay)
    subprocess.check_call([sys.executable, '-B', '-u', 'cold.py'])
    # Import PYNQ only after the cold loader has completed.
    from pynq import PL, MMIO
    from check_resets import check_idle, measure
    from start_capture import select, qualify
    if Path(PL.bitfile_name).resolve() != Path('pl_stereo_native60.bit').resolve():
        raise RuntimeError('PYNQ overlay mismatch')
    c, g, v = [MMIO(addr, 4096) for addr in (0x43c60000,0x41200000,0x43000000)]
    # Profile 0 can fill both FIFOs before the first complete pair.
    # Reset both sensors while selecting 5. Never use profile 0 for DDR.
    for attempt in range(3):
        check_idle(c, v)
        select(5)
        report = measure(c, g, v, 5, 16)
        print(json.dumps(report), flush=True)
        if report['inputs_ok'] and qualify(c, g, 5, 3):
            check_idle(c, v)
            print('READY 5; VDMA halted', flush=True)
            return
    raise SystemExit('Profile 5 unstable, capture not started')


if __name__ == '__main__':
    with open('/run/lock/vga60-markers.lock', 'a') as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        cold_start()
