"""Planar UV projection in world space and BF2 tangent checks."""

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import NamedTuple

import bmesh
from mathutils import Matrix, Vector

from .palette_store import Rect, clamp, inset_rect

Faces = Sequence[bmesh.types.BMFace]

WORLD_UP = Vector((0.0, 0.0, 1.0))
WORLD_RIGHT = Vector((1.0, 0.0, 0.0))

# Cosines of the largest angle between normals of faces kept together.
HORIZONTAL_COSINE = 0.99
COPLANAR_COSINE = 0.996
SAME_SIDE_COSINE = 0.92
ALIGNED_TANGENT_COSINE = 0.985

COPLANAR_DISTANCE = 0.02  # metres
MIN_REPEAT_METRES = 0.01
MIN_SCALE = 0.01
MIN_SPAN = 1e-6


class FlatPatch(NamedTuple):
    """Coplanar faces with the axes and origin of their texture.

    Attributes:
        faces: Faces of the patch.
        u_axis: World direction in which U grows.
        v_axis: World direction in which V grows.
        anchor: Position of a tile corner along both axes, in metres.
    """

    faces: list[bmesh.types.BMFace]
    u_axis: Vector
    v_axis: Vector
    anchor: tuple[float, float]


class Extent(NamedTuple):
    """Range covered by faces along the two texture axes, in metres."""

    u_min: float
    v_min: float
    u_max: float
    v_max: float


@dataclass(frozen=True)
class TileMapping:
    """How a tile is laid on a wall when it keeps its own fit mode.

    Attributes:
        rect: Bounds of the tile on the texture.
        fit_mode: FIT, TRIM_U, TRIM_V or TILE_SUBDIVIDE.
        repeat_size: Metres covered by one repeat along U and V.
        rotation_deg: Rotation of the texture on the wall.
        offset: Shift of the texture, in repeats.
        scale: Size of the texture relative to the repeat size.
        padding: Inset of the tile, see
            :func:`~pr_static_texturer.core.palette_store.inset_rect`.
        texture_aspect: Width of the texture divided by its height. When
            given, the repeat of a strip follows from its thickness, so the
            pattern is never stretched.
    """

    rect: Rect
    fit_mode: str = "FIT"
    repeat_size: tuple[float, float] = (2.0, 2.0)
    rotation_deg: float = 0.0
    offset: tuple[float, float] = (0.0, 0.0)
    scale: tuple[float, float] = (1.0, 1.0)
    padding: float = 0.0
    texture_aspect: float | None = None


class _AxisMapping(NamedTuple):
    """Linear mapping from a world position to one UV coordinate."""

    direction: Vector
    origin: float
    metres: float
    offset: float
    uv_low: float
    uv_length: float
    stays_inside: bool = False

    def coordinate(self, point: Vector) -> float:
        """Return the UV coordinate of a world position."""
        part = (point.dot(self.direction) - self.origin) / self.metres
        part += self.offset
        if self.stays_inside:
            part = clamp(part, 0.0, 1.0)
        return self.uv_low + part * self.uv_length


def normal_to_world(world_matrix: Matrix) -> Matrix:
    """Return the matrix that turns object normals into world normals."""
    return world_matrix.to_3x3().inverted_safe().transposed()


def compute_face_basis(
    normal: Vector, rotation_deg: float = 0.0
) -> tuple[Vector, Vector, Vector]:
    """Return the texture axes of a wall.

    On walls V points up and U to the right of someone looking at the wall.
    On floors and ceilings U follows the world X axis.

    Args:
        normal: World normal of the wall.
        rotation_deg: Rotation of the axes around the normal.

    Returns:
        Right-handed unit vectors: U axis, V axis and normal.
    """
    unit_normal = normal.normalized()
    if unit_normal.length_squared == 0.0:
        unit_normal = WORLD_UP.copy()
    if abs(unit_normal.dot(WORLD_UP)) < HORIZONTAL_COSINE:
        u_axis = WORLD_UP.cross(unit_normal).normalized()
    else:
        along_normal = unit_normal * WORLD_RIGHT.dot(unit_normal)
        u_axis = (WORLD_RIGHT - along_normal).normalized()
    v_axis = unit_normal.cross(u_axis).normalized()

    if abs(rotation_deg) > 1e-6:
        angle = math.radians(rotation_deg)
        cosine, sine = math.cos(angle), math.sin(angle)
        u_axis, v_axis = (
            (u_axis * cosine + v_axis * sine).normalized(),
            (v_axis * cosine - u_axis * sine).normalized(),
        )
    return u_axis, v_axis, unit_normal


def average_world_normal(faces: Faces, world_matrix: Matrix) -> Vector:
    """Return the world normal of faces, weighted by their areas."""
    to_world = normal_to_world(world_matrix)
    total = Vector((0.0, 0.0, 0.0))
    for face in faces:
        total += (to_world @ face.normal).normalized() * face.calc_area()
    if total.length_squared < 1e-12:
        return WORLD_UP.copy()
    return total.normalized()


def measure_extent(
    faces: Faces, world_matrix: Matrix, u_axis: Vector, v_axis: Vector
) -> Extent:
    """Return the range covered by faces along two world directions."""
    points = [
        world_matrix @ loop.vert.co for face in faces for loop in face.loops
    ]
    if not points:
        return Extent(0.0, 0.0, 1.0, 1.0)
    along_u = [point.dot(u_axis) for point in points]
    along_v = [point.dot(v_axis) for point in points]
    return Extent(min(along_u), min(along_v), max(along_u), max(along_v))


def is_collapsed(
    face: bmesh.types.BMFace, uv_layer: bmesh.types.BMLayerItem
) -> bool:
    """Return whether a face is parked on one texel to hide a map.

    New faces have all corners at (0, 0) and do not count.
    """
    first = face.loops[0][uv_layer].uv
    if first.length_squared < 1e-12:
        return False
    return all(
        (loop[uv_layer].uv - first).length_squared < 1e-10
        for loop in face.loops
    )


def collapse_uv(
    faces: Faces,
    uv_layer: bmesh.types.BMLayerItem,
    point: tuple[float, float],
) -> None:
    """Park whole faces on one texel."""
    for face in faces:
        for loop in face.loops:
            loop[uv_layer].uv = point


def copy_uv(
    faces: Faces,
    source: bmesh.types.BMLayerItem,
    target: bmesh.types.BMLayerItem,
) -> None:
    """Copy UVs of faces from one channel to another."""
    for face in faces:
        for loop in face.loops:
            loop[target].uv = loop[source].uv.copy()


def _write_uv(
    faces: Iterable[bmesh.types.BMFace],
    uv_layer: bmesh.types.BMLayerItem,
    world_matrix: Matrix,
    u_mapping: _AxisMapping,
    v_mapping: _AxisMapping,
) -> None:
    for face in faces:
        for loop in face.loops:
            point = world_matrix @ loop.vert.co
            loop[uv_layer].uv = (
                u_mapping.coordinate(point),
                v_mapping.coordinate(point),
            )


def _repeat_metres(
    mapping: TileMapping, rect: Rect, extent: Extent
) -> tuple[float, float]:
    """Return the size of one repeat along U and V."""
    scale_u, scale_v = (max(MIN_SCALE, abs(s)) for s in mapping.scale)
    metres_u = mapping.repeat_size[0] * scale_u
    metres_v = mapping.repeat_size[1] * scale_v
    aspect = mapping.texture_aspect
    if aspect and mapping.fit_mode == "TRIM_U":
        thickness = max(MIN_SPAN, rect[3] - rect[1])
        height = extent.v_max - extent.v_min
        metres_u = height * aspect / thickness * scale_u
    elif aspect and mapping.fit_mode == "TRIM_V":
        thickness = max(MIN_SPAN, rect[2] - rect[0])
        width = extent.u_max - extent.u_min
        metres_v = width / (aspect * thickness) * scale_v
    return max(MIN_REPEAT_METRES, metres_u), max(MIN_REPEAT_METRES, metres_v)


def _cell_origin(
    low: float, high: float, anchor: float | None, metres: float
) -> float:
    """Return the start of the tile repeat that holds the range low..high."""
    if anchor is None:
        return low
    cell = math.floor((0.5 * (low + high) - anchor) / metres)
    return anchor + cell * metres


def project_tile(
    faces: Faces,
    uv_layer: bmesh.types.BMLayerItem,
    world_matrix: Matrix,
    mapping: TileMapping,
    anchor: tuple[float, float] | None = None,
) -> None:
    """Lay a tile on faces that look in roughly the same direction.

    Args:
        faces: Faces to texture, treated as one wall.
        uv_layer: UV channel to write.
        world_matrix: World matrix of the object.
        mapping: Tile and the way it is fitted.
        anchor: Corner of the first tile on a wall that was cut into
            tiles. Used only by the TILE_SUBDIVIDE mode.
    """
    if not faces:
        return
    rect = inset_rect(mapping.rect, mapping.padding)
    u_axis, v_axis, _ = compute_face_basis(
        average_world_normal(faces, world_matrix), mapping.rotation_deg
    )
    extent = measure_extent(faces, world_matrix, u_axis, v_axis)
    metres_u, metres_v = _repeat_metres(mapping, rect, extent)
    offset_u, offset_v = mapping.offset
    uv_width = max(MIN_SPAN, rect[2] - rect[0])
    uv_height = max(MIN_SPAN, rect[3] - rect[1])

    if mapping.fit_mode == "TILE_SUBDIVIDE":
        anchor_u, anchor_v = anchor or (None, None)
        for face in faces:
            cell = measure_extent([face], world_matrix, u_axis, v_axis)
            origin_u = _cell_origin(cell.u_min, cell.u_max, anchor_u, metres_u)
            origin_v = _cell_origin(cell.v_min, cell.v_max, anchor_v, metres_v)
            _write_uv(
                [face],
                uv_layer,
                world_matrix,
                _AxisMapping(
                    u_axis,
                    origin_u,
                    metres_u,
                    offset_u,
                    rect[0],
                    uv_width,
                    stays_inside=True,
                ),
                _AxisMapping(
                    v_axis,
                    origin_v,
                    metres_v,
                    offset_v,
                    rect[1],
                    uv_height,
                    stays_inside=True,
                ),
            )
        return

    if mapping.fit_mode == "TRIM_U":
        u_mapping = _AxisMapping(
            u_axis, extent.u_min, metres_u, offset_u, 0.0, 1.0
        )
    else:
        wall_width = max(MIN_SPAN, extent.u_max - extent.u_min)
        u_mapping = _AxisMapping(
            u_axis, extent.u_min, wall_width, offset_u, rect[0], uv_width
        )
    if mapping.fit_mode == "TRIM_V":
        v_mapping = _AxisMapping(
            v_axis, extent.v_min, metres_v, offset_v, 0.0, 1.0
        )
    else:
        wall_height = max(MIN_SPAN, extent.v_max - extent.v_min)
        v_mapping = _AxisMapping(
            v_axis, extent.v_min, wall_height, offset_v, rect[1], uv_height
        )
    _write_uv(faces, uv_layer, world_matrix, u_mapping, v_mapping)


def apply_swatch(
    faces: Faces,
    uv_layer: bmesh.types.BMLayerItem,
    world_matrix: Matrix,
    rect: Rect,
    mode: str = "CENTER",
    padding: float = 0.0,
) -> None:
    """Give faces a colour from the base texture.

    Args:
        faces: Faces to recolour.
        uv_layer: UV channel of the base texture.
        world_matrix: World matrix of the object.
        rect: Bounds of the colour on the texture.
        mode: CENTER puts whole faces on the middle of the colour, so
            mipmaps never mix it with its neighbours. FIT spreads the
            faces over the colour.
        padding: Inset used by FIT.
    """
    if mode == "CENTER":
        center = (0.5 * (rect[0] + rect[2]), 0.5 * (rect[1] + rect[3]))
        collapse_uv(faces, uv_layer, center)
        return
    mapping = TileMapping(rect, padding=padding)
    for group in group_same_side_faces(faces, world_matrix):
        project_tile(group, uv_layer, world_matrix, mapping)


def group_coplanar_faces(
    faces: Faces, world_matrix: Matrix
) -> list[list[bmesh.types.BMFace]]:
    """Group faces that lie on the same plane."""
    to_world = normal_to_world(world_matrix)
    planes: list[tuple[Vector, float, list[bmesh.types.BMFace]]] = []
    for face in faces:
        normal = (to_world @ face.normal).normalized()
        distance = normal.dot(world_matrix @ face.calc_center_median())
        for plane_normal, plane_distance, members in planes:
            if (
                plane_normal.dot(normal) >= COPLANAR_COSINE
                and abs(plane_distance - distance) <= COPLANAR_DISTANCE
            ):
                members.append(face)
                break
        else:
            planes.append((normal, distance, [face]))
    return [members for _, _, members in planes]


def group_same_side_faces(
    faces: Faces, world_matrix: Matrix
) -> list[list[bmesh.types.BMFace]]:
    """Group faces that look in roughly the same direction."""
    to_world = normal_to_world(world_matrix)
    sides: list[tuple[Vector, list[bmesh.types.BMFace]]] = []
    for face in faces:
        normal = (to_world @ face.normal).normalized()
        for side_normal, members in sides:
            if side_normal.dot(normal) >= SAME_SIDE_COSINE:
                members.append(face)
                break
        else:
            sides.append((normal, [face]))
    return [members for _, members in sides]


class TangentReport(NamedTuple):
    """Number of faces whose cracks are turned against the detail map."""

    mirrored: int
    rotated: int


def _uv_orientation(
    face: bmesh.types.BMFace, uv_layer: bmesh.types.BMLayerItem
) -> tuple[Vector, float] | None:
    """Return the direction of U on a face and the winding of its UVs.

    The triangle with the largest UV area is measured. Returns None for a
    face without UV area.
    """
    corners = [(loop.vert.co, loop[uv_layer].uv) for loop in face.loops]
    origin, origin_uv = corners[0]
    largest = 0.0
    tangent = None
    for (second, second_uv), (third, third_uv) in zip(
        corners[1:], corners[2:], strict=False
    ):
        uv_edge1, uv_edge2 = second_uv - origin_uv, third_uv - origin_uv
        area = uv_edge1.x * uv_edge2.y - uv_edge2.x * uv_edge1.y
        if abs(area) <= abs(largest):
            continue
        largest = area
        edge1, edge2 = second - origin, third - origin
        direction = (edge1 * uv_edge2.y - edge2 * uv_edge1.y) / area
        if direction.length_squared > 1e-12:
            tangent = direction.normalized()
    if tangent is None or abs(largest) < 1e-10:
        return None
    return tangent, math.copysign(1.0, largest)


def check_crack_orientation(
    faces: Faces,
    detail_layer: bmesh.types.BMLayerItem,
    crack_layer: bmesh.types.BMLayerItem,
) -> TangentReport:
    """Count faces with cracks rotated or mirrored against the detail map.

    BF2 builds the tangent space of a StaticMesh from UV1 only, so such
    cracks get wrong light from their normal map.
    """
    mirrored = rotated = 0
    for face in faces:
        detail = _uv_orientation(face, detail_layer)
        crack = _uv_orientation(face, crack_layer)
        if detail is None or crack is None:
            continue
        if detail[1] != crack[1]:
            mirrored += 1
        elif detail[0].dot(crack[0]) < ALIGNED_TANGENT_COSINE:
            rotated += 1
    return TangentReport(mirrored, rotated)
