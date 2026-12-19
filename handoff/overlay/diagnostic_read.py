from pynq import Overlay, Clocks, MMIO
import time
bit = '/home/xilinx/overlays/pl_stereo_hdmi/diagnostic_20261213/pl_stereo_compact_optimized.bit'
overlay = Overlay(bit)
Clocks.set_pl_clk(0, div0=5, div1=2)
regs = MMIO(0x43c60000, 0x1000)
print('loaded; read-only samples', flush=True)
for i in range(6):
    line = regs.read(0x64)
    state = (line >> 12) & 3
    state_name = ('wait_cam1', 'read_cam1', 'wait_cam2', 'read_cam2')[state]
    print('sample %d cam1=%08x cam2=%08x status=%08x erridx=%08x errmeta=%08x line_state=%s line_index=%d fifo1=%d fifo2=%d' % (
        i, regs.read(0x50), regs.read(0x54), regs.read(0x58),
        regs.read(0x5c), regs.read(0x60), state_name, line & 0xfff,
        regs.read(0x68), regs.read(0x6c)), flush=True)
    time.sleep(2)
