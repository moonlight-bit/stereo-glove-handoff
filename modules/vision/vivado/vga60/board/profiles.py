"""Switch test profile only while VDMA is idle and verify both DVP inputs."""
from bench import *

def input_counts(c,config):
    c.write(0x58,config|128)
    time.sleep(.002)
    vals=[]
    for addr in (0x60,0x68):
        v=c.read(addr)|(c.read(addr+4)<<32)
        vals.append([v>>30,(v>>10)&0xfffff,v&1023])
    c.write(0x58,config)
    return vals

def select(profile):
    assert Path(PL.bitfile_name).resolve()==Path('pl_stereo_native60.bit').resolve()
    c=MMIO(0x43c60000,4096)
    assert c.read(4)==0x630b and not c.read(12)&0x1f05 and not c.read(0x38) and not c.read(0x54)
    assert MMIO(0x43000000,4096).read(0x34)&1
    g=MMIO(0x41200000,4096)
    assert 0<=profile<=13 and (profile&7)<=5
    config=profile<<1
    c.write(0x58,c.read(0x58)|1)
    time.sleep(.005)
    c.write(0x58,config|1)
    time.sleep(.01)
    c.write(0x58,config)
    assert c.read(0x58)==config
    time.sleep(1.5)
    before=sample(g,c)
    start=time.monotonic()
    counts=input_counts(c,config)
    time.sleep(1)
    after=sample(g,c)
    dt=time.monotonic()-start
    hz=[round(((after[key]-before[key])&mask)/dt,2) for key,mask in
        [('camera1',16383),('camera2',16383),('joined',65535),('source',0xffffffff)]]
    print(json.dumps(dict(profile=profile,hz=hz,counts=counts,again=input_counts(c,config),end=after)),flush=True)

if __name__=='__main__':
    for p in sys.argv[1:]:select(int(p))
