"""Unpack verified IP for this snapshot. Run with Python 3.10+."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile

vision = Path(__file__).resolve().parents[1] / 'modules/vision'
for name, digest in {
    'geometry': '3cf0f0f3b5caa7f5932f9ac1c07a81470ad3a06cb614dbca6bbb670ff19d435c',
    'markers': '948113aab83968564601ea620d2f5c72eec89a8d824f1cb093beba9728e83e10',
}.items():
    archive = vision / 'export/ip/optimized-xyz-v0.2.0' / (name + '.zip')
    if sha256(archive.read_bytes()).hexdigest() != digest:
        raise SystemExit('Checksum mismatch: ' + str(archive))
    dest = vision / 'vivado/optimized_xyz/ip' / name
    with ZipFile(archive) as z:
        for item in z.infolist():
            path = dest / item.filename
            if not path.resolve().is_relative_to(dest.resolve()):
                raise SystemExit('Unsafe path')
            if item.is_dir():
                continue
            data = z.read(item)
            if path.exists():
                if path.read_bytes() != data:
                    raise SystemExit('Keep existing changes: ' + str(path))
                continue
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(data)
    print(name, 'OK')
