"""Generate the monochrome 1:1 A4 practice sheet on the development PC."""
import os
from pathlib import Path
from reportlab.lib.units import mm
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen.canvas import Canvas
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from key_layout import (WHITE, PITCH, WIDTH, DEPTH, BLACK_CENTERS, BLACK_WIDTH,
                      BLACK_FRONT, TARGETS, WHITE_STRIKE)

X, Y = 21., 88.  # Keep the A4 projection and measured A-D frame unchanged.


def draw(c):
    def line(x, y, u, v, weight=.3, gray=0):
        c.setStrokeGray(gray)
        c.setLineWidth(weight*mm)
        c.line(x*mm, y*mm, u*mm, v*mm)

    def rect(x, y, w, h, gray, radius=0):
        c.setFillGray(gray)
        c.roundRect(x*mm, y*mm, w*mm, h*mm, radius*mm, stroke=0, fill=1)

    def text(x, y, s, size=10, font='Body', align='left', gray=0):
        c.setFillGray(gray)
        c.setFont(font, size)
        fn = {'left': c.drawString, 'center': c.drawCentredString, 'right': c.drawRightString}
        fn[align](x*mm, y*mm, s)

    def target(x, y):
        # Isolate the whole square correlation window from the dark key face.
        c.setFillGray(1)
        c.circle(x*mm, y*mm, 5.3*mm, stroke=0, fill=1)
        c.setStrokeGray(0)
        c.setLineWidth(.4*mm)
        c.circle(x*mm, y*mm, 2.2*mm)
        line(x-3.2, y, x+3.2, y, .2)
        line(x, y-3.2, x, y+3.2, .2)
        c.setFillGray(0)
        c.circle(x*mm, y*mm, .46*mm, stroke=0, fill=1)

    bold = 'Helvetica-Bold'
    for k, h in enumerate((4, 6, 3, 5, 4)):
        rect(21+1.6*k, 277-h/2, 1, h, .08)
    text(32, 275, 'PianoMotion', 16, bold)
    text(189, 275.5, '双指练习    /    C4 – B4', 10, align='right')
    line(21, 269, 189, 269, .45)
    text(21, 256, '食指与中指交替', 20)
    text(21, 246, '按下后先抬指，再弹下一音。', 10)
    for i, (note, finger) in enumerate((('C4', '2   食指'), ('D4', '3   中指'), ('C4', '2   食指'))):
        x = 21+59*i
        rect(x, 225, 50, 14, .93, 1.4)
        text(x+5, 230, note, 15, bold)
        text(x+45, 230.5, finger, 10, align='right')
        if i != 2:
            line(x+52, 232, x+57, 232)
            for dy in (-1.5, 1.5):
                line(x+55.5, 232+dy, x+57, 232)
    text(105, 215, '远端', 9, align='center', gray=.3)

    # The key faces extend underneath the black keys. Keep all seams inside A-D.
    rect(X, Y, WIDTH, DEPTH, .09)
    for i, note in enumerate(WHITE):
        left = X+i*PITCH
        mid = left+PITCH/2
        rect(left+.24, Y+.36, PITCH-.48, DEPTH-.72, .76, 1.1)
        rect(left+.24, Y+2.1, PITCH-.48, DEPTH-2.5, 1, .9)
        line(left+.6, Y+DEPTH-1.4, left+PITCH-.6, Y+DEPTH-1.4, 1.7, .86)
        rect(mid-2.5, Y+WHITE_STRIKE-.35, 5, .7, .54, .34)
        text(mid, Y+13, note, 15, bold, 'center')
        text(mid, Y+7, ('Do', 'Re', 'Mi', 'Fa', 'Sol', 'La', 'Si')[i], 9,
             'Helvetica', 'center', .28)
    for mid in BLACK_CENTERS:
        left, bottom = X+mid-BLACK_WIDTH/2, Y+BLACK_FRONT
        h = DEPTH-BLACK_FRONT
        rect(left+.65, bottom-1, BLACK_WIDTH+.25, h, .72, .9)
        rect(left, bottom, BLACK_WIDTH, h, .02, .7)
        rect(left+.65, bottom+3.1, BLACK_WIDTH-1.3, h-3.6, .14, .45)
        line(left+1, bottom+3, left+BLACK_WIDTH-1, bottom+3, .35, .42)
        line(left+.8, bottom+4, left+.8, bottom+h-1, .22, .42)
    for label, (x, y), (dx, dy) in zip('ABCDEF', TARGETS,
            [(-5,-6), (5,-6), (5,5), (-5,5), (-1.5,6.8), (2,6.8)]):
        target(X+x, Y+y)
        text(X+x+dx, Y+y+dy, label, 9, bold, 'center', int(label in 'EF'))
    text(105, 79, '近端    /    演奏者一侧', 9, align='center')
    text(21, 65, '打印与定位', 12)
    line(49, 66.5, 189, 66.5, .25, .65)
    text(21, 55, 'A4 纵向，按实际大小（100%）打印。用直尺检查下方标尺，关闭“适合页面”。', 9.5)
    text(21, 47, '固定纸张，保持六个圆环无遮挡。A–D 用于定位，E、F 用于校验，灰色短线提示落指位置。', 9.5)
    text(21, 37, '实测键盘宽度  A–B  ________ mm                   实测键盘深度  A–D  ________ mm', 10)
    line(21, 22, 121, 22, .35)
    for j in range(11):
        line(21+10*j, 22, 21+10*j, 22+(4 if j%5==0 else 2), .25)
    for x, s, align in [(21, '0', 'left'), (71, '50', 'center'), (121, '100 mm', 'right')]:
        text(x, 16, s, 8, 'Helvetica', align)
    text(189, 20, '标称尺寸    168 × 120 mm', 9, align='right')


if __name__ == '__main__':
    out = Path(__file__).resolve().parent/'output/pdf/PianoMotion-A4.pdf'
    out.parent.mkdir(exist_ok=True, parents=True)
    pdfmetrics.registerFont(TTFont('Body', os.environ.get('PIANO_CJK', 'C:/Windows/Fonts/msyh.ttc'),
                                   subfontIndex=0))
    canvas = Canvas(str(out), pagesize=A4, invariant=1)
    canvas.setTitle('PianoMotion | C4 - B4')
    draw(canvas)
    canvas.showPage()
    canvas.save()
    print(out)
