from pynq import MMIO
c = MMIO(0x43c60000, 0x1000)
v = MMIO(0x43000000, 0x1000)
g = MMIO(0x41200000, 0x1000)
print('id=%08x caps=%08x status=%08x detail=%08x pixels_sent=%08x cap_pixels=%08x capture_id=%08x' % (c.read(0), c.read(4), c.read(0x0c), c.read(0x2c), c.read(0x30), c.read(0x3c), c.read(0x34)))
print('first_error_index=%08x first_error_meta=%08x cam1=%08x cam2=%08x cam_status=%08x' % (c.read(0x5c), c.read(0x60), c.read(0x50), c.read(0x54), c.read(0x58)))
print('vdma_control=%08x vdma_status=%08x source_frames=%08x' % (v.read(0x30), v.read(0x34), g.read(8)))
