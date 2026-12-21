"""Shared dorsal right-hand projection. Only the cyan contact rings are measurements."""
import math
from concert import target
from key_layout import WHITE

# Projected offsets from the wrist. A five-note hand position, thumb to little.
HOME=(-350,-195,-40,115,270)
REST=(-300,-158,-46,59,150)
ARCH=(-48,-210,-236,-204,-153)
SX,SY=.76,.72
KEY_SCALE=.63


def strike(note,f):
    x,y=target(note)
    # The short thumb plays close to the front, middle further in.
    return x,y+(round((69,0,-22,5,31)[f-1]*KEY_SCALE) if note in WHITE else 0)


def teacher(chord,pressure):
    """Use the key locations and digit numbers, including simultaneous notes."""
    tips={f:strike(note,f) for note,f in chord}
    wx=round(sum(x-HOME[f-1]*KEY_SCALE for f,(x,y) in tips.items())/len(tips))
    wy=round(sum(y-(-62,-205,-226,-201,-169)[f-1]*SY for f,(x,y) in tips.items())/len(tips))
    if all(n in WHITE for n,f in chord):
        wy=target('E4')[1]+round(207*SY)
    # Include the key-to-key depth change in the wrist, not just in one finger.
    wy-=round((1-pressure)*11)
    parts={}
    for f in range(1,6):
        if f in tips:
            x,y=tips[f]
            parts[f]=(x,y-round((1-pressure)*27),round(2+pressure),32)
        else:
            x=wx+round(REST[f-1]*SX)
            for j,(a,b) in tips.items():
                if j>f:x=min(x,a-round(87*SX)*(j-f))
                if j<f:x=max(x,a+round(87*SX)*(f-j))
            parts[f]=(x,wy+round((ARCH[f-1]-(6 if f in (1,4,5) else 14))*SY),3,26)
    return (wx,wy),parts


def player(points,tips,offsets):
    guesses={}
    for f,(x,y) in tips.items():
        angle=points[f][3]
        length=(232 if f==2 else 247)-min(85,angle)*.64
        # Preserve the measured separation; scale only the inferred palm centre.
        guesses[f]=(x-HOME[f-1]*KEY_SCALE,y+length*SY)
    active=[f for f in guesses if points[f][-1]] or list(guesses)
    if len(active)==1:
        f=active[0]
        ax,ay=offsets.get(f,(0,0))
        wx,wy=guesses[f][0]+ax,guesses[f][1]+ay
    else:
        wx=round(.34*guesses[2][0]+.66*guesses[3][0])
        wy=round(.5*(guesses[2][1]+guesses[3][1]))
        if all(points[f][-1] for f in active):
            offsets.update({f:(wx-x,wy-y) for f,(x,y) in guesses.items()})
    wx,wy=round(wx),round(wy)
    parts={}
    # A fading track must never erase an individual finger. Only the badges
    # use per-track opacity. Fill unseen fingers in a relaxed, unscored pose.
    opacity=max(p[4] for p in points.values())
    for f in (2,3):
        rx=wx+round(REST[f-1]*SX)
        ry=wy+round(ARCH[f-1]*SY)
        x,y=tips.get(f,(rx,ry))
        blend=points[f][4]/max(1,opacity) if f in tips else 0.
        bend=min(4,max(0,1+round(points[f][3]/27))) if f in tips else 3
        parts[f]=(round(rx+blend*(x-rx)),round(ry+blend*(y-ry)),bend,opacity)
    return (wx,wy),parts


def project_digits(tiles,prefix,wrist,parts):
    """Keep joints attached. For impossible measurements keep the exact badge separately."""
    wx,wy=wrist
    roots=tiles[prefix+'palm']['roots']
    prev=None
    for f,(rx,ry) in enumerate(roots,1):
        if f not in parts:continue
        x,y,bend,alpha=parts[f]
        rootx,rooty=wx+rx,wy+ry
        if prev is not None:
            x=max(x,prev+round(94*SX))
        dx,dy=x-rootx,min(-round(72*SY),y-rooty)
        # Limit sideways abduction of the four fingers. The thumb rotates
        # around its own, much lower carpometacarpal joint.
        limit=round(230*SX) if f==1 else min(round(158*SX),round(-dy*(.98 if prefix=='blue' else .92)))
        dx=max(-limit,min(limit,dx))
        if prefix=='blue':
            # Stay inside the web spaces of the baked thumb and ring finger.
            dx=max(-88,min(24,dx)) if f==2 else max(-30,min(63,dx))
            length=round((230 if f==2 else 246)*SY)
            dy=min(-round(length*.72),max(-round(length*1.12),dy))
        if f==1:
            dx=min(-round(90*SX),dx)
            bend=int(bend>=3)
        else:
            # Pick a projected MJCF pose close to the requested reach.
            # Favour the measured bend when multiple poses fit.
            reach=math.hypot(dx,dy)
            base=prefix+str(f)+'_'
            def cost(i):
                length=math.hypot(*tiles[base+str(i)]['tip'])
                return abs(length-reach)+4*abs(i-bend)
            bend=min(range(5),key=cost)
        name=prefix+str(f)+'_'+str(bend)
        prev=rootx+dx
        yield name,rootx,rooty,dx,dy,alpha
