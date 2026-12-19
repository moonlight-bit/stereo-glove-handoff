"""Build a standalone fb41121a capture + joint runtime archive on the PC."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
VISION = Path('modules/vision/vivado')
VGA = VISION/'vga60'
SOFT = VISION/'optimized_xyz/software'
INTEGRATION = Path('integration')
CAL = Path('handoff/calibration')

# Explicit paths only. No local SSH helpers, recordings, or machine configuration.
GROUPS = [
    (INTEGRATION, ['VGA60_PCLK.md', 'vga60_pclk_results.json', 'vga60_pclk_windows.csv',
                   'verify_pclk_motion.py']),
    (INTEGRATION/'software/pc', ['vga_live.py','vga_monitor.py','VGA_LIVE.md']),
    (INTEGRATION/'software/ps', ['vga_joints.py','joint_input.py','board_stream.py',
                                 'vision_latest.py','wrist_ring.py']),
    (VGA/'runtime', ['vga_match.py','vga_driver.py','angle_filter.py','MATCH.md']),
    (SOFT/'marker_ingress_v2', ['dual_track.py','sticker_track.py','glove_roi.py','sticker_meter.py']),
    (SOFT, ['glove_color_thresholds.json']),
    (Path('modules/strain/software/ps'), ['strain_uart.py']),
    (CAL, ['glove_pclk5.json','stereo_vga5.json','stereo_vga5.npz']),
]


def package(target):
    if target.exists():
        raise FileExistsError('Use a new zip path: ' + str(target))
    sys.path.insert(0, str(ROOT/VGA/'aec'))
    from stage import stage
    subprocess.run([sys.executable,'-B',str(ROOT/INTEGRATION/'verify_pclk_motion.py')],check=True)
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)/'release'
        stage(base,pclk=True)
        files = {p.relative_to(base).as_posix():p.read_bytes() for p in base.rglob('*') if p.is_file()}
    for parent, names in GROUPS:
        for name in names:
            path = parent/name
            files[path.as_posix()] = (ROOT/path).read_bytes()
    evidence = json.loads(files['integration/vga60_pclk_results.json'])
    if sha256(files['board/pl_stereo_native60.bit']).hexdigest() != evidence['bit_sha256']:
        raise ValueError('Bitstream does not match recorded trial')
    for name, digest in evidence['calibration_and_thresholds'].items():
        data = files[(CAL/name).as_posix()]
        if sha256(data).hexdigest() != digest:
            raise ValueError('Calibration/threshold file changed: ' + name)
    files['README.md'] = ('# ACZ7015 VGA PCLK\n\n[启动、复测与板端限制](integration/VGA60_PCLK.md)\n').encode()
    files['SHA256SUMS'] = ''.join(sha256(files[k]).hexdigest()+'  '+k+'\n'
                                   for k in sorted(files)).encode()
    with ZipFile(target, 'x', compression=ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            archive.writestr(name, data)
    with ZipFile(target) as archive:
        if archive.testzip() or any(archive.read(k) != v for k,v in files.items()):
            raise RuntimeError('Archive validation failed')
    print('PCLK motion',len(files),'files',target,sha256(target.read_bytes()).hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output_zip', type=Path)
    package(parser.parse_args().output_zip)
