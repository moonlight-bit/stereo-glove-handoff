"""Board-side paper tracking. Read only a leased R|L pair, never own a DMA."""
import ctypes as ct
import time
import cv2
import numpy as np
from locate import DEFAULT, SHEET, SparseGeometry, peaks
from piano import lib

lib.paper_probe.argtypes=[ct.c_void_p,ct.c_void_p,ct.c_int,ct.c_int,ct.c_int]
lib.paper_probe.restype=ct.c_int


def targets(cal):
    return np.column_stack((SHEET*[cal['key_mm']/24.,cal['depth_mm']/120.],np.zeros(6)))


def world(cal):
    return targets(cal).dot(np.asarray(cal['axes']))+cal['origin_mm']


def fit_visible(cal,points):
    """Fit a proper (or sensor-mirrored) rigid frame to a wide subset of A..F."""
    ids=sorted(points)
    if len(ids)<4:
        raise ValueError('Need at least four paired rings')
    dst=targets(cal)[ids]
    area=cv2.contourArea(cv2.convexHull(np.float32(dst[:,:2])))
    if area<.32*7*cal['key_mm']*cal['depth_mm']:
        raise ValueError('Insufficient span')
    src=np.array([points[i] for i in ids],float)
    if not np.isfinite(src).all() or np.any(src[:,2]<=0):
        raise ValueError('Invalid depth')
    u,_,v=np.linalg.svd((src-src.mean(0)).T.dot(dst-dst.mean(0)))
    axes=v.T.dot(u.T)
    if (np.linalg.det(axes)<0)!=bool(cal.get('sensor_flip_y')):
        v[2]*=-1
        axes=v.T.dot(u.T)
    origin=src.mean(0)-dst.mean(0).dot(axes)
    err=np.linalg.norm((src-origin).dot(axes.T)-dst,axis=1).max()
    if err>2.5 or np.dot(-origin,axes[2])<=0:
        raise ValueError('Inconsistent plane')
    return dict(origin_mm=origin.tolist(),axes=axes.tolist(),rings=len(ids),residual=round(float(err),3))


def assign(cal,geo,picks):
    """Match by absolute metric distances and orientation, not by image X ordering."""
    if len(picks)!=2 or min(map(len,picks))<4:
        raise ValueError('Insufficient rings')
    rect=[geo.rectify(i,(list(p),[],[]))[0] for i,p in enumerate(picks)]
    options=[]
    for i,a in enumerate(rect[0]):
        for j,b in enumerate(rect[1]):
            if abs(a[1]-b[1])>2.5:
                continue
            p=geo.xyz(a,b)
            if p is not None and abs(p[2]-cal['origin_mm'][2])<160:
                options.append((i,j,np.asarray(p)))
    if not 4<=len(options)<=14:
        raise ValueError('Unclear stereo correspondences')
    ref=targets(cal)
    delta=ref[:,None]-ref
    lengths=np.linalg.norm(delta,axis=2)
    xyz=np.array([item[2] for item in options])
    q=xyz.dot(np.asarray(cal['axes']).T)
    # Each directed edge must agree with the known printed length and be
    # within 25 degrees of the calibrated keyboard direction.
    edges={}
    for i,(ri,li,_) in enumerate(options):
        for j,(rj,lj,_) in enumerate(options[:i]):
            if ri==rj or li==lj:
                continue
            v=q[i]-q[j]
            size=np.linalg.norm(v)
            ok=(abs(lengths-size)<3.6)&(delta.dot(v)>.906*lengths*size)
            if ok.any():
                edges[i,j]=ok
    best=[]
    def search(start,items):
        if len(items)>=4:
            if not best or len(items)>len(best[0]):
                best[:]=[items]
            elif len(items)==len(best[0]):
                best.append(items)
        if len(items)==6:
            return
        for i in range(start,len(options)):
            if len(items)+len(options)-i<max(4,len(best[0]) if best else 0):
                break
            valid=np.ones(6,bool)
            for j,k in items:
                edge=edges.get((i,j))
                if edge is None:
                    break
                valid&=edge[:,k]
            else:
                for k in np.flatnonzero(valid):
                    search(i+1,items+[(i,int(k))])
    search(0,[])
    if len(best)!=1:
        raise ValueError('No unique paper layout')
    matches=best[0]
    points={k:xyz[i] for i,k in matches}
    pose=fit_visible(cal,points)
    uv={k:tuple(picks[s][options[i][s]][1:] for s in (0,1)) for i,k in matches}
    return pose,uv


def find_sheet(frame,cal,geo):
    gray=cv2.cvtColor(frame.view(np.uint8).reshape(480,1280,2),cv2.COLOR_BGR5652GRAY)
    # Ring diameter at the measured camera distance is about nine pixels.
    # The multi-scale initial calibration remains available for other rigs.
    radii=(3.25,3.5,3.75,4.) if cal.get('far_rings') else (4.5,)
    picks=[peaks(img,.50,radii) for img in np.hsplit(gray,2)]
    return assign(cal,geo,picks)


def patch(frame,eye,coord):
    x,y=(int(round(v)) for v in coord)
    if not (12<=x<628 and 12<=y<468):
        return None
    x+=640*eye
    # Copy just the green channel of a 24x24 crop. No buffer view can
    # survive release_pair. The cold search is the only full-frame copy.
    return ((frame[y-12:y+12,x-12:x+12].copy()>>5)&63).astype(np.uint8)


def templates(frame,uv):
    out={}
    for k,coords in uv.items():
        pair=[patch(frame,s,xy) for s,xy in enumerate(coords)]
        if all(a is not None and np.std(a)>1. for a in pair):
            out[k]=[(xy,a[5:-5,5:-5].copy()) for xy,a in zip(coords,pair)]
    return out


def anchored(frame,refs):
    """Two separated rings must still be in place in both eyes."""
    seen=[]
    for k,pair in refs.items():
        for eye,(xy,ref) in enumerate(pair):
            buf=patch(frame,eye,xy)
            if buf is None or cv2.minMaxLoc(cv2.matchTemplate(buf,ref,cv2.TM_CCOEFF_NORMED))[1]<.72:
                break
        else:
            if any(sum((float(a)-float(b))**2 for a,b in zip(SHEET[k],SHEET[j]))>=55**2 for j in seen):
                return True
            seen.append(k)
    return False


def probe(frame,reference,radius):
    """A quick check in one eye, never used for triangulation or scoring."""
    (x,y),ref=reference
    if (frame.shape!=(480,1280) or frame.dtype!=np.uint16 or not frame.flags.c_contiguous
            or ref.shape!=(14,14) or ref.dtype!=np.uint8 or not ref.flags.c_contiguous):
        raise ValueError('Invalid probe buffer')
    # Older NumPy on PYNQ keeps a scalar dtype after round().
    x,y=int(round(x)),int(round(y))
    pos=lib.paper_probe(frame.ctypes.data,ref.ctypes.data,x,y,radius)
    if pos<0:return None
    return pos%640-x,pos//640-y


# Search the same +/-96 px displacement range over several camera leases.
# Try the common small shifts first. Adjacent 49x49 grids overlap at edges.
TILES=((0,0),)+tuple(sorted(((x,y) for x in (24,-24,72,-72) for y in (24,-24,72,-72)),
                            key=lambda xy:xy[0]**2+xy[1]**2))


def displaced(frame,reference,offset,radius):
    (x,y),ref=reference
    x,y=int(round(x)),int(round(y))
    cx=max(7,min(633,x+offset[0]))
    cy=max(7,min(473,y+offset[1]))
    found=probe(frame,((cx,cy),ref),radius)
    if found is None:return None
    u,v=cx+found[0],cy+found[1]
    shift=u-x,v-y
    # Reject texture coincidences from the coarse 5x5 correlation.
    if not 5<=max(map(abs,shift))<=96 or probe(frame,((u,v),ref),0) is None:
        return None
    return shift


def rotating(a,b,da,db):
    # For a small in-plane rotation the change in the vector joining two
    # distant rings is mostly tangential. This is evidence to PAUSE and
    # recheck in stereo, never permission to transform keys from one eye.
    x,y = float(b[0]-a[0]),float(b[1]-a[1])
    u,v = db[0]-da[0],db[1]-da[1]
    length2 = x*x+y*y
    return (length2>=95**2 and abs(x*u+y*v)<.06*length2
            and .045*length2<abs(x*v-y*u)<.22*length2)


class PaperWatch:
    """Pending poses never reach contact detection. Confirm a new pose in two pairs."""
    def __init__(self,cal,geo=None):
        self.cal=dict(cal)
        self.geo=geo or SparseGeometry(DEFAULT)
        self.rev=0
        self.refs={}
        self.pending=None
        self.locked=False
        self.next_check=0.
        self.next_fit=0.
        self.last_checked=0.
        self.scans=self.probes=0
        self.pose=None
        self.hand_until=0.
        self.last_full=0.
        self.misses=0
        self.cursor=self.missing=self.live_probes=self.searches=0
        self.shift=None
        self.started=None

    def hand(self,now):
        if self.locked:
            self.hand_until=now+.60
            self.misses=0

    def moved(self,frame,now):
        # Spread reads across leases. A visible original anchor rules out
        # translation. Glove occlusion alone cannot trigger a pause.
        ids=tuple(self.refs)
        k=ids[self.cursor%len(ids)]
        self.cursor+=1
        self.live_probes+=1
        ref=self.refs[k][0]
        if probe(frame,ref,4) is not None:
            self.missing=0
            self.shift=None
            return False
        self.missing+=1
        if self.missing<=len(ids):
            return False
        self.searches+=1
        before=self.shift
        # Probe all visible rings in this tile. If we already have a
        # plausible shift, first look for it at a different ring, including
        # across a tile boundary. Only one search is run per camera lease.
        count=self.missing-len(ids)-1
        # Finish the central tile first. Rotation moves opposite corners in
        # different directions. For larger translations the second, local
        # probe uses all 14 x 14 pixels (radius <= 5) for a dimmer ring.
        predicted=before and now-before[0]<.16 and k!=before[1] and count>=len(ids)
        centre=before[2] if predicted else TILES[(count//len(ids))%len(TILES)]
        offset=displaced(frame,ref,centre,5 if predicted else 24)
        if offset is None:return False
        self.shift=(now,k,offset)
        if before is None:return False
        t,j,delta=before
        # Two different rings, in distinct frames, moving together. Only
        # this positive evidence prompts stereo refitting while playing.
        if k==j or now-t>=.65:
            return False
        parallel=(sum((a-b)**2 for a,b in zip(offset,delta))<=12**2 and
                  sum(a*b for a,b in zip(offset,delta))>0)
        return parallel or rotating(self.refs[j][0][0],ref[0],delta,offset)

    def seek(self,now):
        self.refs={}
        self.locked=False
        self.misses=self.missing=self.cursor=0
        self.shift=self.pending=None
        self.started=now
        self.next_check=self.next_fit=now+.06
        print('paper seek',self.rev,flush=True)

    def process(self,frame,now):
        if now<self.next_check:
            return
        if self.started is None and self.rev==0:self.started=now
        if self.locked and self.refs and now<self.hand_until:
            self.next_check=now+.045
            if self.moved(frame,now):
                self.seek(now)
            elif self.missing>len(self.refs):
                self.next_check=now+.012
            return
        self.next_check=now+.20
        if self.refs:
            self.probes+=1
            if anchored(frame,self.refs):
                if not self.locked:
                    print('paper ready',self.rev,'after_s',round(now-self.started,3),flush=True)
                self.locked=True
                self.last_checked=now
                self.misses=self.missing=0
                self.shift=None
                return
            self.misses+=1
            if self.misses<2:
                return
            self.seek(now)
            return
        if now<self.next_fit:
            return
        self.scans+=1
        started=time.monotonic()
        try:
            pose,uv=find_sheet(frame.copy(),self.cal,self.geo)
        except ValueError:
            self.pending=None
            return
        finally:
            # On A9 a full-frame search can exceed 0.5 s. Let the pending
            # DMA frame drain and publish fresh "paused" samples in between.
            self.next_fit=now+(time.monotonic()-started)+.30
        candidate=dict(self.cal,**pose)
        corners=world(candidate)[:4]
        prior=self.pending
        self.pending=corners
        if prior is None or np.max(np.linalg.norm(corners-prior,axis=1))>3.0:
            return
        refs=templates(frame,uv)
        if len(refs)<4 or not anchored(frame,refs):
            self.pending=None
            return
        movement=float(np.max(np.linalg.norm(corners-world(self.cal)[:4],axis=1)))
        # Avoid changing a calibrated coordinate system for stereo noise.
        if movement>=4.0:
            self.cal=candidate
        self.rev+=1
        self.pose=dict(rev=self.rev,axes=self.cal['axes'],origin_mm=self.cal['origin_mm'],
                       rings=len(refs),shift_mm=round(movement,2),residual=pose['residual'])
        self.refs=refs
        self.pending=None
        self.last_full=0.
        # Recheck the confirmed position in a fresh lease before allowing strokes.
        self.next_check=now+(time.monotonic()-started)+.045
        print('paper fit',self.pose,flush=True)

    def current(self,now):
        if not self.locked:
            return None
        if now-self.last_full>.50:
            self.last_full=now
            return self.pose
        return self.rev


class WatchedCapture:
    """Use the existing single-owner lease, not a second camera/VDMA process."""
    def __init__(self,hardware,watch):
        self.hardware,self.watch=hardware,watch

    def __getattr__(self,name):
        return getattr(self.hardware,name)

    def eyes(self,token):
        tables=self.hardware.eyes(token)
        now=time.monotonic()
        if now>=self.watch.next_check:
            # The matcher receives this frame later. Use the raw colour
            # tables to keep even the first frame of a stroke cheap.
            if self.watch.locked:
                rows=tables['R'][0]
                if any(r['color']=='yellow' and 60<=r['area_px']<=1100 for r in rows) and any(
                        r['color']=='blue' and r['area_px']>=40 for r in rows):
                    self.watch.hand(now)
            from vga_driver import BASE, SLOTS
            if self.hardware.token!=token or token['base'] not in SLOTS:
                raise RuntimeError('Invalid camera lease')
            frame=np.frombuffer(self.hardware.mem,'<u2',count=480*1280,
                                offset=token['base']-BASE).reshape(480,1280)
            try:
                self.watch.process(frame,now)
            finally:
                del frame
        return tables
