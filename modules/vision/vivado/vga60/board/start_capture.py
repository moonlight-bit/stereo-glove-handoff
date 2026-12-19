"""Qualify a free-running VGA pair before arming DDR. Never bypass an active lease."""
import argparse
from profiles import select,input_counts
from bench import MMIO,PL,Path,hashlib,json,sample,time,main

def qualify(c,g,mode,seconds):
    cfg=mode<<1
    if c.read(0x58)!=cfg:
        return False
    start=time.monotonic()
    a=sample(g,c)
    for _ in range(int(seconds*10)):
        counts=input_counts(c,cfg)
        if any(row[1:]!=[614400,480] for row in counts):
            return False
        time.sleep(.098)
    b=sample(g,c)
    elapsed=time.monotonic()-start
    frames=(b['joined']-a['joined'])&65535
    vs=[(b[k]-a[k])&16383 for k in ('camera1','camera2')]
    pixels=(b['emitted']-a['emitted'])&0xffffffff
    expected=64.154 if mode==5 else 59.883
    print('profile',mode,'joined',frames,'eyes',vs,'pixel equivalents',pixels/614400,flush=True)
    return (a['flags']==b['flags']==12 and abs(frames-expected*elapsed)<1.2
            and all(abs(frames-v)<=1 for v in vs) and abs(pixels/614400-frames)<1.05
            and abs(((b['source']-a['source'])&0xffffffff)-frames)<=1)

if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('--frames',type=int,default=600)
    ap.add_argument('--profile',type=int,choices=[3,5],default=5)
    args=ap.parse_args()
    if args.frames<2:ap.error('at least two frames')
    assert Path(PL.bitfile_name).resolve()==Path('pl_stereo_native60.bit').resolve()
    assert hashlib.sha256(Path(PL.bitfile_name).read_bytes()).hexdigest()==json.loads(Path('verified.json').read_text())['files']['pl_stereo_native60.bit']
    c=MMIO(0x43c60000,4096)
    g=MMIO(0x41200000,4096)
    assert c.read(4)==0x630b and not c.read(12)&0x1f05 and not c.read(0x38) and not c.read(0x54)
    assert MMIO(0x43000000,4096).read(0x34)&1
    for mode in ([5,3] if args.profile==5 else [3]):
        for attempt in range(6):
            if attempt or c.read(0x58)!=mode<<1:
                select(mode)
            if qualify(c,g,mode,3):
                print('selected profile',mode,flush=True)
                main(args.frames)

                raise SystemExit(0)
    raise SystemExit('unstable inputs, DDR not armed')
