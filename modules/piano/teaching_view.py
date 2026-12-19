"""ARM software reference renderer. Only writes preview images, never writes DDR or HDMI."""
from functools import lru_cache
import time
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageColor
from piano import fk, Engine,Lesson,BASE,KEYS,load,NAMES

INK='#0b1423'
PANEL='#13243a'
MUTED='#93abc5'
TEXT='#edf5ff'
GOLD='#ffcb64'
TEAL='#46e0cf'
RED='#ff8577'
GREEN='#75e8a8'
STEEL='#5f7a98'

@lru_cache(maxsize=32)
def font(size,bold):
    linux='/usr/share/fonts/truetype/dejavu/DejaVuSans'+('-Bold' if bold else '')+'.ttf'
    win='C:/Windows/Fonts/'+('segoeuib' if bold else 'segoeui')+'.ttf'
    return ImageFont.truetype(linux if Path(linux).is_file() else win,size)


@lru_cache(maxsize=96)
def glyphs(s,n,b):
    f=font(n,b)
    w=f.getlength(s) if hasattr(f,'getlength') else f.getsize(s)[0]
    mask=Image.new('L',(int(w)+5,2*n))
    ImageDraw.Draw(mask).text((0,0),s,font=f,fill=255)
    return mask,w


def txt(d,x,y,s,n=18,c=TEXT,b=True,align=0):
    mask,w=glyphs(s,n,b)
    d.bitmap((int(x-w*align),int(y)),mask,fill=c)


rgb=lru_cache(maxsize=40)(ImageColor.getrgb)


@lru_cache(maxsize=8)
def disk(r):
    mask=Image.new('L',(2*r+1,2*r+1))
    ImageDraw.Draw(mask).ellipse((0,0,2*r,2*r),fill=255)
    return mask


def circle(d,x,y,r,c):
    d.bitmap((x-r,y-r),disk(r),fill=rgb(c))


def hand(d,points,active,tint,visible):
    # Depth sorted capsules, palm and joints, with measured and inferred digits separated.
    zorder=[]
    for i,(x,y,z) in enumerate(points):
        digit=(i-1)//4+1
        if digit in (2,3) and digit not in visible: continue
        if i and (i-1)%4:
            a,b,dep=points[i-1]
            zorder.append(((dep+z)/2,'bone',i))
        zorder.append((z-5,'joint',i))
    zorder.append((1,'palm',0))
    for _,mode,i in sorted(zorder,reverse=True):
        j=(i-1)//4+1
        bright=j==active
        x,y,_=points[i]
        if mode=='palm':
            px,py,_=points[0]
            outline=[(px+dx,py+dy) for dx,dy in
                    [(-60,-126),(-19,-139),(31,-129),(63,-110),(68,-63),(37,3),(-36,3),(-68,-39)]]
            d.polygon(outline,fill=rgb('#648099'),outline=rgb(INK))
            d.polygon([(px-48,py-98),(px+37,py-105),(px+50,py-68),(px+22,py-16),
                       (px-22,py-16),(px-51,py-62)],fill=rgb('#263f58'),outline=rgb('#9ab2c8'))
            d.rectangle((px-26,py-65,px+26,py-60),fill=rgb(tint))
            d.rectangle((px-36,py-12,px+36,py+14),fill=rgb('#355068'),outline=rgb(INK))
        elif mode=='bone':
            a,b,_=points[i-1]
            for width,c in [(23,INK),(19,tint if bright else '#92acc2'),(9,'#36506b'),
                            (3,tint if bright else '#668ba6')]:
                d.line((a,b,x,y),fill=rgb(c),width=width)
        else:
            for r,c in [(13,INK),(11,tint if bright else '#7696b3'),(6,'#2e4860')]:
                circle(d,x,y,r,c)
    x,y,_=points[4*active]
    circle(d,x,y,18,INK)
    circle(d,x,y,15,tint)
    txt(d,x,y-13,str(active),20,INK,True,.5)


def panel(im,x,label,note,finger,tint,mark):
    d=ImageDraw.Draw(im)
    d.rectangle((x,211,x+578,643),fill=PANEL)
    d.rectangle((x,211,x+578,214),fill=tint)
    txt(d,x+22,231,label,17,tint)
    summary='{}    /    {}'.format(note,'INDEX  2' if finger==2 else 'MIDDLE  3') if finger else 'NO SCORE'
    txt(d,x+556,226,summary,21,TEXT,True,1)
    for k,desc in enumerate(KEYS):
        a=x+23+k*76
        c=mark if desc==note else '#d6e3ee'
        d.rectangle((a,281,a+71,478),fill='#819bb5')
        d.rectangle((a,281,a+71,471),fill=c)
        txt(d,a+36,296,desc,20,'#1c3143',True,.5)
    if not finger:
        txt(d,x+289,538,'Waiting for a fresh observation',20,MUTED,False,.5)


def pose(x,note,finger,angles):
    bends=[.015,.22,.23,.31,.32]
    _,p=fk(bends,angles)
    anchor=p[4*finger]
    return [(int(x+59+KEYS.index(note)*76+(u-anchor[0])*1.52),
             int(362+(v-anchor[1])*1.52),depth) for u,v,depth in p]


def backdrop(code,goal_note,gf,note,finger,pos):
    im=Image.new('RGB',(1280,720),INK)
    d=ImageDraw.Draw(im)
    for i,l in enumerate((18,29,23,31,16)):
        d.rectangle((50+i*7,47-l//2,53+i*7,47+l//2),fill=TEAL)
    txt(d,100,29,'PianoMotion',26)
    txt(d,1233,36,'ACZ7015     /     SYNTHETIC EXERCISE',15,MUTED,True,1)
    d.line((48,79,1232,79),fill='#28415e',width=2)
    which='index' if gf==2 else 'middle'
    headers={'wrong_finger':('Right note, wrong finger','Keep {}. Use your {} finger ({}).'.format(goal_note,which,gf),RED),
             'wrong_key':('Try the highlighted key','Move from {} to {}. Use finger {}.'.format(note,goal_note,gf),RED),
             'correct':('Correct note and finger','Release the key before the next stroke.',GREEN),
             'untracked':('Tracking paused','Lift your finger to resume. This is not scored.',MUTED)}
    head,sub,color=headers[code]
    txt(d,48,93,head,35,color)
    txt(d,50,149,sub,20,TEXT,False)
    for i,k in enumerate(('C4','D4','C4')):
        a=891+i*117
        d.rectangle((a,109,a+105,168),fill=TEAL if i<pos else GOLD if i==pos else PANEL)
        txt(d,a+52,122,k,24,INK if i<=pos else MUTED,True,.5)
    panel(im,48,'DEMONSTRATION',goal_note,gf,GOLD,GOLD)
    hand(d,pose(48,goal_note,gf,[27 if j==gf else 0 for j in (2,3)]),gf,GOLD,{2,3})
    panel(im,654,'PLAYER',note,finger,TEAL,GREEN if code=='correct' else RED)
    txt(d,48,667,'2   Index      3   Middle',16,TEXT)
    txt(d,1231,667,'C4   /   D4   /   C4       •       Self-paced finger practice',16,MUTED,False,1)
    return im


class Preview:
    """Reuse the screen. Consumers must copy if they want to retain a past frame."""
    def __init__(self):
        self.key=None
        self.dirty=None

    def paint(self,state):
        code,goal,hit,angles,visible,pos=state
        note,finger=hit.get('note'),hit.get('finger')
        key=(code,goal['note'],goal['finger'],note,finger,pos)
        if key!=self.key:
            self.bg=backdrop(*key)
            self.im=self.bg.copy()
            self.key=key
            self.dirty=None
        elif self.dirty:
            self.im.paste(self.bg.crop(self.dirty),self.dirty)
        if finger and finger in visible:
            points=pose(654,note,finger,angles)
            hand(ImageDraw.Draw(self.im),points,finger,TEAL,visible)
            xs,ys,_=zip(*points)
            x,y,_=points[0]
            self.dirty=(max(0,min(x-70,min(xs)-20)),max(0,min(y-140,min(ys)-20)),
                        min(1280,max(x+71,max(xs)+21)),min(720,max(y+16,max(ys)+21)))
        return self.im


def main():
    from fixtures import demo
    from calibrate import fit
    from fixtures import samples
    eng=Engine(fit(samples()))
    lesson=Lesson(load(BASE/'exercise.json'))
    states={}
    for row in demo():
        events=eng.step(row)
        angles=[eng.angles.get(k) for k in NAMES]
        visible={j for j,k in enumerate(NAMES,2) if k in eng.seen}
        if len(visible)<2 and lesson.target:
            states['untracked']=('untracked',lesson.target,{},angles,visible,lesson.pos)
        for evt in events:
            if evt['kind']!='on':continue
            goal=lesson.target
            code=lesson.judge(evt)
            states.setdefault(code,(code,goal,evt,angles,visible,lesson.pos))
    view=Preview()
    for name,s in states.items():
        view.paint(s).save(str(BASE/'build'/(name+'.png')))
    import math
    ticks=[]
    ex=states['wrong_finger']
    view.paint(ex)
    for i in range(180):
        angles=[26+12*math.sin(i*.13),12+8*math.cos(i*.09)]
        state=ex[:3]+(angles,)+ex[4:]
        t=time.perf_counter()
        frame=view.paint(state)
        ticks.append(1000*(time.perf_counter()-t))
        if i%45==0:
            assert frame.tobytes()==Preview().paint(state).tobytes(), 'stale pixels'
    print('Synthetic images',sorted(states),'1280x720 warm paint ms mean, p95, max',
          *[round(n,3) for n in (sum(ticks)/len(ticks),sorted(ticks)[170],max(ticks))])

if __name__=='__main__':main()
