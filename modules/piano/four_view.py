"""Chinese J6 prompts for the two-hand trial. Bake the static ribbon on a development PC."""
from pathlib import Path
import os
from PIL import Image, ImageDraw, ImageFont
import numpy as np

from concert import target
from four_lesson import HOME, IDS, STEPS
from display565 import pack

HERE = Path(__file__).resolve().parent
ATLAS = HERE/'four_hud.png'
GOLD, TEAL, INK = '#ffd785', '#70e5d2', '#10171e'
NAMES = ('左中指','左食指','右食指','右中指')
MESSAGES = [
    ('四指轻触灰线', '按住 C4、D4、G4、A4，等四个指示灯都变绿'),
    ('四指一起抬高', '向上抬约 2 厘米，保持到出现金色提示'),
    ('正确，全部抬起', '等下一个金色提示再落键'),
    ('请全部抬起', '核对指法和琴键，等金色提示后再试'),
    ('请全部抬起', '和弦请同时落键，两指之间尽量少于 95 毫秒'),
    ('练习完成', '可以放松双手了'),
    ('本轮结束', '已保存本轮数据，可以放松双手'),
] + [('请弹   '+'   +   '.join(HOME[k] for k in group),
      '第 %d / %d 步     %s'%(n+1,len(STEPS),'、'.join(NAMES[IDS.index(k)] for k in group)))
     for n,group in enumerate(STEPS)] + [
    ('请把双手移出画面', '正在定位纸面，看到提示后再把双手放回琴键'),
    ('纸面已定位，请抬起四指', '保留练习进度，等金色提示后再落键')]


def bake():
    font = os.environ.get('PIANO_CJK','C:/Windows/Fonts/msyhbd.ttc')
    fonts = {i:ImageFont.truetype(font,i) for i in (19,22,25,43)}
    atlas = Image.new('RGB',(1280,150*len(MESSAGES)+5*80),INK)
    d = ImageDraw.Draw(atlas)
    def center(x,y,s,n,color):
        d.text((x,y),s,font=fonts[n],fill=color,anchor='mm')
    for i,(title,hint) in enumerate(MESSAGES):
        y = 150*i
        center(640,y+49,title,43,TEAL if i in (1,2,5) else GOLD)
        center(640,y+109,hint,25,'#e9ecef')
    for i,k in enumerate(IDS):
        x = i*320
        for j,(flag,col) in enumerate(zip(('未识别','已跟踪','已就位','已按下','请调整'),
                                         ('#fa8a85','#a6b6c7',TEAL,TEAL,GOLD))):
            y = 150*len(MESSAGES)+80*j
            d.rounded_rectangle((x+12,y+2,x+308,y+71),radius=12,fill='#1b2833')
            center(x+85,y+35,NAMES[i]+'  '+HOME[k],22,'#f6f6f6')
            center(x+240,y+35,flag,19,col)
    atlas.save(ATLAS)


class View:
    def __init__(self):
        with Image.open(str(HERE/'concert/grand.png')) as img:
            self.pixels = pack(img)
        with Image.open(str(ATLAS)) as img:
            self.atlas = pack(img)
        self.pixels[460:] = self.atlas[0,0]
        self.badges = {}
        self.last = None
        for k in IDS:
            x,_ = target(HOME[k])
            for i,bg in enumerate(('#e8e6dc',GOLD,TEAL)):
                tile = Image.new('RGB',(70,67),bg)
                d = ImageDraw.Draw(tile)
                f = ImageFont.truetype('C:/Windows/Fonts/segoeuib.ttf' if os.name=='nt' else
                                       '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',24)
                size = d.textbbox((0,0),k,font=f) if hasattr(d,'textbbox') else (0,0,*f.getsize(k))
                d.text(((70-size[2])/2, (64-size[3])/2),k,INK,font=f)
                self.badges[k,i] = pack(tile)

    def update(self, trial, hits, stop=False, paper=False):
        phase = trial.phase
        if stop:
            banner = 6
        elif paper:
            banner = len(MESSAGES)-2
        elif phase == 'play':
            banner = 7+trial.pos
        elif phase == 'release':
            banner = {'ok':2, 'late':4, 'paper':len(MESSAGES)-1}.get(trial.feedback,3)
        else:
            banner = {'touch':0,'lift':1,'done':5}[phase]
        def state(k):
            if k not in hits:
                return 0
            pad = hits[k]['pad']
            if phase == 'touch':
                return 2 if trial.at_home(k,pad) else 4
            if phase in ('lift','release'):
                return 2 if trial.raised(k,pad) else 4
            return 3 if k in trial.held else 1
        flags = tuple(state(k) for k in IDS)
        active = () if stop or paper else trial.target
        if (banner,flags,active) == self.last:
            return False
        self.last = banner,flags,active
        return True

    def copy_page(self, dst, old):
        # Each J6 page has its own prior tiles. Avoid repainting 1280x230 for
        # every tracking change, especially during the chord confirmation window.
        banner,flags,active = self.last
        if old is None:
            dst[:] = self.pixels
        if old is None or old[0] != banner:
            dst[490:640] = self.atlas[banner*150:banner*150+150]
        for i,(k,j) in enumerate(zip(IDS,flags)):
            if old is None or j != old[1][i]:
                y = 150*len(MESSAGES)+j*80
                dst[640:,i*320:i*320+320] = self.atlas[y:y+80,i*320:i*320+320]
            x,_ = target(HOME[k])
            dst[306:373,x-35:x+35] = self.badges[k,2 if j in (2,3) else int(k in active)]
        return self.last


if __name__ == '__main__':
    bake()
