"""Board diagnostic. Show both cameras on J6 and record short labelled PL region traces."""
import argparse
import json
from pathlib import Path
import signal
import sys
import time
from types import SimpleNamespace

import cv2
import numpy as np

from orange import pad_config
ROOT = Path(__file__).resolve().parents[2]


def capture(prefix, wait):
    from display565 import label
    from j6 import display
    from teaching_view import INK, GREEN, GOLD, TEAL
    sys.path.insert(0, str(ROOT/'integration/software/ps'))
    import vga_joints as v
    base = ROOT/'handoff/calibration'
    v.checked_calibration(base/'stereo_vga5.npz')
    cfg = pad_config(v.config(base/'glove_pclk5.json'))
    cfg['min_area'] = 56
    names = ('red', 'green', 'blue', 'yellow')
    plan = [('wait', 'Place both hands on C4 D4    /    G4 A4', wait),
            ('touch', '1   TOUCH     C4    D4        G4    A4     /     Hold still', 5),
            ('lift', '2   LIFT     All four fingertips 20 mm     /     Hold still', 5),
            ('tap', '3   TAP     C4   >   D4   >   G4   >   A4     /     Repeat', 18),
            ('done', 'DONE     /     Rest your hands', 0),
            ('stop', 'Paused    /    Not enough visible markers', 0)]
    view = SimpleNamespace(pixels=np.zeros((720,1280),np.uint16), layers={}, damage=[(0,0,1280,720)])
    headings = [label(1280,100,'PianoMotion    /    '+title,29,GREEN if i==4 else GOLD,INK,34,27)
                for i,(_,title,_) in enumerate(plan)]
    view.pixels[580:] = label(1280,140,'Left     3   C4      2   D4                     Right     2   G4      3   A4',
                              30,TEAL,INK,90,50)
    stop = [False]
    def request(*args):
        stop[0] = True
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(sig, request)
    cv2.setNumThreads(1)
    images = {}
    counts = dict.fromkeys([name for name,_,_ in plan], 0)
    path = Path(str(prefix)+'.jsonl')
    with path.open('x', buffering=262144) as out, display() as sink:
        hw = v.open_hardware(cfg, pclk=True, hold_sof=False)
        try:
            if hw.control.read(0x58) != 10:
                raise RuntimeError('Expected J6 profile 5')
            phase = consecutive = frame = 0
            start = last_view = time.monotonic()
            last_view -= 1
            hw.start_capture(v.SLOTS[0])
            while phase < 4 and not stop[0]:
                token = hw.acquire_pair()
                frame += 1
                hw.start_capture(v.SLOTS[frame % len(v.SLOTS)])
                eyes = hw.eyes(token)
                raw = [(eyes[s][0], eyes[s][1]['errors']) for s in 'RL']
                now = time.monotonic()
                if phase == 0:
                    seen = all(not err and sum(min(4, sum(r['color']==c for r in rows))
                                                for c in names) >= 9 for rows,err in raw)
                    consecutive = consecutive+1 if seen else 0
                name, _, seconds = plan[phase]
                elapsed = now - start
                draw = now-last_view >= .125
                save = phase and elapsed > 3 and name not in images
                if draw or save:
                    im = hw.snapshot(token)
                    if save:
                        images[name] = im.copy()
                    if draw:
                        view.pixels[100:580] = im[::-1]
                        view.pixels[100:580,639:641] = 0xffff
                        last_view = now
                hw.release_pair()
                if draw:
                    view.pixels[:100] = headings[phase]
                    view.pixels[93:100,:] = 0
                    view.pixels[93:100,:int(1280*min(1,elapsed/seconds))] = 0x4ef9
                    sink.present(view)
                    sink.finish(1.)
                counts[name] += 1
                if phase:
                    doc = dict(source_frame_id=token['frame_id'], capture_boundary_timestamp_us=token['timestamp_us'],
                               phase=name, phase_s=round(elapsed,4))
                    out.write(json.dumps([doc,raw],separators=(',',':'))+'\n')
                if phase == 0 and consecutive >= 12:
                    phase = 1
                elif elapsed >= seconds:
                    phase = phase+1 if phase else 5
                else:
                    continue
                start = now
                last_view -= 1
                print(plan[phase][0], flush=True)
        finally:
            hw.close()
        view.pixels[:100] = headings[5 if stop[0] else phase]
        view.pixels[100:580] = 0
        sink.present(view)
        sink.finish(1.)
    for name, data in images.items():
        bgr = cv2.cvtColor(data.view(np.uint8).reshape(480,1280,2), cv2.COLOR_BGR5652BGR)
        with open(str(prefix)+'-'+name+'.png','xb') as f:
            f.write(cv2.imencode('.png',bgr[::-1])[1].tobytes())
    print(json.dumps(counts))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('prefix', type=Path)
    parser.add_argument('--wait', type=int, default=100)
    args = parser.parse_args()
    if args.wait < 1:
        parser.error('positive wait required')
    capture(args.prefix, args.wait)
