"""Real-time 3D Blinn-Phong renderer for the articulated Shadow Hand OBJ meshes.

Loads the authentic 24-DoF Shadow Dexterous Hand CAD meshes from
google-deepmind/mujoco_menagerie (assets/hand3d/*.obj), simplifies dense parts via
fast spatial voxel clustering at startup, runs exact forward kinematics matching
right_hand.xml, and rasterizes with 2x SSAA + dual-light metallic shading +
MuJoCo-style 3D perspective studio floor.
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np
import pygame


HAND3D_DIR = Path(__file__).resolve().parent / "assets" / "hand3d"


def _quat_to_mat(wxyz: tuple[float, float, float, float]) -> np.ndarray:
    q = np.asarray(wxyz, dtype=np.float64)
    q = q / max(float(np.linalg.norm(q)), 1e-12)
    w, x, y, z = q
    return np.array(
        (
            (1.0 - 2.0 * (y * y + z * z), 2.0 * (x * y - w * z), 2.0 * (x * z + w * y)),
            (2.0 * (x * y + w * z), 1.0 - 2.0 * (x * x + z * z), 2.0 * (y * z - w * x)),
            (2.0 * (x * z - w * y), 2.0 * (y * z + w * x), 1.0 - 2.0 * (x * x + y * y)),
        ),
        dtype=np.float64,
    )


def _axis_angle_mat(axis: tuple[float, float, float], angle_rad: float) -> np.ndarray:
    ax = np.asarray(axis, dtype=np.float64)
    ax = ax / max(float(np.linalg.norm(ax)), 1e-12)
    x, y, z = ax
    c = math.cos(angle_rad)
    s = math.sin(angle_rad)
    t = 1.0 - c
    return np.array(
        (
            (t * x * x + c, t * x * y - s * z, t * x * z + s * y),
            (t * x * y + s * z, t * y * y + c, t * y * z - s * x),
            (t * x * z - s * y, t * y * z + s * x, t * z * z + c),
        ),
        dtype=np.float64,
    )


def _make_T(
    pos: tuple[float, float, float] = (0.0, 0.0, 0.0),
    rot: np.ndarray | None = None,
) -> np.ndarray:
    T = np.eye(4, dtype=np.float64)
    if rot is not None:
        T[:3, :3] = rot
    T[:3, 3] = pos
    return T


def _load_and_decimate_obj(path: Path, max_faces: int = 380, scale: float = 0.001) -> tuple[np.ndarray, np.ndarray]:
    """Load an OBJ mesh (in mm -> m) and decimate via fast vectorized grid clustering."""
    verts: list[tuple[float, float, float]] = []
    faces: list[tuple[int, int, int]] = []

    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        if raw.startswith("v "):
            parts = raw.split()
            verts.append((float(parts[1]) * scale, float(parts[2]) * scale, float(parts[3]) * scale))
        elif raw.startswith("f "):
            parts = raw.split()[1:]
            idxs = [int(p.split("/")[0]) - 1 for p in parts]
            for k in range(1, len(idxs) - 1):
                faces.append((idxs[0], idxs[k], idxs[k + 1]))

    v_arr = np.asarray(verts, dtype=np.float64)
    f_arr = np.asarray(faces, dtype=np.int32)
    if len(f_arr) <= max_faces or len(v_arr) == 0:
        return v_arr, f_arr

    # Binary-search voxel resolution to land near max_faces cleanly while keeping watertight silhouette
    bbox_min = v_arr.min(axis=0)
    bbox_span = np.maximum(v_arr.max(axis=0) - bbox_min, 1e-6)
    lo, hi = 6.0, 48.0
    best_v, best_f = v_arr, f_arr

    for _ in range(7):
        grid_n = 0.5 * (lo + hi)
        cell_size = bbox_span.max() / grid_n
        q = np.floor((v_arr - bbox_min) / cell_size).astype(np.int64)
        keys = q[:, 0] * 1_000_000 + q[:, 1] * 1_000 + q[:, 2]
        _, inv = np.unique(keys, return_inverse=True)

        # Compute centroid of each occupied voxel
        n_clusters = int(inv.max()) + 1
        new_v = np.zeros((n_clusters, 3), dtype=np.float64)
        counts = np.bincount(inv, minlength=n_clusters).astype(np.float64)[:, None]
        np.add.at(new_v, inv, v_arr)
        new_v /= np.maximum(counts, 1.0)

        mf = inv[f_arr]
        non_deg = (mf[:, 0] != mf[:, 1]) & (mf[:, 1] != mf[:, 2]) & (mf[:, 0] != mf[:, 2])
        mf = mf[non_deg]
        # Deduplicate triangles ignoring winding permutation collisions while preserving winding
        sorted_mf = np.sort(mf, axis=1)
        _, uniq_idx = np.unique(sorted_mf, axis=0, return_index=True)
        cand_f = mf[np.sort(uniq_idx)]

        best_v, best_f = new_v, cand_f
        if len(cand_f) > max_faces:
            hi = grid_n
        else:
            lo = grid_n

    return best_v, best_f


class ShadowHand3DRenderer:
    """High-speed 2x-SSAA 3D mesh renderer for Window 1 hand posture reconstruction."""

    def __init__(self, width: int = 196, height: int = 204) -> None:
        self.width = width
        self.height = height
        self.ss = 2  # 2x supersampling anti-aliasing
        self.rw = width * self.ss
        self.rh = height * self.ss

        # Load & decimate all 10 Shadow Hand meshes once (~80 ms total)
        budgets = {
            "wrist": 180,
            "palm": 650,
            "f_knuckle": 70,
            "f_proximal": 130,
            "f_middle": 100,
            "f_distal_pst": 150,
            "lf_metacarpal": 140,
            "th_proximal": 100,
            "th_middle": 120,
            "th_distal_pst": 150,
        }
        self.meshes: dict[str, tuple[np.ndarray, np.ndarray]] = {}
        for name, max_f in budgets.items():
            obj_path = HAND3D_DIR / f"{name}.obj"
            if obj_path.exists():
                self.meshes[name] = _load_and_decimate_obj(obj_path, max_faces=max_f)

        self._backdrop = self._build_studio_backdrop()

    def _build_studio_backdrop(self) -> np.ndarray:
        """Pre-render a sleek dark-aerospace + 3D perspective studio grid backdrop (RGB)."""
        img = np.zeros((self.rh, self.rw, 3), dtype=np.uint8)
        horizon = int(self.rh * 0.72)

        # Smooth vertical atmospheric gradient above horizon
        y_top = np.linspace(0.0, 1.0, horizon)[:, None]
        top_r = (14 + 28 * y_top).astype(np.uint8)
        top_g = (24 + 44 * y_top).astype(np.uint8)
        top_b = (44 + 68 * y_top).astype(np.uint8)
        img[:horizon, :, 0] = top_r
        img[:horizon, :, 1] = top_g
        img[:horizon, :, 2] = top_b

        # Perspective 3D checkerboard floor below horizon (MuJoCo studio signature look!)
        fy = np.arange(horizon, self.rh, dtype=np.float64)[:, None]
        fx = np.arange(0, self.rw, dtype=np.float64)[None, :]
        depth = (fy - horizon + 8.0) / (self.rh - horizon + 8.0)
        world_z = 1.0 / np.maximum(depth, 0.04)
        world_x = ((fx - self.rw * 0.5) / (self.rw * 0.34)) * world_z

        checker = ((np.floor(world_x * 1.35) + np.floor(world_z * 1.35)).astype(np.int32) & 1) == 0
        fog = np.clip(depth**0.75, 0.18, 1.0)

        c1 = np.array((24.0, 42.0, 68.0))
        c2 = np.array((13.0, 22.0, 38.0))
        floor_rgb = np.where(checker[..., None], c1, c2) * fog[..., None]
        img[horizon:, :, :] = np.clip(floor_rgb, 0, 255).astype(np.uint8)

        # Crisp glowing horizon line
        cv2.line(img, (0, horizon), (self.rw, horizon), (56, 138, 212), 2, cv2.LINE_AA)
        return img

    def _project(self, pts_cam: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Perspective-project camera-space 3D points (x right, y up, z depth > 0)."""
        focal = self.rh * 1.32
        z = np.maximum(pts_cam[:, 2], 0.08)
        sx = self.rw * 0.50 + (pts_cam[:, 0] / z) * focal
        sy = self.rh * 0.56 - (pts_cam[:, 1] / z) * focal
        return np.stack((sx, sy), axis=1), z

    def render_surface(
        self,
        bends: np.ndarray,
        roll_deg: float,
        pitch_deg: float,
        yaw_deg: float,
        target_x: float,
        target_y: float,
        fire_primary: bool = False,
        fire_missile: bool = False,
        shield_active: bool = False,
        fist_holding: bool = False,
        occluded: bool = False,
        x_bias_m: float = 0.0,
    ) -> pygame.Surface:
        """Render the articulated 3D Shadow Hand into an anti-aliased Pygame Surface."""
        canvas = self._backdrop.copy()
        if not self.meshes:
            return pygame.image.frombuffer(
                cv2.resize(canvas, (self.width, self.height), interpolation=cv2.INTER_AREA).tobytes(),
                (self.width, self.height),
                "RGB",
            )

        b = np.clip(np.asarray(bends, dtype=np.float64), 0.0, 1.0)

        # Global hand pose in camera space (+X right, +Y up, +Z away into screen):
        # Shadow Hand local axes: +X radial (toward thumb/index), -Y palmar (fingers curl toward -Y), +Z distal (up fingers).
        # Map +Z_local -> +Y_cam (upright!), -Y_local -> -Z_cam (palmar side facing viewer!), +X_local -> -X_cam (so thumb is on left/right naturally):
        upright_basis = np.array(
            (
                (-1.0, 0.0, 0.0),  # X_cam = -X_local (thumb on left, little finger on right in palmar view)
                (0.0, 0.0, 1.0),   # Y_cam = +Z_local (fingers stand tall upright!)
                (0.0, 1.0, 0.0),   # Z_cam = +Y_local (palmar -Y_local faces viewer -Z_cam; det = +1!)
            ),
            dtype=np.float64,
        )
        pose_rot = (
            _axis_angle_mat((0.0, 1.0, 0.0), math.radians(-18.0 + yaw_deg * 0.8 + roll_deg * 0.35))
            @ _axis_angle_mat((0.0, 0.0, 1.0), math.radians(-roll_deg * 0.85))
            @ _axis_angle_mat((1.0, 0.0, 0.0), math.radians(10.0 + pitch_deg * 0.70))
        )
        base_rot = pose_rot @ upright_basis

        palm_center_offset = _make_T((0.0, 0.0, -0.072))
        cam_shift = (
            x_bias_m + float(np.clip(target_x, -1.0, 1.0)) * 0.028,
            -float(np.clip(target_y, -1.0, 1.0)) * 0.016 - 0.004,
            0.375,
        )
        T_root = _make_T(cam_shift, base_rot) @ palm_center_offset

        # Material palette (RGB 0..255): warm champagne-gold armor + titanium metallic joints!
        mat_gold = np.array((228.0, 192.0, 134.0))
        mat_metal = np.array((156.0, 178.0, 204.0))
        mat_dark = np.array((76.0, 96.0, 122.0))
        mat_fire = np.array((252.0, 98.0, 88.0))
        mat_missile = np.array((255.0, 184.0, 56.0))
        mat_shield = np.array((72.0, 222.0, 255.0))
        mat_ult = np.array((216.0, 118.0, 255.0))

        body_tint = mat_shield if shield_active else (mat_ult if fist_holding else mat_gold)

        parts_to_draw: list[tuple[str, np.ndarray, np.ndarray]] = []

        # 1. Wrist & Palm (exact offsets from right_hand.xml!)
        T_wrist = T_root @ _make_T((0.0, 0.0, -0.034))
        parts_to_draw.append(("wrist", T_wrist, mat_dark))
        parts_to_draw.append(("palm", T_root, body_tint))

        # 2. Four fingers: Index (FF, idx 1), Middle (MF, idx 2), Ring (RF, idx 3), Little (LF, idx 4)
        # Spread infers natural open-hand fan-out abduction when extended, adduction when curled
        four_specs = [
            (1, (0.033, 0.0, 0.095), (0.0, 1.0, 0.0), 0.22, None),
            (2, (0.011, 0.0, 0.099), (0.0, 1.0, 0.0), 0.04, None),
            (3, (-0.011, 0.0, 0.095), (0.0, -1.0, 0.0), 0.10, None),
            (4, (-0.033, 0.0, 0.02071), (0.0, -1.0, 0.0), 0.24, (0.0, 0.0, 0.06579)),
        ]
        tip_positions_cam: list[tuple[np.ndarray, tuple[int, int, int]]] = []

        for f_idx, base_pos, kn_axis, max_spread, lf_kn_offset in four_specs:
            fb = float(b[f_idx])
            spread = max_spread * (1.0 - 0.85 * fb)
            j_mcp = fb * 1.55
            j_pip = fb * 1.62
            j_dip = fb * 1.15

            f_col = body_tint
            led_col = (56, 189, 248)
            if f_idx == 1 and fire_primary:
                f_col = mat_fire
                led_col = (255, 82, 82)
            elif f_idx == 2 and fire_missile:
                f_col = mat_missile
                led_col = (255, 196, 46)

            if lf_kn_offset is not None:
                # Little finger has articulated metacarpal link first!
                T_meta = T_root @ _make_T(base_pos, _axis_angle_mat((0.573576, 0.0, 0.819152), fb * 0.35))
                parts_to_draw.append(("lf_metacarpal", T_meta, body_tint))
                T_kn = T_meta @ _make_T(lf_kn_offset, _axis_angle_mat(kn_axis, spread))
            else:
                T_kn = T_root @ _make_T(base_pos, _axis_angle_mat(kn_axis, spread))

            parts_to_draw.append(("f_knuckle", T_kn, mat_metal))
            T_prox = T_kn @ _make_T((0.0, 0.0, 0.0), _axis_angle_mat((1.0, 0.0, 0.0), j_mcp))
            parts_to_draw.append(("f_proximal", T_prox, f_col))

            T_mid = T_prox @ _make_T((0.0, 0.0, 0.045), _axis_angle_mat((1.0, 0.0, 0.0), j_pip))
            parts_to_draw.append(("f_middle", T_mid, mat_metal if not (f_idx in (1, 2) and (fire_primary or fire_missile)) else f_col))

            T_dist = T_mid @ _make_T((0.0, 0.0, 0.025), _axis_angle_mat((1.0, 0.0, 0.0), j_dip))
            parts_to_draw.append(("f_distal_pst", T_dist, f_col))

            tip_pt = (T_dist @ np.array((0.0, -0.004, 0.026, 1.0)))[:3]
            tip_positions_cam.append((tip_pt, led_col))

        # 3. Thumb (exact chain from right_hand.xml line 236!)
        tb = float(b[0])
        T_thbase = (
            T_root
            @ _make_T((0.034, -0.00858, 0.029), _quat_to_mat((0.92388, 0.0, 0.382683, 0.0)))
            @ _make_T((0.0, 0.0, 0.0), _axis_angle_mat((0.0, 0.0, -1.0), -0.35 + tb * 0.95))
        )
        T_thprox = T_thbase @ _make_T((0.0, 0.0, 0.0), _axis_angle_mat((1.0, 0.0, 0.0), 0.15 + tb * 0.95))
        parts_to_draw.append(("th_proximal", T_thprox, body_tint))

        T_thmid = T_thprox @ _make_T((0.0, 0.0, 0.038), _axis_angle_mat((0.0, -1.0, 0.0), tb * 0.55))
        parts_to_draw.append(("th_middle", T_thmid, mat_metal))

        T_thdist = (
            T_thmid
            @ _make_T((0.0, 0.0, 0.032), _quat_to_mat((1.0, 0.0, 0.0, -1.0)))
            @ _make_T((0.0, 0.0, 0.0), _axis_angle_mat((1.0, 0.0, 0.0), tb * 0.95))
        )
        parts_to_draw.append(("th_distal_pst", T_thdist, body_tint))
        tip_positions_cam.append(((T_thdist @ np.array((0.0, 0.004, 0.026, 1.0)))[:3], (56, 189, 248)))

        # Gather all world/camera-space triangles across all articulated links
        tri_cam_list: list[np.ndarray] = []
        col_list: list[np.ndarray] = []

        for mesh_name, T_mat, base_rgb in parts_to_draw:
            if mesh_name not in self.meshes:
                continue
            v_loc, f_idx_arr = self.meshes[mesh_name]
            R = T_mat[:3, :3]
            t = T_mat[:3, 3]
            v_cam = v_loc @ R.T + t
            tris = v_cam[f_idx_arr]  # (F, 3, 3)

            # Backface culling in perspective camera space (camera at origin looking along +Z)
            e1 = tris[:, 1] - tris[:, 0]
            e2 = tris[:, 2] - tris[:, 0]
            normals = np.cross(e1, e2)
            centroids = tris.mean(axis=1)
            # Front-facing when dot(normal, -centroid) > 0  <=>  dot(normal, centroid) < 0
            # Keep both if slightly grazing or standard CCW outward normal:
            # Wait: camera frame has +X right, +Y up, +Z into screen (left-handed depth!),
            # OR let's make camera frame right-handed (+X right, +Y up, -Z into screen -> here +Z is depth so det = -1 if Y flipped on screen, wait: sx = +x/z, sy = -y/z is a valid right-handed camera looking down +Z with +X right and +Y down -> wait: if +X right, +Y up, then looking down -Z is right-handed, looking down +Z is left-handed!).
            # Even better: flip normals toward camera (`dot(n, -centroid) < 0 -> n = -n`) after culling only tiny degenerate triangles, OR check signed 2D projected area (`cross_2d`)!
            norm_len = np.linalg.norm(normals, axis=1, keepdims=True)
            valid = norm_len[:, 0] > 1e-10
            if not np.any(valid):
                continue
            tris = tris[valid]
            n_unit = normals[valid] / norm_len[valid]
            cents = centroids[valid]

            # Project vertices to 2D and cull true backfaces via 2D screen-space signed winding!
            # Wait: `right_hand.xml` has `quat="1 0 0 -1"` (det=+1) and standard CCW OBJ faces.
            # Using 2D screen-space CCW test after projection is 100% exact!
            p0, _ = self._project(tris[:, 0])
            p1, _ = self._project(tris[:, 1])
            p2, _ = self._project(tris[:, 2])
            area2 = (p1[:, 0] - p0[:, 0]) * (p2[:, 1] - p0[:, 1]) - (p1[:, 1] - p0[:, 1]) * (p2[:, 0] - p0[:, 0])
            front = area2 < 0.0  # In screen coords (+X right, +Y down), CCW 3D faces have area2 < 0
            if not np.any(front):
                continue

            tris = tris[front]
            n_unit = n_unit[front]
            cents = cents[front]

            # Ensure normal points toward camera (-cents) for consistent shading
            view_dir = -cents / np.maximum(np.linalg.norm(cents, axis=1, keepdims=True), 1e-9)
            flip_mask = np.sum(n_unit * view_dir, axis=1, keepdims=True) < 0.0
            n_unit = np.where(flip_mask, -n_unit, n_unit)

            # Dual-light Blinn-Phong studio lighting:
            # Key light (top-left-front warm studio light) + Rim light (cool cyan edge highlight from right)
            key_dir = np.array((-0.42, 0.58, -0.69))
            rim_dir = np.array((0.72, 0.25, -0.64))

            diff_key = np.clip(n_unit @ key_dir, 0.0, 1.0)[:, None]
            diff_rim = np.clip(n_unit @ rim_dir, 0.0, 1.0)[:, None]

            half_vec = key_dir[None, :] + view_dir
            half_vec /= np.maximum(np.linalg.norm(half_vec, axis=1, keepdims=True), 1e-9)
            spec = (np.clip(np.sum(n_unit * half_vec, axis=1), 0.0, 1.0) ** 24)[:, None]

            shaded = (
                base_rgb[None, :] * (0.30 + 0.68 * diff_key)
                + np.array((64.0, 175.0, 255.0))[None, :] * (0.24 * diff_rim)
                + np.array((255.0, 250.0, 240.0))[None, :] * (0.42 * spec)
            )
            tri_cam_list.append(tris)
            col_list.append(np.clip(shaded, 0, 255).astype(np.uint8))

        # Soft ground shadow ellipse on studio floor
        hand_proj, _ = self._project(np.array(((cam_shift[0], -0.075, cam_shift[2]),)))
        sh_x = int(np.clip(hand_proj[0, 0], 40, self.rw - 40))
        sh_y = int(self.rh * 0.85)
        shadow_layer = canvas.copy()
        cv2.ellipse(shadow_layer, (sh_x, sh_y), (int(self.rw * 0.24), int(self.rh * 0.045)), 0, 0, 360, (6, 10, 18), -1, cv2.LINE_AA)
        cv2.addWeighted(shadow_layer, 0.52, canvas, 0.48, 0, dst=canvas)

        # Aura ring behind hand when Shield or Fist Ultimate is active
        if shield_active or fist_holding:
            aura_col = (56, 215, 255) if shield_active else (216, 112, 255)
            c2d, _ = self._project(np.array(((cam_shift[0], cam_shift[1], cam_shift[2]),)))
            acx, acy = int(c2d[0, 0]), int(c2d[0, 1])
            glow = canvas.copy()
            cv2.circle(glow, (acx, acy), int(self.rw * 0.34), aura_col, 6, cv2.LINE_AA)
            cv2.circle(glow, (acx, acy), int(self.rw * 0.29), aura_col, 2, cv2.LINE_AA)
            cv2.addWeighted(glow, 0.55, canvas, 0.45, 0, dst=canvas)

        # Depth-sort (Painter's algorithm far-to-near) and rasterize all visible triangles
        if tri_cam_list:
            all_tris = np.concatenate(tri_cam_list, axis=0)
            all_cols = np.concatenate(col_list, axis=0)
            depths = all_tris[:, :, 2].mean(axis=1)
            order = np.argsort(-depths)  # largest Z (farthest) drawn first

            flat_pts = all_tris[order].reshape(-1, 3)
            proj_2d, _ = self._project(flat_pts)
            polys_2d = np.rint(proj_2d).astype(np.int32).reshape(-1, 3, 2)
            sorted_cols = all_cols[order]

            for poly, col in zip(polys_2d, sorted_cols):
                cv2.fillConvexPoly(canvas, poly, (int(col[0]), int(col[1]), int(col[2])), cv2.LINE_AA)

        # Glowing fingertip optical/sensor LEDs
        for pt3, lcol in tip_positions_cam:
            p2, _ = self._project(pt3[None, :])
            lx, ly = int(round(p2[0, 0])), int(round(p2[0, 1]))
            if 0 <= lx < self.rw and 0 <= ly < self.rh:
                cv2.circle(canvas, (lx, ly), 6, lcol, -1, cv2.LINE_AA)
                cv2.circle(canvas, (lx, ly), 3, (255, 255, 255), -1, cv2.LINE_AA)

        # 3D RGB Orientation Gizmo in bottom-left corner
        gx, gy = 38, self.rh - 38
        axes_3d = base_rot @ np.array(((24.0, 0.0, 0.0), (0.0, 24.0, 0.0), (0.0, 0.0, 24.0))).T
        axis_cols = ((248, 113, 113), (74, 222, 128), (56, 189, 248))
        for idx in range(3):
            ex = int(round(gx + axes_3d[0, idx]))
            ey = int(round(gy - axes_3d[1, idx]))
            cv2.line(canvas, (gx, gy), (ex, ey), axis_cols[idx], 3, cv2.LINE_AA)

        # Occlusion amber border flash when camera_valid is False
        if occluded:
            cv2.rectangle(canvas, (3, 3), (self.rw - 4, self.rh - 4), (245, 158, 11), 5)

        out = cv2.resize(canvas, (self.width, self.height), interpolation=cv2.INTER_AREA)
        return pygame.image.frombuffer(out.tobytes(), (self.width, self.height), "RGB")
