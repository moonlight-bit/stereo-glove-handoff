"""PC-only packaging. Include a timing-gated bit/HWH only with --j6-release."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[1]
HAND=Path('modules/vision/vivado/optimized_xyz/software/marker_ingress_v2')
FILES="""Makefile core.cpp hand565.cpp piano.py key_layout.py observe.py exercise.json
fixtures.py practice.py j6.py coach.py orange.py display565.py teaching_view.py benchmark.py calibrate.py
locate.py check_sheet.py evaluate.py paper.py reference.cjs stage.py
concert.py tracking.py paper_follow.py bake_shadow.py bake_concert.py
posture.py repertoire.py perform.py preview_audio.py test_music.py score_editor.html stereo_budget.py
scores/joy-five.csv scores/joy-duet.csv scores/chord-check.csv MUSIC.md
NEXT.md MULTIHAND.md trace_capacity.py test_capacity.py
FOUR.md four_capture.py four_live.py four_lesson.py four_track.py four_view.py four_hud.png test_four.py
MAT.md mat_eval.py mat_motion.py mat_replay.py mat_markers.py mat_template.py test_mat.py
scores/four-check.csv output/pdf/PianoMotion-Mat-A4.pdf
WIDE.md wide_live.py wide_keys.py wide_hud.png wide_range.py wide_replay.py wide_report.py wide_mat.py test_wide.py
concert/SHADOW_LICENSE.txt concert/shadow.json concert/shadow.png
concert/glyphs.json concert/glyphs.png concert/grand.png concert/keys.png
test_piano.py test_screen.py test_paper.py README.md J6.md J6_trials.json stage_j6.py
preview/arm-wrong_finger.png preview/keyboard.png preview/concert.png preview/wide.png
CONCERT.md output/pdf/PianoMotion-A4.pdf""".split()
SHARED="""handoff/PIANO_MOTION_PROJECT.md handoff/calibration/stereo_vga5.npz modules/vision/software/ps/hdmi_helper.py
contracts/vga60_joints.md modules/vision/vivado/vga60/runtime/vga_match.py
modules/vision/vivado/vga60/runtime/angle_filter.py""".split()


def build(dest,j6_release=None):
    paths=[Path('modules/piano')/name for name in FILES]+[Path(f) for f in SHARED]
    paths.extend(HAND/p for p in ['hand_math.js','hand_view.js','glove_roi.py',
                                  'sticker_meter.py','sticker_track.py','dual_track.py'])
    data={p.as_posix():(ROOT/p).read_bytes() for p in paths}
    refs=subprocess.check_output(['node','reference.cjs'],cwd=str(HERE))
    if len(refs.splitlines())!=128 or not all(len(json.loads(s)['p'])==21 for s in refs.splitlines()):
        raise ValueError('Invalid JS reference')
    data['modules/piano/build/refs.jsonl']=refs.replace(b'\r\n',b'\n')
    data['README.txt']=("""PianoMotion  |  ACZ7015  |  RGB565
在解压目录以普通用户执行以下命令。需要 g++、make、Python 3.6+、NumPy、OpenCV、Pillow 和 DejaVu 字体。
sha256sum -c SHA256SUMS
cd modules/piano
make test
python3 -B fixtures.py
python3 -B practice.py --cycles 4
python3 -B benchmark.py

测试使用模拟观测，在进程内存里绘制，不会启动采集、写入 HDMI 或加载位流。
复现详细说明见 modules/piano/README.md。
已包含原始双目标定、纸键练习纸和离线工具的依赖。视觉工程及历史实验链接需在完整仓库中查看。
""").encode('utf8')
    if j6_release:
        from stage_j6 import include
        include(data,j6_release)
    data['SHA256SUMS']=''.join(hashlib.sha256(data[f]).hexdigest()+'  '+f+'\n'
                               for f in sorted(data)).encode('ascii')
    with zipfile.ZipFile(str(dest),'x',zipfile.ZIP_DEFLATED,compresslevel=9) as z:
        for name,payload in data.items():
            z.writestr(name,payload)
    with zipfile.ZipFile(str(dest)) as z:
        if z.testzip() or any(z.read(k)!=v for k,v in data.items()):
            raise ValueError('corrupt archive')
    print(dest,len(data),'files',hashlib.sha256(dest.read_bytes()).hexdigest())


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output',type=Path)
    parser.add_argument('--j6-release',type=Path,help='Vivado combined build release directory')
    args=parser.parse_args()
    build(args.output,args.j6_release)
