"""Preflight VGA AEC with no DDR writer. Run in the staged board directory."""
import fcntl
import hashlib
import json
import time
from pathlib import Path

import start_capture as sc
from pynq import PL, MMIO


def steady(c, g, v, mode, duration):
    cfg=mode<<1
    assert c.read(0x58)==cfg and not c.read(12)&0x1f05 and v.read(0x34)&1
    mask=16383
    def values():
        x=g.read(0)
        return [(x>>14)&mask,x&mask,g.read(8)&65535,c.read(0x70),x>>28]
    a=values()
    prev=a
    t0=time.monotonic()
    c.write(0x58,cfg|128)
    try:
        time.sleep(.003)
        assert c.read(0x58)==cfg|128
        count=0
        while time.monotonic()-t0<duration:
            cur=values()
            if cur[4]!=12 or any(((cur[k]-prev[k])&mask)>1 for k in (0,1)):
                print("unqualified flags or missed sample",cur,prev,flush=True)
                return False
            for i,addr in enumerate((0x60,0x68)):
                val=c.read(addr)
                if (val & 0x3fffffff) != (614400 << 10) + 480:
                    time.sleep(.0003)
                    val=c.read(addr)
                    if (val & 0x3fffffff) != (614400 << 10) + 480:
                        print("profile",mode,"eye",i+1,"bad DVP bytes",(val>>10)&0xfffff,"lines",val&1023,"time",round(time.monotonic()-t0,3),flush=True)
                        return False
            prev=cur
            time.sleep(.0019)
            count+=1
    finally:
        c.write(0x58,cfg)
    b=values()
    elapsed=time.monotonic()-t0
    delta=[(b[i]-a[i])&mask for i in range(4)]
    print('profile',mode,'DVP polls',count,'counts',delta,'rates',[round(d/elapsed,3) for d in delta], 'flags',b[4],flush=True)
    if max(delta)-min(delta)>1 or abs(delta[3]/elapsed-({5:64.154,3:59.883}[mode]))>.25:return False
    return sc.qualify(c,g,mode,3)


def main():
    if not __debug__:
        raise RuntimeError('Run without -O')
    assert Path(PL.bitfile_name).resolve() == Path('pl_stereo_native60.bit').resolve()
    for f, h in json.loads(Path('verified.json').read_text())['files'].items():
        assert hashlib.sha256(Path(f).read_bytes()).hexdigest() == h, f
    c, g, v = [MMIO(addr,4096) for addr in (0x43c60000,0x41200000,0x43000000)]
    assert c.read(0) == 0x4d495632 and c.read(4) == 0x630b
    assert not c.read(12)&0x1f05 and not c.read(0x38) and not c.read(0x54)
    assert v.read(0x34)&1 and not v.read(0x34)&0x8ff0
    for mode in (5, 3):
        for attempt in range(4):
            if attempt or c.read(0x58) != mode << 1:
                sc.select(mode)
            if steady(c, g, v, mode, 16):
                print('READY', mode, 'idle DMA', hex(v.read(0x34)), flush=True)
                return
    raise SystemExit('unqualified, no capture')


if __name__ == '__main__':
    with open('/run/lock/vga60-markers.lock', 'a') as owner:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        main()
