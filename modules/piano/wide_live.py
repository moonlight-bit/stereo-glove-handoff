"""J6 range trial. Bake CJK graphics on PC and run on the same verified camera path."""
import argparse
import json
import os
from pathlib import Path
import signal
import time

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from display565 import pack, snapshot
from four_lesson import IDS
from four_live import run
from wide_keys import WideTrial, SEAMS

ROOT = Path(__file__).resolve().parent
INK = '#101922'
GOLD = '#ffcf78'
CYAN = '#70e5d2'
NAMES = dict(zip(IDS,('左中指','左食指','右食指','右中指')))
PROMPTS = [
    ('双手先移开', '正在用六个圆环定位键盘'),
    ('先在琴键上轻触灰线', '左中指 C4      左食指 D4                   右食指 G4      右中指 A4'),
    ('请在灰线上方抬起四指', '原地抬高约 2 厘米，保持 1 秒，等出现 C3 再移向两侧'),
    ('正确，先抬起四指', '看到下一条金色提示再落键'),
    ('请抬起四指再试一次', '让青色指示点对准金色琴键，手指落在灰线的延长线上'),
    ('请抬起四指', '核对落键位置，和弦的所有手指需要同时落下'),
    ('验证完成', '可以放松双手了'),
    ('本轮结束', '可以放松双手了'),
    ('已重新定位，请抬起四指', '等待下一条金色提示，再落键'),
]


def middle(i,n):
    return int(round(640+1110*((i+.5)/n-.5)))

def bake(n,path):
    font = os.environ.get('PIANO_CJK','C:/Windows/Fonts/msyhbd.ttc')
    f = {s:ImageFont.truetype(font,s) for s in (16,19,23,26,37)}
    trial = WideTrial(dict(plane=dict(key_mm=24.,depth_mm=120.)),n)
    prompts = list(PROMPTS)
    for i,group in enumerate(trial.program):
        line = '     +     '.join(NAMES[k]+'  '+v for k,v in group.items())
        prompts.append((line, '第 %d / 7 步     ·     请沿灰线向两侧移，青点对准金色琴键再落指'%(i+1)))
    atlas = Image.new('RGB',(1280,720+len(prompts)*146),INK)
    d = ImageDraw.Draw(atlas)
    def text(x,y,s,size,col):
        d.text((x,y),s,font=f[size],fill=col,anchor='mm')
    for i,(title,hint) in enumerate(prompts):
        y = 720+i*146
        text(640,y+52,title,37,CYAN if i in (2,3,6) else GOLD)
        text(640,y+110,hint,23,'#d6dee6')
    d.rectangle((54,148,1225,490),fill='#070b0f')
    d.rectangle((84,167,1196,174),fill='#982d33')
    for i,key in enumerate(trial.white_names):
        l,r = middle(i-.5,n)+1,middle(i+.5,n)-2
        d.rounded_rectangle((l,176,r,473),4,'#b6b2a8')
        d.rounded_rectangle((l,176,r,465),3,'#f9f7ed')
        d.rectangle((l,176,r,189),fill='#dad9d3')
        text(middle(i,n),435,key,19,'#353e44')
    for i in range(1,n):
        if i%7 in SEAMS:
            x = middle(i-.5,n)
            w = round(1110/n*.26)
            d.rounded_rectangle((x-w,176,x+w,358),3,'#060809')
            d.rounded_rectangle((x-w+3,176,x+w-3,347),2,'#20262b')
            d.rectangle((x-w+4,341,x+w-4,345),fill='#525960')
    for k,i in trial.edge.items():
        text(middle(i,n),563,NAMES[k],16,'#c6d5df')
    text(640,554,'L3    L2                                      R2    R3',19,'#92a3b1')
    d.line([(80,593),(1200,593)],fill='#31414c',width=2)
    text(640,638,'中指对应上排青点，食指对应下排       ·       每步结束，四指都要抬起',26,'#ebf0f3')
    text(640,687,'PIANOMOTION      /      %d 键音域测试      /      C3  –  %s'%(trial.info()['notes'],trial.white_names[-1]),19,'#8fabbc')
    atlas.save(path)


class RangeView:
    def __init__(self,path):
        with Image.open(str(path)) as im:
            self.atlas = pack(im)
        if self.atlas.shape!=(720+146*(len(PROMPTS)+7),1280):
            raise ValueError('Rebake the J6 graphics for this version')
        self.pixels = self.atlas[:720]
        # The J6 pages are O_SYNC device memory. On Cortex-A9 a strided
        # 32-bit store to an odd RGB565 pixel can raise SIGBUS. Compose
        # any variable-X graphics in normal RAM and copy full rows only.
        self.band = self.pixels[364:411].copy()
        self.track = self.pixels[490:544].copy()
        self.dots = []
        for on in (False,True):
            img = self.pixels[493:514,0:21].copy()
            cv2.circle(img,(10,10),10,0x2550 if not on else 0xffea,-1)
            cv2.circle(img,(10,10),7,0x4f9b if not on else 0x07e0,-1)
            self.dots.append(img)
        self.last,self.next = None,0.

    def update(self,trial,hits,stop=False,paper=False):
        if stop:
            msg = 7
        elif paper:
            msg = 0
        elif trial.phase=='play':
            msg = len(PROMPTS)+trial.pos
        elif trial.phase=='release':
            msg = {'ok':3,'late':5,'paper':8}.get(trial.feedback,4)
        else:
            msg = dict(touch=1,lift=2,done=6)[trial.phase]
        now = time.monotonic()
        if self.last and self.last[0]==msg and now<self.next:
            return False
        active = [] if msg<len(PROMPTS) else [trial.edge[k] for k in trial.target]
        dots = []
        if msg not in (0,6,7):
            for k in IDS:
                if k not in hits:
                    continue
                x,y,z = hits[k]['pad']
                u = int(round((85+(x-trial.x0)*1110/trial.width)/3))*3
                on = trial.at_home(k,(x,y,z)) if msg==1 else k in trial.held
                dots.append((min(1258,max(22,u)),503 if k[1]=='3' else 531,on))
        state = (msg,tuple(active),tuple(dots))
        self.next = now+.085
        if self.last==state:
            return False
        self.last = state
        return True

    def copy_page(self,dst,old):
        msg,active,dots = self.last
        if old is None:
            dst[:] = self.pixels
        if old is None or old[0]!=msg:
            y = 720+146*msg
            dst[:146] = self.atlas[y:y+146]
        if old is None or old[1]!=active:
            self.band[:] = self.pixels[364:411]
            for i in active:
                u = middle(i,15)
                self.band[6:40,u-29:u+29] = 0xc421
                self.band[6:35,u-29:u+29] = 0xfe45
            dst[364:411] = self.band
        self.track[:] = self.pixels[490:544]
        for u,v,on in dots:
            self.track[v-500:v-479,u-10:u+11] = self.dots[int(on)]
        dst[490:544] = self.track
        return self.last


def preview(path,out):
    trial = WideTrial(dict(plane=dict(key_mm=24.,depth_mm=120.)))
    trial.phase,trial.pos = 'play',6
    view = RangeView(path)
    view.update(trial,{k:dict(pad=(x,30.,15.)) for k,x in trial.info()['target_x_mm'].items()})
    page = np.empty_like(view.pixels)
    view.copy_page(page,None)
    snapshot(page).save(out)


def scan_test(path,sink,cycles=8):
    """Only exercise display page writes. No camera and no test data published."""
    trial = WideTrial(dict(plane=dict(key_mm=24.,depth_mm=120.)))
    view = RangeView(path)
    trial.phase = 'play'
    start = time.monotonic()
    for i in range(7*cycles):
        trial.pos = i%7
        hits = {k:dict(pad=(x+(i%9-4)*1.5,30.,15.))
                for k,x in trial.info()['target_x_mm'].items()}
        view.update(trial,hits)
        sink.present(view)
        sink.finish(time.monotonic()-start)
    view.update(trial,{},stop=True)
    sink.present(view)
    stats = sink.finish(time.monotonic()-start)
    if (stats['underflows'] or stats['format_errors'] or
            stats['acknowledged']!=7*cycles+1):
        raise RuntimeError('Incomplete scanout: '+str(stats))
    print('Display only',stats)


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--atlas',type=Path,default=ROOT/'wide_hud.png')
    parser.add_argument('--bake',action='store_true')
    parser.add_argument('--preview',type=Path)
    parser.add_argument('--scan-test',action='store_true',help='J6 synthetic page check, no capture')
    parser.add_argument('--sheet',type=Path)
    placement = parser.add_mutually_exclusive_group()
    placement.add_argument('--offset-mm',type=float,default=0.,
                           help='Shift only the test keys along paper X, positive towards B4')
    placement.add_argument('--mat',action='store_true',
                           help='Stickered mat, ruler spans C4..B4 (7 whites) or C3..B4 (14 whites)')
    parser.add_argument('--out',type=Path)
    parser.add_argument('--seconds',type=int,default=90)
    args = parser.parse_args()
    if args.bake:
        bake(15,args.atlas)
    if args.preview:
        preview(args.atlas,args.preview)
    if args.scan_test:
        from j6 import display
        with display() as sink:
            scan_test(args.atlas,sink)
    elif not args.bake and not args.preview:
        if not args.sheet or not args.out or not 1<=args.seconds<=150:
            parser.error('Use --sheet, --out and a time limit of 1..150 seconds')
        from j6 import display
        sheet = json.loads(args.sheet.read_text(encoding='utf8'))
        if args.mat:
            trial = WideTrial.for_mat(sheet)
        else:
            if abs(sheet['plane']['key_mm']-24.)>1. or abs(sheet['plane']['depth_mm']-120.)>5:
                parser.error('Use the 168 mm A4 reference or --mat with measured C4..B4')
            trial = WideTrial(sheet,offset_mm=args.offset_mm)
        view = RangeView(args.atlas)
        stop = [False]
        def request(*unused):
            stop[0] = True
        for sig in (signal.SIGINT,signal.SIGTERM,signal.SIGHUP):
            signal.signal(sig,request)
        cv2.setNumThreads(1)
        with args.out.open('x') as out, display() as sink:
            report,rows = run(sheet,args.seconds,sink,stop,trial=trial,view=view)
            report['wide'] = trial.info()
            print(json.dumps(report),flush=True)
            json.dump(dict(report=report,rows=rows),out,separators=(',',':'),allow_nan=False)
