"""Live PC viewer for the ACZ7015 dual OV5640 RGB565 stereo camera feed over SSH (Pygame)."""

from __future__ import annotations

import argparse
import base64
import getpass
import json
import struct
import subprocess
import time

import numpy as np
import pygame


HEADER = struct.Struct("<4sIIQ")
FRAME_BYTES = 480 * 1280 * 2
REMOTE_CANDIDATES = (
    "/home/xilinx/glove_tracking_fb41121a/modules/vision/vivado/vga60/aec/grab_preview.py",
    "/home/xilinx/glove_pclk120_1219/calibration/grab_preview.py",
    "/home/xilinx/glove_pclk120_1219/modules/vision/vivado/vga60/aec/grab_preview.py",
)

REMOTE_INLINE = (
    "import fcntl,mmap,os,runpy,struct,sys,time;"
    "from pathlib import Path;"
    "from pynq import MMIO;"
    "cands=" + json.dumps(REMOTE_CANDIDATES) + ";"
    "hit=next((p for p in cands if Path(p).is_file()),None);"
    "runpy.run_path(hit,run_name=\"__main__\") if hit else None;"
    "sys.exit(0) if hit else None;"
    "SLOTS=(0x1e000000,0x1e200000,0x1e600000);BASE=0x1e000000;"
    "H=struct.Struct(\"<4sIIQ\");"
    "lk=open(\"/run/lock/vga60-markers.lock\",\"w\");"
    "fcntl.flock(lk,fcntl.LOCK_EX|fcntl.LOCK_NB);"
    "ctrl=MMIO(0x43c60000,4096);cap=MMIO(0x43000000,4096);"
    "fd=os.open(\"/dev/mem\",os.O_RDWR|os.O_SYNC);"
    "mem=mmap.mmap(fd,0x1000000,flags=mmap.MAP_SHARED,prot=mmap.PROT_READ|mmap.PROT_WRITE,offset=BASE);"
    "ctrl.write(0x38,0);ctrl.write(0x38,1);seq=0;"
    "\nwhile True:\n"
    " line=sys.stdin.buffer.readline()\n"
    " if not line or line.strip()==b\"stop\": break\n"
    " if line.strip()!=b\"grab\": continue\n"
    " base=SLOTS[seq%3];ctrl.write(0x54,1);cap.write(0x30,4)\n"
    " while cap.read(0x30)&4: time.sleep(0.0001)\n"
    " cap.write(0x34,0x7770);cap.write(0xac,base);cap.write(0xa4,2560);cap.write(0xa8,2560)\n"
    " cap.write(0x30,0x1003);cap.write(0xa0,480);ctrl.write(0x10,base);ctrl.write(0x34,1)\n"
    " t0=time.monotonic()\n"
    " while (ctrl.read(12)&0x700)==0:\n"
    "  if time.monotonic()-t0>2.0: raise RuntimeError(\"capture timeout\")\n"
    "  time.sleep(0.0005)\n"
    " ctrl.write(0x54,0);off=base-BASE;raw=mem[off:off+480*1280*2]\n"
    " sys.stdout.buffer.write(H.pack(b\"VGA6\",0,seq,int(time.monotonic()*1e6))+raw);sys.stdout.buffer.flush();seq+=1\n"
)


def _read_exact(stream, size: int) -> bytes:
    chunks: list[bytes] = []
    remaining = size
    while remaining > 0:
        part = stream.read(remaining)
        if not part:
            raise RuntimeError("SSH stream closed (check if vga_joints.py is still running on the board)")
        chunks.append(part)
        remaining -= len(part)
    return b"".join(chunks)


def _rgb565_to_rgb888(raw: bytes) -> np.ndarray:
    """Decode little-endian RGB565 (480, 1280) bytes into (480, 1280, 3) uint8 RGB."""
    u16 = np.frombuffer(raw, dtype="<u2").reshape(480, 1280)
    r = ((u16 >> 11) & 0x1F) * 255 // 31
    g = ((u16 >> 5) & 0x3F) * 255 // 63
    b = (u16 & 0x1F) * 255 // 31
    return np.stack((r, g, b), axis=-1).astype(np.uint8)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="192.168.137.99")
    parser.add_argument("--user", default="xilinx")
    parser.add_argument("--script", default="", help="Optional explicit remote grab_preview.py path")
    args = parser.parse_args()

    sudo_pw = getpass.getpass(f"请输入开发板 {args.user}@{args.host} 的密码 (输入时不可见，回车确认): ")
    if args.script:
        remote_cmd = f"sudo -S -p '' python3 -B -u {args.script}"
    else:
        b64 = base64.b64encode(REMOTE_INLINE.encode("utf-8")).decode("ascii")
        remote_cmd = f"sudo -S -p '' python3 -B -u -c \"import base64;exec(base64.b64decode('{b64}'))\""

    proc = subprocess.Popen(
        [
            "ssh",
            "-o",
            "ServerAliveInterval=15",
            f"{args.user}@{args.host}",
            remote_cmd,
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None

    # Feed sudo password once, then request first frame before creating GUI window
    proc.stdin.write((sudo_pw + "\n").encode("utf-8"))
    proc.stdin.flush()

    screen: pygame.Surface | None = None
    font: pygame.font.Font | None = None
    t_last = time.perf_counter()
    fps = 0.0
    saved_idx = 0

    try:
        running = True
        while running:
            proc.stdin.write(b"grab\n")
            proc.stdin.flush()

            hdr = _read_exact(proc.stdout, HEADER.size)
            magic, _mode, seq, _stamp = HEADER.unpack(hdr)
            if magic != b"VGA6":
                raise RuntimeError(f"Unexpected header {magic!r}; check if vga_joints.py is still running")

            raw = _read_exact(proc.stdout, FRAME_BYTES)
            rgb = _rgb565_to_rgb888(raw)

            if screen is None:
                pygame.init()
                pygame.display.set_caption("ACZ7015 双目实拍彩色预览 (右眼 R | 左眼 L)  [S截图 / Q退出]")
                screen = pygame.display.set_mode((1280, 480))
                matched = pygame.font.match_font("Microsoft YaHei UI", bold=True) or pygame.font.match_font("SimHei", bold=True)
                font = pygame.font.Font(matched, 18) if matched else pygame.font.SysFont(None, 22, bold=True)

            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key in (pygame.K_q, pygame.K_ESCAPE):
                        running = False
                    elif event.key == pygame.K_s:
                        saved_idx += 1
                        out_name = f"stereo_snapshot_{saved_idx}.png"
                        pygame.image.save(screen, out_name)
                        print("Saved:", out_name)

            now = time.perf_counter()
            dt = max(now - t_last, 1e-4)
            t_last = now
            fps = 1.0 / dt if fps == 0.0 else (0.8 * fps + 0.2 / dt)

            surf = pygame.image.frombuffer(rgb.tobytes(), (1280, 480), "RGB")
            screen.blit(surf, (0, 0))
            pygame.draw.line(screen, (0, 220, 255), (640, 0), (640, 480), 2)
            if font is not None:
                t1 = font.render(f"右眼 Right (cam0) | frame={seq} | {fps:.1f} FPS", True, (255, 255, 0))
                t2 = font.render("左眼 Left (cam1)", True, (255, 255, 0))
                screen.blit(t1, (14, 10))
                screen.blit(t2, (654, 10))
            pygame.display.flip()
    finally:
        try:
            proc.stdin.write(b"stop\n")
            proc.stdin.flush()
            proc.stdin.close()
        except Exception:
            pass
        proc.terminate()
        if screen is not None:
            pygame.quit()


if __name__ == "__main__":
    main()
