"""Board-side VGA60 calibration. One raw, leased pair per line 'grab' over SSH."""
import hashlib
import json
from pathlib import Path
import signal
import struct
import sys

BOARD = Path(__file__).resolve().parents[1] / 'board'
sys.path.insert(0, str(BOARD))
MAGIC = b'VGA6'


def capture():
    if not __debug__:
        raise RuntimeError('never run board tools with -O')
    from bench import Capture, SLOTS, PL, MMIO
    bit = Path(PL.bitfile_name).resolve()
    manifest = json.loads((BOARD/'verified.json').read_text())['files']
    if bit.name != 'pl_stereo_native60.bit' or any(
            hashlib.sha256(path.read_bytes()).hexdigest() != manifest[path.name]
            for path in (bit, bit.with_suffix('.hwh'))):
        raise RuntimeError('not the verified VGA60 overlay')
    if MMIO(0xf8000000, 4096).read(0x170) != 0x200500:
        raise RuntimeError('unexpected clock')
    c = MMIO(0x43c60000, 4096)
    g = MMIO(0x41200000, 4096)
    if (c.read(0) != 0x4d495632 or c.read(4) != 0x630b or c.read(0x38)
            or c.read(0x54) or c.read(0x58) not in (6, 10)):
        raise RuntimeError('controller busy or unqualified mode')
    mode = c.read(0x58) >> 1
    hw = Capture()
    stopping = [False]
    def stop(*args):
        stopping[0] = True
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, stop)
    try:
        for cmd in sys.stdin.buffer:
            if stopping[0] or cmd.strip() == b'stop':
                break
            if cmd.strip() != b'grab':
                continue
            if g.read(0) >> 28 != 12 or c.read(0x58) != mode << 1:
                raise RuntimeError('unstable inputs or changed profile')
            hw.start_capture(SLOTS[0])
            # The next frame is not needed until a new preview request.
            # Match the live driver and release SOF backpressure once armed.
            c.write(0x54, 0)
            token = hw.acquire_pair()
            try:
                if c.read(0x3c) != 614400 or g.read(0) >> 28 != 12:
                    raise RuntimeError('bad frame')
                pixels = hw.snapshot(token)
            finally:
                hw.release_pair()
            sys.stdout.buffer.write(struct.pack('<4sIIQ', MAGIC, mode, token['frame_id'],
                                                token['timestamp_us']))
            sys.stdout.buffer.write(pixels.tobytes())
            sys.stdout.buffer.flush()
    finally:
        if hw.pending is None and hw.token is None:
            hw.close()


if __name__ == '__main__':
    import fcntl
    with open('/run/lock/vga60-markers.lock', 'a') as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        capture()
