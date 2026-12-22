"""Pixel access, neutral ('empty') texels and texture lookup for BF2 materials."""

import os

import bpy
import numpy as np

from .bf2_compat import STATICMESH_MAP_TYPES, get_texture_key
from .palette_store import layout_key

_NORMAL_MAP_SUFFIXES = ("_b", "_deb", "_crb")
_empty_cache = {}
_visible_cache = {}


def image_pixels(image):
    """(H, W, 4) float array, row 0 at the bottom. None if the image has no data."""
    width, height = image.size
    if not width or not height:
        return None
    channels = image.channels
    buf = np.empty(width * height * channels, dtype=np.float32)
    image.pixels.foreach_get(buf)
    arr = buf.reshape(height, width, channels)
    if channels == 4:
        return arr
    out = np.ones((height, width, 4), dtype=np.float32)
    out[..., : min(3, channels)] = arr[..., : min(3, channels)]
    return out


def use_straight_alpha(image) -> None:
    """With alpha mode 'None' Blender reports alpha 1 everywhere, which hides decal cut-outs."""
    if image.alpha_mode != "STRAIGHT":
        image.alpha_mode = "STRAIGHT"


def find_empty_uv(pixels, map_type):
    """UV of a texel that leaves the wall unchanged, as far from any detail as possible.

    Crack is blended by its alpha, so empty means alpha 0. Dirt multiplies the wall,
    so empty means white.
    """
    if map_type == "Crack":
        mask = pixels[..., 3] <= 0.01
    else:
        mask = pixels[..., :3].min(axis=2) >= 0.98
    if not mask.any():
        return None
    height, width = mask.shape
    table = np.zeros((height + 1, width + 1), dtype=np.int64)
    table[1:, 1:] = mask.cumsum(axis=0).cumsum(axis=1)
    for radius in (48, 32, 16, 8, 4, 2, 1, 0):
        side = 2 * radius + 1
        if side > height or side > width:
            continue
        count = table[side:, side:] - table[:-side, side:] - table[side:, :-side] + table[:-side, :-side]
        ys, xs = np.nonzero(count == side * side)
        if len(ys):
            return (xs[0] + radius + 0.5) / width, (ys[0] + radius + 0.5) / height
    return None


def visible_bounds(image, bounds, role, pixels=None):
    """Part of a tile that shows something: opaque in _cr, not white in _di. None if empty.

    Other textures have no neutral colour, so their tiles are returned unchanged.
    """
    if role not in ("CRACK", "DIRT"):
        return bounds
    key = (image.name, image.alpha_mode, tuple(image.size), role, bounds)
    if key in _visible_cache:
        return _visible_cache[key]
    if pixels is None:
        pixels = image_pixels(image)
        if pixels is None:
            return bounds
    height, width = pixels.shape[:2]
    x0, x1 = max(0, round(bounds[0] * width)), min(width, round(bounds[2] * width))
    y0, y1 = max(0, round(bounds[1] * height)), min(height, round(bounds[3] * height))
    tile = pixels[y0:y1, x0:x1]
    mask = tile[..., 3] > 0.1 if role == "CRACK" else tile[..., :3].min(axis=2) < 0.95
    columns, rows = np.flatnonzero(mask.any(axis=0)), np.flatnonzero(mask.any(axis=1))
    result = None
    if len(columns):
        result = (
            (x0 + int(columns[0])) / width, (y0 + int(rows[0])) / height,
            (x0 + int(columns[-1]) + 1) / width, (y0 + int(rows[-1]) + 1) / height,
        )
    _visible_cache[key] = result
    return result


def forget_visible_bounds():
    """Textures may have been reloaded since the last placement."""
    _visible_cache.clear()


def bf2_addon_key():
    """Module name of the enabled io_scene_bf2 add-on, whatever repository it lives in."""
    for key in bpy.context.preferences.addons.keys():
        if key.rpartition(".")[2] == "io_scene_bf2":
            return key
    return None


def mod_dirs():
    key = bf2_addon_key()
    if key is None:
        return []
    prefs = bpy.context.preferences.addons[key].preferences
    return [p.mod_directory for p in prefs.mod_directories if p.mod_directory]


def material_map_image(material, map_type):
    """Image of exactly this BF2 map; loads it from the mod folder when no node shows it."""
    slot = getattr(material, f"texture_slot_{STATICMESH_MAP_TYPES.index(map_type)}", "")
    if not slot:
        return None
    key = get_texture_key(slot)
    if material.node_tree is not None:
        for node in material.node_tree.nodes:
            if node.type == "TEX_IMAGE" and node.image is not None:
                if key in (get_texture_key(node.image.filepath), get_texture_key(node.image.name)):
                    return node.image
    for root in mod_dirs():
        path = os.path.join(root, slot)
        if os.path.isfile(path):
            return bpy.data.images.load(path, check_existing=True)
    return None


def material_empty_uv(material, map_type):
    """Empty texel of the material's Dirt / Crack texture, or None if it cannot be found."""
    image = material_map_image(material, map_type)
    if image is None:
        return None
    if map_type == "Crack":
        use_straight_alpha(image)
    key = (map_type, image.name, image.filepath, tuple(image.size))
    if key not in _empty_cache:
        pixels = image_pixels(image)
        if pixels is None:
            return None
        _empty_cache[key] = find_empty_uv(pixels, map_type)
    return _empty_cache[key]


def palette_image(context, palette):
    """Colour texture of a palette: the one in the UV editor first, then any loaded one."""
    candidates = [
        area.spaces.active.image
        for area in context.screen.areas
        if area.type == "IMAGE_EDITOR" and area.spaces.active.image is not None
    ]
    images = list(bpy.data.images)
    candidates += [i for i in images if get_texture_key(i.filepath or i.name) == palette.texture_key]
    candidates += images
    for image in candidates:
        name = image.filepath or image.name
        stem = os.path.splitext(get_texture_key(name))[0]
        if stem and layout_key(name) == palette.texture_key and not stem.endswith(_NORMAL_MAP_SUFFIXES):
            return image
    return None
