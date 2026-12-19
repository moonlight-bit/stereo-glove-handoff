"""Read-only Linux diagnostics and optional joints.v1 recording. No camera driver or root."""
import argparse
import json
import math
import sys
import time
from pathlib import Path

SOURCE = Path('/dev/shm/joints.json')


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


def observations(seconds,path=SOURCE):
    """One producer session only. Recording includes partial and entirely missing observations."""
    deadline=time.monotonic()+seconds
    previous=None
    while time.monotonic()<deadline:
        try:
            row=json.loads(path.read_text(encoding='utf8'))
        except (OSError,ValueError):
            row=None
        if fresh(row,time.monotonic()) and newer(row,previous):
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
