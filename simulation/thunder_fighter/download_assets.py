"""Download open-source CC0/MIT game sprites and Shadow Hand 3D OBJ meshes from GitHub."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import urllib.parse
import urllib.request


ASSETS_ROOT = Path(__file__).resolve().parent / "assets"

LUKE_BASE = "https://raw.githubusercontent.com/LukeTsengTW/pygame-space-shooting-game/master/"
TASDIK_BASE = "https://raw.githubusercontent.com/tasdikrahman/spaceShooter/master/spaceshooter/"
MENAGERIE_BASE = "https://raw.githubusercontent.com/google-deepmind/mujoco_menagerie/main/shadow_hand/"

DOWNLOAD_MANIFEST: list[tuple[str, str]] = [
    # 1. Shadow Hand 3D kinematic XML & OBJ meshes (BSD-3-Clause / Apache-2.0)
    (MENAGERIE_BASE + "right_hand.xml", "hand3d/right_hand.xml"),
    (MENAGERIE_BASE + "assets/wrist.obj", "hand3d/wrist.obj"),
    (MENAGERIE_BASE + "assets/palm.obj", "hand3d/palm.obj"),
    (MENAGERIE_BASE + "assets/f_knuckle.obj", "hand3d/f_knuckle.obj"),
    (MENAGERIE_BASE + "assets/f_proximal.obj", "hand3d/f_proximal.obj"),
    (MENAGERIE_BASE + "assets/f_middle.obj", "hand3d/f_middle.obj"),
    (MENAGERIE_BASE + "assets/f_distal_pst.obj", "hand3d/f_distal_pst.obj"),
    (MENAGERIE_BASE + "assets/lf_metacarpal.obj", "hand3d/lf_metacarpal.obj"),
    (MENAGERIE_BASE + "assets/th_proximal.obj", "hand3d/th_proximal.obj"),
    (MENAGERIE_BASE + "assets/th_middle.obj", "hand3d/th_middle.obj"),
    (MENAGERIE_BASE + "assets/th_distal_pst.obj", "hand3d/th_distal_pst.obj"),
    # 2. Space backgrounds (MIT / FoozleCC CC0)
    (LUKE_BASE + "img/background/lv1_background.jpg", "backgrounds/nebula_blue.jpg"),
    (LUKE_BASE + "img/background/lv4_background.jpg", "backgrounds/nebula_deep.jpg"),
    (TASDIK_BASE + "assets/starfield.png", "backgrounds/starfield.png"),
    # 3. Player flagship, engine thrusters, animated round shield, and weapons
    (LUKE_BASE + "img/player/main_ship/full_health.png", "ships/player_full.png"),
    (LUKE_BASE + "img/player/main_ship/slight_damaged.png", "ships/player_slight.png"),
    (LUKE_BASE + "img/player/main_ship/damaged.png", "ships/player_damaged.png"),
    (LUKE_BASE + "img/player/main_ship/very_damaged.png", "ships/player_critical.png"),
    *[
        (LUKE_BASE + f"img/player/effects/Engine_frame_{i}.png", f"effects/thruster_{i}.png")
        for i in range(1, 5)
    ],
    *[
        (LUKE_BASE + f"img/player/shields/round_shield/round_shield_frame_{i}.png", f"shields/shield_{i:02d}.png")
        for i in range(1, 13)
    ],
    *[
        (LUKE_BASE + f"img/player/bullets/zapper_assets/zapper_frame_{i}.png", f"projectiles/laser_{i}.png")
        for i in range(1, 5)
    ],
    *[
        (LUKE_BASE + f"img/player/bullets/rocket_assets/rocket_frame_{i}.png", f"projectiles/rocket_{i}.png")
        for i in range(1, 4)
    ],
    (TASDIK_BASE + "assets/missile.png", "projectiles/kenney_missile.png"),
    # 4. Enemy fleet & Boss dreadnought / battlecruiser
    (LUKE_BASE + "img/enemy/lv1_to_5/base/Fighter.png", "ships/enemy_scout.png"),
    (LUKE_BASE + "img/enemy/lv1_to_5/base/Bomber.png", "ships/enemy_elite.png"),
    (LUKE_BASE + "img/enemy/lv1_to_5/base/Frigate_assets/Frigate.png", "ships/enemy_heavy.png"),
    (LUKE_BASE + "img/enemy/lv1_to_5/base/Dreadnought.png", "ships/enemy_boss.png"),
    *[
        (
            LUKE_BASE + f"img/enemy/lv1_to_5/Projectiles/Bullet_assets/Bullet_frame_{i}.png",
            f"projectiles/enemy_orb_{i}.png",
        )
        for i in range(1, 5)
    ],
    *[
        (
            LUKE_BASE + f"img/enemy/lv1_to_5/Projectiles/Big_Bullet_assets/Big_Bullet_frame_{i}.png",
            f"projectiles/boss_orb_{i}.png",
        )
        for i in range(1, 5)
    ],
    # 5. Power-up icons
    (LUKE_BASE + "img/item/Engines/add_hp/add_hp_frame_1.png", "items/pickup_hp.png"),
    (LUKE_BASE + "img/item/Weapons/Pickup Icon - Weapons - Auto Cannons.png", "items/pickup_weapon.png"),
    (LUKE_BASE + "img/item/Shield_Generators/All_around_shield_frame_1.png", "items/pickup_ult.png"),
    (TASDIK_BASE + "assets/bolt_gold.png", "items/bolt_gold.png"),
    (TASDIK_BASE + "assets/shield_gold.png", "items/shield_gold.png"),
    # 6. High-res 9-frame fiery & sonic explosions (Kenney CC0)
    *[
        (TASDIK_BASE + f"assets/regularExplosion0{i}.png", f"explosions/fire_{i}.png")
        for i in range(9)
    ],
    *[
        (TASDIK_BASE + f"assets/sonicExplosion0{i}.png", f"explosions/sonic_{i}.png")
        for i in range(9)
    ],
]


def _fetch_one(url: str, rel_dst: str) -> tuple[str, int]:
    dst = ASSETS_ROOT / rel_dst
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() and dst.stat().st_size > 64:
        return rel_dst, dst.stat().st_size
    parts = urllib.parse.urlsplit(url)
    safe_url = urllib.parse.urlunsplit(
        (parts.scheme, parts.netloc, urllib.parse.quote(parts.path), parts.query, parts.fragment)
    )
    req = urllib.request.Request(safe_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        data = resp.read()
    dst.write_bytes(data)
    return rel_dst, len(data)


def main() -> None:
    ok = 0
    total_bytes = 0
    failures: list[tuple[str, str]] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(_fetch_one, u, d): (u, d) for u, d in DOWNLOAD_MANIFEST}
        for fut in as_completed(futures):
            u, d = futures[fut]
            try:
                rel, nbytes = fut.result()
                ok += 1
                total_bytes += nbytes
            except Exception as exc:
                failures.append((d, str(exc)))
    print(f"Downloaded {ok}/{len(DOWNLOAD_MANIFEST)} assets ({total_bytes / 1024:.1f} KB)")
    if failures:
        for d, err in failures:
            print("  FAILED:", d, err)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
