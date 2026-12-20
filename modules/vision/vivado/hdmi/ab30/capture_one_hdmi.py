"""Single-frame snapshot on the already running AB30 colour-bars overlay."""
import json
import mmap
import os
import hashlib
import time
import numpy as np


def main():
    from guard import ROOT as folder, check_board
    from pynq import MMIO, PL
    check_board(PL, cold=False)
    ROOT = folder/'build'
    ROOT.mkdir(exist_ok=True)
    trace=open(str(ROOT/'capture_one_trace.jsonl'),'w',buffering=1)
    def stage(name,**fields):
     row=dict(stage=name,time=time.monotonic(),**fields)
     trace.write(json.dumps(row)+'\n');trace.flush();os.fsync(trace.fileno());print(json.dumps(row),flush=True)
    def wait(condition,name,timeout=3):
     deadline=time.monotonic()+timeout
     while not condition():
      if time.monotonic()>deadline:raise RuntimeError(name+' timeout')
      time.sleep(.001)
    control=MMIO(0x43c60000,4096);capture=MMIO(0x43000000,4096);display=MMIO(0x43010000,4096)
    assert control.read(4)==0x600b and control.read(12)&0xf01==0
    assert display.read(0)&1 and display.read(0x5c)==0x1e800000 and ((display.read(0x28)>>16)&31)==0, 'Expected colour bars on bank 0'
    assert control.read(0x38)==0,'Keep recognition branch held in reset'
    stage('CAPTURE_RESET_WRITE')
    capture.write(0x30,4)
    stage('CAPTURE_RESET_POLL')
    wait(lambda:not capture.read(0x30)&4,'capture reset')
    for reg,value in ((0x34,0x7770),(0xac,0x1e000000),(0xa4,2560),(0xa8,2560),(0x30,0x1003),(0xa0,480)):
     stage('CAPTURE_WRITE',offset=hex(reg),value=hex(value));capture.write(reg,value)
    stage('ARM_GATE')
    control.write(0x10,0x1e000000);control.write(0x34,1)
    stage('WAIT_COMPLETE')
    def complete():
     status=control.read(12);vdma=capture.read(0x34)
     if status&0x1004 or vdma&0xff0:raise RuntimeError('capture error controller=%x vdma=%x'%(status,vdma))
     return bool(status&0x400)
    wait(complete,'complete frame',3)
    stage('STOP_CAPTURE_AFTER_EOF',pixels=control.read(0x3c),vdma=hex(capture.read(0x34)))
    assert control.read(0x3c)==1280*480
    capture.write(0x30,capture.read(0x30)&~1)
    wait(lambda:bool(capture.read(0x34)&1),'capture halted')
    assert not capture.read(0x34)&0x8ff0
    control.write(8,16);assert control.read(12)&0x800
    frame_id=control.read(0x1c)
    stage('COPY_IMMUTABLE_FRAME_TO_BACK_BUFFER',frame_id=frame_id)
    fd=os.open('/dev/mem',os.O_RDWR|os.O_SYNC)
    mem=mmap.mmap(fd,0x1000000,flags=mmap.MAP_SHARED,prot=mmap.PROT_READ|mmap.PROT_WRITE,offset=0x1e000000)
    try:
     pixels=np.frombuffer(mem[:1280*480*2],dtype='<u2').reshape(480,1280)
     (ROOT/'capture_one.rgb565').write_bytes(pixels.tobytes())
     back=np.ndarray((720,1280),dtype='<u2',buffer=mem,offset=0xa00000)
     back[:480]=pixels;back[480:]=0x1082
     stats=dict(unique_colors=int(np.unique(pixels).size),min=int(pixels.min()),max=int(pixels.max()),sha256=hashlib.sha256(pixels.tobytes()).hexdigest())
     del back
    finally:mem.close();os.close(fd)
    stage('PARK_DISPLAY_BACK_BUFFER',statistics=stats)
    display.write(0x60,0x1ea00000)
    # VDMA latches updated frame-store addresses on the VSIZE write.
    display.write(0x50,720);display.write(0x28,1)
    wait(lambda:((display.read(0x28)>>16)&31)==1,'scanout acknowledgement')
    control.write(8,8)
    gpio=MMIO(0x41210000,4096);status=gpio.read(8)
    result=dict(status='CAMERA_SNAPSHOT_ON_HDMI_REQUIRES_VISUAL_CONFIRMATION',frame_id=frame_id,
     statistics=stats,display_status=hex(display.read(4)),underflows=gpio.read(0),locked=bool(status>>31),format_errors=status&0x7fffffff)
    (ROOT/'capture_one_hdmi.json').write_text(json.dumps(result,indent=2))
    stage('CAMERA_SNAPSHOT_ON_HDMI',result=result);trace.close()


if __name__ == '__main__':
    main()
