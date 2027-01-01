"""Unified ACZ7015 board service switcher and RPS1/J6 SSE client."""

from __future__ import annotations

import base64
import base64
from dataclasses import dataclass
import json
import threading
import time
import urllib.error
import urllib.request
from typing import Any


@dataclass(frozen=True, slots=True)
class BoardAppSpec:
    """Definition of one switchable ACZ7015 board application."""

    key: str
    title: str
    subtitle: str
    workdir: str
    start_cmd_tpl: str
    ready_hint: str
    http_port: int | None = None


BOARD_APPS: dict[str, BoardAppSpec] = {
    "vga_joints": BoardAppSpec(
        key="vga_joints",
        title="VGA60 双目双指追踪 (雷霆战机)",
        subtitle="64Hz 立体视觉 + 3D 虚拟手",
        workdir="/home/xilinx/glove_tracking_fb41121a",
        start_cmd_tpl=(
            "OPENBLAS_NUM_THREADS=1 python3 -B -u integration/software/ps/vga_joints.py "
            "--mode dual --pclk --frames 0 --host {pc_ip} --preview-hand-port 47000"
        ),
        ready_hint="UDP :47001",
    ),
    "rps": BoardAppSpec(
        key="rps",
        title="裸手先手猜拳 (RPS)",
        subtitle="免手套双目轮廓快速反制",
        workdir="/home/xilinx/pmj6/field1",
        start_cmd_tpl=(
            "OPENBLAS_NUM_THREADS=1 python3 -Bu ../rps07/arena.py "
            "--host {board_ip} --peer {pc_ip} --log ../rps07/rounds.jsonl --seconds 3600"
        ),
        ready_hint="HTTP :18769",
        http_port=18769,
    ),
    "piano": BoardAppSpec(
        key="piano",
        title="PianoMotion 空间钢琴 (预留接口)",
        subtitle="接入钢琴分支后一键切换",
        workdir="/home/xilinx/glove_tracking_fb41121a",
        start_cmd_tpl="",
        ready_hint="待接入",
    ),
}


_SOFT_RESET_CMD = (
    "cd /home/xilinx/glove_pclk120_1219/board && "
    "python3 -B -u -c \"import time; from pynq import MMIO; "
    "v=MMIO(0x43000000,4096); v.write(0x30,4); time.sleep(0.01); "
    "s=MMIO(0xf8000000,4096); s.write(8,0xdf0d); s.write(0x240,1); time.sleep(0.01); "
    "s.write(0x240,0); s.write(4,0x767b); time.sleep(0.05)\" && "
    "python3 -B -u profiles.py 5"
)


class BoardManager:
    """Thread-safe controller that switches ACZ7015 apps over SSH + HTTP."""

    def __init__(
        self,
        board_ip: str = "192.168.137.99",
        pc_ip: str = "192.168.137.100",
        user: str = "xilinx",
    ) -> None:
        self.board_ip = board_ip
        self.pc_ip = pc_ip
        self.user = user
        self.password: str | None = None
        self.active_app: str | None = None
        self.busy: bool = False
        self.status_text: str = "未连接板卡控制 (点击切换时自动连接)"
        self.last_error: str = ""
        self._lock = threading.Lock()

    def has_password(self) -> bool:
        return self.password is not None and len(self.password) > 0

    def _run_ssh(self, cmd: str, sudo: bool = False, timeout: float = 20.0) -> tuple[int, str, str]:
        import paramiko

        if not self.password:
            raise RuntimeError("请先输入开发板密码")
        client = paramiko.SSHClient()
        client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client.connect(
            self.board_ip,
            username=self.user,
            password=self.password,
            timeout=6.0,
            banner_timeout=6.0,
            auth_timeout=6.0,
        )
        try:
            full_cmd = f"sudo -S -p '' bash -lc {json.dumps(cmd)}" if sudo else f"bash -lc {json.dumps(cmd)}"
            stdin, stdout, stderr = client.exec_command(full_cmd, timeout=timeout)
            if sudo:
                stdin.write(self.password + "\n")
                stdin.flush()
            stdin.channel.shutdown_write()
            rc = stdout.channel.recv_exit_status()
            out = stdout.read().decode("utf-8", errors="replace")
            err = stderr.read().decode("utf-8", errors="replace")
            return rc, out, err
        finally:
            client.close()

    def _stop_rps_http(self) -> None:
        url = f"http://{self.board_ip}:18769/stop"
        req = urllib.request.Request(
            url,
            data=b"",
            method="POST",
            headers={"Origin": f"http://{self.board_ip}:18769"},
        )
        try:
            with urllib.request.urlopen(req, timeout=1.5):
                pass
            time.sleep(0.4)
        except Exception:
            pass

    def _wait_http_ready(self, port: int, timeout_s: float = 30.0) -> bool:
        deadline = time.monotonic() + timeout_s
        url = f"http://{self.board_ip}:{port}/state"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while time.monotonic() < deadline:
            try:
                with opener.open(url, timeout=2.0) as resp:
                    if resp.status == 200:
                        return True
            except Exception:
                time.sleep(0.4)
        return False

    def switch_to(self, app_key: str) -> None:
        """Launch background switch to `app_key` ('vga_joints' or 'rps')."""
        if app_key not in BOARD_APPS:
            self.last_error = f"未知应用: {app_key}"
            return
        spec = BOARD_APPS[app_key]
        if not spec.start_cmd_tpl:
            self.last_error = f"{spec.title} 尚未配置板端启动命令"
            return

        with self._lock:
            if self.busy:
                return
            self.busy = True
            self.last_error = ""
            self.status_text = f"正在切换至 {spec.title}..."

        t = threading.Thread(target=self._do_switch, args=(spec,), daemon=True)
        t.start()

    def _do_switch(self, spec: BoardAppSpec) -> None:
        try:
            self.status_text = "正在停止开发板旧采集服务..."
            self._stop_rps_http()

            stop_cmd = (
                "pkill -INT -f 'vga_joints\\.py|arena\\.py' || true; "
                "for i in 1 2 3 4 5; do pgrep -f 'vga_joints\\.py|arena\\.py' >/dev/null || break; sleep 0.3; done; "
                "pkill -KILL -f 'vga_joints\\.py|arena\\.py|grab_preview\\.py' || true; "
                "sleep 0.2"
            )
            self._run_ssh(stop_cmd, sudo=True, timeout=12.0)

            self.status_text = "正在检查 FPGA 采集控制器状态..."
            chk_cmd = (
                "python3 -c \"from pynq import MMIO; "
                "c=MMIO(0x43c60000,4096); v=MMIO(0x43000000,4096); "
                "bad=(c.read(12)&0x1f05) or c.read(0x38) or c.read(0x54) or (not v.read(0x34)&1); "
                "print('CLEAN' if not bad else 'DIRTY')\""
            )
            rc, out, err = self._run_ssh(chk_cmd, sudo=True, timeout=12.0)
            if "CLEAN" not in out:
                self.status_text = "正在执行 PL 3秒软复位并恢复双目 Profile 5..."
                rc_r, out_r, err_r = self._run_ssh(_SOFT_RESET_CMD, sudo=True, timeout=25.0)
                if rc_r != 0:
                    raise RuntimeError(f"PL 软复位失败: {err_r.strip() or out_r.strip()}")

            self.status_text = f"正在启动 {spec.title}..."
            cmd_body = spec.start_cmd_tpl.format(board_ip=self.board_ip, pc_ip=self.pc_ip)
            launcher_py = (
                f"import os, subprocess; os.chdir({spec.workdir!r}); "
                "f=open('/tmp/agy_board_app.log','wb'); "
                f"subprocess.Popen({cmd_body!r}, shell=True, stdin=subprocess.DEVNULL, stdout=f, stderr=subprocess.STDOUT, start_new_session=True)"
            )
            b64 = base64.b64encode(launcher_py.encode("utf-8")).decode("ascii")
            launch_cmd = (
                f"python3 -c \"import base64;exec(base64.b64decode('{b64}'))\" && "
                "sleep 1.5 && pgrep -f 'vga_joints\\.py|arena\\.py' >/dev/null"
            )
            rc_s, out_s, err_s = self._run_ssh(launch_cmd, sudo=True, timeout=15.0)
            if rc_s != 0:
                _, log_txt, _ = self._run_ssh("tail -n 12 /tmp/agy_board_app.log || true", sudo=False, timeout=8.0)
                raise RuntimeError(f"板端启动失败: {log_txt.strip() or err_s.strip()}")

            if spec.http_port is not None:
                self.status_text = f"等待板端 HTTP :{spec.http_port} 就绪..."
                if not self._wait_http_ready(spec.http_port, timeout_s=45.0):
                    _, log_txt, _ = self._run_ssh("tail -n 12 /tmp/agy_board_app.log || true", sudo=False, timeout=8.0)
                    raise RuntimeError(f"猜拳服务端口未响应: {log_txt.strip()}")

            self.active_app = spec.key
            self.status_text = f"已就绪 · {spec.title} ({spec.ready_hint})"
        except Exception as exc:
            msg = str(exc).strip() or repr(exc)
            self.last_error = msg
            self.status_text = f"切换失败: {msg[:68]}"
        finally:
            self.busy = False


class RpsHttpClient:
    """Background SSE / state subscriber for board-hosted RPS (`http://board_ip:18769`)."""

    def __init__(self, board_ip: str = "192.168.137.99", port: int = 18769) -> None:
        self.board_ip = board_ip
        self.port = port
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.connected: bool = False
        self.state: dict[str, Any] = {}
        self.jpeg_bytes: bytes | None = None
        self.last_action_msg: str = ""

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def snapshot(self) -> tuple[bool, dict[str, Any], bytes | None]:
        with self._lock:
            return self.connected, dict(self.state), self.jpeg_bytes

    def trigger_go(self) -> bool:
        url = f"http://{self.board_ip}:{self.port}/go"
        req = urllib.request.Request(
            url,
            data=b"",
            method="POST",
            headers={"Origin": f"http://{self.board_ip}:{self.port}"},
        )
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(req, timeout=2.0) as resp:
                self.last_action_msg = "已开始新一局，请准备出拳！"
                return resp.status in (200, 204)
        except urllib.error.HTTPError as exc:
            self.last_action_msg = f"当前状态暂不可开局 (HTTP {exc.code})"
            return False
        except Exception as exc:
            self.last_action_msg = f"请求失败: {exc}"
            return False

    def _loop(self) -> None:
        live_url = f"http://{self.board_ip}:{self.port}/live"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        while not self._stop.is_set():
            try:
                req = urllib.request.Request(live_url, headers={"Accept": "text/event-stream"})
                with opener.open(req, timeout=5.0) as resp:
                    self.connected = True
                    while not self._stop.is_set():
                        raw = resp.readline()
                        if not raw:
                            break
                        line = raw.decode("utf-8", errors="ignore").strip()
                        if not line.startswith("data:"):
                            continue
                        payload = json.loads(line[5:].strip())
                        jpg_b64 = payload.pop("jpeg", None)
                        jpg = base64.b64decode(jpg_b64) if isinstance(jpg_b64, str) and jpg_b64 else None
                        with self._lock:
                            self.state = payload
                            if jpg is not None:
                                self.jpeg_bytes = jpg
            except Exception:
                self.connected = False
                time.sleep(0.5)
