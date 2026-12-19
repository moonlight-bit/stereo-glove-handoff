"""Headless VGA60 test. No recognition or display DMA access."""
import hashlib,json,mmap,os,sys,time,zlib
from pathlib import Path
import numpy as np
from pynq import PL,MMIO
from run_direct_board import DirectMarkerHardware,BASE,SLOTS

class Capture(DirectMarkerHardware):
    def __init__(self):
        self.control=MMIO(0x43c60000,4096)
        assert self.control.read(4)==0x630b and not self.control.read(12)&0x1f05
        self.capture=MMIO(0x43000000,4096)
        assert self.capture.read(0x34)&1
        self.fd=os.open('/dev/mem',os.O_RDWR|os.O_SYNC)
        self.mem=mmap.mmap(self.fd,0x1000000,flags=mmap.MAP_SHARED,prot=mmap.PROT_READ|mmap.PROT_WRITE,offset=BASE)
        self.pending=self.token=None

def sample(g,c):
    x,y=g.read(0),g.read(8)
    a,b,d,e,f=[c.read(i) for i in range(0x60,0x74,4)]
    return dict(camera1=x>>14&16383,camera2=x&16383,flags=x>>28,joined=y&65535,
                queue=[d>>14,d&16383],row=[b&511,a>>22&511],col=[b>>19&1023,b>>9&1023],
                state=a>>9&7,signals=hex(a&511),emitted=e,source=f,ctrl=hex(c.read(12)))

def main(n):
    assert Path(PL.bitfile_name).resolve()==Path('pl_stereo_native60.bit').resolve()
    assert MMIO(0xf8000000,4096).read(0x170)==0x200500
    c=MMIO(0x43c60000,4096)
    assert c.read(4)==0x630b
    g=MMIO(0x41200000,4096)
    first=sample(g,c)
    print(first,flush=True)
    time.sleep(.5)
    second=sample(g,c)
    print(second,flush=True)
    if not n:return
    assert second['flags']==12 and (second['joined']-first['joined'])&65535>0
    hw=Capture()
    rows=[]
    try:
        hw.start_capture(SLOTS[0])
        for i in range(n):
            token=hw.acquire_pair()
            end=time.monotonic()
            if i+1<n:hw.start_capture(SLOTS[(i+1)%3])
            else:c.write(0x54,0)
            assert c.read(0x3c)==614400
            # Non-contiguous samples from top, middle and bottom of each eye.
            base=token['base']-BASE
            def fingerprint(offset):
                return zlib.crc32(b''.join(hw.mem[p:p+128] for p in
                    (base+2560*y+offset+576 for y in (0,80,160,240,320,400,479))))
            x=g.read(0)
            rows.append((end,token['frame_id'],token['timestamp_us'],x>>14&16383,x&16383,
                         g.read(8)&65535,fingerprint(0),fingerprint(1280),x>>28))
            if i+1==n:
                image=hw.snapshot(token)
            hw.release_pair()
        elapsed=rows[-1][0]-rows[0][0]
        def diff(j,mask):
            return [(b[j]-a[j])&mask for a,b in zip(rows,rows[1:])]
        seq=diff(1,0xffffffff)
        summary=dict(frames=n,ddr_hz=(n-1)/elapsed,pl_hz=(n-1)*1e6/(rows[-1][2]-rows[0][2]),
                     vsync_hz=[sum(diff(j,16383))/elapsed for j in (3,4)],
                     joined_hz=sum(diff(5,65535))/elapsed,missing=sum(max(0,x-1) for x in seq),
                     duplicates=seq.count(0),bad_flags=sum(r[8]!=12 for r in rows),
                     identical_samples=[diff(j,0xffffffff).count(0) for j in (6,7)],
                     distinct_samples=[len(set(r[j] for r in rows)) for j in (6,7)],
                     pl_interval_us=np.percentile(diff(2,0xffffffffffffffff),[0,50,95,100]).tolist(),
                     bit_sha256=hashlib.sha256(Path(PL.bitfile_name).read_bytes()).hexdigest())
        summary['profile']=c.read(0x58)>>1
        summary['eye_stats']=[]
        for eye in np.hsplit(image,2):
            stats=dict(nonconstant_rows=int(np.count_nonzero(np.ptp(eye,axis=1))),
                       distinct_colors=int(len(np.unique(eye))))
            for label,raw in [('native',eye),('swap',eye.byteswap())]:
                green=((raw>>5)&63).astype('float32')
                stats[label]=[float(np.mean(green)),float(np.std(green)),
                              float(np.mean(np.abs(np.diff(green,axis=0)))),
                              float(np.mean(np.abs(np.diff(green,axis=1))))]
            summary['eye_stats'].append(stats)
        print(json.dumps(summary),flush=True)
        Path('result_{}.json'.format(n)).write_text(json.dumps(dict(summary=summary,rows=rows)))
    finally:
        hw.close()
        print(sample(g,c),flush=True)

if __name__=='__main__':
    main(int(sys.argv[1]))
