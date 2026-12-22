"""Planar TrenchBroom-style UV projection and BF2 tangent-alignment math."""

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from mathutils import Vector

from .palette_store import resolve_region_bounds_with_padding


def compute_face_basis(
    normal: Vector,
    rotation_deg: float = 0.0,
) -> Tuple[Vector, Vector, Vector]:
    """Compute a right-handed orthonormal (tangent, bitangent, normal) basis for a face.

    For walls (non-horizontal faces), bitangent aligns with world +Z (up) and
    tangent points right when looking straight at the front face.
    For floors/ceilings, tangent aligns with world +X.
    """
    n = normal.normalized()
    if n.length_squared == 0.0:
        n = Vector((0.0, 0.0, 1.0))

    world_up = Vector((0.0, 0.0, 1.0))
    if abs(n.dot(world_up)) < 0.99:
        u = world_up.cross(n).normalized()
        v = n.cross(u).normalized()
    else:
        ref_x = Vector((1.0, 0.0, 0.0))
        u = (ref_x - n * ref_x.dot(n)).normalized()
        v = n.cross(u).normalized()

    if abs(rotation_deg) > 1e-6:
        rad = math.radians(rotation_deg)
        c = math.cos(rad)
        s = math.sin(rad)
        u_rot = u * c + v * s
        v_rot = -u * s + v * c
        u, v = u_rot.normalized(), v_rot.normalized()

    return u, v, n


def average_world_normal(faces, world_matrix) -> Vector:
    """Area-weighted average world normal for a list of BMesh faces."""
    normal_matrix = world_matrix.to_3x3().inverted_safe().transposed()
    acc = Vector((0.0, 0.0, 0.0))
    for f in faces:
        n_world = (normal_matrix @ f.normal)
        area = f.calc_area()
        if area > 0.0:
            acc += n_world.normalized() * area
    if acc.length_squared < 1e-12:
        return Vector((0.0, 0.0, 1.0))
    return acc.normalized()


def project_faces_bounds(
    faces,
    world_matrix,
    u_axis: Vector,
    v_axis: Vector,
) -> Tuple[float, float, float, float]:
    """Compute min/max planar projections (pu_min, pv_min, pu_max, pv_max) in world meters."""
    pu_min = pv_min = float("inf")
    pu_max = pv_max = float("-inf")
    for f in faces:
        for loop in f.loops:
            pw = world_matrix @ loop.vert.co
            pu = pw.dot(u_axis)
            pv = pw.dot(v_axis)
            if pu < pu_min:
                pu_min = pu
            if pu > pu_max:
                pu_max = pu
            if pv < pv_min:
                pv_min = pv
            if pv > pv_max:
                pv_max = pv
    if pu_min == float("inf"):
        return (0.0, 0.0, 1.0, 1.0)
    return (pu_min, pv_min, pu_max, pv_max)


def apply_region_uv(
    faces,
    uv_layer,
    world_matrix,
    bounds: Tuple[float, float, float, float],
    fit_mode: str = "FIT",
    world_width: float = 2.0,
    world_height: float = 2.0,
    rotation_deg: float = 0.0,
    offset_u: float = 0.0,
    offset_v: float = 0.0,
    scale_u: float = 1.0,
    scale_v: float = 1.0,
    padding: float = 0.0,
    tile_anchor_uv: Optional[Tuple[float, float]] = None,
    use_per_face_basis: bool = False,
    tex_aspect: Optional[float] = None,
) -> Tuple[Vector, Vector]:
    """Project a region onto faces for a given UV layer.

    Returns the (u_axis, v_axis) used so dependent BF2 layers (Crack/NCrack)
    can reuse the exact same tangent orientation.
    """
    if not faces:
        return Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0))

    u0, v0, u1, v1 = resolve_region_bounds_with_padding(*bounds, padding=padding)
    du_reg = max(1e-6, u1 - u0)
    dv_reg = max(1e-6, v1 - v0)

    safe_ww = max(0.01, world_width * max(0.01, abs(scale_u)))
    safe_wh = max(0.01, world_height * max(0.01, abs(scale_v)))

    if use_per_face_basis:
        normal_matrix = world_matrix.to_3x3().inverted_safe().transposed()
        last_u, last_v = Vector((1.0, 0.0, 0.0)), Vector((0.0, 1.0, 0.0))
        for f in faces:
            n_world = (normal_matrix @ f.normal).normalized()
            u_axis, v_axis, _ = compute_face_basis(n_world, rotation_deg=rotation_deg)
            _write_faces_uv(
                [f], uv_layer, world_matrix, u_axis, v_axis,
                (u0, v0, u1, v1), du_reg, dv_reg,
                fit_mode, safe_ww, safe_wh, offset_u, offset_v,
                tile_anchor_uv=tile_anchor_uv,
            )
            last_u, last_v = u_axis, v_axis
        return last_u, last_v

    avg_n = average_world_normal(faces, world_matrix)
    u_axis, v_axis, _ = compute_face_basis(avg_n, rotation_deg=rotation_deg)
    if tex_aspect and fit_mode in ("TRIM_U", "TRIM_V"):
        # Square texels: the repeat length follows from the strip's thickness.
        pu_min, pv_min, pu_max, pv_max = project_faces_bounds(faces, world_matrix, u_axis, v_axis)
        if fit_mode == "TRIM_U":
            safe_ww = max(0.01, (pv_max - pv_min) * tex_aspect / dv_reg * max(0.01, abs(scale_u)))
        else:
            safe_wh = max(0.01, (pu_max - pu_min) / (tex_aspect * du_reg) * max(0.01, abs(scale_v)))
    _write_faces_uv(
        faces, uv_layer, world_matrix, u_axis, v_axis,
        (u0, v0, u1, v1), du_reg, dv_reg,
        fit_mode, safe_ww, safe_wh, offset_u, offset_v,
        tile_anchor_uv=tile_anchor_uv,
    )
    return u_axis, v_axis


def _write_faces_uv(
    faces,
    uv_layer,
    world_matrix,
    u_axis: Vector,
    v_axis: Vector,
    reg_bounds: Tuple[float, float, float, float],
    du_reg: float,
    dv_reg: float,
    fit_mode: str,
    safe_ww: float,
    safe_wh: float,
    offset_u: float,
    offset_v: float,
    tile_anchor_uv: Optional[Tuple[float, float]] = None,
) -> None:
    u0, v0, u1, v1 = reg_bounds
    pu_min, pv_min, pu_max, pv_max = project_faces_bounds(faces, world_matrix, u_axis, v_axis)
    span_u = max(1e-6, pu_max - pu_min)
    span_v = max(1e-6, pv_max - pv_min)

    if fit_mode == "TILE_SUBDIVIDE":
        # Map each individual face cleanly inside [u0..u1, v0..v1] while preserving
        # texel density on narrower remainder tiles produced by auto-subdivide.
        for f in faces:
            f_pu_min, f_pv_min, f_pu_max, f_pv_max = project_faces_bounds([f], world_matrix, u_axis, v_axis)
            anchor_u = f_pu_min if tile_anchor_uv is None else (
                tile_anchor_uv[0] + math.floor((0.5 * (f_pu_min + f_pu_max) - tile_anchor_uv[0]) / safe_ww) * safe_ww
            )
            anchor_v = f_pv_min if tile_anchor_uv is None else (
                tile_anchor_uv[1] + math.floor((0.5 * (f_pv_min + f_pv_max) - tile_anchor_uv[1]) / safe_wh) * safe_wh
            )
            for loop in f.loops:
                pw = world_matrix @ loop.vert.co
                lu = (pw.dot(u_axis) - anchor_u) / safe_ww + offset_u
                lv = (pw.dot(v_axis) - anchor_v) / safe_wh + offset_v
                # Clamp softly inside cell rect so seams never bleed into neighboring palette cells.
                lu = max(0.0, min(1.0, lu))
                lv = max(0.0, min(1.0, lv))
                loop[uv_layer].uv = (u0 + lu * du_reg, v0 + lv * dv_reg)
        return

    for f in faces:
        for loop in f.loops:
            pw = world_matrix @ loop.vert.co
            pu = pw.dot(u_axis)
            pv = pw.dot(v_axis)

            if fit_mode == "FIT":
                tu = (pu - pu_min) / span_u + offset_u
                tv = (pv - pv_min) / span_v + offset_v
                loop[uv_layer].uv = (u0 + tu * du_reg, v0 + tv * dv_reg)
            elif fit_mode == "TRIM_U":
                # Full-width horizontal trim strip: U wraps freely across [0..1], V stays inside [v0..v1].
                tu = (pu - pu_min) / safe_ww + offset_u
                tv = (pv - pv_min) / span_v + offset_v
                loop[uv_layer].uv = (tu, v0 + tv * dv_reg)
            elif fit_mode == "TRIM_V":
                # Full-height vertical trim strip: V wraps freely across [0..1], U stays inside [u0..u1].
                tu = (pu - pu_min) / span_u + offset_u
                tv = (pv - pv_min) / safe_wh + offset_v
                loop[uv_layer].uv = (u0 + tu * du_reg, tv)
            else:
                tu = (pu - pu_min) / span_u + offset_u
                tv = (pv - pv_min) / span_v + offset_v
                loop[uv_layer].uv = (u0 + tu * du_reg, v0 + tv * dv_reg)


def apply_swatch_uv(
    faces,
    uv_layer,
    bounds: Tuple[float, float, float, float],
    padding: float = 0.15,
    mode: str = "CENTER",
    world_matrix=None,
) -> None:
    """Assign Base (UV0) color swatch to faces for single-atlas prop recoloring.

    CENTER collapses every loop to the center pixel of the swatch (zero bleed!).
    FIT projects the faces inside the padded swatch rectangle.
    """
    if not faces:
        return
    u0, v0, u1, v1 = resolve_region_bounds_with_padding(*bounds, padding=padding)
    if mode == "CENTER" or world_matrix is None:
        cu = 0.5 * (u0 + u1)
        cv = 0.5 * (v0 + v1)
        for f in faces:
            for loop in f.loops:
                loop[uv_layer].uv = (cu, cv)
        return

    for group in group_normal_aligned_faces(faces, world_matrix):
        apply_region_uv(
            group,
            uv_layer,
            world_matrix,
            bounds=(u0, v0, u1, v1),
            fit_mode="FIT",
            padding=0.0,
        )


def copy_uv_layer_values(faces, src_layer, dst_layer) -> None:
    """Copy exact UV coordinates from src_layer to dst_layer on the given faces."""
    for f in faces:
        for loop in f.loops:
            loop[dst_layer].uv = loop[src_layer].uv.copy()


def _face_uv_tangent_and_sign(face, uv_layer) -> Optional[Tuple[Vector, float]]:
    """Compute a face's 3D UV-U tangent direction and UV winding sign (+1 / -1)."""
    loops = face.loops
    if len(loops) < 3:
        return None

    p0 = loops[0].vert.co
    uv0 = loops[0][uv_layer].uv
    best_det = 0.0
    best_t = None

    for i in range(1, len(loops) - 1):
        p1 = loops[i].vert.co
        p2 = loops[i + 1].vert.co
        uv1 = loops[i][uv_layer].uv
        uv2 = loops[i + 1][uv_layer].uv

        du1 = uv1.x - uv0.x
        dv1 = uv1.y - uv0.y
        du2 = uv2.x - uv0.x
        dv2 = uv2.y - uv0.y
        det = du1 * dv2 - du2 * dv1
        if abs(det) > abs(best_det):
            best_det = det
            e1 = p1 - p0
            e2 = p2 - p0
            t = (e1 * dv2 - e2 * dv1) / det
            if t.length_squared > 1e-12:
                best_t = t.normalized()

    if best_t is None or abs(best_det) < 1e-10:
        return None
    return best_t, (1.0 if best_det > 0.0 else -1.0)


def check_crack_detail_tangent_alignment(
    faces,
    detail_layer,
    crack_layer,
    cos_threshold: float = 0.985,
) -> Dict[str, int]:
    """Check whether Crack/NCrack UVs are rotated or mirrored relative to Detail/NDetail (UV1).

    In BF2 StaticMesh shaders, tangent space is generated solely from UV1.
    Any rotation or mirroring of Crack relative to UV1 corrupts NCrack lighting.
    """
    checked = 0
    mirrored = 0
    rotated = 0

    for f in faces:
        det_info = _face_uv_tangent_and_sign(f, detail_layer)
        crk_info = _face_uv_tangent_and_sign(f, crack_layer)
        if det_info is None or crk_info is None:
            continue
        checked += 1
        t_det, s_det = det_info
        t_crk, s_crk = crk_info
        if s_det != s_crk:
            mirrored += 1
        elif t_det.dot(t_crk) < cos_threshold:
            rotated += 1

    return {
        "checked": checked,
        "mirrored": mirrored,
        "rotated": rotated,
    }


def group_coplanar_faces(
    faces: Sequence,
    world_matrix,
    normal_cos_threshold: float = 0.996,
    plane_dist_threshold: float = 0.02,
) -> List[List]:
    """Cluster faces into flat coplanar patches (ideal for walls before bisect/project)."""
    normal_matrix = world_matrix.to_3x3().inverted_safe().transposed()
    patches: List[Tuple[Vector, float, List]] = []

    for f in faces:
        n_world = (normal_matrix @ f.normal).normalized()
        center_world = world_matrix @ f.calc_center_median()
        dist = n_world.dot(center_world)

        placed = False
        for pn, pd, plist in patches:
            if pn.dot(n_world) >= normal_cos_threshold and abs(pd - dist) <= plane_dist_threshold:
                plist.append(f)
                placed = True
                break
        if not placed:
            patches.append((n_world, dist, [f]))

    return [plist for _, _, plist in patches]


def group_normal_aligned_faces(
    faces: Sequence,
    world_matrix,
    normal_cos_threshold: float = 0.92,
) -> List[List]:
    """Cluster faces facing roughly the same direction (e.g. North wall vs East wall)."""
    normal_matrix = world_matrix.to_3x3().inverted_safe().transposed()
    groups: List[Tuple[Vector, List]] = []
    for f in faces:
        n_world = (normal_matrix @ f.normal).normalized()
        placed = False
        for gn, glist in groups:
            if gn.dot(n_world) >= normal_cos_threshold:
                glist.append(f)
                placed = True
                break
        if not placed:
            groups.append((n_world, [f]))
    return [glist for _, glist in groups]
