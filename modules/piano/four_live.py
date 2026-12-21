"""Standalone J6 two-glove trial. Does not load an overlay or publish to joints.json."""
import argparse
from collections import Counter
import json
from pathlib import Path
import signal
import sys
import time

import cv2
import numpy as np

from four_track import FourTracker, IDS, ROOT, DEFAULT
from four_lesson import Trial
from four_view import View
from orange import pad_config
from paper_follow import PaperWatch, WatchedCapture


def summary(rows):
    if len(rows)<2:
        return dict(frames=len(rows))
    t = (rows[-1][1]-rows[0][1])*1e-6
    valid = Counter(k for row in rows for k in row[3])
    full = sum(len(row[3])==4 for row in rows)
    def rate(n):
        return round(n/t,2)
    return dict(frames=len(rows), seconds=round(t,3), input_hz=rate(len(rows)-1),
                gaps=sum(((b[0]-a[0]) & 0xffffffff)-1 for a,b in zip(rows,rows[1:])),
                observed={k:valid[k] for k in IDS}, all_four=full,
                all_four_hz=rate(full-int(len(rows[0][3])==4)),
                all_four_pct=round(full*100/len(rows),2),
                processing_ms=np.percentile([r[4] for r in rows],[50,95,99]).round(3).tolist())


def run(sheet, seconds, sink, stop, pipeline=True, trial=None, view=None):
    sys.path.insert(0, str(ROOT/'integration/software/ps'))
    import vga_joints as v
    v.checked_calibration(DEFAULT)
    if sheet.get('source') != 'measured' or not sheet['plane'].get('sensor_flip_y'):
        raise ValueError('Expected a measured --flip-y sheet from this rig')
    tracker = FourTracker(sheet)
    trial = Trial(sheet) if trial is None else trial
    view = View() if view is None else view
    watch = PaperWatch(sheet['plane'],tracker.geo)
    locked = False
    locks = []
    view.update(trial,{},paper=True)
    sink.present(view)
    sink.finish(1.)
    cfg = pad_config(v.config(DEFAULT.with_name('glove_pclk5.json')))
    cfg['min_area'] = 56
    # The right middle finger's red disc reaches V=88 in the darker eye.
    # Retain saturated shadowed rims. Keep the baseline profile untouched.
    for side in 'RL':
        cfg[side]['red'].update(v_min=55,s_min=100)
        cfg[side]['green'].update(v_min=62,s_min=50)
        cfg[side]['blue'].update(v_min=68)
        cfg[side]['yellow'].update(v_min=70)
    rows = []
    last = None
    attempt = expired = errors = 0
    duplicates = 0
    last_ui = None
    hw = v.open_hardware(cfg, pclk=True, hold_sof=False)
    pending = None

    def finish():
        # Called during the next right-eye scan. Only decoded region lists
        # survive their DDR lease. No stale observation can generate a press.
        nonlocal pending, expired, last_ui
        if pending is None:
            return
        seq,stamp,raw,now,locked = pending
        pending = None
        hits = tracker.process(raw,stamp) if locked else {}
        if locked and time.monotonic()-now > .05:
            expired += 1
            hits = {}
        if locked:
            trial.step(seq,stamp,hits)
        phase = trial.phase if locked else 'paper'
        state = phase, trial.pos
        if state != last_ui:
            print(state, trial.feedback, flush=True)
            last_ui = state
        if not trial.together and view.update(trial,hits,paper=not locked):
            sink.present(view)
        sink.poll()
        rows.append((seq,stamp,phase,
                     {k:(*h['pad'],h['degrees'],h['filtered_degrees']) for k,h in hits.items()},
                     (time.monotonic()-now)*1000))

    try:
        if hw.control.read(0x58)!=10:
            raise RuntimeError('Expected J6 profile 5')
        hw.on_right = tracker.prepare_right
        stream = WatchedCapture(hw,watch)
        if pipeline:
            hw.on_start = finish
        begin = time.monotonic()
        hw.start_capture(v.SLOTS[0])
        while not stop[0] and time.monotonic()-begin < seconds and trial.phase!='done':
            token = hw.acquire_pair()
            now = time.monotonic()
            attempt += 1
            hw.start_capture(v.SLOTS[attempt % len(v.SLOTS)])
            seq,stamp = token['frame_id'],token['timestamp_us']
            if last == seq:
                hw.release_pair()
                duplicates += 1
                continue
            if last is not None and ((seq-last)&0xffffffff) >= 2**31:
                raise RuntimeError('Frame ID went backwards')
            last = seq
            eyes = stream.eyes(token)
            hw.release_pair()
            raw = [(eyes[k][0],eyes[k][1]['errors']) for k in 'RL']
            errors += int(any(err for _,err in raw))
            if locked and not watch.locked:
                trial.paper_moved()
            if not locked and watch.locked:
                tracker = FourTracker(dict(sheet,plane=watch.cal))
                hw.on_right = tracker.prepare_right
                locks.append((stamp,watch.pose))
            locked = watch.locked
            if trial.phase == 'done':
                break
            pending = seq,stamp,raw,now,locked
            if not pipeline:
                finish()
        finish()
    finally:
        hw.close()
    elapsed = time.monotonic()-begin
    sink.finish(elapsed)
    if view.update(trial,{},stop=trial.phase!='done'):
        sink.present(view)
    screen = sink.finish(elapsed)
    first = next((i for i,row in enumerate(rows) if row[2]=='play'),len(rows))
    active = rows[first:]
    return dict(phase=trial.phase,steps=trial.pos,attempts=trial.attempts,pipeline=pipeline,
                events=trial.events,level_mm=trial.level,expired=expired,errors=errors,
                locks=locks,duplicates=duplicates,overall=summary(rows),exercise=summary(active),j6=screen),rows


if __name__ == '__main__':
    from j6 import display
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sheet',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--seconds',type=int,default=115)
    parser.add_argument('--serial',action='store_true',help='finish each frame before the next PL scan')
    args = parser.parse_args()
    if not 1 <= args.seconds <= 150:
        parser.error('use 1..150 seconds per trial')
    cv2.setNumThreads(1)
    stop = [False]
    def request(*unused):
        stop[0] = True
    for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
        signal.signal(sig,request)
    with args.out.open('x') as out, display() as sink:
        report, rows = run(json.loads(args.sheet.read_text()),args.seconds,sink,stop,not args.serial)
        print(json.dumps(report),flush=True)
        json.dump(dict(report=report,rows=rows),out,separators=(',',':'),allow_nan=False)
