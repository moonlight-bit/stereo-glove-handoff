"""Single-owner ACZ7015 VGA60 DDR -> PL glove_markers -> PS region tables.

Requires the already running, qualified native60 overlay. No download, clock
switch, or sensor reset. This module does not import the legacy board scripts:
they share unqualified module names with the 640x720 deployment.
"""
import functools
import hashlib
import mmap
import os
from pathlib import Path
import re
import struct
import time

import numpy as np

WIDTH, HEIGHT = 640, 480
STRIDE = 2 * WIDTH * 2
BASE, SPAN = 0x1e000000, 0x1000000
SLOTS = (BASE, BASE + 0x200000, BASE + 0x600000)
OUTPUT = 0x740000
PACKET = struct.Struct('<10I')
RX_BYTES = 2048 * PACKET.size
COLORS = ('red', 'yellow', 'green', 'blue')
BIT_SHA = '4300e758316a2f1bb88feb89e8d69a919d62105050035181ccd691dbfd24f02f'
HWH_SHA = '061394ea05eaf5658b9d90c75eede4452bd18fae136eb55a8713f95b6de60f9d'
PCLK_SHA = 'fb41121ab7c8ce2e6381530adef894d59e2fb7cebf81660d34bd15013be42ff9'
PCLK_HWH_SHA = '54aa9e0c609d72555cdd571969d6056cf1f1878de65b602f1ed68868670611df'
# Verify the exact release pair. Never mix old and new HWH files.
VERIFIED = {BIT_SHA: HWH_SHA, PCLK_SHA: PCLK_HWH_SHA}


def _thresholds(cfg):
    def field(value, limit=255):
        if type(value) is not int or not 0 <= value <= limit:
            raise ValueError('Invalid region threshold')
        return value
    words = {}
    for eye in ('R', 'L'):
        packed = []
        for color in COLORS:
            t = cfg[eye][color]
            packed.append(field(t['h_min'], 179) | field(t['h_max'], 179) << 8 |
                          field(t['s_min']) << 16 | field(t['v_min']) << 24)
        words[eye] = tuple(packed)
    if not (0 < field(cfg['min_area'], WIDTH * HEIGHT) <= field(cfg['max_area'], WIDTH * HEIGHT)):
        raise ValueError('Invalid area bounds')
    return words


def _decode(data, token, started, hardware_ms):
    """Check both summary and region tags. Never turn stale DMA data into markers."""
    if not PACKET.size <= len(data) <= RX_BYTES or len(data) % PACKET.size:
        raise RuntimeError('Invalid region data length')
    summary = PACKET.unpack_from(data, len(data) - PACKET.size)
    errors = summary[0] >> 16
    tag = token['frame_id'], token['timestamp_us'] & 0xffffffff, token['timestamp_us'] >> 32
    count = len(data) // PACKET.size - 1
    if (summary[0] & 0xffff != 1 or errors & ~6 or (errors and count) or
            summary[6:9] != tag or summary[9] != count):
        raise RuntimeError('Invalid PL summary or frame tag')
    points = []
    for i in range(count):
        header, area, sx, sy, lo, hi, seq, low, high, _ = PACKET.unpack_from(data, i * PACKET.size)
        x, y, xmax, ymax = lo & 65535, lo >> 16, hi & 65535, hi >> 16
        if (header not in (256, 512, 768, 1024) or (seq, low, high) != tag or
                not (x <= xmax < WIDTH and y <= ymax < HEIGHT) or
                not 0 < area <= (xmax - x + 1) * (ymax - y + 1) or
                not (x * area <= sx <= xmax * area and y * area <= sy <= ymax * area)):
            raise RuntimeError('Invalid PL region or frame tag')
        points.append(dict(color=COLORS[(header >> 8) - 1], u=sx / area, v=sy / area,
                           area_px=area, sum_x=sx, sum_y=sy, bbox=[x, y, xmax - x + 1, ymax - y + 1]))
    points.sort(key=lambda p: (COLORS.index(p['color']), p['u'], p['v']))
    counts = {}
    for p in points:
        c = p['color']
        counts[c] = counts.get(c, 0) + 1
        p['label'] = c + str(counts[c])
    return points, dict(input_stage_ms=0., hardware_dma_ms=hardware_ms,
                        total_eye_ms=(time.monotonic() - started) * 1000, errors=errors,
                        total_runs=summary[1], max_row_runs=summary[2],
                        allocated_labels=summary[3], bytes=len(data))


def _transaction(method):
    @functools.wraps(method)
    def guarded(self, *args):
        if self.closed or self.fault:
            raise RuntimeError('Hardware closed or faulted; inspect DMA and lease before restart')
        try:
            return method(self, *args)
        except BaseException:
            # Even SIGINT can interrupt a register transaction, before Python
            # bookkeeping reflects it. Do not force a reset or release on error.
            self.fault = True
            raise
    return guarded


def _wait(test, operation):
    deadline = time.monotonic() + 2
    while not test():
        if time.monotonic() >= deadline:
            raise RuntimeError(operation + ' timeout; preserve lease for diagnosis')
        time.sleep(.00005)


class VgaHardware:
    """Keep one immutable input slot while VDMA writes the next slot."""

    def __init__(self, cfg, control, capture, camera, dma, ip, mem, owner=None, hold_sof=True):
        self.control, self.capture, self.camera = control, capture, camera
        self.dma, self.ip, self.mem, self.owner = dma, ip, mem, owner
        self.pending = self.token = None
        self.hold_sof = hold_sof
        self.on_start = self.on_right = None
        self.fault = self.closed = False
        self.cfg, self.words = cfg, _thresholds(cfg)
        self._configured = (None,) * 4
        self._tagged = None

    @_transaction
    def _enable(self):
        # Marker HLS, bridge and S2MM are held in reset until this write.
        # Access only the ingress registers before verifying branch_enable.
        self.control.write(0x38, 1)
        if self.check() & 0xf01 or self.control.read(0x38) != 1:
            raise RuntimeError('Marker branch failed to enable')
        self.dma.write(0x30, 4)
        _wait(lambda: not self.dma.read(0x30) & 4, 'Result DMA reset')
        self.dma.write(0x30, 1)
        self.ip.write(0x20, WIDTH)
        self.ip.write(0x28, HEIGHT)
        self.ip.write(0x30, self.cfg['min_area'])
        self.ip.write(0x38, self.cfg['max_area'])

    def check(self):
        state = self.control.read(0xc)
        if state & 0x1004:
            raise RuntimeError('Ingress error status=%08x detail=%08x' % (state, self.control.read(0x2c)))
        return state

    @_transaction
    def start_capture(self, base):
        if (base not in SLOTS or self.pending is not None or
                (self.token is not None and self.token['base'] == base)):
            raise ValueError('Invalid slot or already owned')
        if self.check() & 0x700:
            raise RuntimeError('Previous capture not consumed')
        # J6 lets ingress discard unarmed SOFs. The OV5640s cannot pause
        # while Linux deschedules us between MMIO writes. If rearming runs
        # late, the gate waits for the next SOF and source_id shows a gap.
        # Preflight requires hold_next_sof=0 before either mode starts.
        if self.hold_sof:
            self.control.write(0x54, 1)
        v = self.capture
        v.write(0x30, 4)
        _wait(lambda: not v.read(0x30) & 4, 'VDMA reset')
        v.write(0x34, 0x7770)
        v.write(0xac, base)
        v.write(0xa4, STRIDE)
        v.write(0xa8, STRIDE)
        v.write(0x30, 0x1003)
        v.write(0xa0, HEIGHT)
        self.control.write(0x10, base)
        self.control.write(0x34, 1)
        if self.hold_sof:
            self.control.write(0x54, 0)
        self.check()
        self.pending = base

    @_transaction
    def acquire_pair(self):
        if self.token is not None or self.pending is None:
            raise RuntimeError('Invalid lease transition')
        v, c = self.capture, self.control

        def complete():
            state = self.check()
            if v.read(0x34) & 0x8ff0:
                raise RuntimeError('Capture VDMA error')
            return state & 0x400

        _wait(complete, 'Capture EOF')
        if c.read(0x3c) != 2 * WIDTH * HEIGHT or self.camera.read(0) >> 28 != 12:
            raise RuntimeError('Incomplete image or camera overflow')
        # Single-shot VDMA may not raise IOC (see INGRESS_HISTORY.md).
        # No new input after EOF; halt and check write completion before lease.
        v.write(0x30, v.read(0x30) & ~1)
        _wait(lambda: v.read(0x34) & 1, 'Capture halt')
        if v.read(0x34) & 0x8ff0:
            raise RuntimeError('Capture error after halt')
        c.write(8, 16)
        if self.check() & 0xf01 != 0x800 or c.read(0x28) != self.pending:
            raise RuntimeError('Lease mismatch')
        self.token = dict(base=self.pending, frame_id=c.read(0x1c),
                          timestamp_us=c.read(0x20) | c.read(0x24) << 32)
        self.pending = None
        return dict(self.token)

    def _begin(self, token, eye):
        if token != self.token or self.token is None or eye not in self.words:
            raise ValueError('Invalid eye or lease')
        started = time.monotonic()
        # Only green saturation normally differs between eyes. The three
        # frame tag registers are shared by both invocations for this lease.
        for i, value in enumerate(self.words[eye]):
            if value != self._configured[i]:
                self.ip.write(0x10 + 4 * i, value)
        self._configured = self.words[eye]
        if self._tagged is not self.token:
            self.ip.write(0x40, token['frame_id'])
            self.ip.write(0x48, token['timestamp_us'] & 0xffffffff)
            self.ip.write(0x4c, token['timestamp_us'] >> 32)
            self._tagged = self.token
        self.dma.write(0x34, 0x7000)
        self.dma.write(0x48, BASE + OUTPUT)
        self.dma.write(0x58, RX_BYTES)
        self.control.write(0x18, int(eye == 'L'))
        self.ip.write(0, 1)
        self.control.write(8, 1)
        return started, time.monotonic()

    def _finish(self, timing):
        def done():
            status, rx = self.check(), self.dma.read(0x34)
            if rx & 0x770:
                raise RuntimeError('Result DMA error %08x' % rx)
            return status & 2 and not status & 1 and rx & 0x1000

        _wait(done, 'PL marker read')
        _wait(lambda: self.ip.read(0) & 4, 'Marker HLS idle')
        if self.control.read(0x30) != WIDTH * HEIGHT:
            raise RuntimeError('Reader pixel count mismatch')
        elapsed = (time.monotonic() - timing[1]) * 1000
        size = self.dma.read(0x58)
        if not PACKET.size <= size <= RX_BYTES or size % PACKET.size:
            raise RuntimeError('Invalid region DMA length')
        # mmap slicing returns immutable bytes; the next DMA can reuse OUTPUT.
        return self.mem[OUTPUT:OUTPUT + size], timing[0], elapsed

    @_transaction
    def eye(self, token, eye):
        raw, started, elapsed = self._finish(self._begin(token, eye))
        return _decode(raw, token, started, elapsed)

    @_transaction
    def eyes(self, token):
        first = self._begin(token, 'R')
        if self.on_start:
            self.on_start()
        raw, started, elapsed = self._finish(first)
        second = self._begin(token, 'L')
        right = _decode(raw, token, started, elapsed)
        if self.on_right:
            self.on_right(right[0], right[1]['errors'])
        raw, started, elapsed = self._finish(second)
        return {'R': right, 'L': _decode(raw, token, started, elapsed)}

    def snapshot(self, token):
        if self.fault or self.closed or self.token is None or token != self.token:
            raise ValueError('Snapshot requires a valid lease')
        offset = self.token['base'] - BASE
        return np.frombuffer(self.mem[offset:offset + STRIDE * HEIGHT], '<u2').reshape(HEIGHT, WIDTH * 2)

    @_transaction
    def release_pair(self):
        if self.token is None or self.check() & 0x801 != 0x800:
            raise RuntimeError('No lease or PL reader active')
        self.control.write(8, 8)
        if self.check() & 0x800:
            raise RuntimeError('Release failed')
        self.token = None

    def close(self):
        if self.closed:
            return
        try:
            # For an orderly stop, consume any frame armed for the next loop.
            # On a fault keep the PL state for diagnosis, including its lease.
            if not self.fault:
                if self.token is not None:
                    self.release_pair()
                if self.pending is not None:
                    self.acquire_pair()
                    self.release_pair()
                if self.check() & 0xf01 or not self.capture.read(0x34) & 1:
                    raise RuntimeError('Hardware still busy; not resetting marker branch')
                self.control.write(0x38, 0)
                if self.control.read(0x38):
                    raise RuntimeError('Failed to put marker branch in reset')
        finally:
            self.closed = True
            self.mem.close()
            if self.owner is not None:
                self.owner.close()


def _verify_deployment(bit, pclk=False):
    digest = hashlib.sha256(bit.read_bytes()).hexdigest() if bit.is_file() else None
    hwh = bit.with_suffix('.hwh')
    if (digest != (PCLK_SHA if pclk else BIT_SHA) or not hwh.is_file() or
            hashlib.sha256(hwh.read_bytes()).hexdigest() != VERIFIED[digest]):
        raise RuntimeError('Expected the verified native60 bit/HWH pair')
    state = Path('/sys/class/fpga_manager/fpga0/state').read_text().strip()
    ram = re.findall(r'([0-9a-f]+)-([0-9a-f]+) : System RAM', Path('/proc/iomem').read_text())
    if (state != 'operating' or not ram or
            any(int(a, 16) < BASE + SPAN and int(b, 16) >= BASE for a, b in ram)):
        raise RuntimeError('FPGA not operating or DDR reservation missing')


def _preflight(control, capture, camera):
    if (control.read(0) != 0x4d495632 or control.read(4) != 0x630b or
            control.read(0x14) != STRIDE or control.read(0x58) not in (6, 10)):
        raise RuntimeError('Use matching VGA60 overlay and qualify sensor profile 5 or 3 first')
    if (control.read(0xc) & 0x1f05 or control.read(0x38) or control.read(0x54)
            or not capture.read(0x34) & 1):
        raise RuntimeError('Ingress busy, faulted or owned by another reader')
    start = camera.read(8)
    time.sleep(.12)
    if camera.read(0) >> 28 != 12 or not (camera.read(8) - start) & 0xffff:
        raise RuntimeError('Camera initialization, overflow or stall')


def open_hardware(thresholds, pclk=False, hold_sof=True):
    """Open only after board/start_capture.py has qualified the two cameras."""
    import fcntl
    from pynq import MMIO, PL

    _thresholds(thresholds)
    owner = open('/run/lock/vga60-markers.lock', 'a')
    mem = None
    try:
        fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
        _verify_deployment(Path(PL.bitfile_name), pclk=pclk)
        if MMIO(0xf8000000, 4096).read(0x170) != 0x200500:
            raise RuntimeError('Unexpected FCLK0')
        c, v, g = (MMIO(address, 4096) for address in (0x43c60000, 0x43000000, 0x41200000))
        _preflight(c, v, g)
        # Creating the mappings must not perform any read/write on the
        # held-in-reset marker peripherals. _enable releases reset first.
        dma, ip = MMIO(0x40400000, 4096), MMIO(0x43c20000, 4096)
        fd = os.open('/dev/mem', os.O_RDWR | os.O_SYNC)
        try:
            mem = mmap.mmap(fd, SPAN, flags=mmap.MAP_SHARED,
                            prot=mmap.PROT_READ | mmap.PROT_WRITE, offset=BASE)
        finally:
            os.close(fd)
        hw = VgaHardware(thresholds, c, v, g, dma, ip, mem, owner, hold_sof)
        hw._enable()
        return hw
    except BaseException:
        if mem is not None:
            mem.close()
        owner.close()
        raise
