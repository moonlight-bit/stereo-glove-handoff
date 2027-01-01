"""Manual AB30 diagnostic, only on a cold, idle ACZ7015 with reserved DDR."""
import json
import mmap
import os
import sys
import time
import numpy as np


def main():
    from guard import BIT, ROOT as folder, check_board
    from pynq import PL, Bitstream, MMIO
    check_board(PL, cold=True)
    sys.path.insert(0, str(folder.parents[2]/'software/ps'))
    import hdmi_helper as hdmi
    ROOT = folder/'build'
    ROOT.mkdir(exist_ok=True)

    def stage(name):
        print(name, flush=True)
    stage('SET_PS_CLOCK_100MHZ')
    hdmi.set_fclk0_100mhz()
    stage('DOWNLOAD_AB30')
    Bitstream(str(BIT)).download()
    time.sleep(.2)
    stage('CHECK_ALWAYS_ON_CONTROL')
    control=MMIO(0x43c60000,4096)
    assert control.read(4)==0x600b
    # Keep recognition branch in reset and never access its AXI-Lite targets.
    stage('CONFIGURE_HDMI_TRANSMITTER')
    hdmi.rebind_i2c1();device,name=hdmi.find_hdmi_i2c_device();tx=hdmi.Sii9022(device)
    try:
     tx.write(0xc7,0);time.sleep(.02)
     chip=tx.read(0x1b);assert chip not in (0,255)
     tx.configure_720p60()
     transmitter={hex(r):hex(tx.read(r)) for r in (0x1b,0x1c,0x1a,0x3d)}
    finally:tx.close()
    stage('FILL_RESERVED_DISPLAY_BUFFER')
    base=0x1e800000
    fd=os.open('/dev/mem',os.O_RDWR|os.O_SYNC)
    fb=mmap.mmap(fd,0x200000,flags=mmap.MAP_SHARED,prot=mmap.PROT_READ|mmap.PROT_WRITE,offset=base)
    try:
     image=np.ndarray((720,1280),dtype='<u2',buffer=fb)
     colors=[0xffff,0xffe0,0x07ff,0x07e0,0xf81f,0xf800,0x001f,0]
     for i,color in enumerate(colors):image[:,i*160:(i+1)*160]=color
     image[480:,:]=0x1082
     # White rectangle and central dividing line make dimensions identifiable.
     image[0:4,:]=0xffff;image[476:480,:]=0xffff
     image[:480,638:642]=0xffff
     hdmi.flush_framebuffer(fb)
     del image
    finally:fb.close();os.close(fd)
    stage('START_DISPLAY_MM2S_ONLY')
    vdma=MMIO(0x43010000,4096)
    vdma.write(0,4);deadline=time.monotonic()+3
    while vdma.read(0)&4:
     assert time.monotonic()<deadline,'Display reset timeout'
     time.sleep(.001)
    vdma.write(4,0x7770)
    for i in range(4):vdma.write(0x5c+4*i,base)
    vdma.write(0x28,0);vdma.write(0x58,2560);vdma.write(0x54,2560)
    vdma.write(0,0x10001);vdma.write(0x50,720)
    time.sleep(1)
    stage('READ_DISPLAY_AND_CAMERA_GPIO')
    display=MMIO(0x41210000,4096);camera=MMIO(0x41200000,4096)
    samples=[]
    for i in range(6):
     raw=camera.read(0);status=display.read(8)
     row=dict(time=time.monotonic(),vsync1=(raw>>15)&0x7fff,vsync2=raw&0x7fff,
              init1=bool(raw>>31&1),init2=bool(raw>>30&1),stitched=camera.read(8),
              display_locked=bool(status>>31),display_format_errors=status&0x7fffffff,
              underflows=display.read(0),vdma_status=hex(vdma.read(4)))
     samples.append(row);print(json.dumps(row),flush=True)
     if i<5:time.sleep(1)
    a,b=samples[0],samples[-1];elapsed=b['time']-a['time']
    result=dict(status='COLOR_BARS_RUNNING_REQUIRES_VISUAL_CONFIRMATION',transmitter=transmitter,samples=samples,
     vsync1_hz=((b['vsync1']-a['vsync1'])&0x7fff)/elapsed,
     vsync2_hz=((b['vsync2']-a['vsync2'])&0x7fff)/elapsed,
     stitched_hz=((b['stitched']-a['stitched'])&0xffffffff)/elapsed)
    (ROOT/'hdmi_color_bars.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result),flush=True)


if __name__ == '__main__':
    main()
