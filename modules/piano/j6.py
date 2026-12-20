"""ACZ7015 J6. Park RGB565 MM2S on completed pages only. Never download a bitstream."""
from contextlib import contextmanager
import hashlib
import json
import mmap
import os
from pathlib import Path
import re
import sys
import time

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
BASE, PAGE = 0x1e800000, 0x200000
BANKS = [BASE + i*PAGE for i in range(4)]
AB30 = ('36eab7d29dafa7b303ed9decdb4f70ec6a88589f5b493f44c9ccaa4e297bf4f8',
        '29a57cca769fe66ae2298b9cea97cfcb94f560f360da78b8f59715849f7d4938')


class Pages:
    """Each page retains its own previous hand bounds and tile identities."""
    def __init__(self, buffers):
        self.buffers = buffers
        self.previous = [None]*4

    def paint(self, bank, view):
        dst = self.buffers[bank]
        last = self.previous[bank]
        if hasattr(view,'copy_page'):
            self.previous[bank] = view.copy_page(dst,last)
            return
        if last is None:
            dst[:] = view.pixels
        else:
            layers, old = last
            boxes = set(old + view.damage)
            for pos, tile in view.layers.items():
                if layers.get(pos) is not tile:
                    x, y = pos
                    h, w = tile.shape
                    boxes.add((x, y, x+w, y+h))
            for x, y, r, b in boxes:
                dst[y:b,x:r] = view.pixels[y:b,x:r]
        self.previous[bank] = view.layers.copy(), view.damage[:]


class Scanout:
    def __init__(self, vdma, status, pages, flush):
        self.v, self.status = vdma, status
        self.pages, self.flush = pages, flush
        reg = vdma.read(0x28)
        self.front = (reg >> 16) & 31
        if (self.front != reg & 31 or self.front >= 4 or vdma.read(0) & 7 != 1 or
                [vdma.read(i) for i in (0x50,0x54,0x58)] != [720,2560,2560] or
                [vdma.read(0x5c+4*i) for i in range(4)] != BANKS):
            raise RuntimeError('Not a stable parked 720p four-page scanout')
        self.pending = None
        self.retiring = {}
        self.flips = self.busy = 0
        self.since = time.monotonic()
        self.initial = self.health()

    def health(self):
        state = self.status.read(8)
        if not state >> 31 or self.v.read(4) & 0x8ff1:
            raise RuntimeError('J6 lost lock or MM2S halted/faulted')
        return self.status.read(0), state & 0x7fffffff

    def poll(self):
        v = self.v
        ctrl = v.read(0x28)
        current = (ctrl >> 16) & 31
        target = self.front if self.pending is None else self.pending
        if ctrl & 31 != target or current not in (self.front,target):
            raise RuntimeError('Another display owner changed the page')
        state = v.read(4)
        if state & 0x8ff1:
            raise RuntimeError('MM2S fault: '+hex(state))
        if state & 0x1000:
            v.write(4,0x1000)
            self.retiring = {k:n-1 for k,n in self.retiring.items() if n>1}
        if current != self.front:
            self.retiring[self.front] = 2
            self.front, self.pending = current, None
            self.flips += 1
            self.since = time.monotonic()
        if time.monotonic()-self.since > .5 and self.pending is not None:
            raise RuntimeError('J6 page switch timeout')

    def present(self, view):
        self.poll()
        # Allow a nearby vertical boundary without blocking on a whole scan.
        deadline = time.monotonic()+.0025
        while self.pending is not None and time.monotonic()<deadline:
            time.sleep(.00025)
            self.poll()
        # Source and pixel clocks have unrelated phase. It is safe to prepare a
        # third page while scanout is still acknowledging the previous request.
        bank = next((i for i in range(4) if i not in (self.front,self.pending)
                     and i not in self.retiring),None)
        if bank is None:
            self.busy += 1
            return
        self.pages.paint(bank,view)
        self.flush()
        if self.pending is not None:
            self.poll()
            if self.pending is not None:
                self.busy += 1
                return
        self.v.write(0x28,bank)
        self.pending = bank
        self.since = time.monotonic()

    def finish(self, elapsed):
        while self.pending is not None:
            self.poll()
            time.sleep(.001)
        under, errors = self.health()
        return dict(acknowledged=self.flips, busy=self.busy, flip_hz=round(self.flips/elapsed,2),
                    underflows=under-self.initial[0], format_errors=errors-self.initial[1])


def start(v, fb, hdmi):
    # cold.py set FCLK0 before loading the cameras. Enable only the I2C1 gate here.
    slcr = hdmi.MMIO(0xf8000000,4096)
    if slcr.read(0x170) != 0x200500:
        raise RuntimeError('Unexpected FCLK0')
    if not slcr.read(0x12c) & hdmi.I2C1_APER_CLOCK:
        slcr.write(8,0xdf0d)
        try:
            slcr.write(0x12c,slcr.read(0x12c) | hdmi.I2C1_APER_CLOCK)
        finally:
            slcr.write(4,0x767b)
    hdmi.rebind_i2c1()
    device, _ = hdmi.find_hdmi_i2c_device()
    tx = hdmi.Sii9022(device)
    try:
        tx.write(0xc7,0)
        time.sleep(.02)
        if tx.read(0x1b) in (0,255):
            raise RuntimeError('SIL9022A not responding')
        tx.configure_720p60()
    finally:
        tx.close()
    fb[0].fill(0)
    hdmi.flush_framebuffer(fb[0].base)
    v.write(0,4)
    deadline = time.monotonic()+2
    while v.read(0)&4:
        if time.monotonic()>deadline:
            raise RuntimeError('Display reset timeout')
        time.sleep(.001)
    v.write(4,0x7770)
    for i,addr in enumerate(BANKS):
        v.write(0x5c+4*i,addr)
    for reg,value in [(0x28,0),(0x58,2560),(0x54,2560),(0,0x10001),(0x50,720)]:
        v.write(reg,value)
    time.sleep(.25)


@contextmanager
def display(ab30=False):
    import fcntl
    from pynq import MMIO, PL
    sys.path.insert(0,str(ROOT/'modules/vision/software/ps'))
    import hdmi_helper as hdmi
    with open('/run/lock/piano-j6.lock','a') as owner:
        fcntl.flock(owner,fcntl.LOCK_EX|fcntl.LOCK_NB)
        bit = Path(PL.bitfile_name).resolve()
        expected = AB30
        if not ab30:
            if bit != ROOT/'board/pl_stereo_native60.bit':
                raise RuntimeError('First cold boot this J6 release')
            expected = json.loads((ROOT/'board/j6_pair.json').read_text())
        if [hashlib.sha256(p.read_bytes()).hexdigest() for p in (bit,bit.with_suffix('.hwh'))] != list(expected):
            raise RuntimeError('Wrong loaded bit/HWH for J6')
        ram = re.findall(r'([0-9a-f]+)-([0-9a-f]+)\s*:\s*System RAM',Path('/proc/iomem').read_text(),re.I)
        if not ram or not any(int(b,16) for _,b in ram) or any(
                int(a,16)<BASE+4*PAGE and int(b,16)>=BASE for a,b in ram):
            raise RuntimeError('Missing reserved DDR')
        if Path('/sys/class/fpga_manager/fpga0/state').read_text().strip() != 'operating':
            raise RuntimeError('FPGA is not operating')
        if ab30:
            sys.path.insert(0,str(bit.parent))
            from guard import check_board
            check_board(PL,False)
        if MMIO(0x43c60000,4096).read(4) != (0x600b if ab30 else 0x630b):
            raise RuntimeError('Ingress mismatch')
        v = MMIO(0x43010000,4096)
        if ab30 and (not v.read(0x34)&1 or not v.read(0)&1):
            raise RuntimeError('AB30 requires active parked display with halted writer')
        fd = os.open('/dev/mem',os.O_RDWR|os.O_SYNC)
        try:
            with mmap.mmap(fd,PAGE*4,offset=BASE) as mem:
                fb = [np.ndarray((720,1280),dtype='<u2',buffer=mem,offset=i*PAGE) for i in range(4)]
                if not v.read(0)&1:
                    if not v.read(4)&1:
                        raise RuntimeError('MM2S not idle')
                    start(v,fb,hdmi)
                time.sleep(.06)
                yield Scanout(v,MMIO(0x41210000,4096),Pages(fb),lambda:hdmi.flush_framebuffer(mem))
        finally:
            os.close(fd)
