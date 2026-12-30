"""Entrypoint for the FPGA Hand Teleoperation Thunder Fighter game."""

from __future__ import annotations

import argparse
from pathlib import Path

from protocol import DEFAULT_PORT
from ui_app import ThunderFighterApp, enable_hidpi


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="基于 FPGA 手部动捕的体感雷霆战机系统 (兼容 HAND v2 UDP 实时流 / 自动演示 / 键鼠试玩)"
    )
    parser.add_argument(
        "--menu",
        action="store_true",
        help="打开全图形化科幻指挥启动台 (支持在界面内选择模式与配置参数)",
    )
    parser.add_argument(
        "--mode",
        choices=("demo", "manual", "udp", "vga60"),
        default="demo",
        help="初始输入模式: demo=内置体感演示, manual=键鼠试玩, udp=HAND v2(:47000), vga60=VGA60双目关节(:47001)",
    )
    parser.add_argument("--bind", default="0.0.0.0", help="UDP 监听地址 (默认: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"HAND v2 UDP 端口 (默认: {DEFAULT_PORT})")
    parser.add_argument("--sequence", type=Path, default=None, help="可选: 加载录制的 .npz 动作序列回放")
    parser.add_argument("--mirror-x", action="store_true", help="水平镜像翻转 X 轴 (适配迎面放置的双目相机)")
    parser.add_argument("--light", action="store_true", help="使用清爽浅色面板主题 (默认: 赛博深空舰桥暗黑科技主题)")
    parser.add_argument("--dark", action="store_true", help="使用赛博深空舰桥暗黑科技主题 (默认开启)")
    parser.add_argument("--seconds", type=float, default=None, help="运行指定秒数后自动退出 (用于冒烟测试)")
    parser.add_argument("--screenshot", type=Path, default=None, help="可选: 自动保存运行界面截图路径")
    return parser.parse_args()


def main() -> None:
    enable_hidpi()
    args = parse_args()
    app = ThunderFighterApp(
        initial_mode=args.mode,
        udp_host=args.bind,
        udp_port=args.port,
        sequence_path=args.sequence,
        mirror_x=args.mirror_x,
        dark_arena=(not args.light),
        start_in_menu=args.menu,
    )
    app.run(max_seconds=args.seconds, screenshot_path=args.screenshot)


if __name__ == "__main__":
    main()
