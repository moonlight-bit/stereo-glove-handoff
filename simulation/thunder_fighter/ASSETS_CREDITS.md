# Open-Source Assets & Attribution

`simulation/thunder_fighter/assets/` integrates open-source 3D CAD meshes and 2D game sprites downloaded from GitHub:

1. **Shadow Dexterous Hand 3D Meshes (`assets/hand3d/`)**
   - **Source**: [`google-deepmind/mujoco_menagerie`](https://github.com/google-deepmind/mujoco_menagerie/tree/main/shadow_hand)
   - **License**: BSD-3-Clause (Shadow Robot Company / DeepMind)
   - **Usage**: Real-time 3D articulated forward-kinematics and Blinn-Phong studio rendering in Window 1 (`hand3d_renderer.py`).

2. **Space Fleet Sprites, Animated Energy Shields, Thrusters & Nebula Backgrounds (`assets/ships/`, `assets/shields/`, `assets/effects/`, `assets/backgrounds/`, `assets/items/`)**
   - **Source**: [`LukeTsengTW/pygame-space-shooting-game`](https://github.com/LukeTsengTW/pygame-space-shooting-game) (FoozleCC Void Fleet & Main Ship asset packs)
   - **License**: MIT / CC0 Public Domain

3. **Multi-Frame Fiery & Sonic Explosions, Homing Missiles & Pickups (`assets/explosions/`, `assets/projectiles/kenney_missile.png`, `assets/items/bolt_gold.png`)**
   - **Source**: [`tasdikrahman/spaceShooter`](https://github.com/tasdikrahman/spaceShooter) (Kenney Space Shooter Redux)
   - **License**: MIT / CC0 Public Domain

To re-verify or re-download assets from GitHub, run:
```powershell
python simulation\thunder_fighter\download_assets.py
```
