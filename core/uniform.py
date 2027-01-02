"""One texture scale for all tiles.

Every tile gets the same number of pixels per metre. A wall larger than its
tile is cut, never stretched.
"""

import math
from typing import NamedTuple

import bmesh
from mathutils import Matrix

from .palette_store import Rect, inset_rect, spans_texture
from .subdivide import cut_wall
from .uv_math import (
    Faces,
    FlatPatch,
    average_world_normal,
    compute_face_basis,
    group_coplanar_faces,
    measure_extent,
)

WHOLE_TEXTURE: Rect = (0.0, 0.0, 1.0, 1.0)

MAX_CUTS_PER_WALL_AXIS = 256
MAX_TILES_PER_WALL = 4000
MIN_TILE_METRES = 1e-3


class TooManyCutsError(Exception):
    """The tile is so small that a wall would fall into thousands of parts."""


class TilePlan(NamedTuple):
    """Size of a tile in the world.

    Attributes:
        rect: Part of the texture used by the tile.
        size: Width and height covered by that part, in metres.
        repeats: For U and V, whether the texture repeats by itself, so the
            wall needs no cuts in that direction.
    """

    rect: Rect
    size: tuple[float, float]
    repeats: tuple[bool, bool]


def plan_tile(
    rect: Rect,
    texture_size: tuple[int, int],
    pixels_per_metre: float,
    fit_mode: str = "FIT",
    padding: float = 0.0,
    scale: tuple[float, float] = (1.0, 1.0),
) -> TilePlan:
    """Work out how large a tile is at the common scale.

    Args:
        rect: Bounds of the tile.
        texture_size: Width and height of the texture in pixels.
        pixels_per_metre: The common scale.
        fit_mode: Fit mode of the tile; strips repeat along their length.
        padding: Inset of the tile in directions in which it is cut.
        scale: Extra size set by the user.
    """
    repeats_u = fit_mode == "TRIM_U" or spans_texture(rect[0], rect[2])
    repeats_v = fit_mode == "TRIM_V" or spans_texture(rect[1], rect[3])
    u0, v0, u1, v1 = inset_rect(rect, padding)
    if repeats_u:
        u0, u1 = 0.0, 1.0
    if repeats_v:
        v0, v1 = 0.0, 1.0
    width = (u1 - u0) * texture_size[0] / pixels_per_metre * scale[0]
    height = (v1 - v0) * texture_size[1] / pixels_per_metre * scale[1]
    return TilePlan(
        (u0, v0, u1, v1),
        (max(MIN_TILE_METRES, width), max(MIN_TILE_METRES, height)),
        (repeats_u, repeats_v),
    )


def _tile_borders(
    low: float, high: float, anchor: float, metres: float
) -> list[float]:
    """Return tile borders lying strictly between low and high."""
    first = math.floor((low - anchor) / metres) + 1
    last = math.ceil((high - anchor) / metres) - 1
    return [anchor + i * metres for i in range(first, last + 1)]


def _check_tile_count(
    plan: TilePlan, limits: tuple[tuple[float, float], ...]
) -> None:
    tiles_u, tiles_v = (
        0.0 if repeats else (high - low) / metres
        for repeats, metres, (low, high) in zip(
            plan.repeats, plan.size, limits, strict=True
        )
    )
    if (
        max(tiles_u, tiles_v) > MAX_CUTS_PER_WALL_AXIS
        or (tiles_u + 1) * (tiles_v + 1) > MAX_TILES_PER_WALL
    ):
        raise TooManyCutsError


def find_walls(
    faces: Faces,
    world_matrix: Matrix,
    plan: TilePlan,
    rotation_deg: float = 0.0,
    offset: tuple[float, float] = (0.0, 0.0),
) -> list[FlatPatch]:
    """Split faces into flat walls and place the first tile on each.

    Args:
        faces: Faces to texture.
        world_matrix: World matrix of the object.
        plan: Tile from :func:`plan_tile`.
        rotation_deg: Rotation of the texture on the wall.
        offset: Shift of the texture, in tiles.
    """
    walls = []
    for wall in group_coplanar_faces(faces, world_matrix):
        u_axis, v_axis, _ = compute_face_basis(
            average_world_normal(wall, world_matrix), rotation_deg
        )
        extent = measure_extent(wall, world_matrix, u_axis, v_axis)
        anchor = (
            extent.u_min - offset[0] * plan.size[0],
            extent.v_min - offset[1] * plan.size[1],
        )
        walls.append(FlatPatch(wall, u_axis, v_axis, anchor))
    return walls


def cut_walls(
    bm: bmesh.types.BMesh,
    walls: list[FlatPatch],
    world_matrix: Matrix,
    plan: TilePlan,
) -> list[FlatPatch]:
    """Cut walls along the borders of their tiles.

    Raises:
        TooManyCutsError: A wall needs too many cuts. The mesh is unchanged.
    """
    limits_of_walls = []
    for wall in walls:
        extent = measure_extent(
            wall.faces, world_matrix, wall.u_axis, wall.v_axis
        )
        limits = ((extent.u_min, extent.u_max), (extent.v_min, extent.v_max))
        _check_tile_count(plan, limits)
        limits_of_walls.append(limits)

    result = []
    for wall, limits in zip(walls, limits_of_walls, strict=True):
        pieces = set(wall.faces)
        for i, direction in enumerate((wall.u_axis, wall.v_axis)):
            if plan.repeats[i]:
                continue
            borders = _tile_borders(*limits[i], wall.anchor[i], plan.size[i])
            pieces = cut_wall(
                bm, pieces, world_matrix, direction, borders, limits[i]
            )
        result.append(wall._replace(faces=list(pieces)))
    return result


def _tile_parts(positions: list[float], repeats: bool) -> list[float]:
    """Turn positions counted in tiles into positions inside one tile."""
    if repeats:
        return positions
    tile = math.floor(0.5 * (min(positions) + max(positions)))
    return [min(1.0, max(0.0, position - tile)) for position in positions]


def write_uniform_uv(
    wall: FlatPatch,
    uv_layer: bmesh.types.BMLayerItem,
    world_matrix: Matrix,
    plan: TilePlan,
) -> None:
    """Write UVs of a wall at the common scale."""
    u0, v0, u1, v1 = plan.rect
    for face in wall.faces:
        points = [world_matrix @ loop.vert.co for loop in face.loops]
        parts_u, parts_v = (
            _tile_parts(
                [(point.dot(direction) - anchor) / metres for point in points],
                repeats,
            )
            for direction, anchor, metres, repeats in zip(
                (wall.u_axis, wall.v_axis),
                wall.anchor,
                plan.size,
                plan.repeats,
                strict=True,
            )
        )
        for loop, part_u, part_v in zip(
            face.loops, parts_u, parts_v, strict=True
        ):
            loop[uv_layer].uv = (
                u0 + part_u * (u1 - u0),
                v0 + part_v * (v1 - v0),
            )
