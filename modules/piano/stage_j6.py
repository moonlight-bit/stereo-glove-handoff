"""PC: package the separate, timing-gated J6 release. Keep the original PCLK image intact."""
from hashlib import sha256
import json
import re
from pathlib import Path
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from stage import ROOT

sys.path.insert(0,str(ROOT/'integration'))
from stage_pclk_motion import VGA, GROUPS

PAIR = ('pl_stereo_native60.bit','pl_stereo_native60.hwh')
ARCHIVE = ROOT/'modules/vision/vivado/hdmi/piano_j6'
# Exact post-route pair used for the J6 trials in J6.md. Keep it separate
# from the camera-only PCLK image even though the files have the same names.
ARCHIVE_SHA = ('715c2c22c0579b99fd5e0513f511942accb89eb129824f6156351ca455b1f35c',
               'd81451b201d21e8388b7c16fe390d8afca02af9064e53be26174930d68d0bf52')


def prepare_ip():
    """Only unpack the two frozen HLS archives needed by the VGA build."""
    vision = ROOT/'modules/vision'
    info = vision/'export/bitstream/acz7015/optimized-xyz-v0.2.0/build_info.json'
    hashes = json.loads(info.read_text())['sha256']
    for name in ('geometry','markers'):
        key = 'export/ip/optimized-xyz-v0.2.0/'+name+'.zip'
        archive = vision/key
        if sha256(archive.read_bytes()).hexdigest() != hashes[key]:
            raise ValueError('Wrong IP '+name)
        out = vision/'vivado/optimized_xyz/ip'/name
        with ZipFile(archive) as z:
            for item in z.infolist():
                target = out/item.filename
                if not target.resolve().is_relative_to(out.resolve()):
                    raise ValueError('Invalid archive entry')
                if not target.exists():
                    z.extract(item,out)
                elif not item.is_dir() and target.read_bytes() != z.read(item):
                    raise ValueError('Local IP differs: '+str(target))
        print('Verified',name)


def check_hwh(data):
    h = ET.fromstring(data)
    cells = {m.get('INSTANCE'): m for m in h.iter('MODULE')}
    regs = {m.get('INSTANCE'):int(m.get('BASEVALUE'),16) for m in h.iter('MEMRANGE')
            if m.get('INSTANCE') != 'ps7'}
    expected = dict(camera_gpio=0x41200000, capture_vdma=0x43000000, marker_dma=0x40400000,
                    markers=0x43c20000, marker_geometry=0x43c40000, ingress=0x43c60000,
                    display_status=0x41210000, display_vdma=0x43010000)
    if regs != expected or cells['hdmi_lite'].get('MODTYPE') != 'hdmi_720p_lite':
        raise ValueError('Expected the PCLK + J6 register map and RGB565 transmitter')
    params = {p.get('NAME'):p.get('VALUE') for p in
              cells['display_vdma'].findall('./PARAMETERS/PARAMETER')}
    for name, val in [('C_NUM_FSTORES','4'),('C_INCLUDE_MM2S','1'),
                      ('C_INCLUDE_S2MM','0'),('C_M_AXIS_MM2S_TDATA_WIDTH','16')]:
        if params.get(name) != val:
            raise ValueError('Unexpected display VDMA '+name)


def check_build(release, pair):
    if release.resolve() == ARCHIVE.resolve():
        if tuple(pair) != ARCHIVE_SHA:
            raise ValueError('Archived J6 pair differs from the board trial')
        return
    timing = (release/'timing_summary.rpt').read_text(errors='replace')
    routing = (release/'route_status.rpt').read_text(errors='replace')
    if ('All user specified timing constraints are met.' not in timing or
            not re.search(r'nets with routing errors\.+\s*:\s*0\s*:', routing)):
        raise ValueError('Require clean routing and timing reports')
    if ((release/PAIR[0]).read_bytes() != (release.parent/'vxyz.runs/impl_1/system_wrapper.bit').read_bytes()
            or (release/PAIR[1]).read_bytes() !=
            (release.parent/'vxyz.gen/sources_1/bd/system/hw_handoff/system.hwh').read_bytes()):
        raise ValueError('Mismatched build outputs')


def include(data, release):
    # finish.tcl publishes this pair only after routing, setup and hold checks.
    board = ROOT/VGA/'board'
    pclk = ROOT/VGA/'pclk'
    original = json.loads((pclk/'verified.json').read_text())['files']
    check_hwh((release/PAIR[1]).read_bytes())
    hashes = {}
    for name, expected in original.items():
        src = release if name in PAIR else board
        buf = (src/name).read_bytes()
        hashes[name] = sha256(buf).hexdigest()
        if name not in PAIR and hashes[name] != expected:
            raise ValueError('Changed capture driver '+name)
        data['board/'+name] = buf
    pair = [hashes[n] for n in PAIR]
    check_build(release, pair)
    data['board/j6_pair.json'] = json.dumps(pair).encode()
    data['board/verified.json'] = json.dumps(dict(files=hashes), indent=2).encode()
    for name in ('boot.py','check_resets.py'):
        data['board/'+name] = (pclk/name).read_bytes()
    data['calibration/grab_preview.py'] = (ROOT/VGA/'aec/grab_preview.py').read_bytes()
    for parent, names in GROUPS:
        if parent.parts[:3] == ('integration','software','pc') or parent == Path('integration'):
            continue
        for n in names:
            data[(parent/n).as_posix()] = (ROOT/parent/n).read_bytes()
    # Specialize only the staged driver. The stock runtime still rejects this overlay.
    key = (VGA/'runtime/vga_driver.py').as_posix()
    for name in PAIR:
        digest = original[name].encode()
        if data[key].count(digest) != 1:
            raise ValueError('PCLK driver digest mismatch')
        data[key] = data[key].replace(digest,hashes[name].encode())
    data['README.txt'] += b'\nIncludes J6 hardware. See modules/piano/J6.md for cold boot and live practice.\n'


if __name__=='__main__':
    prepare_ip()
