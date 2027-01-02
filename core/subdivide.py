"""Cutting flat walls into tile-sized pieces."""

import math
from collections.abc import Iterable, Sequence

import bmesh
from mathutils import Matrix, Vector

from .uv_math import (
    Faces,
    FlatPatch,
    average_world_normal,
    compute_face_basis,
    group_coplanar_faces,
    measure_extent,
)

MIN_TILE_METRES = 0.1
MAX_CUTS_PER_AXIS = 32
MIN_PIECE_METRES = 0.015  # no cuts closer than this to the edge of a wall


def select_only(
    bm: bmesh.types.BMesh, faces: Iterable[bmesh.types.BMFace]
) -> None:
    """Select the given faces and nothing else."""
    for face in bm.faces:
        face.select = False
    for face in faces:
        face.select = True
    bm.select_flush_mode()


def cut_wall(
    bm: bmesh.types.BMesh,
    faces: Iterable[bmesh.types.BMFace],
    world_matrix: Matrix,
    direction: Vector,
    positions: Sequence[float],
    limits: tuple[float, float],
) -> set[bmesh.types.BMFace]:
    """Cut a flat wall across a direction, leaving other faces alone.

    Args:
        bm: Mesh of the wall.
        faces: Faces of the wall.
        world_matrix: World matrix of the object.
        direction: World direction along which positions are measured.
        positions: Places of the cuts.
        limits: Start and end of the wall along the direction.

    Returns:
        Faces of the wall after the cuts.
    """
    pieces = set(faces)
    if not positions or not pieces:
        return pieces
    to_object = world_matrix.inverted_safe()
    cut_normal = (to_object.to_3x3() @ direction).normalized()
    origin = world_matrix @ next(iter(pieces)).calc_center_median()
    origin_position = origin.dot(direction)
    low, high = limits
    for position in positions:
        if not low + MIN_PIECE_METRES < position < high - MIN_PIECE_METRES:
            continue
        cut_point = origin + direction * (position - origin_position)
        vertices = {vertex for face in pieces for vertex in face.verts}
        edges = {edge for face in pieces for edge in face.edges}
        result = bmesh.ops.bisect_plane(
            bm,
            geom=[*pieces, *edges, *vertices],
            dist=1e-4,
            plane_co=to_object @ cut_point,
            plane_no=cut_normal,
        )
        pieces.update(
            element
            for element in result["geom"]
            if isinstance(element, bmesh.types.BMFace)
        )
        pieces = {face for face in pieces if face.is_valid}
    return pieces


def _even_cuts(low: float, high: float, metres: float) -> list[float]:
    """Return places of cuts every given number of metres."""
    count = math.ceil((high - low) / metres) - 1
    count = min(MAX_CUTS_PER_AXIS, max(0, count))
    return [low + (i + 1) * metres for i in range(count)]


def subdivide_walls(
    bm: bmesh.types.BMesh,
    faces: Faces,
    world_matrix: Matrix,
    tile_size: tuple[float, float],
    rotation_deg: float = 0.0,
) -> list[FlatPatch]:
    """Cut every flat wall into tiles and select the result.

    Args:
        bm: Mesh of the walls.
        faces: Faces to cut.
        world_matrix: World matrix of the object.
        tile_size: Width and height of a tile in metres.
        rotation_deg: Rotation of the tiles on the wall.

    Returns:
        Walls made of the cut faces. Their anchors are the corners from
        which the tiles were measured.
    """
    tile_width, tile_height = (max(MIN_TILE_METRES, s) for s in tile_size)
    patches = []
    for wall in group_coplanar_faces(faces, world_matrix):
        u_axis, v_axis, _ = compute_face_basis(
            average_world_normal(wall, world_matrix), rotation_deg
        )
        extent = measure_extent(wall, world_matrix, u_axis, v_axis)
        u_limits = (extent.u_min, extent.u_max)
        v_limits = (extent.v_min, extent.v_max)
        pieces = cut_wall(
            bm,
            wall,
            world_matrix,
            u_axis,
            _even_cuts(*u_limits, tile_width),
            u_limits,
        )
        pieces = cut_wall(
            bm,
            pieces,
            world_matrix,
            v_axis,
            _even_cuts(*v_limits, tile_height),
            v_limits,
        )
        anchor = (extent.u_min, extent.v_min)
        patches.append(FlatPatch(list(pieces), u_axis, v_axis, anchor))
    select_only(bm, (face for patch in patches for face in patch.faces))
    return patches
