"""Load, slice, scale, and cache open-source sprite sheets and additive glow textures."""

from __future__ import annotations

from pathlib import Path

import pygame


ASSETS_DIR = Path(__file__).resolve().parent / "assets"


def _make_radial_glow(radius: int, color: tuple[int, int, int], intensity: float = 1.0) -> pygame.Surface:
    """Create a soft additive-blended radial light sprite."""
    size = radius * 2
    surf = pygame.Surface((size, size))
    surf.fill((0, 0, 0))
    steps = max(8, radius // 2)
    for i in range(steps, 0, -1):
        t = i / steps
        falloff = ((1.0 - t) ** 1.85) * intensity
        c = (
            min(255, int(color[0] * falloff)),
            min(255, int(color[1] * falloff)),
            min(255, int(color[2] * falloff)),
        )
        pygame.draw.circle(surf, c, (radius, radius), int(radius * t))
    return surf


def _load_rgba(rel_path: str) -> pygame.Surface | None:
    p = ASSETS_DIR / rel_path
    if not p.exists():
        return None
    return pygame.image.load(str(p)).convert_alpha()


def _slice_horizontal_strip(
    surf: pygame.Surface,
    frame_w: int,
    frame_h: int,
    scale_to: tuple[int, int] | None = None,
    rotate_deg: float = 0.0,
    smooth: bool = False,
) -> list[pygame.Surface]:
    count = max(1, surf.get_width() // frame_w)
    frames: list[pygame.Surface] = []
    for i in range(count):
        sub = pygame.Surface((frame_w, frame_h), pygame.SRCALPHA)
        sub.blit(surf, (0, 0), (i * frame_w, 0, frame_w, frame_h))
        if rotate_deg != 0.0:
            sub = pygame.transform.rotate(sub, rotate_deg)
        if scale_to is not None:
            sub = (
                pygame.transform.smoothscale(sub, scale_to)
                if smooth
                else pygame.transform.scale(sub, scale_to)
            )
        frames.append(sub)
    return frames


class SpriteBank:
    """Centralized GPU/CPU-friendly cache of all game sprites, animations, and glows."""

    def __init__(self, arena_w: int, arena_h: int) -> None:
        self.arena_w = arena_w
        self.arena_h = arena_h

        # 1. Scrolling Deep-Space Nebula Backgrounds
        self.bg_nebula_deep = self._prepare_bg("backgrounds/nebula_deep.jpg")
        self.bg_nebula_blue = self._prepare_bg("backgrounds/nebula_blue.jpg")

        # 2. Player Flagship (4 health states) & Animated Thruster & 12-Frame Hex Shield
        self.player_ships: dict[str, pygame.Surface] = {}
        for key, fname in (
            ("full", "ships/player_full.png"),
            ("slight", "ships/player_slight.png"),
            ("damaged", "ships/player_damaged.png"),
            ("critical", "ships/player_critical.png"),
        ):
            raw = _load_rgba(fname)
            if raw is not None:
                self.player_ships[key] = pygame.transform.scale(raw, (68, 60))

        self.thrusters: list[pygame.Surface] = []
        for i in range(1, 5):
            raw = _load_rgba(f"effects/thruster_{i}.png")
            if raw is not None:
                # Rotate/scale thruster flame under rear of player ship
                self.thrusters.append(pygame.transform.scale(raw, (34, 14)))

        self.shields: list[pygame.Surface] = []
        for i in range(1, 13):
            raw = _load_rgba(f"shields/shield_{i:02d}.png")
            if raw is not None:
                self.shields.append(pygame.transform.scale(raw, (96, 96)))

        # 3. Animated Enemy Fleet Strips (rotated 180 deg so ships face downward!)
        self.enemy_anims: dict[str, list[pygame.Surface]] = {}
        enemy_specs = [
            ("scout", "ships/enemy_scout.png", 64, 64, (68, 68)),
            ("elite", "ships/enemy_elite.png", 64, 64, (80, 80)),
            ("heavy", "ships/enemy_heavy.png", 64, 64, (96, 96)),
            ("boss", "ships/enemy_boss.png", 128, 128, (176, 176)),
        ]
        for kind, rel, fw, fh, target_sz in enemy_specs:
            raw = _load_rgba(rel)
            if raw is not None:
                self.enemy_anims[kind] = _slice_horizontal_strip(
                    raw, fw, fh, scale_to=target_sz, rotate_deg=180.0, smooth=False
                )

        # 4. Projectiles (Plasma Laser, Homing Missile, Enemy Orbs)
        self.player_lasers: list[pygame.Surface] = []
        for i in range(1, 5):
            raw = _load_rgba(f"projectiles/laser_{i}.png")
            if raw is not None:
                self.player_lasers.append(pygame.transform.scale(raw, (12, 30)))

        raw_missile = _load_rgba("projectiles/kenney_missile.png")
        self.missile_base = (
            pygame.transform.smoothscale(raw_missile, (14, 38)) if raw_missile is not None else None
        )

        self.enemy_orbs: list[pygame.Surface] = []
        for i in range(1, 5):
            raw = _load_rgba(f"projectiles/enemy_orb_{i}.png")
            if raw is not None:
                self.enemy_orbs.append(pygame.transform.scale(raw, (10, 22)))

        self.boss_orbs: list[pygame.Surface] = []
        for i in range(1, 5):
            raw = _load_rgba(f"projectiles/boss_orb_{i}.png")
            if raw is not None:
                self.boss_orbs.append(pygame.transform.scale(raw, (16, 26)))

        # 5. Power-up Pickups
        self.pickups: dict[str, list[pygame.Surface]] = {}
        hp_raw = _load_rgba("items/pickup_hp.png")
        if hp_raw is not None:
            self.pickups["hp"] = [pygame.transform.scale(hp_raw, (32, 24))]
        wp_raw = _load_rgba("items/pickup_weapon.png")
        if wp_raw is not None:
            self.pickups["weapon"] = _slice_horizontal_strip(wp_raw, 32, 32, scale_to=(34, 34))
        ult_raw = _load_rgba("items/bolt_gold.png")
        if ult_raw is not None:
            self.pickups["ult"] = [pygame.transform.smoothscale(ult_raw, (22, 34))]

        # 6. 9-Frame Kenney Fiery & Sonic Explosions
        self.fire_explosions: list[pygame.Surface] = []
        self.sonic_explosions: list[pygame.Surface] = []
        for i in range(9):
            rf = _load_rgba(f"explosions/fire_{i}.png")
            if rf is not None:
                self.fire_explosions.append(rf)
            rs = _load_rgba(f"explosions/sonic_{i}.png")
            if rs is not None:
                self.sonic_explosions.append(rs)

        # 7. Pre-baked additive lighting halos (BLEND_RGB_ADD)
        self.glow_cyan_sm = _make_radial_glow(20, (24, 175, 255), 0.72)
        self.glow_cyan_lg = _make_radial_glow(58, (20, 190, 255), 0.62)
        self.glow_amber = _make_radial_glow(26, (255, 150, 36), 0.75)
        self.glow_crimson = _make_radial_glow(22, (255, 48, 85), 0.72)
        self.glow_boss = _make_radial_glow(88, (220, 38, 90), 0.45)

    def _prepare_bg(self, rel_path: str) -> pygame.Surface | None:
        raw = _load_rgba(rel_path)
        if raw is None:
            return None
        # Scale width to arena_w while preserving aspect ratio for seamless vertical wrap
        aspect = raw.get_height() / max(1, raw.get_width())
        scaled_h = max(self.arena_h, int(round(self.arena_w * aspect)))
        return pygame.transform.smoothscale(raw, (self.arena_w, scaled_h)).convert()
