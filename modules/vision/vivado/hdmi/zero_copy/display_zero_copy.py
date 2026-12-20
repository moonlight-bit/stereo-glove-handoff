"""D04 only: hardware reads immutable capture slots; PS submits metadata."""
import time
from hls_display.display_control import encode_result

BASE=0x1e000000
SLOTS=(BASE,BASE+0x200000,BASE+0x600000)
BLANK=BASE+0x800000
FRAME_BYTES=1280*720*2

class ZeroCopyDisplay:
    def __init__(self,hardware,registers,overlay=None):
        if overlay is None:
            from pynq import PL,MMIO
            if 'marker_display_zero_copy' not in PL.ip_dict.get('marker_display',{}).get('type',''):
                raise RuntimeError('D04 zero-copy hardware required; refuse old display ABI')
            overlay=MMIO(0x43c30000,0x10000)
        self.hardware=hardware;self.registers=registers;self.overlay=overlay
        self.last_commit=None;self.sequence=0;self.active_source=None;self.pending_source=None
        self.acknowledged_count=0;self.ack_events=[];self.pending_frame_id=None;self.pending_since=None

    def initialize(self):
        if not self.overlay.read(0)&4:raise RuntimeError('Display must be idle')
        offset=BLANK-BASE
        self.hardware.mem[offset:offset+FRAME_BYTES]=bytes(FRAME_BYTES)
        self.overlay.array[self.registers['boxes']//4:self.registers['boxes']//4+256]=0
        self.overlay.array[self.registers['text']//4:self.registers['text']//4+640]=0
        self.overlay.write(self.registers['frames'],BASE);self.overlay.write(self.registers['frames']+4,0)
        for bank in (0,1):self.overlay.write(self.registers['source_offsets']+bank*4,offset//8)
        self.overlay.write(self.registers['commit'],0);self.overlay.write(0,0x81)
        self.last_commit=0

    def attach_existing(self):
        if self.overlay.read(self.registers['frames'])!=BASE or self.overlay.read(self.registers['frames']+4)!=0:
            raise RuntimeError('Unexpected memory base')
        commit=self.overlay.read(self.registers['commit'])
        if not self.overlay.read(0)&0x80 or self.overlay.read(self.registers['acknowledged'])!=commit:
            raise RuntimeError('Existing display must be continuous and acknowledged')
        source=BASE+8*self.overlay.read(self.registers['source_offsets']+(commit&1)*4)
        if source not in SLOTS+(BLANK,):raise RuntimeError('Unknown scanout source')
        self.last_commit=commit;self.sequence=commit>>2
        self.active_source=source if source in SLOTS else None

    @property
    def held_slots(self):
        if self.pending_source is not None and self.overlay.read(self.registers['acknowledged'])==self.last_commit:
            observed=time.monotonic();self.acknowledged_count+=1
            self.ack_events.append(dict(commit=self.last_commit,source_frame_id=self.pending_frame_id,
                source_base=self.pending_source,ack_observed_monotonic=observed,
                submit_to_ack_observed_ms=(observed-self.pending_since)*1000))
            if len(self.ack_events)>600:self.ack_events.pop(0)
            self.active_source=self.pending_source;self.pending_source=None
        return {x for x in (self.active_source,self.pending_source) if x is not None}

    def next_capture_slot(self,current):
        deadline=time.monotonic()+2
        while True:
            held=self.held_slots
            for base in SLOTS:
                if base!=current and base not in held:return base
            if time.monotonic()>deadline:raise RuntimeError('Display switch timeout; preserve all source slots')
            time.sleep(.0001)

    def update(self,token,result):
        if token!=self.hardware.token or token['base'] not in SLOTS:
            raise RuntimeError('Display requires a current capture lease')
        if self.last_commit is None:raise RuntimeError('Display not initialized')
        held=self.held_slots
        if self.pending_source is not None:return dict(updated=False,reason='display switch pending')
        if token['base'] in held:raise RuntimeError('Capture overwrote a displayed source')
        started=time.monotonic();boxes,text=encode_result(result);encoded=time.monotonic()
        bank=1-(self.last_commit&1)
        self.overlay.write(self.registers['source_offsets']+bank*4,(token['base']-BASE)//8)
        offset=self.registers['boxes']//4+bank*128;self.overlay.array[offset:offset+128]=boxes
        offset=self.registers['text']//4+bank*320;self.overlay.array[offset:offset+320]=text
        self.sequence=(self.sequence+1)&0x3fffffff
        commit=(self.sequence<<2)|2|bank
        self.overlay.write(self.registers['commit'],commit)
        self.pending_source=token['base'];self.last_commit=commit
        self.pending_frame_id=token['frame_id'];self.pending_since=time.monotonic()
        return dict(updated=True,source_frame_id=token['frame_id'],commit=commit,bank=bank,
                    source_base=token['base'],encode_ms=(encoded-started)*1000,
                    submit_ms=(time.monotonic()-encoded)*1000,cpu_frame_copy_bytes=0)
