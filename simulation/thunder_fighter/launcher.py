"""One-click entrypoint opening the native HiDPI Pygame Sci-Fi Command Hub."""

from __future__ import annotations

from ui_app import ThunderFighterApp, enable_hidpi


def main() -> None:
    enable_hidpi()
    app = ThunderFighterApp(initial_mode="manual", mirror_x=True, dark_arena=True, start_in_menu=True)
    app.run()


if __name__ == "__main__":
    main()
