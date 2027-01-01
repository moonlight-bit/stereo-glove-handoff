"""AB30 capture/marker path only. The display reader uses different VDMA addresses."""
import mmap
import os
import time
import numpy as np
WIDTH, HEIGHT = 640, 480
BASE = 0x1e000000
INPUT = 0x400000
OUTPUT = 0x500000
RX_BYTES = 2048 * 40
COLORS = ('red', 'yellow', 'green', 'blue')

def validate_summary(summary,region_count):
    header=int(summary[0]);errors=header>>16
    if (header&65535)!=1 or int(summary[9])!=region_count or errors&~6 or (errors and region_count):
        raise RuntimeError('invalid summary/errors: '+str(summary.tolist()))
    return errors

SLOTS=(0x1e000000,0x1e200000,0x1e600000)

class DirectMarkerHardware:
    def __init__(self,thresholds):
        from pynq import MMIO
        self.control=MMIO(0x43c60000,0x1000)
        if self.control.read(0)!=0x4d495632 or self.control.read(4)!=0x600b:
            raise RuntimeError('V2 hardware ID/capability mismatch; use matching bit/hwh')
        if self.control.read(12)&0xf01:
            raise RuntimeError('V2 already active; stop its owner first')
        self.cfg=thresholds
        self.fd=os.open('/dev/mem',os.O_RDWR|os.O_SYNC)
        self.mem=mmap.mmap(self.fd,0x1000000,flags=mmap.MAP_SHARED,prot=mmap.PROT_READ|mmap.PROT_WRITE,offset=BASE)
        self.dma=MMIO(0x40400000,0x1000);self.ip=MMIO(0x43c20000,0x1000)
        self.capture=MMIO(0x43000000,0x1000)
        self.camera=MMIO(0x41200000,0x1000)
        self.control.write(0x38,0);self.control.write(0x38,1)
        # V2 DMA has S2MM only. Never access absent MM2S registers.
        self.dma.write(0x30,4);self.wait(lambda:not self.dma.read(0x30)&4,'result DMA reset')
        self.dma.write(0x30,1)
        for reg,value in [(0x20,WIDTH),(0x28,HEIGHT),(0x30,thresholds['min_area']),(0x38,thresholds['max_area'])]:self.ip.write(reg,value)
        self.pending=None;self.token=None

    @staticmethod
    def wait(condition,name,timeout=3):
        deadline=time.monotonic()+timeout
        while not condition():
            if time.monotonic()>deadline:raise RuntimeError(name+' timed out; preserve lease and reload safely')
            time.sleep(0.0001)

    def check(self):
        status=self.control.read(12)
        if status&0x1004:raise RuntimeError('V2 controller error status=%08x detail=%08x'%(status,self.control.read(0x2c)))
        return status

    def start_capture(self,base):
        if base not in SLOTS or self.pending is not None or (self.token and base==self.token['base']):
            raise ValueError('capture slot still owned or outside reserved whitelist')
        if self.check()&0x700:raise RuntimeError('previous capture not consumed')
        # Gate is closed. Reset VDMA before updating its single frame-store address.
        self.capture.write(0x30,4);self.wait(lambda:not self.capture.read(0x30)&4,'capture reset')
        self.capture.write(0x34,0x7770)
        self.capture.write(0xac,base);self.capture.write(0xa4,2560);self.capture.write(0xa8,2560)
        self.capture.write(0x30,0x1003);self.capture.write(0xa0,480)
        self.control.write(0x10,base);self.control.write(0x34,1);self.check()
        self.pending=base

    def acquire_pair(self):
        if self.token is not None or self.pending is None:raise RuntimeError('invalid lease transition')
        def complete():
            status=self.check();vdma=self.capture.read(0x34)
            if vdma&0x0ff0:raise RuntimeError('capture VDMA error %08x'%vdma)
            return bool(status&0x400)
        self.wait(complete,'complete video frame',25)
        # Gate has sent every pixel and is closed. Stop only after EOF, then
        # wait for VDMA to complete outstanding operations before granting lease.
        self.capture.write(0x30,self.capture.read(0x30)&~1)
        self.wait(lambda:bool(self.capture.read(0x34)&1),'capture writes halted')
        if self.capture.read(0x34)&0x8ff0:raise RuntimeError('capture error after halt')
        self.control.write(8,16);self.check()
        token=dict(base=self.control.read(0x28),frame_id=self.control.read(0x1c),
                   timestamp_us=self.control.read(0x20)|(self.control.read(0x24)<<32))
        if token['base']!=self.pending or not self.control.read(12)&0x800:raise RuntimeError('lease mismatch')
        self.pending=None;self.token=token
        return token

    def release_pair(self):
        if self.token is None or self.control.read(12)&1:raise RuntimeError('cannot release active reader')
        self.control.write(8,8);self.check();self.token=None

    def snapshot(self,token):
        if token!=self.token:raise RuntimeError('snapshot requires active lease')
        start=token['base']-BASE
        return np.frombuffer(self.mem[start:start+1280*480*2],dtype='<u2').reshape(480,1280)

    def eye(self,token,eye):
        if token!=self.token or eye not in ('L','R'):raise ValueError('invalid eye/lease')
        started=time.monotonic();sequence=token['frame_id'];timestamp=token['timestamp_us']
        for i,color in enumerate(COLORS):
            t=self.cfg[eye][color]
            self.ip.write(0x10+i*4,t['h_min']|t['h_max']<<8|t['s_min']<<16|t['v_min']<<24)
        self.ip.write(0x40,sequence);self.ip.write(0x48,timestamp&0xffffffff);self.ip.write(0x4c,timestamp>>32)
        self.dma.write(0x34,0x7000);self.dma.write(0x48,BASE+OUTPUT);self.dma.write(0x58,RX_BYTES)
        self.control.write(0x18,int(eye=='L'))
        hardware_start=time.monotonic();self.ip.write(0,1);self.control.write(8,1)
        def complete():
            status=self.check();rx=self.dma.read(0x34)
            if rx&0x770:raise RuntimeError('result DMA error %08x'%rx)
            return bool(status&2 and not status&1 and rx&0x1000)
        self.wait(complete,'direct marker transfer')
        self.wait(lambda:bool(self.ip.read(0)&4),'HLS idle')
        if self.control.read(0x30)!=WIDTH*HEIGHT:raise RuntimeError('reader pixel count mismatch')
        hardware_ms=(time.monotonic()-hardware_start)*1000
        received = self.dma.read(0x58)
        if not 40 <= received <= RX_BYTES or received % 40:
            raise RuntimeError('invalid result length %d' % received)
        words = np.frombuffer(self.mem[OUTPUT:OUTPUT+received], dtype='<u4').reshape(-1,10)
        summary = words[-1]
        errors=validate_summary(summary,len(words)-1)
        if int(summary[6])!=sequence or (int(summary[7])|int(summary[8])<<32)!=timestamp:
            raise RuntimeError('summary frame/timestamp mismatch')
        points = []
        for row in words[:-1]:
            w = [int(x) for x in row]
            color = (w[0]>>8)&255
            if w[0]&255 or w[0]>>16 or not 1 <= color <= 4 or w[6] != sequence or (w[7]|w[8]<<32) != timestamp or not w[1]:
                raise RuntimeError('invalid region packet')
            xmin,ymin = w[4]&65535,w[4]>>16
            xmax,ymax = w[5]&65535,w[5]>>16
            points.append(dict(color=COLORS[color-1],u=w[2]/w[1],v=w[3]/w[1],
                area_px=w[1],sum_x=w[2],sum_y=w[3],bbox=[xmin,ymin,xmax-xmin+1,ymax-ymin+1]))
        points.sort(key=lambda p:(COLORS.index(p['color']),p['u'],p['v']))
        counts = {}
        for p in points:
            counts[p['color']] = counts.get(p['color'],0)+1
            p['label'] = p['color']+str(counts[p['color']])
        return points, dict(input_stage_ms=0.0,hardware_dma_ms=hardware_ms,total_eye_ms=(time.monotonic()-started)*1000,
            errors=errors,total_runs=int(summary[1]),max_row_runs=int(summary[2]),allocated_labels=int(summary[3]),bytes=received)


    def close(self):
        self.mem.close()
        os.close(self.fd)
