"""AB30-only checks. No PYNQ imports, so the artifact pair can be checked offline."""
import hashlib
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent
BIT = ROOT/'pl_stereo_ab30.bit'
HWH = BIT.with_suffix('.hwh')


def verify_pair():
    expected = json.loads((ROOT/'hashes.json').read_text())
    if set(expected) != {BIT.name, HWH.name}:
        raise RuntimeError('Incomplete AB30 manifest')
    for path in (BIT, HWH):
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected[path.name]:
            raise RuntimeError('AB30 digest mismatch: '+path.name)
    system = ET.parse(str(HWH))
    expected_map = dict(capture_vdma=0x43000000, display_vdma=0x43010000,
                        render_reader=0x43020000, display_status=0x41210000,
                        marker_display=0x43c30000, ingress=0x43c60000,
                        marker_dma=0x40400000, camera_gpio=0x41200000, markers=0x43c20000)
    actual_map = {m.get('INSTANCE'): int(m.get('BASEVALUE'),16)
                  for m in system.iter('MEMRANGE') if m.get('INSTANCE') in expected_map}
    if actual_map != expected_map:
        raise RuntimeError('Wrong AB30 register map')
    modules = {m.get('INSTANCE'): m for m in system.findall('.//MODULE')}
    params = {p.get('NAME'):p.get('VALUE') for p in
              modules['display_vdma'].findall('./PARAMETERS/PARAMETER')}
    if params.get('C_NUM_FSTORES') != '4' or 'display_status' not in modules:
        raise RuntimeError('Expected four display banks and status GPIO')


def check_board(pl, cold):
    if not __debug__:
        raise RuntimeError('Run without -O')
    verify_pair()
    if cold:
        if pl.ip_dict or Path(pl.bitfile_name).is_file():
            raise RuntimeError('Cold boot required. Do not replace a running overlay.')
    elif Path(pl.bitfile_name).resolve() != BIT:
        raise RuntimeError('Run AB30 colour bars first. Never access the PCLK overlay here.')
    ram = re.findall(r'([0-9a-f]+)-([0-9a-f]+)\s*:\s*System RAM',
                     Path('/proc/iomem').read_text(), re.I)
    if not ram or not any(int(b,16) for _,b in ram) or any(
            int(a,16)<0x1f000000 and int(b,16)>=0x1e000000 for a,b in ram):
        raise RuntimeError('Cannot confirm display range outside System RAM')
    for maps in Path('/proc').glob('[0-9]*/maps'):
        if maps.parent.resolve() == Path('/proc/self').resolve():
            continue
        try:
            if any('/dev/mem' in line and int(line.split()[2],16)<0xf8000000
                   for line in maps.read_text().splitlines()):
                raise RuntimeError('Other hardware owner: '+str(maps))
        except (FileNotFoundError, ProcessLookupError):
            continue


if __name__ == '__main__':
    verify_pair()
    print('AB30 bit/HWH OK')
