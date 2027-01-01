"""Board-only J6 guided setup and live lesson. The loaded overlay must already be qualified."""
import argparse
from contextlib import contextmanager, ExitStack
import json
import socket
from pathlib import Path
import subprocess
import sys
import time

import numpy as np

from calibrate import fit, fit_plane
from display565 import Screen, label
from j6 import ROOT, display
from key_layout import aim
from observe import CaptureFault, CaptureGuard, FrameQueue, observations
from orange import decode,prepare
from piano import BASE, Engine, NAMES, load
from practice import run
from repertoire import read_score
from teaching_view import INK, GOLD, TEAL, GREEN, RED


@contextmanager
def joints(orange=False,follow_paper=None,queue_frames=False):
    with ExitStack() as stack:
        feed=None
        args=[]
        if orange and queue_frames:
            rx,tx=socket.socketpair(socket.AF_UNIX,socket.SOCK_DGRAM)
            stack.enter_context(rx)
            stack.enter_context(tx)
            feed=FrameQueue(rx)
            args=[tx.fileno()]
        with publisher(orange,follow_paper,feed,args) as guard:
            yield guard


@contextmanager
def publisher(orange,follow_paper,feed,fds):
    cmd = [sys.executable,'-B','-u',str(ROOT/'integration/software/ps/vga_joints.py'),
           '--mode','dual','--pclk','--frames','0','--stop-on-stdin','--free-running',
           '--calibration',str(ROOT/'handoff/calibration/stereo_vga5.npz')]
    if orange:
        cmd = [sys.executable,'-B','-u',str(BASE/'orange.py')]
        if feed:
            cmd.extend(['--session-fd',str(fds[0])])
        if follow_paper:
            cmd.extend(['--follow-paper',str(follow_paper)])
    p = subprocess.Popen(cmd,stdin=subprocess.PIPE,pass_fds=fds)
    guard=CaptureGuard(p,feed)
    try:
        start = time.monotonic()
        guard.begin(16.)
        for row in observations(15,guard=guard):
            if row['monotonic'] >= start and p.poll() is None:
                break
        else:
            raise CaptureFault('No fresh PCLK frames at startup')
        yield guard
    finally:
        # EOF lets the marker owner drain the current frame and return its lease.
        p.stdin.close()
        try:
            status=p.wait(timeout=4)
        except subprocess.TimeoutExpired:
            # Never kill a process mid-transaction or start another DMA owner.
            raise CaptureFault('Camera drain timed out. Check the DMA owner before retrying')
        if status!=0 and not isinstance(sys.exc_info()[1],CaptureFault):
            raise CaptureFault('Sensor process failed, inspect its log before retrying')


GRAB = [sys.executable,'-B',str(ROOT/'calibration/grab_preview.py')]


def paper(raw,width=None,depth=None,preview=None,flip_y=False,far=False):
    import cv2
    from locate import identify, reconstruct, SparseGeometry, DEFAULT
    import struct
    magic,profile,frame,stamp = struct.unpack('<4sIIQ',raw[:20])
    if magic != b'VGA6' or profile != 5:
        raise RuntimeError('Wrong input profile')
    px = np.frombuffer(raw[20:],'<u2').reshape(480,1280)
    gray = cv2.cvtColor(px.view(np.uint8).reshape(480,1280,2),cv2.COLOR_BGR5652GRAY)
    if preview:
        with preview.open('xb') as f:
            f.write(cv2.imencode('.png',gray)[1].tobytes())
    geo = SparseGeometry(DEFAULT)
    def points(im):
        if flip_y:
            # Detect upright, then restore calibrated raw pixel coordinates before rectification.
            return [[x,479-y] for x,y in identify(im[::-1].copy(),min_score=.54,far=far)]
        return identify(im,min_score=.54,far=far)
    right,left = points(gray[:,:640]),points(gray[:,640:])
    auto = width is None
    if auto:
        # Measure both opposite edges from stereo. E and F stay independent.
        rect = [geo.rectify(i,([[0]+p for p in points[:4]],[],[]))[0]
                for i,points in enumerate((right,left))]
        pts = [geo.xyz(a,b) for a,b in zip(*rect)]
        if any(pt is None for pt in pts):
            raise ValueError('Invalid stereo corner')
        xy = np.asarray(pts)
        edges = np.linalg.norm(xy-np.roll(xy,-1,axis=0),axis=1)
        if np.max(np.abs(edges/[168,120,168,120]-1))>.04:
            raise ValueError('Check print scale or stereo geometry: '+str(edges))
        width,depth = map(float,edges.reshape(2,2).mean(axis=0))
    doc = reconstruct(right,left,geo,width,depth,3.,'measured',sensor_flip_y=flip_y)
    doc['size_source'] = 'stereo_edges' if auto else 'ruler'
    if far:
        doc['plane']['far_rings']=True
    doc.update(frame_id=frame,timestamp_us=stamp)
    return doc


def align(sink,seconds,size,flip_y,far=False):
    """Show both uncropped camera views on J6 until two independent pairs agree."""
    from types import SimpleNamespace
    view = SimpleNamespace(pixels=np.zeros((720,1280),np.uint16),layers={},
                           damage=[(0,0,1280,720)])
    view.pixels[:100]=label(1280,100,'PianoMotion    /    Fit all six rings in BOTH views',31,GOLD,INK,42,28)
    prev = None
    deadline = time.monotonic()+seconds
    with subprocess.Popen(GRAB,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as p:
        try:
            while time.monotonic()<deadline:
                p.stdin.write(b'grab\n')
                p.stdin.flush()
                raw = p.stdout.read(20+1280*480*2)
                if len(raw)!=20+1280*480*2:
                    raise RuntimeError('Incomplete camera frame')
                image = np.frombuffer(raw[20:],'<u2').reshape(480,1280)
                view.pixels[100:580] = image[::-1] if flip_y else image
                view.pixels[100:580,639:641] = 0xffff
                ready = False
                try:
                    frame = paper(raw,*size,flip_y=flip_y,far=far)
                    if prev and prev['frame_id']!=frame['frame_id']:
                        delta = np.array(prev['corners_camera_mm'])-frame['corners_camera_mm']
                        ready = np.linalg.norm(delta,axis=1).max()<4
                    prev = frame
                    msg = 'Sheet locked   /   Keep paper still' if ready else 'Checking stability ...'
                except ValueError as error:
                    prev = None
                    msg = str(error)
                    print(msg,flush=True)
                view.pixels[580:]=label(1280,140,msg[:85],22,GREEN if ready else TEAL,INK,42,42)
                sink.present(view)
                sink.finish(1.)
                if ready:
                    return frame
        finally:
            p.stdin.close()
    raise RuntimeError('Paper not locked before timeout')


def contact(sheet, samples, forward=None):
    plane = fit_plane(sheet)
    cfg = dict(sheet,fingers={},margin_mm=2.,timeout_ms=80.,min_gap_mm=3.)
    for i,k in enumerate(NAMES):
        touch = np.asarray(samples['touch'][k],float)
        if len(touch)<10 or len(samples['hover'][k])<10:
            raise ValueError('Need more observations of '+k)
        pts = (touch-plane['origin_mm']).dot(np.array(plane['axes']).T)
        axis = pts[:,2]-pts[:,1]
        length = np.linalg.norm(axis,axis=1)
        if np.any(length<8) or np.any(length>100):
            raise ValueError('Check sticker distance')
        axis = axis[:,:2]/length[:,None]
        target = np.array(aim(('C4','D4')[i]))*[plane['key_mm']/24.,plane['depth_mm']/120.]
        delta = target-pts[:,2,:2]
        if forward is None:
            norm = np.sum(axis**2,axis=1)
            good = norm>.25
            if good.sum()<10:
                raise ValueError('Flatten fingers for contact calibration')
            distance = float(np.median(np.sum((delta*axis)[good],axis=1)/norm[good]))
            if not -4<=distance<=40:
                raise ValueError('Check '+k+' target position and direction')
            distance = max(0.,distance)
        else:
            distance = forward[i]
        miss = np.median(np.linalg.norm(delta-distance*axis,axis=1))
        if not 0<=distance<=40 or not miss<9:
            raise ValueError('Missed '+k+' target by %.1f mm'%miss)
        cfg['fingers'][k] = dict(forward_mm=distance,touch=touch.tolist(),hover=samples['hover'][k])
    cal = fit(cfg)
    Engine(cal)
    cal['forward_source'] = 'touch_fit' if forward is None else 'manual'
    cal['counts'] = {phase:{k:len(data[k]) for k in NAMES} for phase,data in samples.items()}
    return cal


def pad_calibration(sheet,samples):
    cal = fit_plane(sheet)
    cal.update(forward_source='orange',margin_mm=2.,timeout_ms=80.,fingers={})
    for i,k in enumerate(NAMES):
        if any(len(samples[phase][k])<20 for phase in ('touch','hover')):
            raise ValueError('Too few valid pad samples for '+k)
        touch,hover = [(np.asarray(samples[phase][k])-cal['origin_mm']).dot(np.array(cal['axes']).T)
                       for phase in ('touch','hover')]
        if min(len(touch),len(hover))<20 or not all(np.isfinite(x).all() for x in (touch,hover)):
            raise ValueError('Too few valid pad samples for '+k)
        x,y,z = np.median(touch,axis=0)
        pitch = cal['key_mm']
        if not i*pitch+1 < x < (i+1)*pitch-1 or not 5<y<.4*cal['depth_mm']:
            raise ValueError('Check pad target for %s (%.1f, %.1f)'%(k,x,y))
        high = float(np.percentile(touch[:,2],95)-z)
        low = float(np.percentile(hover[:,2],5)-z)
        if low-high<4:
            raise ValueError('Touch/hover too close for '+k)
        cal['fingers'][k]=dict(forward_mm=0.,pad_mm=float(z),down_mm=min(high+2.5,high+.3*(low-high)),
                               up_mm=high+min(9.,.67*(low-high)),touch_p95_mm=high,hover_p05_mm=low)
    Engine(cal)
    return cal


def guide(sink,sheet,forward,orange=False,guard=None):
    screen = Screen(load(BASE/'exercise.json'),'LIVE CALIBRATION')
    def show(message,tint):
        screen.stamp(0,0,label(1280,96,message,29,tint,INK,44,24))
        sink.present(screen)
        sink.finish(1.)
    # Highlight the two reference marks used to estimate fingertip offsets.
    screen.setup()
    samples = {}
    try:
        show('Show both fingers     /     Aim at the C4 and D4 marks',TEAL)
        consecutive = 0
        if guard:guard.begin()
        for row in observations(60,guard=guard):
            if orange:decode(row)
            ok = row.get('status')=='both' and (not orange or len(row.get('pad_xyz_mm',{}))==2)
            consecutive = consecutive+1 if ok else 0
            if consecutive>=12:
                break
        else:
            raise ValueError('Both fingers not acquired')
        for phase,phrase in [('touch','Touch both marks on C4 and D4'),('hover','Lift both fingertips 2 cm')]:
            for t in range(6,0,-1):
                if guard:
                    guard.begin()
                    guard.check(time.monotonic())
                show('%s     /     Hold still in %d s'%(phrase,t),GOLD)
                time.sleep(1)
            show('Hold still     /     Recording both fingers',TEAL)
            samples[phase] = {k:[] for k in NAMES}
            if guard:guard.begin()
            for row in observations(2,guard=guard):
                if orange:decode(row)
                if row.get('status')!='both' or not all(k in row['degrees'] for k in NAMES):
                    continue
                points = row.get('pad_xyz_mm' if orange else 'xyz_mm',{})
                if all(k in points for k in NAMES):
                    for k in NAMES:
                        samples[phase][k].append(points[k])
            print(phase,len(samples[phase]['index']),flush=True)
        result = pad_calibration(sheet,samples) if orange else contact(sheet,samples,forward)
    except ValueError:
        show('Setup paused     /     Check both markers and C4, D4 positions',RED)
        raise
    show('Ready     /     Lift both fingers to begin',GREEN)
    return result


def save(path,doc):
    with path.open('x',encoding='utf8') as out:
        json.dump(doc,out,indent=2,allow_nan=False)
    print(json.dumps(doc),flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--paper',nargs=2,type=float,metavar=('WIDTH_MM','DEPTH_MM'))
    modes.add_argument('--paper-auto',action='store_true',help='measure A-D from stereo on a 100% print')
    parser.add_argument('--preview',type=Path,help='save unmarked grayscale stereo pair for alignment')
    parser.add_argument('--flip-y',action='store_true',help='raw cameras put A at top left and D below it')
    parser.add_argument('--align',action='store_true',help='show both views on J6 during paper setup')
    parser.add_argument('--far-rings',action='store_true',help='search smaller A4 targets at 70-80 cm')
    modes.add_argument('--setup',type=Path,help='measured sheet JSON')
    modes.add_argument('--play',type=Path,help='measured keys JSON')
    parser.add_argument('--out',type=Path)
    parser.add_argument('--forward',nargs=2,type=float)
    parser.add_argument('--orange',action='store_true',help='measure both extra orange pad stickers during setup')
    parser.add_argument('--fixed-paper',action='store_true',help='use the saved plane without tracking paper motion')
    parser.add_argument('--seconds',type=int,default=120)
    parser.add_argument('--score',type=Path,default=BASE/'exercise.json')
    args = parser.parse_args()
    if args.seconds<=0 or (not args.play and (not args.out or args.out.exists())):
        parser.error('Use a positive duration and a new --out for paper or setup')
    if args.paper or args.paper_auto:
        if args.align:
            if args.preview:
                parser.error('--align does not save camera images')
            with display() as sink:
                doc = align(sink,args.seconds,args.paper or [],args.flip_y,args.far_rings)
        else:
            raw = subprocess.check_output(GRAB,input=b'grab\nstop\n')
            doc = paper(raw,*(args.paper or []),preview=args.preview,flip_y=args.flip_y,far=args.far_rings)
        save(args.out,doc)
        return
    cfg = load(args.setup or args.play)
    if cfg.get('source')!='measured':
        parser.error('Measured paper/keys required')
    orange = args.orange if args.setup else cfg.get('forward_source')=='orange'
    if orange:
        prepare()
    follow=args.play if orange and not args.fixed_paper else None
    score=read_score(args.score,live=True)
    with display() as sink:
        view=None
        if args.play:
            # Do expensive sprite decoding before starting the frame queue.
            view=Screen(score,'LIVE JOINTS')
            view.paint(('paper' if follow else 'untracked',view.steps[0],{},None,None,0),{})
            sink.present(view)
            sink.finish(1.)
            sink.flips=sink.busy=0
            sink.initial=sink.health()
        try:
            with joints(orange,follow,queue_frames=bool(args.play)) as guard:
                if args.setup:
                    cfg = guide(sink,cfg,args.forward,args.orange,guard)
                    save(args.out,cfg)
                    # The next Screen has different static content.
                    sink.pages.previous = [None]*4
                    sink.flips = sink.busy = 0
                    sink.initial = sink.health()
                print(json.dumps(run(cfg,score,live_seconds=args.seconds,display=sink,
                                     follow_paper=bool(follow),guard=guard,view=view)),flush=True)
        except CaptureFault as exc:
            print(json.dumps(dict(status='capture_fault',reason=str(exc))),flush=True)
            sink.finish(1.)
            sink.pages.previous=[None]*4
            screen=Screen(score,'LIVE JOINTS')
            screen.paint(('fault',score['notes'][0],{},[None,None],set(),0),{})
            sink.present(screen)
            sink.finish(1.)
            raise


if __name__=='__main__':
    main()
