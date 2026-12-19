from pathlib import Path
import hashlib,json,re,time
from pynq import PL,MMIO,Bitstream,Clocks
manifest=json.loads(Path('verified.json').read_text())['files']
for name,digest in manifest.items():
    assert hashlib.sha256(Path(name).read_bytes()).hexdigest()==digest,name
assert not Path(PL.bitfile_name).is_file() and not PL.ip_dict,PL.bitfile_name
ram=re.findall(r'([0-9a-f]+)-([0-9a-f]+) : System RAM',Path('/proc/iomem').read_text())
assert ram and all(int(b,16)<0x1e000000 or int(a,16)>=0x1f000000 for a,b in ram)
for proc in Path('/proc').glob('[0-9]*/maps'):
    if proc.parent.resolve()==Path('/proc/self').resolve():continue
    try:
        assert not any(int(line.split()[2],16)<0xf8000000 for line in proc.read_text().splitlines() if '/dev/mem' in line),proc
    except (FileNotFoundError,ProcessLookupError):continue
s=MMIO(0xf8000000,4096)
assert s.read(0x170) in (0x400500,0x200500)
if s.read(0x170)!=0x200500:
    s.write(8,0xdf0d)
    try:Clocks.set_pl_clk(0,div0=5,div1=2)
    finally:s.write(4,0x767b)
assert s.read(0x170)==0x200500
Bitstream(str(Path('pl_stereo_native60.bit').resolve())).download()
time.sleep(3)
assert Path('/sys/class/fpga_manager/fpga0/state').read_text().strip()=='operating'
print(PL.bitfile_name,hex(MMIO(0x43c60000,4096).read(4)))
