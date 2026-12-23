"""Details placed as separate objects: a cut-out plane or a patch copied from the wall."""

import importlib
import os
from pathlib import Path

import bmesh
import bpy
from mathutils import Matrix, Vector

from .bf2_compat import LIGHTMAP_UV_NAME, ensure_uv_layer_bm, get_texture_key, inspect_bf2_material
from .i18n import _t
from .palette_store import layout_key
from .textures import bf2_addon_key, image_pixels, mod_dirs, use_straight_alpha

MAP_BY_ROLE = {"DIRT": "Dirt", "CRACK": "Crack"}


class DecalError(Exception):
    """Placement is impossible; the message is shown to the user."""


def detail_size(image, bounds, px_per_m):
    """Size in metres of a texture rectangle at the given texel density."""
    u0, v0, u1, v1 = bounds
    return (
        max(0.01, (u1 - u0) * image.size[0] / px_per_m),
        max(0.01, (v1 - v0) * image.size[1] / px_per_m),
    )


def uses_patch(mode, role):
    """Dirt has no alpha and multiplies the wall, so on its own plane it is a white box."""
    if role not in MAP_BY_ROLE:
        return False
    return mode == "PATCH" or (mode == "AUTO" and role == "DIRT")


def is_collapsed(face, uv_layer):
    """True for faces parked on one texel (new faces sit at 0,0 and do not count)."""
    first = face.loops[0][uv_layer].uv
    if first.length_squared < 1e-12:
        return False
    return all((loop[uv_layer].uv - first).length_squared < 1e-10 for loop in face.loops)


def is_detail(obj):
    """Placed detail that is still its own object (joining it with a wall changes the count)."""
    return obj.type == "MESH" and obj.get("prst_detail") == len(obj.data.polygons)


def surface_under_ray(context, origin, direction):
    """(location, normal, object, details in front) of the first surface that is no detail."""
    depsgraph = context.evaluated_depsgraph_get()
    details = []
    for _ in range(64):
        hit, location, normal, _index, obj, _matrix = context.scene.ray_cast(depsgraph, origin, direction)
        if not hit:
            return None
        if not is_detail(obj.original):
            if normal.dot(direction) > 0.0:
                normal = -normal
            near = {name for name, point in details if abs((point - location).dot(normal)) < 0.1}
            return location, normal, obj.original, len(near)
        details.append((obj.name, location.copy()))
        origin = location + direction * 1e-4
    return None


def _needs_alpha_test(image, bounds, role):
    if role == "CRACK":
        return True
    if role != "BASE":  # alpha of _de is gloss, _di has none
        return False
    pixels = image_pixels(image)
    if pixels is None:
        return False
    height, width = pixels.shape[:2]
    u0, v0, u1, v1 = bounds
    alpha = pixels[int(v0 * height):max(int(v0 * height) + 1, int(v1 * height)),
                   int(u0 * width):max(int(u0 * width) + 1, int(u1 * width)), 3]
    return bool((alpha < 0.05).mean() > 0.02 and (alpha > 0.9).mean() > 0.02)


def _mod_relative(path):
    for root in mod_dirs():
        try:
            return Path(path).relative_to(Path(root)).as_posix().lower()
        except ValueError:
            continue
    return ""


def _preview_nodes(material, image, alpha_test):
    """Plain node setup for work without io_scene_bf2."""
    material.use_nodes = True
    tree = material.node_tree
    shader = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
    texture = tree.nodes.new("ShaderNodeTexImage")
    texture.image = image
    tree.links.new(texture.outputs["Color"], shader.inputs["Base Color"])
    if alpha_test:
        tree.links.new(texture.outputs["Alpha"], shader.inputs["Alpha"])


def plane_material(image, alpha_test):
    """One shared 'Base' material per texture, so many planes stay one draw call."""
    path = os.path.normpath(bpy.path.abspath(image.filepath)) if image.filepath else ""
    key = f"{(path or image.name).lower()}|{'TEST' if alpha_test else 'NONE'}"
    for material in bpy.data.materials:
        if material.get("prst_plane") == key:
            return material
    stem = os.path.splitext(get_texture_key(image.filepath or image.name))[0]
    material = bpy.data.materials.new(f"{stem}_plane")
    material["prst_plane"] = key
    addon, slot = bf2_addon_key(), _mod_relative(path)
    old_alpha = image.alpha_mode
    if addon and slot:
        material.is_bf2_material = True
        material.bf2_shader = "STATICMESH"
        material.bf2_alpha_mode = "ALPHA_TEST" if alpha_test else "NONE"
        material.texture_slot_0 = slot
        setup = importlib.import_module(f"{addon}.core.material").setup_material
        setup(material, texture_paths=mod_dirs())
    else:
        _preview_nodes(material, image, alpha_test)
    if alpha_test:
        use_straight_alpha(image)
    elif image.alpha_mode != old_alpha:  # the wall may still need alpha as gloss
        image.alpha_mode = old_alpha
    return material


def _frame(center, axes):
    u, v, n = axes
    matrix = Matrix((u, v, n)).transposed().to_4x4()
    matrix.translation = center
    return matrix


def _link(context, name, mesh, matrix, source):
    obj = bpy.data.objects.new(name, mesh)
    obj["prst_detail"] = len(mesh.polygons)
    obj.matrix_world = matrix
    collection = source.users_collection[0] if source and source.users_collection else context.collection
    collection.objects.link(obj)
    for other in context.selected_objects:
        other.select_set(False)
    obj.select_set(True)
    context.view_layer.objects.active = obj
    return obj


def make_plane(context, source, image, region, bounds, center, axes, size, offset):
    """Quad with its own material, facing along axes[2]."""
    u0, v0, u1, v1 = bounds
    x, y = size[0] / 2, size[1] / 2
    material = plane_material(image, _needs_alpha_test(image, bounds, region.role))
    mesh = bpy.data.meshes.new(region.name)
    mesh.from_pydata([(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)], [], [(0, 1, 2, 3)])
    layer = mesh.uv_layers.new(name="UV0")
    for loop, uv in zip(layer.data, ((u0, v0), (u1, v0), (u1, v1), (u0, v1))):
        loop.uv = uv
    mesh.materials.append(material)
    mesh.update()
    return _link(context, region.name, mesh, _frame(center + axes[2] * offset, axes), source)


def make_patch(context, source, texture_key, region, bounds, center, axes, size, offset):
    """Copy of the wall under the detail, with only the Dirt / Crack UV replaced.

    Returns (object, covers_dirt): covers_dirt tells that the wall had its own dirt there.
    """
    map_type = MAP_BY_ROLE[region.role]
    channels = {}
    for index, slot in enumerate(source.material_slots):
        info = inspect_bf2_material(slot.material)
        if info and layout_key(info.maps.get(map_type, "")) == texture_key and map_type in info.maps:
            channels[index] = info.channel_for(map_type)
    if not channels:
        raise DecalError(
            _t(
                "Materiał obiektu '{0}' nie ma {1} w slocie {2}. Ustaw ją w BF2 Material, bo {3} działa "
                "tylko razem z teksturą ściany."
            ).format(source.name, texture_key, map_type, map_type)
        )

    normal = axes[2]
    bm = bmesh.new()
    try:
        bm.from_object(source, context.evaluated_depsgraph_get())
        world = source.matrix_world
        bm.transform(world)
        if world.determinant() < 0:
            bmesh.ops.reverse_faces(bm, faces=bm.faces[:])
        bm.normal_update()
        plane = normal.dot(center)
        other = [
            f for f in bm.faces
            if f.material_index not in channels
            or f.normal.dot(normal) < 0.996
            or abs(normal.dot(f.calc_center_median()) - plane) > 0.02
        ]
        bmesh.ops.delete(bm, geom=other, context="FACES")
        for axis, half in ((axes[0], size[0] / 2), (axes[1], size[1] / 2)):
            for sign in (1.0, -1.0):
                bmesh.ops.bisect_plane(
                    bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-5,
                    plane_co=center + axis * (sign * half), plane_no=axis * sign, clear_outer=True,
                )
        if not bm.faces:
            raise DecalError(_t("Pod detalem nie ma płaskiej ściany z pasującym materiałem."))

        u0, v0, u1, v1 = bounds
        covers_dirt = False
        for channel in set(channels.values()):  # adding a layer invalidates earlier handles
            ensure_uv_layer_bm(bm, channel)
        layers = {c: ensure_uv_layer_bm(bm, c) for c in set(channels.values())}
        for face in bm.faces:
            layer = layers[channels[face.material_index]]
            covers_dirt |= map_type == "Dirt" and not is_collapsed(face, layer)
            face.smooth = False
            for loop in face.loops:
                local = loop.vert.co - center
                s = local.dot(axes[0]) / size[0] + 0.5
                t = local.dot(axes[1]) / size[1] + 0.5
                loop[layer].uv = (u0 + s * (u1 - u0), v0 + t * (v1 - v0))
        lightmap = bm.loops.layers.uv.get(LIGHTMAP_UV_NAME)
        if lightmap is not None:  # a new object needs its own lightmap layout
            bm.loops.layers.uv.remove(lightmap)

        used = sorted({f.material_index for f in bm.faces})
        for face in bm.faces:
            face.material_index = used.index(face.material_index)
        frame = _frame(center + normal * offset, axes)
        bm.transform(frame.inverted() @ Matrix.Translation(normal * offset))
        mesh = bpy.data.meshes.new(region.name)
        bm.to_mesh(mesh)
    finally:
        bm.free()
    custom = mesh.attributes.get("custom_normal")
    if custom is not None:
        mesh.attributes.remove(custom)
    for index in used:
        mesh.materials.append(source.material_slots[index].material)
    mesh.update()
    return _link(context, region.name, mesh, frame, source), covers_dirt


def corners(center, axes, size, offset):
    """World corners in the order of the UVs (u0,v0) (u1,v0) (u1,v1) (u0,v1)."""
    base = Vector(center) + axes[2] * offset
    x, y = axes[0] * (size[0] / 2), axes[1] * (size[1] / 2)
    return [base - x - y, base + x - y, base + x + y, base - x + y]
