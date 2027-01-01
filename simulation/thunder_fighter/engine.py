"""Core gameplay, physics, enemy waves, homing missiles, and EMP ultimate engine."""

from __future__ import annotations

from dataclasses import dataclass, field
import math
import random

from gesture_mapper import ControlState


@dataclass(slots=True)
class Bullet:
    x: float
    y: float
    vx: float
    vy: float
    friendly: bool
    damage: float = 14.0
    radius: float = 5.0
    color_kind: str = "laser"  # "laser", "orb", "boss"


@dataclass(slots=True)
class HomingMissile:
    x: float
    y: float
    vx: float
    vy: float
    target_id: int | None
    damage: float = 46.0
    speed: float = 430.0
    ttl: float = 3.5
    trail_timer: float = 0.0


@dataclass(slots=True)
class Enemy:
    eid: int
    kind: str  # "scout", "elite", "heavy", "boss"
    x: float
    y: float
    vx: float
    vy: float
    hp: float
    max_hp: float
    radius: float
    score_value: int
    fire_cooldown: float
    phase: float = 0.0


@dataclass(slots=True)
class PowerUp:
    x: float
    y: float
    vy: float
    kind: str  # "hp", "weapon", "ult"
    radius: float = 13.0


@dataclass(slots=True)
class Particle:
    x: float
    y: float
    vx: float
    vy: float
    life: float
    max_life: float
    size: float
    color: tuple[int, int, int]


@dataclass(slots=True)
class Shockwave:
    x: float
    y: float
    radius: float
    max_radius: float
    alpha: float = 1.0


@dataclass(slots=True)
class SpriteExplosion:
    x: float
    y: float
    scale: float
    kind: str = "fire"  # "fire" or "sonic"
    age: float = 0.0
    duration: float = 0.42


@dataclass(slots=True)
class FloatingText:
    x: float
    y: float
    text: str
    color: tuple[int, int, int]
    life: float = 1.1
    max_life: float = 1.1


@dataclass(slots=True)
class PlayerState:
    x: float
    y: float
    hp: float = 100.0
    max_hp: float = 100.0
    shield_energy: float = 100.0
    max_shield: float = 100.0
    shield_active: bool = False
    ult_charge: float = 100.0  # 0..100, starts ready for instant demo!
    weapon_level: int = 1
    bank_deg: float = 0.0
    invuln_timer: float = 0.0
    radius: float = 20.0


class ThunderFighterEngine:
    """Headless-capable 2D arcade shooter engine driven by ControlState."""

    def __init__(self, width: float = 556.0, height: float = 616.0, seed: int | None = None, infinite_hp: bool = True) -> None:
        self.width = width
        self.height = height
        self.infinite_hp = infinite_hp
        self.rng = random.Random(seed)
        self.reset()

    def reset(self) -> None:
        self.time_s: float = 0.0
        self.score: int = 0
        self.combo: int = 0
        self.combo_timer: float = 0.0
        self.wave: int = 1
        self.kills: int = 0
        self.bullets_cleared_by_ult: int = 0
        self.game_over: bool = False
        self.paused: bool = False
        self.screen_shake: float = 0.0
        self.banner_text: str = ""
        self.banner_timer: float = 0.0

        self.player = PlayerState(x=self.width * 0.5, y=self.height * 0.80)
        self.bullets: list[Bullet] = []
        self.missiles: list[HomingMissile] = []
        self.enemies: list[Enemy] = []
        self.powerups: list[PowerUp] = []
        self.particles: list[Particle] = []
        self.shockwaves: list[Shockwave] = []
        self.explosions: list[SpriteExplosion] = []
        self.floating_texts: list[FloatingText] = []

        self._next_eid: int = 1
        self._primary_cd: float = 0.0
        self._missile_cd: float = 0.0
        self._spawn_timer: float = 0.45
        self._boss_spawned_for_wave: int = 0

        # Seed initial tactical formation so the arena is lively immediately
        self._spawn_enemy("scout", self.width * 0.24, 96.0)
        self._spawn_enemy("scout", self.width * 0.76, 108.0)
        self._spawn_enemy("elite", self.width * 0.50, 82.0)

    @property
    def active_boss(self) -> Enemy | None:
        for e in self.enemies:
            if e.kind == "boss":
                return e
        return None

    def _spawn_enemy(self, kind: str, x: float | None = None, y: float = -30.0) -> Enemy:
        if x is None:
            x = self.rng.uniform(48.0, self.width - 48.0)
        scale = 1.0 + 0.12 * (self.wave - 1)
        eid = self._next_eid
        self._next_eid += 1

        if kind == "scout":
            e = Enemy(
                eid=eid,
                kind="scout",
                x=x,
                y=y,
                vx=self.rng.choice((-68.0, 68.0)),
                vy=72.0,
                hp=34.0 * scale,
                max_hp=34.0 * scale,
                radius=17.0,
                score_value=150,
                fire_cooldown=self.rng.uniform(0.9, 1.7),
                phase=self.rng.uniform(0.0, math.tau),
            )
        elif kind == "elite":
            e = Enemy(
                eid=eid,
                kind="elite",
                x=x,
                y=y,
                vx=self.rng.choice((-85.0, 85.0)),
                vy=52.0,
                hp=76.0 * scale,
                max_hp=76.0 * scale,
                radius=22.0,
                score_value=350,
                fire_cooldown=self.rng.uniform(0.7, 1.3),
                phase=self.rng.uniform(0.0, math.tau),
            )
        elif kind == "heavy":
            e = Enemy(
                eid=eid,
                kind="heavy",
                x=x,
                y=y,
                vx=36.0 if self.rng.random() > 0.5 else -36.0,
                vy=34.0,
                hp=155.0 * scale,
                max_hp=155.0 * scale,
                radius=28.0,
                score_value=650,
                fire_cooldown=1.1,
                phase=self.rng.uniform(0.0, math.tau),
            )
        else:  # "boss"
            e = Enemy(
                eid=eid,
                kind="boss",
                x=self.width * 0.5,
                y=88.0,
                vx=74.0,
                vy=0.0,
                hp=680.0 * scale,
                max_hp=680.0 * scale,
                radius=46.0,
                score_value=3000,
                fire_cooldown=0.85,
                phase=0.0,
            )
        self.enemies.append(e)
        return e

    def _emit_explosion(self, x: float, y: float, color: tuple[int, int, int], count: int = 16) -> None:
        for _ in range(count):
            ang = self.rng.uniform(0.0, math.tau)
            spd = self.rng.uniform(45.0, 210.0)
            life = self.rng.uniform(0.28, 0.65)
            self.particles.append(
                Particle(
                    x=x,
                    y=y,
                    vx=math.cos(ang) * spd,
                    vy=math.sin(ang) * spd,
                    life=life,
                    max_life=life,
                    size=self.rng.uniform(2.5, 5.8),
                    color=color,
                )
            )

    def _select_missile_targets(self, count: int = 2) -> list[int | None]:
        if not self.enemies:
            return [None] * count
        ranked = sorted(
            self.enemies,
            key=lambda e: (0 if e.kind == "boss" else 1, math.hypot(e.x - self.player.x, e.y - self.player.y)),
        )
        picks: list[int | None] = []
        for i in range(count):
            picks.append(ranked[i % len(ranked)].eid)
        return picks

    def trigger_ultimate(self, occluded: bool = False) -> bool:
        """Unleash EMP full-screen bullet-clear & massive AoE strike."""
        if self.player.ult_charge < 100.0 or self.game_over:
            return False

        self.player.ult_charge = 0.0
        self.screen_shake = 0.45
        self.shockwaves.append(
            Shockwave(
                x=self.player.x,
                y=self.player.y,
                radius=24.0,
                max_radius=math.hypot(self.width, self.height),
            )
        )
        self.explosions.append(
            SpriteExplosion(self.player.x, self.player.y, scale=1.65, kind="sonic", duration=0.55)
        )

        # Clear all enemy bullets on screen
        cleared = 0
        kept_bullets: list[Bullet] = []
        for b in self.bullets:
            if b.friendly:
                kept_bullets.append(b)
            else:
                cleared += 1
                self._emit_explosion(b.x, b.y, (56, 189, 248), count=3)
        self.bullets = kept_bullets
        self.bullets_cleared_by_ult += cleared
        self.score += cleared * 30

        # Heavy AoE damage to all active enemies
        for e in list(self.enemies):
            dmg = 190.0 if e.kind != "boss" else 145.0
            e.hp -= dmg
            self._emit_explosion(e.x, e.y, (251, 191, 36), count=10)

        label = "遮挡保护 · 握拳全屏清弹!" if occluded else "全屏清弹大招释放!"
        self.banner_text = label
        self.banner_timer = 2.0
        self.floating_texts.append(
            FloatingText(self.player.x, self.player.y - 38.0, label, (234, 88, 12), life=1.4, max_life=1.4)
        )
        return True

    def step(self, ctrl: ControlState, dt: float) -> None:
        if self.paused or self.game_over:
            return
        dt = float(min(max(dt, 1e-4), 0.05))
        self.time_s += dt

        if self.banner_timer > 0.0:
            self.banner_timer = max(0.0, self.banner_timer - dt)
        if self.screen_shake > 0.0:
            self.screen_shake = max(0.0, self.screen_shake - dt)
        if self.combo_timer > 0.0:
            self.combo_timer -= dt
            if self.combo_timer <= 0.0:
                self.combo = 0

        p = self.player
        if p.invuln_timer > 0.0:
            p.invuln_timer = max(0.0, p.invuln_timer - dt)

        # 1. Player movement from palm 3D (X, Y) + wrist roll bank & dodge assist
        margin_x = 38.0
        top_y, bot_y = 100.0, self.height - 54.0
        arena_cx = self.width * 0.5
        arena_cy = (top_y + bot_y) * 0.5
        half_w = (self.width - 2.0 * margin_x) * 0.5
        half_h = (bot_y - top_y) * 0.5

        roll_dodge_offset = max(-36.0, min(36.0, ctrl.roll_deg * 0.95))
        desired_x = max(margin_x, min(self.width - margin_x, arena_cx + ctrl.target_x * half_w + roll_dodge_offset))
        desired_y = max(top_y, min(bot_y, arena_cy + ctrl.target_y * half_h))

        follow = min(1.0, dt * 16.0)
        p.x += (desired_x - p.x) * follow
        p.y += (desired_y - p.y) * follow
        p.bank_deg += (max(-35.0, min(35.0, ctrl.roll_deg)) - p.bank_deg) * min(1.0, dt * 14.0)

        # 2. Shield (Open Palm) & Ultimate (Fist) — Schmitt-trigger recharge hysteresis prevents 30Hz flicker at empty!
        can_shield = (p.shield_energy > 0.5) if p.shield_active else (p.shield_energy >= 28.0)
        if ctrl.shield_active and can_shield:
            p.shield_active = True
            p.shield_energy = max(0.0, p.shield_energy - 24.0 * dt)
        else:
            p.shield_active = False
            p.shield_energy = min(p.max_shield, p.shield_energy + 16.0 * dt)

        p.ult_charge = min(100.0, p.ult_charge + 7.5 * dt)
        if ctrl.ultimate_trigger:
            self.trigger_ultimate(occluded=ctrl.occlusion_hold_active)

        # 3. Weapons: Index Finger -> Primary Cannon (deflected by wrist roll!)
        self._primary_cd = max(0.0, self._primary_cd - dt)
        if ctrl.fire_primary and self._primary_cd <= 0.0:
            self._primary_cd = 0.115
            rad = math.radians(ctrl.bullet_angle_deg)
            spd = 580.0
            vx_base = math.sin(rad) * spd
            vy_base = -math.cos(rad) * spd

            if p.weapon_level == 1:
                offsets = (-11.0, 11.0)
                for ox in offsets:
                    self.bullets.append(Bullet(p.x + ox, p.y - 18.0, vx_base, vy_base, True, damage=16.0))
            elif p.weapon_level == 2:
                for ox, extra_deg in ((-14.0, -4.0), (0.0, 0.0), (14.0, 4.0)):
                    r2 = math.radians(ctrl.bullet_angle_deg + extra_deg)
                    self.bullets.append(
                        Bullet(p.x + ox, p.y - 18.0, math.sin(r2) * spd, -math.cos(r2) * spd, True, damage=15.0)
                    )
            else:
                for ox, extra_deg in ((-18.0, -8.0), (-6.0, -2.0), (6.0, 2.0), (18.0, 8.0)):
                    r2 = math.radians(ctrl.bullet_angle_deg + extra_deg)
                    self.bullets.append(
                        Bullet(p.x + ox, p.y - 18.0, math.sin(r2) * spd, -math.cos(r2) * spd, True, damage=14.5)
                    )

        # Middle Finger -> Twin Lock-on Homing Missiles
        self._missile_cd = max(0.0, self._missile_cd - dt)
        if ctrl.fire_missile and self._missile_cd <= 0.0:
            self._missile_cd = 1.05
            targets = self._select_missile_targets(2)
            for side, tid in zip((-18.0, 18.0), targets):
                self.missiles.append(
                    HomingMissile(
                        x=p.x + side,
                        y=p.y - 6.0,
                        vx=side * 4.5,
                        vy=-240.0,
                        target_id=tid,
                    )
                )

        # 4. Enemy Spawning & Boss Schedule
        self._spawn_timer -= dt
        if self.active_boss is None:
            # Spawn Boss quickly on wave 1 (~7s in or after 5 kills) so live demo matches PPT Slide 11!
            should_spawn_boss = (
                self._boss_spawned_for_wave < self.wave
                and (self.kills >= self.wave * 6 or (self.wave == 1 and self.time_s >= 6.5))
            )
            if should_spawn_boss:
                self._boss_spawned_for_wave = self.wave
                self._spawn_enemy("boss")
                self.banner_text = f"警告：第 {self.wave} 波首领战机来袭!"
                self.banner_timer = 2.0
            elif self._spawn_timer <= 0.0 and len(self.enemies) < 7:
                self._spawn_timer = max(0.65, 1.35 - 0.08 * self.wave)
                roll_pick = self.rng.random()
                if roll_pick < 0.52:
                    self._spawn_enemy("scout")
                elif roll_pick < 0.84:
                    self._spawn_enemy("elite")
                else:
                    self._spawn_enemy("heavy")
        else:
            # Escort drones during boss fight
            if self._spawn_timer <= 0.0 and len(self.enemies) < 4:
                self._spawn_timer = 2.4
                self._spawn_enemy("scout")

        # 5. Update Enemies & Enemy Firing
        enemy_by_id: dict[int, Enemy] = {}
        survivors: list[Enemy] = []
        for e in self.enemies:
            e.phase += dt * 2.2
            if e.kind == "boss":
                e.x += e.vx * dt
                if e.x < 86.0:
                    e.x = 86.0
                    e.vx = abs(e.vx)
                elif e.x > self.width - 86.0:
                    e.x = self.width - 86.0
                    e.vx = -abs(e.vx)
                e.y = 92.0 + 14.0 * math.sin(e.phase * 0.7)
            else:
                e.x += (e.vx + 28.0 * math.sin(e.phase)) * dt
                e.y += e.vy * dt
                if e.x < 34.0:
                    e.x = 34.0
                    e.vx = abs(e.vx)
                elif e.x > self.width - 34.0:
                    e.x = self.width - 34.0
                    e.vx = -abs(e.vx)

            if e.y > self.height + 40.0:
                continue

            e.fire_cooldown -= dt
            if e.fire_cooldown <= 0.0:
                if e.kind == "scout":
                    e.fire_cooldown = self.rng.uniform(1.5, 2.3)
                    self.bullets.append(Bullet(e.x, e.y + 14.0, 0.0, 205.0, False, damage=10.0, radius=5.0, color_kind="orb"))
                elif e.kind == "elite":
                    e.fire_cooldown = self.rng.uniform(1.25, 1.85)
                    ang = math.atan2(p.y - e.y, p.x - e.x)
                    self.bullets.append(
                        Bullet(e.x, e.y + 16.0, math.cos(ang) * 235.0, math.sin(ang) * 235.0, False, damage=12.0, radius=5.5, color_kind="orb")
                    )
                elif e.kind == "heavy":
                    e.fire_cooldown = 1.7
                    for deg in (-20.0, 0.0, 20.0):
                        rad = math.radians(90.0 + deg)
                        self.bullets.append(
                            Bullet(e.x, e.y + 20.0, math.cos(rad) * 210.0, math.sin(rad) * 210.0, False, damage=12.0, radius=6.0, color_kind="orb")
                        )
                elif e.kind == "boss":
                    e.fire_cooldown = 1.05
                    # Alternating radial fan & aimed twin shots
                    aim = math.atan2(p.y - e.y, p.x - e.x)
                    for offset_deg in (-28.0, -14.0, 0.0, 14.0, 28.0):
                        ang = aim + math.radians(offset_deg)
                        self.bullets.append(
                            Bullet(
                                e.x,
                                e.y + 28.0,
                                math.cos(ang) * 230.0,
                                math.sin(ang) * 230.0,
                                False,
                                damage=13.0,
                                radius=6.0,
                                color_kind="boss",
                            )
                        )

            survivors.append(e)
            enemy_by_id[e.eid] = e
        self.enemies = survivors

        # 6. Update Homing Missiles
        active_missiles: list[HomingMissile] = []
        for m in self.missiles:
            m.ttl -= dt
            if m.ttl <= 0.0:
                continue
            target = enemy_by_id.get(m.target_id) if m.target_id is not None else None
            if target is None and self.enemies:
                retarget = self._select_missile_targets(1)[0]
                m.target_id = retarget
                target = enemy_by_id.get(retarget) if retarget is not None else None

            if target is not None:
                desired_ang = math.atan2(target.y - m.y, target.x - m.x)
                cur_ang = math.atan2(m.vy, m.vx)
                diff = (desired_ang - cur_ang + math.pi) % math.tau - math.pi
                max_turn = 5.6 * dt
                new_ang = cur_ang + max(-max_turn, min(max_turn, diff))
                m.vx = math.cos(new_ang) * m.speed
                m.vy = math.sin(new_ang) * m.speed

            m.x += m.vx * dt
            m.y += m.vy * dt

            m.trail_timer -= dt
            if m.trail_timer <= 0.0:
                m.trail_timer = 0.03
                self.particles.append(
                    Particle(m.x, m.y, -m.vx * 0.1, -m.vy * 0.1, 0.25, 0.25, 3.5, (251, 146, 60))
                )

            hit_enemy = False
            for e in self.enemies:
                if math.hypot(e.x - m.x, e.y - m.y) <= e.radius + 10.0:
                    e.hp -= m.damage
                    hit_enemy = True
                    self._emit_explosion(m.x, m.y, (249, 115, 22), count=12)
                    self.explosions.append(SpriteExplosion(m.x, m.y, scale=0.62, kind="fire", duration=0.36))
                    break

            if not hit_enemy and (-40.0 <= m.x <= self.width + 40.0) and (-40.0 <= m.y <= self.height + 40.0):
                active_missiles.append(m)
        self.missiles = active_missiles

        # 7. Update Bullets & Collisions
        next_bullets: list[Bullet] = []
        shield_radius = 40.0
        for b in self.bullets:
            b.x += b.vx * dt
            b.y += b.vy * dt
            if b.x < -30.0 or b.x > self.width + 30.0 or b.y < -30.0 or b.y > self.height + 30.0:
                continue

            if b.friendly:
                hit = False
                for e in self.enemies:
                    if math.hypot(e.x - b.x, e.y - b.y) <= e.radius + b.radius:
                        e.hp -= b.damage
                        hit = True
                        self.particles.append(
                            Particle(b.x, b.y, self.rng.uniform(-40, 40), self.rng.uniform(-40, 40), 0.18, 0.18, 3.0, (56, 189, 248))
                        )
                        break
                if not hit:
                    next_bullets.append(b)
            else:
                dist_p = math.hypot(p.x - b.x, p.y - b.y)
                if p.shield_active and dist_p <= shield_radius + b.radius:
                    # Shield absorbs & blocks bullet!
                    p.shield_energy = max(0.0, p.shield_energy - 5.0)
                    self.score += 20
                    self._emit_explosion(b.x, b.y, (34, 211, 238), count=5)
                    continue
                if dist_p <= p.radius * 0.72 + b.radius:
                    if not self.infinite_hp and p.invuln_timer <= 0.0:
                        p.hp = max(0.0, p.hp - b.damage)
                        p.invuln_timer = 0.45
                        self.combo = 0
                        self.screen_shake = 0.22
                        self._emit_explosion(p.x, p.y, (239, 68, 68), count=10)
                        if p.hp <= 0.0:
                            self.game_over = True
                    continue
                next_bullets.append(b)
        self.bullets = next_bullets

        # 8. Enemy Body Collision & Destruction Processing
        alive_enemies: list[Enemy] = []
        for e in self.enemies:
            # Check collision with player
            dist_p = math.hypot(e.x - p.x, e.y - p.y)
            if dist_p <= e.radius + (38.0 if p.shield_active else p.radius * 0.8):
                if p.shield_active:
                    e.hp -= 85.0 * dt
                elif not self.infinite_hp and p.invuln_timer <= 0.0:
                    p.hp = max(0.0, p.hp - 18.0)
                    p.invuln_timer = 0.6
                    self.screen_shake = 0.28
                    if p.hp <= 0.0:
                        self.game_over = True

            if e.hp <= 0.0:
                self.kills += 1
                self.combo += 1
                self.combo_timer = 3.2
                mult = min(3.0, 1.0 + 0.1 * (self.combo - 1))
                gained = int(round(e.score_value * mult))
                self.score += gained
                p.ult_charge = min(100.0, p.ult_charge + (28.0 if e.kind == "boss" else 7.5))

                burst_color = (239, 68, 68) if e.kind == "boss" else (245, 158, 11)
                self._emit_explosion(e.x, e.y, burst_color, count=32 if e.kind == "boss" else 16)
                if e.kind == "boss":
                    self.explosions.append(SpriteExplosion(e.x, e.y, scale=1.75, kind="sonic", duration=0.62))
                    self.explosions.append(SpriteExplosion(e.x - 28.0, e.y + 12.0, scale=1.1, kind="fire", duration=0.48))
                    self.explosions.append(SpriteExplosion(e.x + 28.0, e.y - 10.0, scale=1.1, kind="fire", duration=0.52))
                else:
                    exp_scale = 0.72 if e.kind == "scout" else (0.90 if e.kind == "elite" else 1.15)
                    self.explosions.append(SpriteExplosion(e.x, e.y, scale=exp_scale, kind="fire", duration=0.42))
                self.floating_texts.append(FloatingText(e.x, e.y, f"+{gained}", (56, 189, 248)))

                if e.kind == "boss":
                    self.wave += 1
                    self.banner_text = f"首领击破! 进入第 {self.wave} 波"
                    self.banner_timer = 2.2
                    self.powerups.append(PowerUp(e.x - 18.0, e.y, 85.0, "weapon"))
                    self.powerups.append(PowerUp(e.x + 18.0, e.y, 85.0, "hp"))
                elif self.rng.random() < 0.24:
                    kind = self.rng.choices(("hp", "weapon", "ult"), weights=(0.45, 0.30, 0.25))[0]
                    self.powerups.append(PowerUp(e.x, e.y, 92.0, kind))
            else:
                alive_enemies.append(e)
        self.enemies = alive_enemies

        # 9. Power-ups
        kept_powerups: list[PowerUp] = []
        for pu in self.powerups:
            pu.y += pu.vy * dt
            if pu.y > self.height + 24.0:
                continue
            if math.hypot(pu.x - p.x, pu.y - p.y) <= p.radius + pu.radius + 8.0:
                if pu.kind == "hp":
                    p.hp = min(p.max_hp, p.hp + 25.0)
                    self.floating_texts.append(FloatingText(p.x, p.y - 22.0, "修复 +25 HP", (22, 163, 74)))
                elif pu.kind == "weapon":
                    p.weapon_level = min(3, p.weapon_level + 1)
                    self.score += 250
                    self.floating_texts.append(FloatingText(p.x, p.y - 22.0, f"火力升级 Lv.{p.weapon_level}!", (37, 99, 235)))
                elif pu.kind == "ult":
                    p.ult_charge = min(100.0, p.ult_charge + 45.0)
                    self.floating_texts.append(FloatingText(p.x, p.y - 22.0, "大招充能 +45%", (217, 119, 6)))
                continue
            kept_powerups.append(pu)
        self.powerups = kept_powerups

        # 10. Particles, Shockwaves & Floating Texts
        self.particles = [
            Particle(
                pt.x + pt.vx * dt,
                pt.y + pt.vy * dt,
                pt.vx * 0.95,
                pt.vy * 0.95,
                pt.life - dt,
                pt.max_life,
                pt.size,
                pt.color,
            )
            for pt in self.particles
            if pt.life - dt > 0.0
        ]

        next_waves: list[Shockwave] = []
        for sw in self.shockwaves:
            sw.radius += 820.0 * dt
            sw.alpha = max(0.0, 1.0 - sw.radius / sw.max_radius)
            if sw.radius < sw.max_radius:
                next_waves.append(sw)
        self.shockwaves = next_waves

        next_exps: list[SpriteExplosion] = []
        for ex in self.explosions:
            ex.age += dt
            if ex.age < ex.duration:
                next_exps.append(ex)
        self.explosions = next_exps

        next_texts: list[FloatingText] = []
        for ft in self.floating_texts:
            ft.y -= 32.0 * dt
            ft.life -= dt
            if ft.life > 0.0:
                next_texts.append(ft)
        self.floating_texts = next_texts
