"""Optional auto-subdivide / bisect for tiling interior palette regions on flat walls."""

import math
from typing import Dict, List, Set, Tuple

import bmesh

from .uv_math import (
    average_world_normal,
    compute_face_basis,
    group_coplanar_faces,
    project_faces_bounds,
)


def subdivide_coplanar_patches(
    bm: bmesh.types.BMesh,
    faces: List[bmesh.types.BMFace],
    world_matrix,
    tile_width: float,
    tile_height: float,
    rotation_deg: float = 0.0,
    max_cuts_per_axis: int = 32,
) -> Tuple[List[bmesh.types.BMFace], List[Dict]]:
    """Slice selected coplanar flat patches into tile-sized cells along tangent/bitangent axes.

    Returns (all_resulting_faces, patch_meta) where patch_meta records the anchor
    position on each patch so remainder tiles keep identical texel density.
    """
    safe_tw = max(0.1, float(tile_width))
    safe_th = max(0.1, float(tile_height))
    inv_world = world_matrix.inverted_safe()

    patches = group_coplanar_faces(faces, world_matrix)
    all_out_faces: Set[bmesh.types.BMFace] = set()
    patch_meta: List[Dict] = []

    for patch in patches:
        valid_patch = [f for f in patch if f.is_valid]
        if not valid_patch:
            continue

        avg_n = average_world_normal(valid_patch, world_matrix)
        u_axis, v_axis, _ = compute_face_basis(avg_n, rotation_deg=rotation_deg)
        pu_min, pv_min, pu_max, pv_max = project_faces_bounds(valid_patch, world_matrix, u_axis, v_axis)

        span_u = pu_max - pu_min
        span_v = pv_max - pv_min
        cuts_u = min(max_cuts_per_axis, max(0, int(math.ceil(span_u / safe_tw)) - 1))
        cuts_v = min(max_cuts_per_axis, max(0, int(math.ceil(span_v / safe_th)) - 1))

        patch_faces: Set[bmesh.types.BMFace] = set(valid_patch)

        # Slice along U axis (vertical cuts on a wall)
        patch_faces = _bisect_face_set(
            bm,
            patch_faces,
            world_matrix,
            inv_world,
            u_axis,
            [pu_min + (i + 1) * safe_tw for i in range(cuts_u)],
            pu_min,
            pu_max,
        )

        # Slice along V axis (horizontal cuts on a wall)
        patch_faces = _bisect_face_set(
            bm,
            patch_faces,
            world_matrix,
            inv_world,
            v_axis,
            [pv_min + (i + 1) * safe_th for i in range(cuts_v)],
            pv_min,
            pv_max,
        )

        clean_faces = [f for f in patch_faces if f.is_valid]
        all_out_faces.update(clean_faces)
        patch_meta.append(
            {
                "faces": clean_faces,
                "anchor_uv": (pu_min, pv_min),
                "u_axis": u_axis,
                "v_axis": v_axis,
            }
        )

    # Restore selection to resulting faces so the user immediately sees the cut tiles.
    for f in bm.faces:
        f.select = False
    for f in all_out_faces:
        if f.is_valid:
            f.select = True
    bm.select_flush_mode()

    return [f for f in all_out_faces if f.is_valid], patch_meta


def _bisect_face_set(
    bm: bmesh.types.BMesh,
    face_set: Set[bmesh.types.BMFace],
    world_matrix,
    inv_world,
    axis_world,
    cut_positions: List[float],
    p_min: float,
    p_max: float,
    eps: float = 0.015,
) -> Set[bmesh.types.BMFace]:
    """Bisect only the geometry belonging to face_set along world-space planes."""
    if not cut_positions:
        return face_set

    axis_local = (inv_world.to_3x3() @ axis_world).normalized()
    current_faces = {f for f in face_set if f.is_valid}

    # Reference origin point inside the patch for building planes along axis_world.
    base_co_world = None
    for f in current_faces:
        base_co_world = world_matrix @ f.calc_center_median()
        break
    if base_co_world is None:
        return current_faces
    base_proj = base_co_world.dot(axis_world)

    for cut_pos in cut_positions:
        if cut_pos <= p_min + eps or cut_pos >= p_max - eps:
            continue
        plane_co_world = base_co_world + axis_world * (cut_pos - base_proj)
        plane_co_local = inv_world @ plane_co_world

        verts = set()
        edges = set()
        for f in current_faces:
            if not f.is_valid:
                continue
            verts.update(f.verts)
            edges.update(f.edges)
        geom = list(current_faces) + list(edges) + list(verts)
        if not geom:
            break

        res = bmesh.ops.bisect_plane(
            bm,
            geom=geom,
            dist=1e-4,
            plane_co=plane_co_local,
            plane_no=axis_local,
            use_snap_center=False,
            clear_outer=False,
            clear_inner=False,
        )
        new_faces = [elem for elem in res.get("geom", []) if isinstance(elem, bmesh.types.BMFace) and elem.is_valid]
        current_faces = {f for f in current_faces if f.is_valid}
        current_faces.update(new_faces)

    return current_faces
