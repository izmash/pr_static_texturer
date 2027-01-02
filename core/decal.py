"""Details placed as separate objects.

A detail is either a cut-out plane with its own material or a patch copied
from the wall, on which only the Dirt or Crack UVs are replaced.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple

import bmesh
import bpy
from mathutils import Matrix, Vector

from .bf2_compat import (
    LIGHTMAP_UV_NAME,
    ensure_uv_layer,
    get_texture_key,
    inspect_bf2_material,
)
from .i18n import translate
from .palette_store import Rect, layout_key
from .textures import (
    bf2_addon_key,
    image_pixels,
    mod_dirs,
    use_straight_alpha,
)
from .uv_math import COPLANAR_COSINE, COPLANAR_DISTANCE, is_collapsed

if TYPE_CHECKING:
    from ..properties import PRPaletteRegion

MAP_BY_ROLE = {"DIRT": "Dirt", "CRACK": "Crack"}

MIN_DETAIL_METRES = 0.01
MAX_STACKED_DETAILS = 64
STACK_DISTANCE = 0.1  # details closer than this to a wall lie on it
RAY_STEP = 1e-4

# An image needs an alpha test when both kinds of texels are common enough.
TRANSPARENT_ALPHA = 0.05
OPAQUE_ALPHA = 0.9
MIN_ALPHA_SHARE = 0.02

# Names of custom properties saved with objects and materials.
DETAIL_PROPERTY = "prst_detail"
PLANE_PROPERTY = "prst_plane"


class DecalError(Exception):
    """A detail cannot be placed; the message is shown to the user."""


class Placement(NamedTuple):
    """Where a detail goes in the world.

    Attributes:
        center: Middle of the detail on the wall.
        axes: U axis, V axis and normal of the wall.
        size: Width and height in metres.
        offset: Distance from the wall, so the detail does not flicker.
    """

    center: Vector
    axes: tuple[Vector, Vector, Vector]
    size: tuple[float, float]
    offset: float

    def frame(self) -> Matrix:
        """Return the world matrix of an object put there."""
        matrix = Matrix(self.axes).transposed().to_4x4()
        matrix.translation = self.center + self.axes[2] * self.offset
        return matrix

    def corners(self) -> list[Vector]:
        """Return world corners, counter-clockwise from the lower left."""
        base = Vector(self.center) + self.axes[2] * self.offset
        half_u = self.axes[0] * (self.size[0] / 2)
        half_v = self.axes[1] * (self.size[1] / 2)
        return [
            base - half_u - half_v,
            base + half_u - half_v,
            base + half_u + half_v,
            base - half_u + half_v,
        ]


class SurfaceHit(NamedTuple):
    """Wall found under the mouse.

    Attributes:
        location: World position of the hit.
        normal: World normal turned towards the viewer.
        obj: Object with the wall.
        details_above: Number of details already lying on that spot.
    """

    location: Vector
    normal: Vector
    obj: bpy.types.Object
    details_above: int


class WallPatch(NamedTuple):
    """Result of :func:`make_patch`.

    Attributes:
        obj: The new object.
        covers_dirt: The wall had its own dirt there, so the edge of the
            patch may be visible.
    """

    obj: bpy.types.Object
    covers_dirt: bool


def rect_corners(rect: Rect) -> tuple[tuple[float, float], ...]:
    """Return UV corners in the order of :meth:`Placement.corners`."""
    u0, v0, u1, v1 = rect
    return (u0, v0), (u1, v0), (u1, v1), (u0, v1)


def detail_size(
    image: bpy.types.Image, rect: Rect, pixels_per_metre: float
) -> tuple[float, float]:
    """Return the size in metres of a part of a texture."""
    width = (rect[2] - rect[0]) * image.size[0] / pixels_per_metre
    height = (rect[3] - rect[1]) * image.size[1] / pixels_per_metre
    return max(MIN_DETAIL_METRES, width), max(MIN_DETAIL_METRES, height)


def uses_patch(mode: str, role: str) -> bool:
    """Return whether a detail should be a patch copied from the wall.

    Dirt has no alpha and multiplies the wall, so on a plane of its own it
    would be a white box.

    Args:
        mode: Choice of the user: AUTO, PLANE or PATCH.
        role: Role of the tile.
    """
    if role not in MAP_BY_ROLE:
        return False
    return mode == "PATCH" or (mode == "AUTO" and role == "DIRT")


def is_detail(obj: bpy.types.Object) -> bool:
    """Return whether an object is a placed detail and nothing more.

    Joining a detail with a wall changes the number of faces, and the
    result counts as a wall again.
    """
    return obj.type == "MESH" and obj.get(DETAIL_PROPERTY) == len(
        obj.data.polygons
    )


def surface_under_ray(
    context: bpy.types.Context, origin: Vector, direction: Vector
) -> SurfaceHit | None:
    """Return the first surface on a ray that is not a placed detail."""
    depsgraph = context.evaluated_depsgraph_get()
    details = []
    for _ in range(MAX_STACKED_DETAILS):
        is_hit, location, normal, _, obj, _ = context.scene.ray_cast(
            depsgraph, origin, direction
        )
        if not is_hit:
            return None
        if is_detail(obj.original):
            details.append((obj.name, location.copy()))
            origin = location + direction * RAY_STEP
            continue
        if normal.dot(direction) > 0.0:
            normal = -normal
        details_above = {
            name
            for name, point in details
            if abs((point - location).dot(normal)) < STACK_DISTANCE
        }
        return SurfaceHit(location, normal, obj.original, len(details_above))
    return None


def _needs_alpha_test(image: bpy.types.Image, rect: Rect, role: str) -> bool:
    if role == "CRACK":
        return True
    if role != "BASE":  # alpha of _de is gloss and _di has none
        return False
    pixels = image_pixels(image)
    if pixels is None:
        return False
    height, width = pixels.shape[:2]
    left, bottom = int(rect[0] * width), int(rect[1] * height)
    right = max(left + 1, int(rect[2] * width))
    top = max(bottom + 1, int(rect[3] * height))
    alpha = pixels[bottom:top, left:right, 3]
    transparent_share = (alpha < TRANSPARENT_ALPHA).mean()
    opaque_share = (alpha > OPAQUE_ALPHA).mean()
    return bool(min(transparent_share, opaque_share) > MIN_ALPHA_SHARE)


def _path_in_mod(path: str) -> str:
    """Return a path relative to its mod folder, or an empty string."""
    for mod_dir in mod_dirs():
        try:
            return Path(path).relative_to(mod_dir).as_posix().lower()
        except ValueError:
            continue
    return ""


def _add_preview_nodes(
    material: bpy.types.Material,
    image: bpy.types.Image,
    has_alpha_test: bool,
) -> None:
    """Show an image on a material without the help of the BF2 add-on."""
    material.use_nodes = True
    tree = material.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    texture = tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    links = tree.links
    links.new(texture.outputs["Color"], shader.inputs["Base Color"])
    if has_alpha_test:
        links.new(texture.outputs["Alpha"], shader.inputs["Alpha"])


def _set_up_bf2_material(
    material: bpy.types.Material,
    addon_key: str,
    texture_path: str,
    has_alpha_test: bool,
) -> None:
    material.is_bf2_material = True
    material.bf2_shader = "STATICMESH"
    material.bf2_alpha_mode = "ALPHA_TEST" if has_alpha_test else "NONE"
    material.texture_slot_0 = texture_path
    bf2_material = importlib.import_module(f"{addon_key}.core.material")
    bf2_material.setup_material(material, texture_paths=mod_dirs())


def plane_material(
    image: bpy.types.Image, has_alpha_test: bool
) -> bpy.types.Material:
    """Return the Base material of planes made from a texture.

    All planes share one material per texture, so they stay one draw call.
    """
    path = ""
    if image.filepath:
        path = os.path.normpath(bpy.path.abspath(image.filepath))
    alpha_name = "TEST" if has_alpha_test else "NONE"
    key = f"{(path or image.name).lower()}|{alpha_name}"
    for material in bpy.data.materials:
        if material.get(PLANE_PROPERTY) == key:
            return material

    file_name = get_texture_key(image.filepath or image.name)
    stem = os.path.splitext(file_name)[0]
    material = bpy.data.materials.new(f"{stem}_plane")
    material[PLANE_PROPERTY] = key
    addon_key, path_in_mod = bf2_addon_key(), _path_in_mod(path)
    previous_alpha_mode = image.alpha_mode
    if addon_key and path_in_mod:
        _set_up_bf2_material(material, addon_key, path_in_mod, has_alpha_test)
    else:
        _add_preview_nodes(material, image, has_alpha_test)
    if has_alpha_test:
        use_straight_alpha(image)
    elif image.alpha_mode != previous_alpha_mode:
        # The BF2 add-on changed it, but a wall may need alpha as gloss.
        image.alpha_mode = previous_alpha_mode
    return material


def _add_detail_object(
    context: bpy.types.Context,
    name: str,
    mesh: bpy.types.Mesh,
    matrix: Matrix,
    wall: bpy.types.Object | None,
) -> bpy.types.Object:
    """Put a detail next to its wall in the scene and make it active."""
    obj = bpy.data.objects.new(name, mesh)
    obj[DETAIL_PROPERTY] = len(mesh.polygons)
    obj.matrix_world = matrix
    collection = context.collection
    if wall is not None and wall.users_collection:
        collection = wall.users_collection[0]
    collection.objects.link(obj)
    for other in context.selected_objects:
        other.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


def make_plane(
    context: bpy.types.Context,
    wall: bpy.types.Object | None,
    image: bpy.types.Image,
    region: PRPaletteRegion,
    rect: Rect,
    placement: Placement,
) -> bpy.types.Object:
    """Create a detail as a plane with its own material.

    Args:
        context: Current context.
        wall: Object the detail lies on.
        image: Texture of the detail.
        region: Tile of the detail.
        rect: Visible part of the tile.
        placement: Where the detail goes.
    """
    material = plane_material(
        image, _needs_alpha_test(image, rect, region.role)
    )
    x, y = placement.size[0] / 2, placement.size[1] / 2
    mesh = bpy.data.meshes.new(region.name)
    mesh.from_pydata(
        [(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)], [], [(0, 1, 2, 3)]
    )
    uv_layer = mesh.uv_layers.new(name="UV0")
    for loop, uv in zip(uv_layer.data, rect_corners(rect), strict=True):
        loop.uv = uv
    mesh.materials.append(material)
    mesh.update()
    return _add_detail_object(
        context, region.name, mesh, placement.frame(), wall
    )


def _channels_by_slot(
    wall: bpy.types.Object, map_type: str, texture_key: str
) -> dict[int, int]:
    """Return UV channels of a map for the slots that use the texture."""
    channels = {}
    for index, slot in enumerate(wall.material_slots):
        info = inspect_bf2_material(slot.material)
        if info is None or map_type not in info.maps:
            continue
        if layout_key(info.maps[map_type]) == texture_key:
            channels[index] = info.channel_for(map_type)
    if not channels:
        raise DecalError(
            translate(
                "Materiał obiektu '{0}' nie ma {1} w slocie {2}. Ustaw ją w "
                "BF2 Material, bo {3} działa tylko razem z teksturą ściany."
            ).format(wall.name, texture_key, map_type, map_type)
        )
    return channels


def _load_world_mesh(
    context: bpy.types.Context, bm: bmesh.types.BMesh, obj: bpy.types.Object
) -> None:
    """Load the evaluated mesh of an object in world coordinates."""
    bm.from_object(obj, context.evaluated_depsgraph_get())
    bm.transform(obj.matrix_world)
    if obj.matrix_world.determinant() < 0:  # a mirrored object
        bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
    bm.normal_update()


def _crop_to_placement(
    bm: bmesh.types.BMesh, slots: dict[int, int], placement: Placement
) -> None:
    """Leave only the piece of wall that the detail covers."""
    u_axis, v_axis, normal = placement.axes
    center = placement.center
    plane_distance = normal.dot(center)
    other_faces = [
        face
        for face in bm.faces
        if face.material_index not in slots
        or face.normal.dot(normal) < COPLANAR_COSINE
        or abs(normal.dot(face.calc_center_median()) - plane_distance)
        > COPLANAR_DISTANCE
    ]
    bmesh.ops.delete(bm, geom=other_faces, context="FACES")
    for axis, length in zip((u_axis, v_axis), placement.size, strict=True):
        for outwards in (axis, -axis):
            bmesh.ops.bisect_plane(
                bm,
                geom=[*bm.verts, *bm.edges, *bm.faces],
                dist=1e-5,
                plane_co=center + outwards * (length / 2),
                plane_no=outwards,
                clear_outer=True,
            )
    if not bm.faces:
        raise DecalError(
            translate(
                "Pod detalem nie ma płaskiej ściany z pasującym materiałem."
            )
        )


def _write_detail_uv(
    bm: bmesh.types.BMesh,
    channels: dict[int, int],
    rect: Rect,
    placement: Placement,
) -> bool:
    """Put the detail on the patch.

    Returns:
        Whether the patch showed its own overlay before.
    """
    used_channels = set(channels.values())
    for channel in used_channels:  # new layers invalidate earlier handles
        ensure_uv_layer(bm, channel)
    layers = {
        channel: ensure_uv_layer(bm, channel) for channel in used_channels
    }
    u_axis, v_axis, _ = placement.axes
    width, height = placement.size
    u0, v0, u1, v1 = rect
    was_visible = False
    for face in bm.faces:
        uv_layer = layers[channels[face.material_index]]
        was_visible |= not is_collapsed(face, uv_layer)
        face.smooth = False
        for loop in face.loops:
            from_center = loop.vert.co - placement.center
            part_u = from_center.dot(u_axis) / width + 0.5
            part_v = from_center.dot(v_axis) / height + 0.5
            loop[uv_layer].uv = (
                u0 + part_u * (u1 - u0),
                v0 + part_v * (v1 - v0),
            )
    return was_visible


def _keep_used_slots(bm: bmesh.types.BMesh) -> list[int]:
    """Renumber material slots without gaps and return the old numbers."""
    used = sorted({face.material_index for face in bm.faces})
    for face in bm.faces:
        face.material_index = used.index(face.material_index)
    return used


def make_patch(
    context: bpy.types.Context,
    wall: bpy.types.Object,
    texture_key: str,
    region: PRPaletteRegion,
    rect: Rect,
    placement: Placement,
) -> WallPatch:
    """Create a detail as a copy of the wall with a new Dirt or Crack.

    Args:
        context: Current context.
        wall: Object the detail lies on.
        texture_key: Texture of the detail.
        region: Tile of the detail, with the role DIRT or CRACK.
        rect: Visible part of the tile.
        placement: Where the detail goes.

    Raises:
        DecalError: The wall does not use the texture or is not flat there.
    """
    map_type = MAP_BY_ROLE[region.role]
    channels = _channels_by_slot(wall, map_type, texture_key)
    frame = placement.frame()
    bm = bmesh.new()
    try:
        _load_world_mesh(context, bm, wall)
        _crop_to_placement(bm, channels, placement)
        was_visible = _write_detail_uv(bm, channels, rect, placement)
        lightmap = bm.loops.layers.uv.get(LIGHTMAP_UV_NAME)
        if lightmap is not None:  # a new object needs its own layout
            bm.loops.layers.uv.remove(lightmap)
        used_slots = _keep_used_slots(bm)
        shift = Matrix.Translation(placement.axes[2] * placement.offset)
        bm.transform(frame.inverted() @ shift)
        mesh = bpy.data.meshes.new(region.name)
        bm.to_mesh(mesh)
    finally:
        bm.free()
    custom_normals = mesh.attributes.get("custom_normal")
    if custom_normals is not None:
        mesh.attributes.remove(custom_normals)
    for index in used_slots:
        mesh.materials.append(wall.material_slots[index].material)
    mesh.update()
    obj = _add_detail_object(context, region.name, mesh, frame, wall)
    return WallPatch(obj, was_visible and map_type == "Dirt")
