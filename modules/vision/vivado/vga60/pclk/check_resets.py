"""Board-only. Test repeated sensor resets with VDMA halted. Never arm DDR."""
import argparse
import contextlib
import fcntl
import hashlib
import io
import json
import time
from collections import Counter
from pathlib import Path

from pynq import MMIO, PL
from profiles import select
from bench import sample

# Mode, DVP clocks/frame, measured source frequency.
TIMINGS = {5: (1868352, 64.154), 3: (2001600, 59.883)}


def check_idle(c, v):
    if (c.read(0) != 0x4d495632 or c.read(4) != 0x630b or
            c.read(12) & 0x1f05 or c.read(0x38) or c.read(0x54)):
        raise RuntimeError('Controller busy, error or unsupported identifier')
    status = v.read(0x34)
    if not status & 1 or status & 0x8ff0:
        raise RuntimeError('VDMA not cleanly halted: %x' % status)


def counters(g, c):
    x = g.read(0)
    return [x >> 14 & 16383, x & 16383, g.read(8) & 65535, c.read(0x70), x >> 28]


def dvp(c, reg):
    value = c.read(reg) | (c.read(reg + 4) << 32)
    return (value >> 30, value >> 10 & 0xfffff, value & 1023)


def measure(c, g, v, mode, duration):
    check_idle(c, v)
    cfg = mode << 1
    if c.read(0x58) != cfg:
        raise RuntimeError('Wrong profile')
    clocks, hz = TIMINGS[mode & 7]
    expect = (clocks, 614400, 480)
    observed = [Counter(), Counter()]
    bad_flags = gaps = polls = 0
    c.write(0x58, cfg | 128)
    try:
        time.sleep(.003)
        if c.read(0x58) != cfg | 128:
            raise RuntimeError('DVP diagnostics unavailable')
        start = time.monotonic()
        prev = a = counters(g, c)
        while time.monotonic() - start < duration:
            b = counters(g, c)
            bad_flags += b[4] != 12
            gaps += any(((b[k] - prev[k]) & 16383) > 1 for k in (0, 1))
            for k, reg in enumerate((0x60, 0x68)):
                value = dvp(c, reg)
                if value != expect:  # Exclude an incoherent multi-word read.
                    time.sleep(.0002)
                    value = dvp(c, reg)
                observed[k][value] += 1
            prev = b
            polls += 1
            time.sleep(.002)
        b = counters(g, c)
        dt = time.monotonic() - start
    finally:
        c.write(0x58, cfg)
    check_idle(c, v)
    delta = [(b[k] - a[k]) & m for k, m in enumerate((16383, 16383, 65535, 0xffffffff))]
    bad = [polls - counter[expect] for counter in observed]
    ok = (not bad_flags and not gaps and not any(bad) and
          max(delta) - min(delta) <= 1 and abs(delta[3] - hz * dt) < 1.2 and
          sample(g, c)['flags'] == a[4] == b[4] == 12)
    return dict(profile=mode, seconds=round(dt, 5), polls=polls, bad_flags=bad_flags,
                poll_gaps=gaps, bad_polls=bad, counters=delta, inputs_ok=ok,
                frequent=[counter.most_common(4) for counter in observed])


def main():
    if not __debug__:
        raise RuntimeError('Do not disable assertions')
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('profiles', nargs='+', type=int, choices=[5, 3, 13, 11])
    parser.add_argument('--seconds', type=int, default=5, choices=range(2, 61))
    args = parser.parse_args()
    if args.profiles[-1] not in TIMINGS:
        parser.error('Finish the test on profile 5 or 3')
    if Path(PL.bitfile_name).resolve() != Path('pl_stereo_native60.bit').resolve():
        raise RuntimeError('Wrong loaded image')
    hashes = json.loads(Path('verified.json').read_text())['files']
    for f, h in hashes.items():
        if hashlib.sha256(Path(f).read_bytes()).hexdigest() != h:
            raise RuntimeError('Unexpected checksum for ' + f)
    if MMIO(0xf8000000,4096).read(0x170) != 0x200500:
        raise RuntimeError('Unexpected clock')
    c, g, v = [MMIO(x,4096) for x in (0x43c60000,0x41200000,0x43000000)]
    print(json.dumps(dict(bit=hashes['pl_stereo_native60.bit'])), flush=True)
    for mode in args.profiles:
        check_idle(c, v)
        with contextlib.redirect_stdout(io.StringIO()):
            select(mode)
        print(json.dumps(measure(c, g, v, mode, args.seconds)), flush=True)


if __name__ == '__main__':
    with open('/run/lock/vga60-markers.lock', 'a') as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
