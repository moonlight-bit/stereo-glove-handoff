"""Frame/config bank ownership for marker_display_buffered only."""
import time
from hls_display.display_control import encode_result

FRAME_BYTES=1280*720*2
DISPLAY_BASE=0x1e800000
BANK_STRIDE=0x200000


class DoubleBufferedDisplay:
    def __init__(self, hardware, registers, overlay=None, copy_mode='slice'):
        if copy_mode not in ('slice','view'):
            raise ValueError('Unknown framebuffer copy mode')
        self.copy_mode=copy_mode
        if overlay is None:
            from pynq import MMIO
            overlay=MMIO(0x43c30000,0x10000)
        self.hardware=hardware
        self.overlay=overlay
        self.registers=registers
        self.last_commit=None
        self.sequence=0

    def initialize(self):
        # Only valid on a newly loaded, idle display IP; never erase live buffers.
        if not self.overlay.read(0)&4:
            raise RuntimeError('Display must be idle before initialization')
        offset=DISPLAY_BASE-0x1e000000
        self.hardware.mem[offset:offset+FRAME_BYTES]=bytes(FRAME_BYTES)
        self.hardware.mem[offset+BANK_STRIDE:offset+BANK_STRIDE+FRAME_BYTES]=bytes(FRAME_BYTES)
        self.overlay.array[self.registers['boxes']//4:self.registers['boxes']//4+256]=0
        self.overlay.array[self.registers['text']//4:self.registers['text']//4+640]=0
        self.overlay.write(self.registers['frames'],DISPLAY_BASE)
        self.overlay.write(self.registers['frames']+4,0)
        self.overlay.write(self.registers['commit'],0)
        self.overlay.write(0,0x81)
        self.last_commit=0

    def attach_existing(self):
        # Caller must have exclusive control; preserve scanout and its active image.
        if self.overlay.read(self.registers['frames'])!=DISPLAY_BASE or self.overlay.read(self.registers['frames']+4)!=0:
            raise RuntimeError('Unexpected existing framebuffer base')
        commit=self.overlay.read(self.registers['commit'])
        if self.overlay.read(self.registers['acknowledged'])!=commit:
            raise RuntimeError('Existing display switch still pending')
        if not self.overlay.read(0)&0x80:
            raise RuntimeError('Existing display is not continuously running')
        self.last_commit=commit
        self.sequence=commit>>2

    def update(self, token, result):
        if token!=self.hardware.token:
            raise RuntimeError('Display copy requires active capture lease')
        if self.last_commit is None:
            raise RuntimeError('Display was not initialized')
        if self.overlay.read(self.registers['acknowledged'])!=self.last_commit:
            return dict(updated=False,reason='previous frame switch pending')
        encode_started=time.monotonic()
        boxes,text=encode_result(result)
        encode_ms=(time.monotonic()-encode_started)*1000
        bank=1-(self.last_commit&1)
        source=token['base']-0x1e000000
        destination=DISPLAY_BASE-0x1e000000+bank*BANK_STRIDE
        started=time.monotonic()
        # Image must be copied before publishing config/commit. Active bank stays immutable.
        intermediate_read_ms=None
        if self.copy_mode=='slice':
            pixels=self.hardware.mem[source:source+FRAME_BYTES]
            intermediate_read_ms=(time.monotonic()-started)*1000
            self.hardware.mem[destination:destination+FRAME_BYTES]=pixels
        else:
            with memoryview(self.hardware.mem) as view:
                view[destination:destination+FRAME_BYTES]=view[source:source+FRAME_BYTES]
        copied=time.monotonic()
        start=self.registers['boxes']//4+bank*128
        self.overlay.array[start:start+128]=boxes
        start=self.registers['text']//4+bank*320
        self.overlay.array[start:start+320]=text
        self.sequence+=1
        commit=(self.sequence<<2)|2|bank
        self.overlay.write(self.registers['commit'],commit)
        self.last_commit=commit
        finished=time.monotonic()
        return dict(updated=True,source_frame_id=token['frame_id'],commit=commit,
                    bank=bank,copy_submit_ms=(finished-started)*1000,
                    copy_ms=(copied-started)*1000,encode_ms=encode_ms,
                    intermediate_read_ms=intermediate_read_ms,
                    config_commit_ms=(finished-copied)*1000,copy_mode=self.copy_mode,
                    coherence='framebuffer and annotations latched by same commit')
