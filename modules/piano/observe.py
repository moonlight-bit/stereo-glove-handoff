"""Read-only Linux diagnostics and optional joints.v1 recording. No camera driver or root."""
import argparse
import json
import math
import select
import sys
import time
from pathlib import Path

SOURCE = Path('/dev/shm/joints.json')


class CaptureFault(RuntimeError):
    """The publisher stopped or no longer delivers fresh, advancing frames."""


class FrameQueue:
    """Local coach/marker IPC. Never block the camera on a slow display.

    Connected Unix datagrams preserve message boundaries without opening a
    port or a filesystem socket. The publisher still replaces joints.json.
    """
    def __init__(self,sock):
        self.sock=sock
        self.sock.setblocking(False)
        self.dropped=0

    def send(self,data):
        try:
            self.sock.send(data)
        except (BlockingIOError,ConnectionRefusedError,ConnectionResetError,BrokenPipeError):
            # A missing frame is handled by the source-ID/expiry checks.
            self.dropped+=1

    def receive(self,timeout=0.):
        if timeout>0 and not select.select([self.sock],[],[],timeout)[0]:
            return None
        try:
            return self.sock.recv(65536)
        except BlockingIOError:
            return None

    def discard_startup(self):
        # Screen and calibration may take seconds to load. Do not deliver
        # their backlog as the first notes of a new lesson.
        while self.receive():
            pass


class CaptureGuard:
    def __init__(self,process,feed=None):
        self.process=process
        self.feed=feed
        self.begin()

    def begin(self,grace=2.5):
        self.deadline=time.monotonic()+grace
        self.next_poll=0.

    def check(self,now,advanced=False):
        if now>=self.next_poll:
            self.next_poll=now+.08
            status=self.process.poll()
            if status is not None:
                raise CaptureFault('Camera process exited (status %s)'%status)
        if advanced:
            self.deadline=now+2.5
        elif now>=self.deadline:
            raise CaptureFault('No advancing camera frames for 2.5 s')


def text(path):
    try:
        return Path(path).read_text(encoding='ascii').strip()
    except OSError:
        return None


def fresh(row,now):
    if not isinstance(row,dict):
        return False
    t=row.get('monotonic')
    if type(t) not in (float,int) or not 0<=now-t<=.05:
        return False
    if (row.get('kind'),row.get('mode'),row.get('detector'))!=('vga60.joints.v1','dual','pl_rl'):
        return False
    return all(type(row.get(k))==int and 0<=row[k]<2**bits
               for k,bits in [('seq',32),('source_frame_id',32),('capture_boundary_timestamp_us',64)])


def later(new,old):
    return 0 < ((new-old) & 0xffffffff) < 0x80000000


def newer(row,previous):
    return previous is None or (later(row['seq'],previous['seq'])
            and later(row['source_frame_id'],previous['source_frame_id'])
            and row['capture_boundary_timestamp_us']>previous['capture_boundary_timestamp_us'])


def observations(seconds,path=SOURCE,guard=None):
    """One producer session only. Recording includes partial and entirely missing observations."""
    deadline=time.monotonic()+seconds
    previous=None
    while time.monotonic()<deadline:
        try:
            row=json.loads(path.read_text(encoding='utf8'))
        except (OSError,ValueError):
            row=None
        now=time.monotonic()
        advanced=fresh(row,now) and newer(row,previous)
        if guard:
            guard.check(now,advanced)
        if advanced:
            previous=row
            yield row
        time.sleep(.002)


def diagnose(seconds,sink=None):
    stats=dict(boot_id=text('/proc/sys/kernel/random/boot_id'),
               uptime_s=(text('/proc/uptime') or '?').split()[0],
               fpga_state=text('/sys/class/fpga_manager/fpga0/state'),
               source_exists=SOURCE.is_file(),fresh=0,both_reported=0,source_gaps=0)
    prev=None
    start=time.monotonic()
    for row in observations(seconds):
        if sink is not None:
            sink.write(json.dumps(row,separators=(',',':'),allow_nan=False)+'\n')
        if prev is not None:
            stats['source_gaps']+=((row['source_frame_id']-prev)&0xffffffff)-1
        prev=row['source_frame_id']
        stats['fresh']+=1
        if row.get('status')=='both':
            stats['both_reported']+=1
    stats['seconds']=round(time.monotonic()-start,3)
    stats['advancing']=stats['fresh']>=2
    return stats


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--seconds',type=float,default=2.)
    ap.add_argument('--record',type=Path,help='new JSONL file for offline replay')
    args=ap.parse_args()
    if not math.isfinite(args.seconds) or args.seconds<=0:
        ap.error('expected finite positive duration')
    if args.record:
        with args.record.open('x',encoding='utf8') as stream:
            stats=diagnose(args.seconds,stream)
    else:
        stats=diagnose(args.seconds)
    print(json.dumps(stats,sort_keys=True))
    sys.exit(0 if stats['advancing'] else 2)
