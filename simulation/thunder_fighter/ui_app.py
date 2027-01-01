"""HiDPI-Adaptive Unified Pygame Command Hub (Launcher) & 2-Zone Widescreen Cockpit."""

from __future__ import annotations

import ctypes
import io
import math
import os
from pathlib import Path
import subprocess
import sys
import time
import webbrowser

import numpy as np
import pygame

from board_switcher import BoardManager, RpsHttpClient
from engine import Enemy, ThunderFighterEngine
from gesture_mapper import ControlState, GestureMapper
from hand3d_renderer import ShadowHand3DRenderer
from protocol import (
    DEFAULT_PORT,
    VGA_JOINTS_PORT,
    SensorSample,
    UdpHandReceiver,
    VgaJointsReceiver,
    build_showcase_sample,
    load_npz_sequence,
    rpy_to_quaternion_wxyz,
)
from sprite_bank import SpriteBank


DESIGN_W = 1560
DESIGN_H = 920
ARENA_WORLD_W = 960
ARENA_WORLD_H = 766

HERE = Path(__file__).resolve().parent
SO101_DIR = HERE.parent / "so101_twin"


def enable_hidpi() -> None:
    """Enable native Per-Monitor DPI awareness on Windows so 2.5K/4K text is razor sharp."""
    os.environ.setdefault("SDL_VIDEO_CENTERED", "1")
    if sys.platform == "win32":
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(1)
            except Exception:
                try:
                    ctypes.windll.user32.SetProcessDPIAware()
                except Exception:
                    pass


def _load_cjk_font(pixel_size: int, bold: bool = False) -> pygame.font.Font:
    pixel_size = max(10, int(pixel_size))
    candidates = [
        "Microsoft YaHei UI",
        "Microsoft YaHei",
        "SimHei",
        "PingFang SC",
        "Noto Sans CJK SC",
        "WenQuanYi Micro Hei",
    ]
    for name in candidates:
        matched = pygame.font.match_font(name, bold=bold)
        if matched:
            return pygame.font.Font(matched, pixel_size)
    return pygame.font.SysFont(None, pixel_size, bold=bold)


class KeyboardMouseSimulator:
    """Interactive no-hardware hand simulator driven by mouse + keyboard."""

    def __init__(self) -> None:
        self.norm_x: float = 0.0
        self.norm_y: float = 0.25
        self.roll_deg: float = 0.0
        self.pitch_deg: float = -8.0
        self.bends = np.array([0.20, 0.20, 0.18, 0.18, 0.20], dtype=float)
        self.finger_toggles = [False] * 5

    def toggle_finger(self, idx: int) -> None:
        if 0 <= idx < 5:
            self.finger_toggles[idx] = not self.finger_toggles[idx]

    def adjust_roll(self, delta_deg: float) -> None:
        self.roll_deg = float(np.clip(self.roll_deg + delta_deg, -35.0, 35.0))

    def build_sample(self, arena_screen_rect: pygame.Rect, dt: float, t_now: float) -> SensorSample:
        keys = pygame.key.get_pressed()
        mouse_buttons = pygame.mouse.get_pressed(num_buttons=3)
        mx, my = pygame.mouse.get_pos()

        if arena_screen_rect.collidepoint(mx, my):
            self.norm_x = float(
                np.clip((mx - arena_screen_rect.centerx) / max(1.0, arena_screen_rect.width * 0.45), -1.0, 1.0)
            )
            self.norm_y = float(
                np.clip((my - arena_screen_rect.centery) / max(1.0, arena_screen_rect.height * 0.43), -1.0, 1.0)
            )

        move_spd = 1.45 * dt
        if keys[pygame.K_a] or keys[pygame.K_LEFT]:
            self.norm_x = max(-1.0, self.norm_x - move_spd)
        if keys[pygame.K_d] or keys[pygame.K_RIGHT]:
            self.norm_x = min(1.0, self.norm_x + move_spd)
        if keys[pygame.K_w] or keys[pygame.K_UP]:
            self.norm_y = max(-1.0, self.norm_y - move_spd)
        if keys[pygame.K_s] or keys[pygame.K_DOWN]:
            self.norm_y = min(1.0, self.norm_y + move_spd)

        if keys[pygame.K_q]:
            self.roll_deg = max(-34.0, self.roll_deg - 75.0 * dt)
        elif keys[pygame.K_e]:
            self.roll_deg = min(34.0, self.roll_deg + 75.0 * dt)
        else:
            self.roll_deg *= max(0.0, 1.0 - 2.2 * dt)

        if keys[pygame.K_f] or keys[pygame.K_SPACE] or mouse_buttons[1]:
            target = np.array([0.90, 0.95, 0.95, 0.93, 0.92], dtype=float)
        elif keys[pygame.K_LSHIFT] or keys[pygame.K_RSHIFT] or keys[pygame.K_l]:
            target = np.array([0.06, 0.06, 0.06, 0.06, 0.06], dtype=float)
        else:
            idx_bend = 0.88 if (mouse_buttons[0] or keys[pygame.K_j] or self.finger_toggles[1]) else 0.20
            mid_bend = 0.84 if (mouse_buttons[2] or keys[pygame.K_k] or self.finger_toggles[2]) else 0.18
            thm_bend = 0.82 if self.finger_toggles[0] else 0.22
            rng_bend = 0.82 if self.finger_toggles[3] else 0.18
            lit_bend = 0.82 if self.finger_toggles[4] else 0.20
            target = np.array([thm_bend, idx_bend, mid_bend, rng_bend, lit_bend], dtype=float)

        self.bends += min(1.0, dt * 18.0) * (target - self.bends)
        quat = rpy_to_quaternion_wxyz(math.radians(self.roll_deg), math.radians(self.pitch_deg), 0.0)
        xyz = np.array((self.norm_x * 0.11, self.norm_y * 0.08, 0.465), dtype=float)
        raw = np.rint(np.clip(self.bends, 0.0, 1.0) * 4095.0).astype(np.uint16)
        return SensorSample(
            timestamp_us=int(t_now * 1_000_000) & 0xFFFFFFFF,
            camera_valid=True,
            imu_valid=True,
            reset=False,
            wrist_xyz=xyz,
            wrist_quaternion_wxyz=quat,
            bend=self.bends.copy(),
            flex_raw=raw,
        )


class ThunderFighterApp:
    """Unified HiDPI Sci-Fi Command Hub & 2-Zone Widescreen Tactical Cockpit."""

    MODES = ("manual", "demo", "udp", "vga60", "rps")
    MODE_TITLES = {
        "manual": "键鼠交互试玩",
        "demo": "自动体感演示",
        "udp": "HAND v2 硬件",
        "vga60": "VGA60 双目关节",
        "rps": "裸手先手猜拳",
    }

    def __init__(
        self,
        initial_mode: str = "demo",
        udp_host: str = "0.0.0.0",
        udp_port: int = DEFAULT_PORT,
        sequence_path: Path | None = None,
        mirror_x: bool = False,
        dark_arena: bool = True,
        start_in_menu: bool = False,
    ) -> None:
        enable_hidpi()
        pygame.init()
        pygame.display.set_caption("体感雷霆战机 · FPGA 多传感器动捕实时交互终端")

        info = pygame.display.Info()
        disp_w = info.current_w if info.current_w > 0 else 1920
        disp_h = info.current_h if info.current_h > 0 else 1080

        # Auto-fit initial window comfortably to ~82% of physical screen regardless of 1080p/2.5K/4K!
        target_w = int(min(disp_w * 0.84, (disp_h * 0.84) * (DESIGN_W / DESIGN_H)))
        target_w = max(1120, target_w)
        target_h = int(round(target_w * DESIGN_H / DESIGN_W))

        self.win_w, self.win_h = target_w, target_h
        self.screen = pygame.display.set_mode((self.win_w, self.win_h), pygame.RESIZABLE)
        self.clock = pygame.time.Clock()

        self.scale: float = 1.0
        self.ox: int = 0
        self.oy: int = 0
        self._rebuild_scale_and_fonts(self.win_w, self.win_h)

        # Invariant world-space game engine & sprite bank (960 x 766 widescreen battlefield!)
        self.engine = ThunderFighterEngine(width=float(ARENA_WORLD_W), height=float(ARENA_WORLD_H))
        self.sprites = SpriteBank(ARENA_WORLD_W, ARENA_WORLD_H)

        # Two 3D Shadow Hand renderers (panoramic cockpit viewport & hero menu hologram)
        self.hand3d_cockpit = ShadowHand3DRenderer(width=340, height=192)
        self.hand3d_menu = ShadowHand3DRenderer(width=420, height=256)
        self._cached_cockpit_hand: pygame.Surface | None = None
        self._cached_menu_hand: pygame.Surface | None = None
        self._frame_counter: int = 0

        self.mapper = GestureMapper(mirror_x=mirror_x)
        self.sim = KeyboardMouseSimulator()
        self.dark_theme = dark_arena
        self.view_state = "menu" if start_in_menu else "game"

        self.mode = initial_mode if initial_mode in self.MODES else "demo"
        self.udp_host = udp_host
        self.udp_port = udp_port
        self.vga_port = VGA_JOINTS_PORT
        self.udp_receiver: UdpHandReceiver | None = None
        self.vga_receiver: VgaJointsReceiver | None = None
        self.udp_error: str = ""
        self._bind_udp(udp_port)
        self._bind_vga(self.vga_port)

        self.sequence_samples: list[SensorSample] = (
            load_npz_sequence(sequence_path) if sequence_path is not None else []
        )
        self.sequence_idx: int = 0
        self.last_sample: SensorSample = build_showcase_sample(0.0, reset=True)
        self.ctrl: ControlState = self.mapper.update(self.last_sample, 1.0 / 60.0)

        self.bg_procs: list[subprocess.Popen] = []
        self.sim_sender_proc: subprocess.Popen | None = None
        self.board_mgr = BoardManager()
        self.rps_client = RpsHttpClient(board_ip=self.board_mgr.board_ip)
        self._pw_modal_target: str | None = None
        self._pw_input: str = ""
        self._rps_last_jpg: bytes | None = None
        self._rps_surf: pygame.Surface | None = None

        self.start_monotonic = time.monotonic()
        self.click_zones: list[tuple[str, pygame.Rect]] = []
        self._bg_scroll: float = 0.0
        self._stars = [
            [
                float((i * 137) % ARENA_WORLD_W),
                float((i * 79) % ARENA_WORLD_H),
                20.0 + (i % 5) * 22.0,
                1 + (i % 2),
            ]
            for i in range(75)
        ]

    # ------------------------------------------------------------------
    # Resolution-independent coordinate & font scaling
    # ------------------------------------------------------------------
    def _rebuild_scale_and_fonts(self, w: int, h: int) -> None:
        self.win_w, self.win_h = max(960, w), max(580, h)
        self.scale = min(self.win_w / DESIGN_W, self.win_h / DESIGN_H)
        self.ox = int((self.win_w - DESIGN_W * self.scale) * 0.5)
        self.oy = int((self.win_h - DESIGN_H * self.scale) * 0.5)

        self.font_hero = _load_cjk_font(round(28 * self.scale), bold=True)
        self.font_h1 = _load_cjk_font(round(21 * self.scale), bold=True)
        self.font_h2 = _load_cjk_font(round(17 * self.scale), bold=True)
        self.font_body = _load_cjk_font(round(15 * self.scale), bold=False)
        self.font_body_b = _load_cjk_font(round(15 * self.scale), bold=True)
        self.font_sm = _load_cjk_font(round(13.5 * self.scale), bold=False)
        self.font_sm_b = _load_cjk_font(round(13.5 * self.scale), bold=True)
        self.font_xs = _load_cjk_font(round(12 * self.scale), bold=False)
        self.font_xs_b = _load_cjk_font(round(12 * self.scale), bold=True)

    def sx(self, x: float) -> int:
        return self.ox + int(round(x * self.scale))

    def sy(self, y: float) -> int:
        return self.oy + int(round(y * self.scale))

    def sv(self, v: float) -> int:
        return max(1, int(round(v * self.scale)))

    def srect(self, x: float, y: float, w: float, h: float) -> pygame.Rect:
        return pygame.Rect(self.sx(x), self.sy(y), self.sv(w), self.sv(h))

    def _bind_udp(self, port: int) -> None:
        if self.udp_receiver is not None:
            self.udp_receiver.close()
            self.udp_receiver = None
        self.udp_port = port
        self.udp_error = ""
        try:
            self.udp_receiver = UdpHandReceiver(host=self.udp_host, port=port)
        except OSError as exc:
            self.udp_error = f"端口 {port} 被占用 ({exc.errno})"

    def _bind_vga(self, port: int) -> None:
        if self.vga_receiver is not None:
            self.vga_receiver.close()
            self.vga_receiver = None
        try:
            self.vga_receiver = VgaJointsReceiver(host=self.udp_host, port=port)
        except OSError:
            self.vga_receiver = None

    def _palette(self) -> dict[str, tuple[int, int, int]]:
        if self.dark_theme:
            return {
                "bg_root": (6, 11, 22),
                "topbar_bg": (10, 17, 32),
                "card_bg": (12, 21, 39),
                "card_inner": (17, 29, 53),
                "card_hover": (23, 41, 74),
                "border": (33, 68, 112),
                "border_bright": (56, 189, 248),
                "header_pill": (15, 38, 72),
                "text_main": (234, 243, 255),
                "text_sub": (140, 166, 198),
                "accent": (56, 189, 248),
                "track": (22, 37, 65),
            }
        return {
            "bg_root": (240, 246, 252),
            "topbar_bg": (255, 255, 255),
            "card_bg": (255, 255, 255),
            "card_inner": (241, 247, 254),
            "card_hover": (226, 240, 253),
            "border": (162, 200, 232),
            "border_bright": (1, 100, 165),
            "header_pill": (1, 100, 165),
            "text_main": (24, 36, 54),
            "text_sub": (92, 110, 132),
            "accent": (1, 100, 165),
            "track": (218, 231, 245),
        }

    # ------------------------------------------------------------------
    # Subprocess helpers for optional sensor monitor & self-test sender
    # ------------------------------------------------------------------
    def _is_sim_sender_alive(self) -> bool:
        return self.sim_sender_proc is not None and self.sim_sender_proc.poll() is None

    def _toggle_sim_sender(self) -> None:
        if self._is_sim_sender_alive():
            try:
                self.sim_sender_proc.terminate()
            except OSError:
                pass
            self.sim_sender_proc = None
        else:
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            self.sim_sender_proc = subprocess.Popen(
                [
                    sys.executable,
                    str(HERE / "demo_sender.py"),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(self.udp_port),
                    "--rate",
                    "100",
                    "--seconds",
                    "300",
                ],
                cwd=str(HERE),
                creationflags=flags,
            )

    def _open_raw_monitor(self) -> None:
        mon_script = SO101_DIR / "sensor_monitor.py"
        if not mon_script.exists():
            return
        # If game already bound 47000, open monitor on 47004 or current port if free
        mon_port = 47004 if self.udp_port == 47000 else self.udp_port
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            [sys.executable, str(mon_script), "--bind", "127.0.0.1", "--port", str(mon_port)],
            cwd=str(SO101_DIR),
            creationflags=flags,
        )
        self.bg_procs.append(proc)

    def close(self) -> None:
        if self._is_sim_sender_alive():
            try:
                self.sim_sender_proc.terminate()
            except OSError:
                pass
        for proc in self.bg_procs:
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
        if self.udp_receiver is not None:
            self.udp_receiver.close()
        if self.vga_receiver is not None:
            self.vga_receiver.close()
        self.rps_client.stop()
        pygame.quit()

    def _request_board_switch(self, app_key: str, enter_mode: str) -> None:
        if enter_mode == "rps":
            self.view_state = "rps"
            self.mode = "rps"
            self.rps_client.start()
        else:
            self.enter_game(enter_mode)
        if self.board_mgr.active_app == app_key:
            return
        if self.board_mgr.has_password():
            self.board_mgr.switch_to(app_key)
        else:
            self._pw_modal_target = app_key
            self._pw_input = ""

    def enter_game(self, mode: str) -> None:
        self.mode = mode
        self.view_state = "game"
        # Use physical dorsal-glove IMU quaternion mounting convention when connected to real board UDP
        self.mapper.use_board_mount_frame = (mode == "udp" and not self._is_sim_sender_alive())
        self.mapper.reset_all()
        if mode in ("udp", "vga60"):
            self.last_sample = SensorSample(
                timestamp_us=0,
                camera_valid=False,
                imu_valid=False,
                reset=False,
                wrist_xyz=np.zeros(3, dtype=float),
                wrist_quaternion_wxyz=np.array((1.0, 0.0, 0.0, 0.0), dtype=float),
                bend=np.zeros(5, dtype=float),
                source_kind="vga60_joints" if mode == "vga60" else "hand_v2",
                finger_valid=(False, False),
            )
        self.engine.reset()

    def _acquire_sample(self, dt: float, elapsed: float) -> SensorSample:
        udp_sample = self.udp_receiver.poll() if self.udp_receiver is not None else None
        vga_sample = self.vga_receiver.poll() if self.vga_receiver is not None else None

        if self.view_state == "menu":
            if udp_sample is not None:
                self.last_sample = udp_sample
            elif vga_sample is not None:
                self.last_sample = vga_sample
            else:
                self.last_sample = build_showcase_sample(elapsed)
            return self.last_sample

        if self.mode == "vga60":
            if vga_sample is not None:
                self.last_sample = vga_sample
            return self.last_sample

        if self.mode == "udp":
            if udp_sample is not None:
                self.last_sample = udp_sample
            elif self.sequence_samples:
                self.last_sample = self.sequence_samples[self.sequence_idx % len(self.sequence_samples)]
                self.sequence_idx += 1
            return self.last_sample

        if self.mode == "manual":
            arena_screen = self.srect(566, 118, ARENA_WORLD_W, ARENA_WORLD_H)
            self.last_sample = self.sim.build_sample(arena_screen, dt, elapsed)
            return self.last_sample

        if udp_sample is not None and self.udp_receiver is not None and self.udp_receiver.received > 3:
            self.mode = "udp"
            self.last_sample = udp_sample
            return self.last_sample
        if vga_sample is not None and self.vga_receiver is not None and self.vga_receiver.received > 3:
            self.mode = "vga60"
            self.last_sample = vga_sample
            return self.last_sample

        if self.sequence_samples:
            self.last_sample = self.sequence_samples[self.sequence_idx % len(self.sequence_samples)]
            self.sequence_idx += 1
        else:
            self.last_sample = build_showcase_sample(elapsed)
        return self.last_sample

    def _handle_action(self, action: str) -> bool:
        if action == "start_manual":
            self.enter_game("manual")
        elif action == "start_demo":
            self.enter_game("demo")
        elif action == "start_udp":
            self.enter_game("udp")
        elif action == "start_vga60":
            self.enter_game("vga60")
            if self.board_mgr.has_password() and self.board_mgr.active_app != "vga_joints":
                self.board_mgr.switch_to("vga_joints")
        elif action == "start_rps":
            self._request_board_switch("rps", "rps")
        elif action == "board_connect_vga":
            self._request_board_switch("vga_joints", "vga60")
        elif action == "board_piano_hint":
            self.board_mgr.status_text = "PianoMotion 空间钢琴接口已预留 (接入钢琴分支后一键切换)"
        elif action == "rps_go":
            self.rps_client.trigger_go()
        elif action == "rps_open_browser":
            webbrowser.open(f"http://{self.board_mgr.board_ip}:18769/")
        elif action == "pw_cancel":
            self._pw_modal_target = None
            self._pw_input = ""
        elif action == "pw_confirm":
            if self._pw_modal_target and self._pw_input:
                self.board_mgr.password = self._pw_input
                target = self._pw_modal_target
                self._pw_modal_target = None
                self._pw_input = ""
                self.board_mgr.switch_to(target)
        elif action == "back_menu":
            self.view_state = "menu"
        elif action == "cycle_mode":
            nxt = self.MODES[(self.MODES.index(self.mode) + 1) % len(self.MODES)]
            self.mode = nxt
            self.mapper.reset_origin()
        elif action == "reset_zero":
            if self.engine.game_over:
                self.engine.reset()
            self.mapper.reset_origin()
        elif action == "toggle_mirror":
            self.mapper.mirror_x = not self.mapper.mirror_x
        elif action == "toggle_occlusion":
            self.mapper.simulated_occlusion = not self.mapper.simulated_occlusion
        elif action == "toggle_theme":
            self.dark_theme = not self.dark_theme
        elif action == "restart":
            self.engine.reset()
        elif action == "port_47000":
            self._bind_udp(47000)
        elif action == "port_47005":
            self._bind_udp(47005)
        elif action == "toggle_sim_udp":
            self._toggle_sim_sender()
        elif action == "sim_and_enter_udp":
            if not self._is_sim_sender_alive():
                self._toggle_sim_sender()
            self.enter_game("udp")
        elif action == "open_monitor":
            self._open_raw_monitor()
        return True

    def _process_events(self) -> bool:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return False
            if event.type == pygame.VIDEORESIZE:
                self.screen = pygame.display.set_mode((event.w, event.h), pygame.RESIZABLE)
                self._rebuild_scale_and_fonts(event.w, event.h)
            if event.type == pygame.MOUSEWHEEL and self.view_state == "game" and self.mode == "manual":
                self.sim.adjust_roll(event.y * 5.0)
            if event.type == pygame.MOUSEBUTTONDOWN and event.button == 1:
                for act, rect in self.click_zones:
                    if rect.collidepoint(event.pos):
                        self._handle_action(act)
                        break
            if event.type == pygame.KEYDOWN:
                if self._pw_modal_target is not None:
                    if event.key == pygame.K_ESCAPE:
                        self._handle_action("pw_cancel")
                    elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER):
                        self._handle_action("pw_confirm")
                    elif event.key == pygame.K_BACKSPACE:
                        self._pw_input = self._pw_input[:-1]
                    elif event.unicode and event.unicode.isprintable():
                        self._pw_input += event.unicode
                    continue
                if self.view_state == "menu":
                    if event.key == pygame.K_ESCAPE:
                        return False
                    elif event.key in (pygame.K_RETURN, pygame.K_KP_ENTER, pygame.K_1):
                        self.enter_game("manual")
                    elif event.key == pygame.K_2:
                        self.enter_game("demo")
                    elif event.key == pygame.K_3:
                        self.enter_game("udp")
                    elif event.key == pygame.K_4:
                        self._handle_action("start_vga60")
                    elif event.key == pygame.K_5:
                        self._handle_action("start_rps")
                    elif event.key == pygame.K_v:
                        self.dark_theme = not self.dark_theme
                    elif event.key == pygame.K_m:
                        self.mapper.mirror_x = not self.mapper.mirror_x
                elif self.view_state == "rps":
                    if event.key == pygame.K_ESCAPE:
                        self.view_state = "menu"
                    elif event.key == pygame.K_SPACE:
                        self.rps_client.trigger_go()
                    elif event.key == pygame.K_b:
                        self._handle_action("rps_open_browser")
                    elif event.key == pygame.K_v:
                        self.dark_theme = not self.dark_theme
                else:
                    if event.key == pygame.K_ESCAPE:
                        self.view_state = "menu"
                    elif event.key == pygame.K_TAB:
                        self._handle_action("cycle_mode")
                    elif event.key == pygame.K_r:
                        self._handle_action("reset_zero")
                    elif event.key == pygame.K_n:
                        self.engine.reset()
                    elif event.key == pygame.K_p:
                        self.engine.paused = not self.engine.paused
                    elif event.key == pygame.K_m:
                        self.mapper.mirror_x = not self.mapper.mirror_x
                    elif event.key == pygame.K_o:
                        self.mapper.simulated_occlusion = not self.mapper.simulated_occlusion
                    elif event.key == pygame.K_v:
                        self.dark_theme = not self.dark_theme
                    elif event.key == pygame.K_LEFTBRACKET:
                        self.mapper.adjust_sensitivity(1.15)
                    elif event.key == pygame.K_RIGHTBRACKET:
                        self.mapper.adjust_sensitivity(0.87)
                    elif pygame.K_1 <= event.key <= pygame.K_5 and self.mode == "manual":
                        self.sim.toggle_finger(event.key - pygame.K_1)
        return True

    # ------------------------------------------------------------------
    # Shared Tech Frame Primitives
    # ------------------------------------------------------------------
    def _draw_panel_box(
        self,
        dx: float,
        dy: float,
        dw: float,
        dh: float,
        title: str | None,
        pal: dict[str, tuple[int, int, int]],
        accent_override: tuple[int, int, int] | None = None,
    ) -> pygame.Rect:
        rect = self.srect(dx, dy, dw, dh)
        rad = self.sv(12)
        pygame.draw.rect(self.screen, pal["card_bg"], rect, border_radius=rad)
        pygame.draw.rect(self.screen, accent_override or pal["border"], rect, width=max(1, self.sv(1.3)), border_radius=rad)

        # Sci-fi corner brackets
        cb = accent_override or pal["border_bright"]
        L = self.sv(14)
        bw = max(2, self.sv(2))
        for cx, cy, sx_d, sy_d in (
            (rect.left, rect.top, 1, 1),
            (rect.right - 1, rect.top, -1, 1),
            (rect.left, rect.bottom - 1, 1, -1),
            (rect.right - 1, rect.bottom - 1, -1, -1),
        ):
            pygame.draw.line(self.screen, cb, (cx, cy), (cx + sx_d * L, cy), bw)
            pygame.draw.line(self.screen, cb, (cx, cy), (cx, cy + sy_d * L), bw)

        if title:
            pill = self.srect(dx + 12, dy + 10, dw - 24, 34)
            pygame.draw.rect(self.screen, pal["header_pill"], pill, border_radius=self.sv(7))
            pygame.draw.rect(self.screen, cb, pill, width=1, border_radius=self.sv(7))
            bar = pygame.Rect(pill.x + self.sv(9), pill.y + self.sv(8), max(3, self.sv(4)), pill.height - self.sv(16))
            pygame.draw.rect(self.screen, (56, 189, 248), bar, border_radius=2)
            ts = self.font_h2.render(title, True, (255, 255, 255))
            self.screen.blit(ts, (pill.x + self.sv(21), pill.centery - ts.get_height() // 2))
        return rect

    # ------------------------------------------------------------------
    # SCREEN A: Built-in Sci-Fi Command Hub (启动台)
    # ------------------------------------------------------------------
    def _draw_menu_screen(self, dt: float, pal: dict[str, tuple[int, int, int]]) -> None:
        self.click_zones.clear()
        mx, my = pygame.mouse.get_pos()

        # Subtle drifting starfield across command hub background
        for st in self._stars:
            st[1] = (st[1] + st[2] * 0.45 * dt) % ARENA_WORLD_H
            px = self.sx((st[0] / ARENA_WORLD_W) * DESIGN_W)
            py = self.sy((st[1] / ARENA_WORLD_H) * DESIGN_H)
            c_col = (72, 118, 178) if self.dark_theme else (188, 214, 240)
            pygame.draw.circle(self.screen, c_col, (px, py), max(1, int(st[3] * self.scale)))

        # Top Command Hub Header Bar
        top_rect = self.srect(0, 0, DESIGN_W, 68)
        pygame.draw.rect(self.screen, pal["topbar_bg"], top_rect)
        pygame.draw.line(self.screen, pal["border_bright"], (top_rect.left, top_rect.bottom), (top_rect.right, top_rect.bottom), max(1, self.sv(1.5)))

        chev = [
            (self.sx(28), self.sy(18)),
            (self.sx(40), self.sy(18)),
            (self.sx(33), self.sy(50)),
            (self.sx(21), self.sy(50)),
        ]
        pygame.draw.polygon(self.screen, (56, 189, 248), chev)

        t_col = (240, 249, 255) if self.dark_theme else (1, 100, 165)
        hero = self.font_hero.render("体感雷霆战机 · FPGA 多传感器动捕指挥启动台", True, t_col)
        self.screen.blit(hero, (self.sx(54), top_rect.centery - hero.get_height() // 2))

        # Live UDP Link Badge in Top-Right
        udp_live = self.udp_receiver is not None and self.udp_receiver.rate_hz > 1.0
        sim_live = self._is_sim_sender_alive()
        if udp_live:
            b_txt = f"● HAND v2 在线 ({self.udp_receiver.rate_hz:.0f} Hz · :{self.udp_port})"
            b_col = (52, 211, 153)
        elif self.udp_error:
            b_txt = f"● {self.udp_error}"
            b_col = (248, 113, 113)
        else:
            b_txt = f"● UDP :{self.udp_port} 待命监听中"
            b_col = (56, 189, 248) if self.dark_theme else (1, 100, 165)

        bs = self.font_sm_b.render(b_txt, True, b_col)
        badge_r = pygame.Rect(self.sx(DESIGN_W - 34) - bs.get_width() - self.sv(24), top_rect.centery - self.sv(16), bs.get_width() + self.sv(24), self.sv(32))
        pygame.draw.rect(self.screen, pal["card_inner"], badge_r, border_radius=self.sv(16))
        pygame.draw.rect(self.screen, b_col, badge_r, width=1, border_radius=self.sv(16))
        self.screen.blit(bs, (badge_r.x + self.sv(12), badge_r.centery - bs.get_height() // 2))

        # --------------------------------------------------------------
        # Left Column 1: Live 3D Shadow Hand Hologram Showcase (x=36, y=90, w=604, h=474)
        # --------------------------------------------------------------
        self._draw_panel_box(36, 90, 604, 474, "实时 3D 骨骼全息预览 · Shadow Dexterous Hand (24-DoF)", pal)
        holo_rect = self.srect(52, 138, 572, 344)
        if self._cached_menu_hand is None or (self._frame_counter % 2 == 0):
            raw_3d = self.hand3d_menu.render_surface(
                bends=self.ctrl.bends,
                roll_deg=self.ctrl.roll_deg,
                pitch_deg=self.ctrl.pitch_deg,
                yaw_deg=self.ctrl.yaw_deg,
                target_x=self.ctrl.target_x * 0.6,
                target_y=self.ctrl.target_y * 0.6,
                fire_primary=self.ctrl.fire_primary,
                fire_missile=self.ctrl.fire_missile,
                shield_active=self.ctrl.shield_active,
                fist_holding=self.ctrl.fist_holding,
                occluded=self.ctrl.occlusion_hold_active,
                x_bias_m=0.0,
            )
            self._cached_menu_hand = raw_3d
        scaled_holo = pygame.transform.smoothscale(self._cached_menu_hand, (holo_rect.width, holo_rect.height))
        self.screen.blit(scaled_holo, holo_rect.topleft)
        pygame.draw.rect(self.screen, pal["border_bright"], holo_rect, width=1, border_radius=self.sv(6))

        # Overlay gesture state tag inside 3D hologram
        if self.ctrl.fist_holding:
            g_tag, g_col = "当前手势: 五指握拳 → EMP 全屏清弹大招", (192, 132, 252)
        elif self.ctrl.shield_active:
            g_tag, g_col = "当前手势: 五指张开 → 六边形能量护盾", (34, 211, 238)
        elif self.ctrl.fire_primary and self.ctrl.fire_missile:
            g_tag, g_col = "当前手势: 食指+中指弯曲 → 主炮连射 + 追踪导弹", (251, 191, 36)
        elif self.ctrl.fire_primary:
            g_tag, g_col = "当前手势: 食指弯曲 → 主炮等离子连射", (248, 113, 113)
        else:
            g_tag, g_col = "当前手势: 三维位姿追踪待命", (56, 189, 248)
        gts = self.font_xs_b.render(g_tag, True, (255, 255, 255))
        gtr = pygame.Rect(holo_rect.x + self.sv(10), holo_rect.y + self.sv(10), gts.get_width() + self.sv(18), self.sv(24))
        pygame.draw.rect(self.screen, (11, 19, 36), gtr, border_radius=self.sv(6))
        pygame.draw.rect(self.screen, g_col, gtr, width=1, border_radius=self.sv(6))
        self.screen.blit(gts, (gtr.x + self.sv(9), gtr.centery - gts.get_height() // 2))

        # 5 Mini Finger Sync Bars below Hologram
        f_codes = ("拇指 TH", "食指 FF", "中指 MF", "无名 RF", "小指 LF")
        for i, fc in enumerate(f_codes):
            bx = 52 + i * 116
            lbl = self.font_xs_b.render(fc, True, pal["text_sub"])
            self.screen.blit(lbl, (self.sx(bx), self.sy(494)))
            tr = self.srect(bx, 518, 104, 12)
            pygame.draw.rect(self.screen, pal["track"], tr, border_radius=self.sv(6))
            fw = max(self.sv(6), int(tr.width * float(self.ctrl.bends[i])))
            pygame.draw.rect(self.screen, g_col, (tr.x, tr.y, min(tr.width, fw), tr.height), border_radius=self.sv(6))
            pygame.draw.rect(self.screen, pal["border"], tr, width=1, border_radius=self.sv(6))

        # --------------------------------------------------------------
        # Left Column 2: System & Hardware Config Card (x=36, y=580, w=604, h=308)
        # --------------------------------------------------------------
        self._draw_panel_box(36, 580, 604, 308, "联调与画面参数配置 (点击右侧开关即时生效)", pal)

        cfg_rows = [
            (
                "双目相机水平镜像 (X 轴)",
                "迎面朝向玩家放置双目相机时推荐开启",
                "toggle_mirror",
                f"已开启 ✓" if self.mapper.mirror_x else "已关闭",
                self.mapper.mirror_x,
            ),
            (
                "界面视觉主题风格",
                "支持深空黑曜石舰桥 UI 与清爽科研浅色主题",
                "toggle_theme",
                "赛博深空舰桥" if self.dark_theme else "清爽科研浅色",
                self.dark_theme,
            ),
            (
                "HAND v2 UDP 监听端口",
                "直连开发板默认 47000；与虚拟手双开中继选 47005",
                "port_47005" if self.udp_port == 47000 else "port_47000",
                f"端口 : {self.udp_port} (点击切换)",
                udp_live,
            ),
            (
                "内置 100Hz 真实 UDP 自测发包",
                "无需开发板即可在后台发送真实 HAND v2 网络数据包",
                "toggle_sim_udp",
                "发包运行中 ● (点击停止)" if sim_live else "点击开启后台发包",
                sim_live,
            ),
        ]

        for idx, (r_title, r_sub, act, pill_txt, is_on) in enumerate(cfg_rows):
            ry = 632 + idx * 60
            row_r = self.srect(52, ry, 572, 52)
            hov = row_r.collidepoint(mx, my)
            pygame.draw.rect(self.screen, pal["card_hover"] if hov else pal["card_inner"], row_r, border_radius=self.sv(8))
            pygame.draw.rect(self.screen, pal["border_bright"] if hov else pal["border"], row_r, width=1, border_radius=self.sv(8))

            self.screen.blit(self.font_body_b.render(r_title, True, pal["text_main"]), (row_r.x + self.sv(14), row_r.y + self.sv(6)))
            self.screen.blit(self.font_xs.render(r_sub, True, pal["text_sub"]), (row_r.x + self.sv(14), row_r.y + self.sv(28)))

            ps = self.font_xs_b.render(pill_txt, True, (255, 255, 255) if is_on else pal["accent"])
            pr = pygame.Rect(
                row_r.right - ps.get_width() - self.sv(28),
                row_r.centery - self.sv(14),
                ps.get_width() + self.sv(18),
                self.sv(28),
            )
            p_bg = (14, 116, 184) if is_on else pal["card_bg"]
            if act == "toggle_sim_udp" and is_on:
                p_bg = (15, 118, 110)
            pygame.draw.rect(self.screen, p_bg, pr, border_radius=self.sv(14))
            pygame.draw.rect(self.screen, pal["border_bright"], pr, width=1, border_radius=self.sv(14))
            self.screen.blit(ps, (pr.x + self.sv(9), pr.centery - ps.get_height() // 2))
            self.click_zones.append((act, row_r))

        # --------------------------------------------------------------
        # Right Column: 4 Mode Launch Cards (x=664, y=90, w=860)
        # --------------------------------------------------------------
        sec_hdr = self.font_h1.render("选择体感应用或运行模式", True, pal["text_main"])
        self.screen.blit(sec_hdr, (self.sx(668), self.sy(92)))
        sec_hint = self.font_sm.render("提示：按 [Enter] 键鼠试玩 · [4] 进双目战机 · [5] 进裸手猜拳 · [Esc] 返回", True, pal["text_sub"])
        self.screen.blit(sec_hint, (self.sx(945), self.sy(96)))

        mode_cards = [
            (
                "01",
                "键鼠交互试玩模式",
                "无硬件推荐 · 单机即刻体验完整手势映射",
                "鼠标控制手掌 (X, Y) 走位 · Q/E 倾斜偏转弹幕 · 左键食指连射 · 右键中指导弹",
                "Shift 五指张开六边形护盾 · F / 空格 五指握拳 EMP 全屏清弹",
                "start_manual",
                (56, 189, 248),
                "立即开玩  Enter →",
            ),
            (
                "02",
                "全手势自动体感演示模式",
                "课堂答辩 / 投屏推荐 · 收到板端数据自动无缝接管",
                "内置 100Hz 全手势战术编排流，展示三维走位、侧倾扫射、导弹、护盾与 Boss 战",
                "包含遮挡握拳清弹演示；接入开发板 UDP 后自动切换为实机操控",
                "start_demo",
                (52, 211, 153),
                "启动演示  [2] →",
            ),
            (
                "03",
                "ACZ7015 体感雷霆战机 (双目 / HAND v2)",
                f"实时动捕联调 · VGA60 双指流 (:47001) 或 HAND v2 (:{self.udp_port})",
                "贴色标双目 64Hz 追踪：食指主炮、中指导弹、张手护盾、手腕倾斜偏转弹幕",
                "按 [4] 进入 VGA60 (:47001)，按 [3] 进 HAND v2；已输过密码时自动切板端",
                "start_vga60",
                (192, 132, 252),
                "进入战机  [4] →",
            ),
            (
                "04",
                "ACZ7015 裸手先手猜拳 (RPS)",
                "免戴色标手套 · 自动切换开发板程序 + 原生实时对战屏",
                "基于双目裸手轮廓与反制锁定算法，无需重启板卡即可与雷霆战机秒切",
                "点击直接自动停掉战机推流、启动板端 arena.py (:18769) 并显示对战画面",
                "start_rps",
                (251, 146, 60),
                "切板端并开玩  [5] →",
            ),
        ]

        for idx, (num, m_title, m_tag, line1, line2, act, acol, btn_lbl) in enumerate(mode_cards):
            cy = 132 + idx * 158
            crect = self.srect(664, cy, 860, 146)
            hov = crect.collidepoint(mx, my)

            pygame.draw.rect(self.screen, pal["card_hover"] if hov else pal["card_bg"], crect, border_radius=self.sv(12))
            pygame.draw.rect(
                self.screen,
                acol if hov else pal["border"],
                crect,
                width=max(2, self.sv(2.2)) if hov else max(1, self.sv(1.2)),
                border_radius=self.sv(12),
            )
            bar_r = pygame.Rect(crect.x + self.sv(2), crect.y + self.sv(14), max(4, self.sv(6)), crect.height - self.sv(28))
            pygame.draw.rect(self.screen, acol, bar_r, border_radius=3)

            nb_r = self.srect(684, cy + 14, 42, 32)
            pygame.draw.rect(self.screen, pal["header_pill"], nb_r, border_radius=self.sv(8))
            pygame.draw.rect(self.screen, acol, nb_r, width=1, border_radius=self.sv(8))
            nbs = self.font_body_b.render(num, True, acol)
            self.screen.blit(nbs, (nb_r.centerx - nbs.get_width() // 2, nb_r.centery - nbs.get_height() // 2))

            ts = self.font_h2.render(m_title, True, pal["text_main"])
            self.screen.blit(ts, (self.sx(738), self.sy(cy + 14)))

            tag_s = self.font_xs_b.render(m_tag, True, acol)
            self.screen.blit(tag_s, (self.sx(738), self.sy(cy + 44)))

            cta_s = self.font_sm_b.render(btn_lbl, True, (8, 14, 26) if self.dark_theme else (255, 255, 255))
            cta_r = pygame.Rect(
                crect.right - cta_s.get_width() - self.sv(38),
                crect.y + self.sv(16),
                cta_s.get_width() + self.sv(22),
                self.sv(32),
            )
            pygame.draw.rect(self.screen, acol, cta_r, border_radius=self.sv(16))
            self.screen.blit(cta_s, (cta_r.x + self.sv(11), cta_r.centery - cta_s.get_height() // 2))

            pygame.draw.line(
                self.screen,
                pal["border"],
                (self.sx(684), self.sy(cy + 72)),
                (crect.right - self.sv(18), self.sy(cy + 72)),
                1,
            )
            self.screen.blit(self.font_xs.render("•  " + line1, True, pal["text_main"]), (self.sx(684), self.sy(cy + 84)))
            self.screen.blit(self.font_xs.render("•  " + line2, True, pal["text_sub"]), (self.sx(684), self.sy(cy + 112)))

            self.click_zones.append((act, crect))

        # Bottom Board Switcher & Diagnostic Toolbar (x=664, y=774, w=860, h=114)
        self._draw_panel_box(664, 774, 860, 114, None, pal)
        b_col = (248, 113, 113) if self.board_mgr.last_error else ((251, 191, 36) if self.board_mgr.busy else (52, 211, 153))
        b_lbl = self.font_sm_b.render(f"开发板调度：{self.board_mgr.status_text}", True, b_col)
        self.screen.blit(b_lbl, (self.sx(684), self.sy(790)))

        btn_specs = [
            ("一键切板端→双目战机", "board_connect_vga", 684, 826, 206, (192, 132, 252)),
            ("一键切板端→裸手猜拳", "start_rps", 902, 826, 206, (251, 146, 60)),
            ("空间钢琴 (接口预留)", "board_piano_hint", 1120, 826, 178, (148, 163, 184)),
            ("原始监视器", "open_monitor", 1310, 826, 194, pal["accent"]),
        ]
        for b_txt, b_act, bx, by, bw, b_ac in btn_specs:
            br = self.srect(bx, by, bw, 42)
            bh = br.collidepoint(mx, my)
            pygame.draw.rect(self.screen, pal["card_hover"] if bh else pal["card_inner"], br, border_radius=self.sv(8))
            pygame.draw.rect(self.screen, b_ac if bh else pal["border_bright"], br, width=1, border_radius=self.sv(8))
            bs = self.font_xs_b.render(b_txt, True, b_ac if bh else pal["text_main"])
            self.screen.blit(bs, (br.centerx - bs.get_width() // 2, br.centery - bs.get_height() // 2))
            self.click_zones.append((b_act, br))

        if self._pw_modal_target is not None:
            self._draw_password_modal(pal)

    def _draw_password_modal(self, pal: dict[str, tuple[int, int, int]]) -> None:
        overlay = pygame.Surface((self.win_w, self.win_h), pygame.SRCALPHA)
        overlay.fill((4, 8, 18, 190))
        self.screen.blit(overlay, (0, 0))

        box = self.srect(460, 310, 640, 260)
        pygame.draw.rect(self.screen, pal["card_bg"], box, border_radius=self.sv(14))
        pygame.draw.rect(self.screen, pal["accent"], box, width=2, border_radius=self.sv(14))

        t = self.font_h1.render("请输入 ACZ7015 开发板 SSH 密码", True, pal["text_main"])
        self.screen.blit(t, (box.x + self.sv(28), box.y + self.sv(24)))
        sub = self.font_sm.render(
            f"账号: {self.board_mgr.user}@{self.board_mgr.board_ip}  (仅本次运行缓存在内存中，用于自动切换板端应用)",
            True,
            pal["text_sub"],
        )
        self.screen.blit(sub, (box.x + self.sv(28), box.y + self.sv(66)))

        inp_r = self.srect(488, 412, 584, 48)
        pygame.draw.rect(self.screen, pal["card_inner"], inp_r, border_radius=self.sv(8))
        pygame.draw.rect(self.screen, pal["border_bright"], inp_r, width=2, border_radius=self.sv(8))
        masked = "•" * len(self._pw_input) if self._pw_input else "请输入密码后按 Enter 确认..."
        ms = self.font_body.render(masked, True, pal["text_main"] if self._pw_input else pal["text_sub"])
        self.screen.blit(ms, (inp_r.x + self.sv(14), inp_r.centery - ms.get_height() // 2))

        ok_r = self.srect(790, 492, 130, 44)
        ca_r = self.srect(942, 492, 130, 44)
        pygame.draw.rect(self.screen, (52, 211, 153), ok_r, border_radius=self.sv(10))
        pygame.draw.rect(self.screen, pal["card_inner"], ca_r, border_radius=self.sv(10))
        pygame.draw.rect(self.screen, pal["border"], ca_r, width=1, border_radius=self.sv(10))
        oks = self.font_body_b.render("确认切换", True, (8, 14, 26))
        cas = self.font_body_b.render("取消 Esc", True, pal["text_main"])
        self.screen.blit(oks, (ok_r.centerx - oks.get_width() // 2, ok_r.centery - oks.get_height() // 2))
        self.screen.blit(cas, (ca_r.centerx - cas.get_width() // 2, ca_r.centery - cas.get_height() // 2))
        self.click_zones.clear()
        self.click_zones.append(("pw_confirm", ok_r))
        self.click_zones.append(("pw_cancel", ca_r))

    def _draw_rps_screen(self, pal: dict[str, tuple[int, int, int]]) -> None:
        self.click_zones.clear()
        mx, my = pygame.mouse.get_pos()

        # Top Bar
        top_r = self.srect(20, 14, 1520, 56)
        pygame.draw.rect(self.screen, pal["card_bg"], top_r, border_radius=self.sv(12))
        pygame.draw.rect(self.screen, pal["border"], top_r, width=1, border_radius=self.sv(12))

        title_s = self.font_h1.render("ACZ7015 裸手先手猜拳 · 统一控制终端", True, pal["text_main"])
        self.screen.blit(title_s, (self.sx(40), top_r.centery - title_s.get_height() // 2))

        st_col = (248, 113, 113) if self.board_mgr.last_error else ((251, 191, 36) if self.board_mgr.busy else (52, 211, 153))
        st_s = self.font_sm_b.render(self.board_mgr.status_text, True, st_col)
        self.screen.blit(st_s, (self.sx(500), top_r.centery - st_s.get_height() // 2))

        for lbl, act, bx, bw, col in [
            ("开始对战 [Space]", "rps_go", 1040, 165, (52, 211, 153)),
            ("打开网页版 [B]", "rps_open_browser", 1218, 148, pal["accent"]),
            ("← 返回启动台 [Esc]", "back_menu", 1378, 148, (251, 146, 60)),
        ]:
            br = self.srect(bx, 22, bw, 40)
            hov = br.collidepoint(mx, my)
            pygame.draw.rect(self.screen, pal["card_hover"] if hov else pal["card_inner"], br, border_radius=self.sv(10))
            pygame.draw.rect(self.screen, col, br, width=1, border_radius=self.sv(10))
            bs = self.font_sm_b.render(lbl, True, col)
            self.screen.blit(bs, (br.centerx - bs.get_width() // 2, br.centery - bs.get_height() // 2))
            self.click_zones.append((act, br))

        connected, state, jpg = self.rps_client.snapshot()
        if jpg is not None and jpg is not self._rps_last_jpg:
            try:
                self._rps_surf = pygame.image.load(io.BytesIO(jpg)).convert()
                self._rps_last_jpg = jpg
            except Exception:
                pass

        # Left Panel: Live Camera Feed + Big Countdown Overlay
        self._draw_panel_box(20, 84, 880, 804, "实时双目右眼画面 (http://192.168.137.99:18769)", pal, (251, 146, 60))
        cam_r = self.srect(42, 134, 836, 627)
        pygame.draw.rect(self.screen, (10, 14, 24), cam_r, border_radius=self.sv(8))
        if self._rps_surf is not None:
            scaled = pygame.transform.smoothscale(self._rps_surf, (cam_r.width, cam_r.height))
            self.screen.blit(scaled, cam_r.topleft)
        else:
            wait_msg = "正在连接开发板猜拳画面 (:18769)..." if not self.board_mgr.busy else self.board_mgr.status_text
            ws = self.font_h2.render(wait_msg, True, pal["text_sub"])
            self.screen.blit(ws, (cam_r.centerx - ws.get_width() // 2, cam_r.centery - ws.get_height() // 2))

        box = state.get("box")
        if isinstance(box, (list, tuple)) and len(box) == 4 and box[2] > 0 and box[3] > 0:
            bx = cam_r.x + int(float(box[0]) / 160.0 * cam_r.width)
            by = cam_r.y + int(float(box[1]) / 120.0 * cam_r.height)
            bw = int(float(box[2]) / 160.0 * cam_r.width)
            bh = int(float(box[3]) / 120.0 * cam_r.height)
            pygame.draw.rect(self.screen, (52, 211, 153), (bx, by, bw, bh), width=2, border_radius=4)

        phase = str(state.get("phase") or "idle")
        big_cue = ""
        cue_col = (52, 211, 153)
        if phase == "count":
            t_ms = float(state.get("t", 0.0))
            sec_left = max(1, int(math.ceil(-t_ms / 1000.0))) if t_ms < 0 else 1
            big_cue = str(sec_left)
            cue_col = (248, 113, 113) if state.get("present") else (251, 191, 36)
        elif phase == "throw" and (not state.get("entered")) and state.get("ready"):
            big_cue = "出拳！"
            cue_col = (52, 211, 153)

        if big_cue:
            cs_big = self.font_hero.render(big_cue, True, cue_col)
            pad_w = max(self.sv(110), cs_big.get_width() + self.sv(44))
            pad_h = cs_big.get_height() + self.sv(24)
            badge = pygame.Surface((pad_w, pad_h), pygame.SRCALPHA)
            pygame.draw.rect(badge, (10, 18, 28, 220), badge.get_rect(), border_radius=self.sv(14))
            pygame.draw.rect(badge, cue_col, badge.get_rect(), width=3, border_radius=self.sv(14))
            badge.blit(cs_big, (pad_w // 2 - cs_big.get_width() // 2, pad_h // 2 - cs_big.get_height() // 2))
            self.screen.blit(badge, (cam_r.centerx - pad_w // 2, cam_r.centery - pad_h // 2))

        pygame.draw.rect(self.screen, pal["border_bright"], cam_r, width=1, border_radius=self.sv(8))

        if phase == "count":
            if state.get("present"):
                status_line = "请把手移出镜头外，等到「出拳！」再伸手"
            elif state.get("ready"):
                status_line = "已确认空场 · 请在画外摆好手势，准备出拳"
            else:
                status_line = "正在确认空场..."
        elif phase == "throw":
            status_line = "立即出拳！把摆好的手势伸到画面中央" if not state.get("entered") else "已入镜，保持手势等待锁定..."
        elif phase == "reveal":
            status_line = "本局已判分！按 [Space] 开始下一局"
        elif connected:
            status_line = "已连接开发板 · 按 [Space] 或点击右上角「开始对战」"
        else:
            status_line = "等待板端猜拳服务上线..."

        cs = self.font_h2.render(status_line, True, cue_col if phase in ("count", "throw") else (251, 191, 36))
        self.screen.blit(cs, (self.sx(46), self.sy(786)))
        tip = self.font_sm.render("提示：手腕在左、指尖朝右伸入画面中央；可随时按 [Esc] 切回雷霆战机。", True, pal["text_sub"])
        self.screen.blit(tip, (self.sx(46), self.sy(830)))

        # Right Panel: Throw Cards & Scoreboard
        self._draw_panel_box(920, 84, 620, 804, "实时对弈与战绩统计", pal, (56, 189, 248))
        label_map = {
            0: "石头",
            1: "剪刀",
            2: "布",
            -1: "等待出拳",
            "rock": "石头",
            "scissors": "剪刀",
            "paper": "布",
            None: "等待出拳",
            "": "等待出拳",
        }
        robot_raw = state.get("choice", state.get("machine", state.get("robot")))
        robot_g = label_map.get(robot_raw, str(robot_raw if robot_raw is not None else "等待"))
        player_g = label_map.get(state.get("player"), str(state.get("player") if state.get("player") is not None else "等待"))

        for idx, (who, val, ry, ac) in enumerate([
            ("开发板反制手势", robot_g, 146, (56, 189, 248)),
            ("玩家最终识别", player_g, 356, (52, 211, 153)),
        ]):
            cr = self.srect(948, ry, 564, 180)
            pygame.draw.rect(self.screen, pal["card_inner"], cr, border_radius=self.sv(12))
            pygame.draw.rect(self.screen, ac, cr, width=1, border_radius=self.sv(12))
            self.screen.blit(self.font_h2.render(who, True, pal["text_sub"]), (cr.x + self.sv(22), cr.y + self.sv(20)))
            vs = self.font_hero.render(val, True, ac)
            self.screen.blit(vs, (cr.centerx - vs.get_width() // 2, cr.y + self.sv(78)))

        res_obj = state.get("result") if isinstance(state.get("result"), dict) else {}
        win_key = res_obj.get("winner") or state.get("verdict") or state.get("winner")
        win_map = {"human": "玩家获胜！", "machine": "开发板获胜", "draw": "平局", "void": "本局无效"}
        verdict = win_map.get(win_key, str(win_key or "等待本局开赛"))
        vr = self.srect(948, 566, 564, 110)
        pygame.draw.rect(self.screen, pal["card_inner"], vr, border_radius=self.sv(12))
        pygame.draw.rect(self.screen, pal["border_bright"], vr, width=1, border_radius=self.sv(12))
        vrs = self.font_h1.render(f"本局结果：{verdict}", True, (251, 191, 36))
        self.screen.blit(vrs, (vr.centerx - vrs.get_width() // 2, vr.centery - vrs.get_height() // 2))

        scores_raw = state.get("scores")
        scores = scores_raw if isinstance(scores_raw, dict) else {}
        sc_txt = f"胜 {scores.get('human', 0)}  ·  负 {scores.get('machine', 0)}  ·  平 {scores.get('draw', 0)}  ·  无效 {scores.get('void', 0)}"
        scs = self.font_h1.render(sc_txt, True, pal["text_main"])
        self.screen.blit(scs, (self.sx(1230) - scs.get_width() // 2, self.sy(730)))

        if self._pw_modal_target is not None:
            self._draw_password_modal(pal)

    # ------------------------------------------------------------------
    # SCREEN B: 2-Zone Widescreen Tactical Cockpit (运行界面)
    # ------------------------------------------------------------------
    def _draw_game_topbar(self, pal: dict[str, tuple[int, int, int]]) -> None:
        top_r = self.srect(0, 0, DESIGN_W, 56)
        pygame.draw.rect(self.screen, pal["topbar_bg"], top_r)
        pygame.draw.line(self.screen, pal["border_bright"], (top_r.left, top_r.bottom), (top_r.right, top_r.bottom), 1)

        chev = [
            (self.sx(20), self.sy(14)),
            (self.sx(30), self.sy(14)),
            (self.sx(24), self.sy(42)),
            (self.sx(14), self.sy(42)),
        ]
        pygame.draw.polygon(self.screen, (56, 189, 248), chev)

        t_col = (240, 249, 255) if self.dark_theme else (1, 100, 165)
        ts = self.font_h1.render("雷霆战机 · FPGA 体感实时交互终端", True, t_col)
        self.screen.blit(ts, (self.sx(40), top_r.centery - ts.get_height() // 2))

        # Active mode pill + FPS
        m_txt = f"● {self.MODE_TITLES.get(self.mode, self.mode)}"
        if self.mode == "udp":
            m_txt += f" (:{self.udp_port})"
        elif self.mode == "vga60":
            m_txt += f" (:{self.vga_port})"
        ms = self.font_xs_b.render(m_txt, True, (52, 211, 153))
        mr = pygame.Rect(self.sx(396), top_r.centery - self.sv(13), ms.get_width() + self.sv(20), self.sv(26))
        pygame.draw.rect(self.screen, pal["card_inner"], mr, border_radius=self.sv(13))
        pygame.draw.rect(self.screen, (52, 211, 153), mr, width=1, border_radius=self.sv(13))
        self.screen.blit(ms, (mr.x + self.sv(10), mr.centery - ms.get_height() // 2))

        fps_s = self.font_xs_b.render(f"{self.clock.get_fps():4.0f} FPS", True, pal["accent"])
        self.screen.blit(fps_s, (mr.right + self.sv(14), top_r.centery - fps_s.get_height() // 2))

        # Right-aligned clean 6-button toolbar (uncluttered, generous spacing!)
        toolbar = [
            ("back_menu", "← 启动台(Esc)", True),
            ("restart", "重开(N)", False),
            ("toggle_theme", "主题(V)", False),
            ("toggle_occlusion", f"遮挡:{'开' if self.mapper.simulated_occlusion else '关'}(O)", self.mapper.simulated_occlusion),
            ("toggle_mirror", f"镜像:{'开' if self.mapper.mirror_x else '关'}(M)", self.mapper.mirror_x),
            ("reset_zero", "零点校准(R)", False),
            ("cycle_mode", "切换模式(Tab)", False),
        ]
        rx = self.sx(DESIGN_W - 20)
        mx, my = pygame.mouse.get_pos()
        for act, lbl, highlight in toolbar:
            ls = self.font_xs_b.render(lbl, True, (255, 255, 255) if highlight else pal["text_main"])
            bw = ls.get_width() + self.sv(20)
            br = pygame.Rect(rx - bw, top_r.centery - self.sv(15), bw, self.sv(30))
            hov = br.collidepoint(mx, my)
            bg = (14, 116, 184) if highlight else (pal["card_hover"] if hov else pal["card_inner"])
            pygame.draw.rect(self.screen, bg, br, border_radius=self.sv(8))
            pygame.draw.rect(self.screen, pal["border_bright"] if (highlight or hov) else pal["border"], br, width=1, border_radius=self.sv(8))
            self.screen.blit(ls, (br.centerx - ls.get_width() // 2, br.centery - ls.get_height() // 2))
            self.click_zones.append((act, br))
            rx = br.left - self.sv(8)

    def _draw_left_telemetry_zone(self, pal: dict[str, tuple[int, int, int]]) -> None:
        """Left 34% Console: Panoramic 3D Hand + Floating 6-DoF HUD + 5 Flex Bars + 2x2 Gesture Matrix."""
        self._draw_panel_box(20, 70, 516, 830, "窗口 1：3D 手部姿态重建与多传感器遥测 (100Hz)", pal)
        ctrl = self.ctrl

        # 1. Panoramic 3D Shadow Hand Studio Viewport (488 x 258)
        vp_r = self.srect(34, 118, 488, 258)
        if self._cached_cockpit_hand is None or (self._frame_counter % 2 == 0):
            self._cached_cockpit_hand = self.hand3d_cockpit.render_surface(
                bends=ctrl.bends,
                roll_deg=ctrl.roll_deg,
                pitch_deg=ctrl.pitch_deg,
                yaw_deg=ctrl.yaw_deg,
                target_x=ctrl.target_x,
                target_y=ctrl.target_y,
                fire_primary=ctrl.fire_primary,
                fire_missile=ctrl.fire_missile,
                shield_active=ctrl.shield_active,
                fist_holding=ctrl.fist_holding,
                occluded=ctrl.occlusion_hold_active,
                x_bias_m=-0.078,
            )
        scaled_vp = pygame.transform.smoothscale(self._cached_cockpit_hand, (vp_r.width, vp_r.height))
        self.screen.blit(scaled_vp, vp_r.topleft)

        # Floating translucent 6-DoF HUD card docked neatly on right 40% inside 3D viewport!
        hud_w = self.sv(194)
        hud_h = vp_r.height - self.sv(20)
        hud_glass = pygame.Surface((hud_w, hud_h), pygame.SRCALPHA)
        hud_glass.fill((8, 15, 30, 192))
        pygame.draw.rect(hud_glass, (56, 189, 248, 140), (0, 0, hud_w, hud_h), width=1, border_radius=self.sv(8))

        hdr_s = self.font_xs_b.render("6-DoF 空间位姿", True, (56, 189, 248))
        hud_glass.blit(hdr_s, (self.sv(10), self.sv(8)))

        dx_mm, dy_mm, _ = ctrl.rel_xyz_mm
        pose_rows = [
            ("X 平移", f"{dx_mm:+6.1f} mm"),
            ("Y 平移", f"{dy_mm:+6.1f} mm"),
            ("Z 深度", f"{ctrl.abs_z_mm:6.1f} mm"),
            ("横滚 Roll", f"{ctrl.roll_deg:+5.1f}°"),
            ("俯仰 Pitch", f"{ctrl.pitch_deg:+5.1f}°"),
            ("偏航 Yaw", f"{ctrl.yaw_deg:+5.1f}°"),
        ]
        for idx, (k, v) in enumerate(pose_rows):
            ry = self.sv(36 + idx * 33)
            ks = self.font_xs.render(k, True, (148, 176, 208))
            vs = self.font_xs_b.render(v, True, (240, 249, 255))
            hud_glass.blit(ks, (self.sv(10), ry))
            hud_glass.blit(vs, (hud_w - vs.get_width() - self.sv(10), ry))

        self.screen.blit(hud_glass, (vp_r.right - hud_w - self.sv(10), vp_r.y + self.sv(10)))
        pygame.draw.rect(self.screen, pal["border_bright"], vp_r, width=1, border_radius=self.sv(6))

        # Top-left status pill inside 3D viewport
        b_bg = (217, 119, 6) if ctrl.occlusion_hold_active else (14, 116, 184)
        b_txt = f"遮挡保持 ({ctrl.occlusion_duration_s:.1f}s)" if ctrl.occlusion_hold_active else "ShadowHand 24-DoF"
        bs = self.font_xs_b.render(b_txt, True, (255, 255, 255))
        br = pygame.Rect(vp_r.x + self.sv(8), vp_r.y + self.sv(8), bs.get_width() + self.sv(14), self.sv(22))
        pygame.draw.rect(self.screen, b_bg, br, border_radius=self.sv(6))
        self.screen.blit(bs, (br.x + self.sv(7), br.centery - bs.get_height() // 2))

        # 2. Compact Link & Sensitivity Telemetry Strip (488 x 40)
        link_r = self.srect(34, 386, 488, 38)
        pygame.draw.rect(self.screen, pal["card_inner"], link_r, border_radius=self.sv(8))
        pygame.draw.rect(self.screen, pal["border"], link_r, width=1, border_radius=self.sv(8))
        if self.mode == "vga60":
            if self.vga_receiver is None:
                l_txt = f"VGA60 端口 {self.vga_port} 被占用 (若开了网页端请先关闭)"
            elif self.vga_receiver.received == 0:
                l_txt = f"等待 vga60.joints.v1 JSON 流 (0.0.0.0:{self.vga_port})..."
            else:
                l_txt = f"VGA60 双目双指: {self.vga_receiver.rate_hz:.1f} Hz  |  收包 {self.vga_receiver.received}  |  丢包 {self.vga_receiver.dropped}"
        elif self.mode == "udp":
            if self.udp_receiver is None:
                l_txt = f"UDP 异常: {self.udp_error}"
            elif self.udp_receiver.received == 0:
                l_txt = f"等待 HAND v2 数据流 (0.0.0.0:{self.udp_port})..."
            else:
                l_txt = f"HAND v2: {self.udp_receiver.rate_hz:.1f} Hz  |  收包 {self.udp_receiver.received}  |  丢包 {self.udp_receiver.dropped}"
        elif self.mode == "demo":
            l_txt = "100Hz 全手势自动演示流  |  接入板端 UDP 自动接管"
        else:
            l_txt = "键鼠模式: 鼠标走位 · Q/E侧倾 · 左键主炮 · 右键导弹 · Shift护盾 · F大招"
        ls = self.font_xs_b.render(l_txt, True, pal["accent"])
        self.screen.blit(ls, (link_r.x + self.sv(12), link_r.centery - ls.get_height() // 2))

        # 3. Five-Channel Strain Sensor Progress Bars
        self.screen.blit(
            self.font_body_b.render("五路弯曲传感器实时采集值：", True, pal["accent"]),
            (self.sx(36), self.sy(434)),
        )
        sens_s = self.font_xs.render(f"范围 ±{int(self.mapper.range_x_m * 1000)}mm ([ / ] 调灵敏度)", True, pal["text_sub"])
        self.screen.blit(sens_s, (self.sx(520) - sens_s.get_width(), self.sy(437)))

        finger_names = ("拇指 TH", "食指 FF", "中指 MF", "无名 RF", "小指 LF")
        for i, fname in enumerate(finger_names):
            ry_d = 468 + i * 43
            pct = int(round(float(ctrl.bends[i]) * 100.0))

            bar_col = (56, 189, 248) if self.dark_theme else (26, 115, 174)
            status_txt = f"{pct:2d}% · 伸展"
            t_col = pal["text_sub"]
            is_trig = False

            if ctrl.fist_holding and pct >= 66:
                bar_col, status_txt, t_col, is_trig = (192, 132, 252), f"{pct:2d}% · 握拳大招", (216, 180, 254), True
            elif ctrl.shield_active:
                bar_col, status_txt, t_col, is_trig = (34, 211, 238), f"{pct:2d}% · 张手护盾", (103, 232, 249), True
            elif i == 1 and ctrl.fire_primary:
                bar_col, status_txt, t_col, is_trig = (248, 113, 113), f"{pct:2d}% · 主炮连射", (252, 165, 165), True
            elif i == 2 and ctrl.fire_missile:
                bar_col, status_txt, t_col, is_trig = (251, 191, 36), f"{pct:2d}% · 追踪导弹", (253, 224, 71), True
            elif pct >= 55:
                status_txt, t_col = f"{pct:2d}% · 弯曲", pal["text_main"]

            if not self.dark_theme and is_trig:
                t_col = bar_col

            self.screen.blit(self.font_sm_b.render(fname, True, pal["text_main"]), (self.sx(36), self.sy(ry_d)))
            tr = self.srect(114, ry_d + 3, 266, 16)
            pygame.draw.rect(self.screen, pal["track"], tr, border_radius=self.sv(8))
            fw = max(self.sv(10), int(round(tr.width * max(0.04, float(ctrl.bends[i])))))
            pygame.draw.rect(self.screen, bar_col, (tr.x, tr.y, min(tr.width, fw), tr.height), border_radius=self.sv(8))
            pygame.draw.rect(self.screen, pal["border"], tr, width=1, border_radius=self.sv(8))

            tick_x = tr.x + int(tr.width * 0.55)
            pygame.draw.line(self.screen, pal["card_bg"], (tick_x, tr.y + 2), (tick_x, tr.bottom - 2), 1)

            f_use = self.font_sm_b if is_trig else self.font_sm
            self.screen.blit(f_use.render(status_txt, True, t_col), (tr.right + self.sv(12), self.sy(ry_d)))

        # 4. Compact 2x2 Live Gesture Status Matrix (Replaces old giant 3rd column!)
        pygame.draw.line(self.screen, pal["border"], (self.sx(34), self.sy(688)), (self.sx(522), self.sy(688)), 1)

        moving_now = abs(ctrl.rel_xyz_mm[0]) > 14.0 or abs(ctrl.rel_xyz_mm[1]) > 14.0
        tilting_now = abs(ctrl.roll_deg) > 6.0
        shooting_now = ctrl.fire_primary or ctrl.fire_missile
        skill_now = ctrl.shield_active or ctrl.fist_holding

        tiles = [
            ("① 手掌平移 → 走位", "双目 X/Y 驱动三维机动", moving_now, (56, 189, 248), "追踪中"),
            ("② 手腕倾斜 → 弹道", f"横滚偏转主炮 ({ctrl.bullet_angle_deg:+.0f}°)", tilting_now, (52, 211, 153), "扫射中"),
            ("③ 手指弯曲 → 武器", "食指主炮 · 中指追踪导弹", shooting_now, (248, 113, 113) if ctrl.fire_primary else (251, 191, 36), "开火中"),
            ("④ 张手/握拳 → 技能", "张手护盾 · 握拳遮挡清弹", skill_now, (34, 211, 238) if ctrl.shield_active else (192, 132, 252), "护盾" if ctrl.shield_active else "大招"),
        ]
        for idx, (t_head, t_sub, active, acol, badge) in enumerate(tiles):
            col_i = idx % 2
            row_i = idx // 2
            tx_d = 34 + col_i * 250
            ty_d = 700 + row_i * 94
            tr = self.srect(tx_d, ty_d, 238, 84)
            pygame.draw.rect(self.screen, pal["card_inner"], tr, border_radius=self.sv(10))
            pygame.draw.rect(
                self.screen,
                acol if active else pal["border"],
                tr,
                width=max(2, self.sv(2)) if active else 1,
                border_radius=self.sv(10),
            )
            if active:
                pygame.draw.rect(self.screen, acol, (tr.x, tr.y + self.sv(10), max(3, self.sv(4)), tr.height - self.sv(20)), border_radius=2)

            h_col = acol if (active and self.dark_theme) else pal["text_main"]
            self.screen.blit(self.font_sm_b.render(t_head, True, h_col), (tr.x + self.sv(12), tr.y + self.sv(12)))
            self.screen.blit(self.font_xs.render(t_sub, True, pal["text_sub"]), (tr.x + self.sv(12), tr.y + self.sv(46)))

            if active:
                bs = self.font_xs_b.render(badge, True, (8, 14, 26) if self.dark_theme else (255, 255, 255))
                br = pygame.Rect(tr.right - bs.get_width() - self.sv(18), tr.y + self.sv(11), bs.get_width() + self.sv(10), self.sv(20))
                pygame.draw.rect(self.screen, acol, br, border_radius=self.sv(10))
                self.screen.blit(bs, (br.x + self.sv(5), br.centery - bs.get_height() // 2))

    def _draw_right_widescreen_arena(self, dt: float, pal: dict[str, tuple[int, int, int]]) -> None:
        """Right 65% Widescreen Space Battle Arena (960 x 766 world blitted + native HiDPI HUD)."""
        self._draw_panel_box(552, 70, 988, 830, "窗口 2：宽屏星际主战区 · 体感雷霆战机", pal)
        ar_screen = self.srect(566, 118, ARENA_WORLD_W, ARENA_WORLD_H)
        eng = self.engine
        p = eng.player
        sb = self.sprites

        sx = self.sv(math.sin(eng.time_s * 55.0) * 5.0) if eng.screen_shake > 0.0 else 0
        sy = self.sv(math.cos(eng.time_s * 48.0) * 5.0) if eng.screen_shake > 0.0 else 0

        # Render world entities onto invariant 960x766 surface
        surf = pygame.Surface((ARENA_WORLD_W, ARENA_WORLD_H))
        bg_img = sb.bg_nebula_deep if (eng.wave % 2 == 1) else sb.bg_nebula_blue
        if bg_img is not None:
            bh = bg_img.get_height()
            self._bg_scroll = (self._bg_scroll + 52.0 * dt) % bh
            y_off = int(self._bg_scroll)
            surf.blit(bg_img, (0, y_off - bh))
            surf.blit(bg_img, (0, y_off))
            if y_off + bh < ARENA_WORLD_H:
                surf.blit(bg_img, (0, y_off + bh))
        else:
            surf.fill((8, 13, 28))

        for st in self._stars:
            st[1] = (st[1] + st[2] * dt) % ARENA_WORLD_H
            c_val = 215 if st[3] == 2 else 145
            pygame.draw.circle(surf, (c_val, c_val + 20, 255), (int(st[0]), int(st[1])), int(st[3]))

        for sw in eng.shockwaves:
            ring_w = max(2, int(9 * sw.alpha))
            pygame.draw.circle(surf, (192, 132, 252), (int(sw.x), int(sw.y)), int(sw.radius), width=ring_w)
            if sw.radius > 24:
                pygame.draw.circle(surf, (56, 189, 248), (int(sw.x), int(sw.y)), int(sw.radius * 0.86), width=3)

        anim_tick = int(eng.time_s * 14.0)
        for pu in eng.powerups:
            px_i, py_i = int(pu.x), int(pu.y)
            surf.blit(
                sb.glow_cyan_sm,
                (px_i - sb.glow_cyan_sm.get_width() // 2, py_i - sb.glow_cyan_sm.get_height() // 2),
                special_flags=pygame.BLEND_RGB_ADD,
            )
            frames = sb.pickups.get(pu.kind)
            if frames:
                fr = frames[anim_tick % len(frames)]
                surf.blit(fr, (px_i - fr.get_width() // 2, py_i - fr.get_height() // 2))

        enemy_map: dict[int, Enemy] = {e.eid: e for e in eng.enemies}
        locked_targets: list[Enemy] = []
        for m in eng.missiles:
            if m.target_id in enemy_map:
                te = enemy_map[m.target_id]
                pygame.draw.line(surf, (251, 146, 60), (int(m.x), int(m.y)), (int(te.x), int(te.y)), 2)
                locked_targets.append(te)
        if self.ctrl.fire_missile and not locked_targets and eng.enemies:
            for tid in eng._select_missile_targets(2):
                if tid in enemy_map:
                    te = enemy_map[tid]
                    pygame.draw.line(surf, (245, 158, 11), (int(p.x), int(p.y - 12)), (int(te.x), int(te.y)), 1)
                    locked_targets.append(te)

        pulse = int(3 * math.sin(eng.time_s * 14.0))
        for te in locked_targets:
            bs = int(te.radius + 12 + pulse)
            tx_i, ty_i = int(te.x), int(te.y)
            cl = 11
            for cx_c, cy_c, sx_c, sy_c in (
                (tx_i - bs, ty_i - bs, 1, 1),
                (tx_i + bs, ty_i - bs, -1, 1),
                (tx_i - bs, ty_i + bs, 1, -1),
                (tx_i + bs, ty_i + bs, -1, -1),
            ):
                pygame.draw.line(surf, (251, 191, 36), (cx_c, cy_c), (cx_c + sx_c * cl, cy_c), 2)
                pygame.draw.line(surf, (251, 191, 36), (cx_c, cy_c), (cx_c, cy_c + sy_c * cl), 2)

        for e in eng.enemies:
            ex, ey = int(e.x), int(e.y)
            if e.kind == "boss":
                surf.blit(
                    sb.glow_boss,
                    (ex - sb.glow_boss.get_width() // 2, ey - sb.glow_boss.get_height() // 2),
                    special_flags=pygame.BLEND_RGB_ADD,
                )
            frames = sb.enemy_anims.get(e.kind)
            if frames:
                fr = frames[int(e.phase * 5.0) % len(frames)]
                surf.blit(fr, (ex - fr.get_width() // 2, ey - fr.get_height() // 2))

            if e.kind in ("elite", "heavy") and e.hp < e.max_hp:
                bw = 46
                pygame.draw.rect(surf, (15, 23, 42), (ex - bw // 2, ey - int(e.radius) - 12, bw, 5), border_radius=2)
                pygame.draw.rect(
                    surf,
                    (248, 113, 113),
                    (ex - bw // 2, ey - int(e.radius) - 12, int(bw * max(0.0, e.hp / e.max_hp)), 5),
                    border_radius=2,
                )

        for b in eng.bullets:
            bx, by = int(b.x), int(b.y)
            if b.friendly:
                surf.blit(
                    sb.glow_cyan_sm,
                    (bx - sb.glow_cyan_sm.get_width() // 2, by - sb.glow_cyan_sm.get_height() // 2),
                    special_flags=pygame.BLEND_RGB_ADD,
                )
                if sb.player_lasers:
                    lfr = sb.player_lasers[anim_tick % len(sb.player_lasers)]
                    deg = -math.degrees(math.atan2(b.vx, -b.vy))
                    rot_l = pygame.transform.rotate(lfr, deg) if abs(deg) > 1.5 else lfr
                    surf.blit(rot_l, (bx - rot_l.get_width() // 2, by - rot_l.get_height() // 2))
            else:
                surf.blit(
                    sb.glow_crimson,
                    (bx - sb.glow_crimson.get_width() // 2, by - sb.glow_crimson.get_height() // 2),
                    special_flags=pygame.BLEND_RGB_ADD,
                )
                orb_list = sb.boss_orbs if b.color_kind == "boss" else sb.enemy_orbs
                if orb_list:
                    ofr = orb_list[anim_tick % len(orb_list)]
                    deg = -math.degrees(math.atan2(b.vx, b.vy))
                    rot_o = pygame.transform.rotate(ofr, deg + 180.0)
                    surf.blit(rot_o, (bx - rot_o.get_width() // 2, by - rot_o.get_height() // 2))

        for m in eng.missiles:
            mx_i, my_i = int(m.x), int(m.y)
            surf.blit(
                sb.glow_amber,
                (mx_i - sb.glow_amber.get_width() // 2, my_i - sb.glow_amber.get_height() // 2),
                special_flags=pygame.BLEND_RGB_ADD,
            )
            if sb.missile_base is not None:
                deg = -math.degrees(math.atan2(m.vx, -m.vy))
                rm = pygame.transform.rotate(sb.missile_base, deg)
                surf.blit(rm, (mx_i - rm.get_width() // 2, my_i - rm.get_height() // 2))

        px, py = int(p.x), int(p.y)
        if abs(self.ctrl.bullet_angle_deg) >= 2.0 and self.ctrl.fire_primary:
            arad = math.radians(self.ctrl.bullet_angle_deg)
            pygame.draw.line(
                surf,
                (56, 189, 248),
                (px, py - 24),
                (int(px + math.sin(arad) * 115), int(py - math.cos(arad) * 115)),
                1,
            )

        if p.invuln_timer <= 0.0 or int(eng.time_s * 18) % 2 == 0:
            surf.blit(
                sb.glow_cyan_sm,
                (px - sb.glow_cyan_sm.get_width() // 2, py + 14),
                special_flags=pygame.BLEND_RGB_ADD,
            )
            if sb.thrusters:
                tfr = sb.thrusters[int(eng.time_s * 24.0) % len(sb.thrusters)]
                rot_t = pygame.transform.rotate(tfr, -p.bank_deg * 0.55)
                surf.blit(rot_t, (px - rot_t.get_width() // 2, py + 24))

            hp_pct = p.hp / max(1.0, p.max_hp)
            ship_key = "full" if hp_pct > 0.72 else ("slight" if hp_pct > 0.45 else ("damaged" if hp_pct > 0.2 else "critical"))
            base_ship = sb.player_ships.get(ship_key)
            if base_ship is not None:
                rot_ship = pygame.transform.rotate(base_ship, -p.bank_deg * 0.65)
                surf.blit(rot_ship, (px - rot_ship.get_width() // 2, py - rot_ship.get_height() // 2))

        if p.shield_active:
            surf.blit(
                sb.glow_cyan_lg,
                (px - sb.glow_cyan_lg.get_width() // 2, py - sb.glow_cyan_lg.get_height() // 2),
                special_flags=pygame.BLEND_RGB_ADD,
            )
            if sb.shields:
                sfr = sb.shields[int(eng.time_s * 20.0) % len(sb.shields)]
                surf.blit(sfr, (px - sfr.get_width() // 2, py - sfr.get_height() // 2))

        for ex in eng.explosions:
            seq = sb.sonic_explosions if ex.kind == "sonic" else sb.fire_explosions
            if seq:
                f_idx = min(len(seq) - 1, int((ex.age / max(ex.duration, 1e-4)) * len(seq)))
                raw_fr = seq[f_idx]
                target_d = max(16, int(round(raw_fr.get_width() * ex.scale)))
                scaled_fr = pygame.transform.smoothscale(raw_fr, (target_d, target_d))
                surf.blit(scaled_fr, (int(ex.x) - target_d // 2, int(ex.y) - target_d // 2))

        for pt in eng.particles:
            r_sz = max(1, int(pt.size * (pt.life / pt.max_life)))
            pygame.draw.circle(surf, pt.color, (int(pt.x), int(pt.y)), r_sz)

        # Blit scaled world canvas onto HiDPI screen
        scaled_arena = pygame.transform.smoothscale(surf, (ar_screen.width, ar_screen.height))
        dest_x, dest_y = ar_screen.x + sx, ar_screen.y + sy
        self.screen.blit(scaled_arena, (dest_x, dest_y))

        # Draw Floating Score Popups & Arena HUD directly at native retina resolution!
        for ft in eng.floating_texts:
            fx_s = dest_x + int(ft.x * self.scale)
            fy_s = dest_y + int(ft.y * self.scale)
            ts = self.font_sm_b.render(ft.text, True, ft.color)
            sh = self.font_sm_b.render(ft.text, True, (4, 8, 16))
            self.screen.blit(sh, (fx_s - ts.get_width() // 2 + 1, fy_s + 1))
            self.screen.blit(ts, (fx_s - ts.get_width() // 2, fy_s))

        # Translucent Top Combat HUD Bar (wide & spacious across 960 design width!)
        hud_h = self.sv(44)
        hud_glass = pygame.Surface((ar_screen.width, hud_h), pygame.SRCALPHA)
        hud_glass.fill((8, 15, 30, 210))
        pygame.draw.line(hud_glass, (56, 189, 248, 165), (0, hud_h - 1), (ar_screen.width, hud_h - 1), 1)
        self.screen.blit(hud_glass, (ar_screen.x, ar_screen.y))

        hy_mid = ar_screen.y + hud_h // 2

        # 1) Armor HP Bar
        hp_lbl = self.font_sm_b.render("装甲 ∞" if self.engine.infinite_hp else "装甲 HP", True, (52, 211, 153) if self.engine.infinite_hp else (226, 232, 240))
        self.screen.blit(hp_lbl, (ar_screen.x + self.sv(16), hy_mid - hp_lbl.get_height() // 2))
        hp_tr = pygame.Rect(ar_screen.x + self.sv(82), hy_mid - self.sv(8), self.sv(136), self.sv(16))
        pygame.draw.rect(self.screen, (22, 36, 62), hp_tr, border_radius=self.sv(5))
        hp_ratio = 1.0 if self.engine.infinite_hp else max(0.0, p.hp / p.max_hp)
        hp_col = (52, 211, 153) if hp_ratio > 0.35 else (248, 113, 113)
        pygame.draw.rect(self.screen, hp_col, (hp_tr.x, hp_tr.y, int(hp_tr.width * hp_ratio), hp_tr.height), border_radius=self.sv(5))
        pygame.draw.rect(self.screen, (148, 163, 184), hp_tr, width=1, border_radius=self.sv(5))

        # 2) Energy Shield Bar
        sh_lbl = self.font_sm_b.render("护盾", True, (103, 232, 249) if p.shield_active else (203, 213, 225))
        self.screen.blit(sh_lbl, (ar_screen.x + self.sv(242), hy_mid - sh_lbl.get_height() // 2))
        sh_tr = pygame.Rect(ar_screen.x + self.sv(286), hy_mid - self.sv(8), self.sv(110), self.sv(16))
        pygame.draw.rect(self.screen, (22, 36, 62), sh_tr, border_radius=self.sv(5))
        pygame.draw.rect(
            self.screen,
            (34, 211, 238),
            (sh_tr.x, sh_tr.y, int(sh_tr.width * max(0.0, p.shield_energy / p.max_shield)), sh_tr.height),
            border_radius=self.sv(5),
        )
        pygame.draw.rect(self.screen, (56, 189, 248) if p.shield_active else (100, 116, 139), sh_tr, width=1, border_radius=self.sv(5))

        # 3) EMP Ultimate Charge
        ult_ready = p.ult_charge >= 100.0
        ult_txt = "EMP大招: 就绪 [握拳释放]" if ult_ready else f"EMP充能: {int(p.ult_charge)}%"
        ult_s = self.font_sm_b.render(ult_txt, True, (253, 224, 71) if ult_ready else (192, 132, 252))
        self.screen.blit(ult_s, (ar_screen.x + self.sv(422), hy_mid - ult_s.get_height() // 2))

        # 4) Combo + Wave + Score on Right
        combo_txt = f"COMBO ×{eng.combo}   " if eng.combo > 1 else ""
        sc_txt = f"{combo_txt}WAVE {eng.wave}   ·   SCORE {eng.score:06d}"
        sc_s = self.font_body_b.render(sc_txt, True, (56, 189, 248))
        self.screen.blit(sc_s, (ar_screen.right - sc_s.get_width() - self.sv(18), hy_mid - sc_s.get_height() // 2))

        # Boss Health Bar
        boss = eng.active_boss
        if boss is not None:
            bw_r = self.srect(566 + ARENA_WORLD_W * 0.5 - 210, 118 + 54, 420, 26)
            b_glass = pygame.Surface((bw_r.width, bw_r.height), pygame.SRCALPHA)
            b_glass.fill((15, 23, 42, 205))
            self.screen.blit(b_glass, bw_r.topleft)
            bl = self.font_xs_b.render("警告 · 无畏级首领母舰", True, (253, 164, 175))
            self.screen.blit(bl, (bw_r.x + self.sv(12), bw_r.centery - bl.get_height() // 2))
            bt = pygame.Rect(bw_r.x + self.sv(158), bw_r.centery - self.sv(6), bw_r.width - self.sv(172), self.sv(12))
            pygame.draw.rect(self.screen, (45, 18, 36), bt, border_radius=self.sv(6))
            fw = int(bt.width * max(0.0, boss.hp / boss.max_hp))
            if fw > 0:
                pygame.draw.rect(self.screen, (244, 63, 94), (bt.x, bt.y, fw, bt.height), border_radius=self.sv(6))
            pygame.draw.rect(self.screen, (251, 113, 133), bt, width=1, border_radius=self.sv(6))

        # Tactical Event Banner
        if eng.banner_timer > 0.0 and eng.banner_text:
            bs = self.font_h2.render(eng.banner_text, True, (255, 255, 255))
            br = pygame.Rect(
                ar_screen.centerx - bs.get_width() // 2 - self.sv(24),
                ar_screen.y + self.sv(110),
                bs.get_width() + self.sv(48),
                self.sv(38),
            )
            pygame.draw.rect(self.screen, (15, 23, 42), br, border_radius=self.sv(19))
            pygame.draw.rect(self.screen, (251, 191, 36), br, width=2, border_radius=self.sv(19))
            self.screen.blit(bs, (br.x + self.sv(24), br.centery - bs.get_height() // 2))

        # Bottom Telemetry Status Capsule
        if self.ctrl.occlusion_hold_active:
            pill_msg = "双目视觉遮挡保护生效 · 弯曲传感与 IMU 持续接管武器与大招"
            pill_col = (251, 191, 36)
        elif self.ctrl.imu_steer_fallback:
            ch_hint = "单指自适应模式" if self.ctrl.single_channel_strain else "五指全通道"
            pill_msg = f"未开启双目输入 · 已自动启用 IMU 手腕倾斜控位 ({ch_hint})"
            pill_col = (52, 211, 153)
        else:
            pill_msg = f"手掌三维坐标 (X, Y) 实时驱动飞行走位  ·  主武器火力 Lv.{p.weapon_level}"
            pill_col = (103, 232, 249)
        ps = self.font_xs_b.render(pill_msg, True, pill_col)
        pw = ps.get_width() + self.sv(34)
        ph = self.sv(26)
        p_glass = pygame.Surface((pw, ph), pygame.SRCALPHA)
        p_glass.fill((8, 15, 30, 205))
        pygame.draw.rect(p_glass, (*pill_col, 190), (0, 0, pw, ph), width=1, border_radius=ph // 2)
        p_glass.blit(ps, (self.sv(17), ph // 2 - ps.get_height() // 2))
        self.screen.blit(p_glass, (ar_screen.centerx - pw // 2, ar_screen.bottom - self.sv(34)))

        if eng.paused or eng.game_over:
            overlay = pygame.Surface((ar_screen.width, ar_screen.height), pygame.SRCALPHA)
            overlay.fill((6, 11, 22, 192))
            self.screen.blit(overlay, ar_screen.topleft)
            msg = "战机损毁 · 按 [N] 或 [R] 重新出击" if eng.game_over else "战术暂停 · 按 [P] 继续战斗"
            ms = self.font_hero.render(msg, True, (255, 255, 255))
            self.screen.blit(ms, (ar_screen.centerx - ms.get_width() // 2, ar_screen.centery - self.sv(32)))
            sub = self.font_body.render(
                f"最终得分: {eng.score}   ·   击落敌机: {eng.kills}   ·   EMP清弹: {eng.bullets_cleared_by_ult}   ·   按 [Esc] 返回启动台",
                True,
                (103, 232, 249),
            )
            self.screen.blit(sub, (ar_screen.centerx - sub.get_width() // 2, ar_screen.centery + self.sv(18)))

        pygame.draw.rect(self.screen, pal["border_bright"], ar_screen, width=1)

    def run(self, max_seconds: float | None = None, screenshot_path: Path | None = None) -> None:
        running = True
        captured = False
        capture_at = min(1.8, (max_seconds * 0.85) if max_seconds is not None else 1.8)
        while running:
            dt = self.clock.tick(60) / 1000.0
            if dt <= 0.0:
                dt = 1.0 / 60.0
            elapsed = time.monotonic() - self.start_monotonic

            running = self._process_events()
            if not running:
                break

            sample = self._acquire_sample(dt, elapsed)
            self.ctrl = self.mapper.update(sample, dt)
            if self.view_state == "game":
                self.engine.step(self.ctrl, dt)
            self._frame_counter += 1

            pal = self._palette()
            self.screen.fill(pal["bg_root"])

            if self.view_state == "menu":
                self._draw_menu_screen(dt, pal)
            elif self.view_state == "rps":
                self._draw_rps_screen(pal)
            else:
                self.click_zones.clear()
                self._draw_game_topbar(pal)
                self._draw_left_telemetry_zone(pal)
                self._draw_right_widescreen_arena(dt, pal)

            pygame.display.flip()

            if screenshot_path is not None and not captured and elapsed >= capture_at:
                pygame.image.save(self.screen, str(screenshot_path))
                captured = True

            if max_seconds is not None and elapsed >= max_seconds:
                break

        self.close()
