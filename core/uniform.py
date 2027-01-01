"""One texel density (px/m) for every tile: walls larger than a tile are cut, never stretched."""

import math
from typing import NamedTuple, Tuple

from .palette_store import resolve_region_bounds_with_padding
from .subdivide import _bisect_face_set
from .uv_math import average_world_normal, compute_face_basis, group_coplanar_faces, project_faces_bounds

MAX_CUTS = 256  # per wall and axis
MAX_CELLS = 4000  # per wall


class TilePlan(NamedTuple):
    rect: Tuple[float, float, float, float]
    size: Tuple[float, float]  # metres covered by rect
    wrap: Tuple[bool, bool]  # the texture repeats along this axis by itself, so no cuts are needed


class TooManyCuts(Exception):
    pass


def tile_plan(bounds, tex_size, px_per_m, fit_mode="FIT", padding=0.0, scale=(1.0, 1.0)) -> TilePlan:
    u0, v0, u1, v1 = bounds
    wrap_u = fit_mode == "TRIM_U" or (u0 <= 0.02 and u1 >= 0.98)
    wrap_v = fit_mode == "TRIM_V" or (v0 <= 0.02 and v1 >= 0.98)
    pu0, pv0, pu1, pv1 = resolve_region_bounds_with_padding(u0, v0, u1, v1, padding=padding)
    if wrap_u:
        pu0, pu1 = 0.0, 1.0
    if wrap_v:
        pv0, pv1 = 0.0, 1.0
    return TilePlan(
        (pu0, pv0, pu1, pv1),
        (
            max(1e-3, (pu1 - pu0) * tex_size[0] / px_per_m * scale[0]),
            max(1e-3, (pv1 - pv0) * tex_size[1] / px_per_m * scale[1]),
        ),
        (wrap_u, wrap_v),
    )


def _cuts(low, high, anchor, size):
    """Tile borders strictly inside low..high."""
    first = math.floor((low - anchor) / size) + 1
    last = math.ceil((high - anchor) / size) - 1
    return [anchor + i * size for i in range(first, last + 1)]


def split_patches(bm, faces, world_matrix, plan, rotation_deg=0.0, offset=(0.0, 0.0), cut=True):
    """Flat patches as (faces, u_axis, v_axis, anchor). Raises TooManyCuts before anything is changed."""
    todo = []
    for patch in group_coplanar_faces(faces, world_matrix):
        u_axis, v_axis, _ = compute_face_basis(average_world_normal(patch, world_matrix), rotation_deg=rotation_deg)
        low_u, low_v, high_u, high_v = project_faces_bounds(patch, world_matrix, u_axis, v_axis)
        anchor = (low_u - offset[0] * plan.size[0], low_v - offset[1] * plan.size[1])
        spans = ((low_u, high_u), (low_v, high_v))
        counts = [
            0 if plan.wrap[i] or not cut else (spans[i][1] - spans[i][0]) / plan.size[i] for i in (0, 1)
        ]
        if max(counts) > MAX_CUTS or (counts[0] + 1) * (counts[1] + 1) > MAX_CELLS:
            raise TooManyCuts
        cuts = [
            [] if plan.wrap[i] or not cut else _cuts(*spans[i], anchor[i], plan.size[i]) for i in (0, 1)
        ]
        todo.append((patch, u_axis, v_axis, anchor, spans, cuts))

    inverse = world_matrix.inverted_safe()
    out = []
    for patch, u_axis, v_axis, anchor, spans, cuts in todo:
        cells = set(patch)
        for axis, (low, high), positions in zip((u_axis, v_axis), spans, cuts):
            cells = _bisect_face_set(bm, cells, world_matrix, inverse, axis, positions, low, high)
        out.append(([f for f in cells if f.is_valid], u_axis, v_axis, anchor))
    return out


def write_uv(faces, uv_layer, world_matrix, plan, u_axis, v_axis, anchor):
    u0, v0, u1, v1 = plan.rect
    low = (u0, v0)
    extent = (u1 - u0, v1 - v0)
    for face in faces:
        points = [world_matrix @ loop.vert.co for loop in face.loops]
        uvs = []
        for i, axis in enumerate((u_axis, v_axis)):
            t = [(p.dot(axis) - anchor[i]) / plan.size[i] for p in points]
            if not plan.wrap[i]:
                cell = math.floor(0.5 * (min(t) + max(t)))
                t = [min(1.0, max(0.0, x - cell)) for x in t]
            uvs.append([low[i] + x * extent[i] for x in t])
        for loop, u, v in zip(face.loops, *uvs):
            loop[uv_layer].uv = (u, v)
