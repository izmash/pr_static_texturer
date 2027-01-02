"""Pixels, neutral texels and texture lookup for BF2 materials."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import bpy
import numpy as np

from .bf2_compat import (
    STATICMESH_MAP_TYPES,
    get_texture_key,
    is_image_of,
    node_images,
)
from .palette_store import Rect, layout_key

if TYPE_CHECKING:
    from ..properties import PRPaletteEntry

BF2_ADDON_NAME = "io_scene_bf2"
NORMAL_MAP_SUFFIXES = ("_b", "_deb", "_crb")

# Limits between "nothing to see" and "a detail" in the two overlay maps.
EMPTY_CRACK_ALPHA = 0.01
VISIBLE_CRACK_ALPHA = 0.1
EMPTY_DIRT_BRIGHTNESS = 0.98
VISIBLE_DIRT_BRIGHTNESS = 0.95

# Distances in pixels to the nearest detail, tried from the safest one.
EMPTY_SPOT_RADII = (48, 32, 16, 8, 4, 2, 1, 0)

_empty_uv_cache: dict[tuple, tuple[float, float] | None] = {}
_visible_rect_cache: dict[tuple, Rect | None] = {}


def image_pixels(image: bpy.types.Image) -> np.ndarray | None:
    """Return the pixels of an image as a (height, width, 4) float array.

    Row 0 is the bottom one, as Blender stores it. Returns None when the
    image has no data, for example because its file is missing.
    """
    width, height = image.size
    if not width or not height:
        return None
    channels = image.channels
    buffer = np.empty(width * height * channels, dtype=np.float32)
    image.pixels.foreach_get(buffer)
    pixels = buffer.reshape(height, width, channels)
    if channels == 4:
        return pixels
    rgba = np.ones((height, width, 4), dtype=np.float32)
    colors = min(3, channels)
    rgba[..., :colors] = pixels[..., :colors]
    return rgba


def use_straight_alpha(image: bpy.types.Image) -> None:
    """Make Blender report the real alpha of an image.

    With alpha mode *None* it is 1 everywhere, which hides cut-outs.
    """
    if image.alpha_mode != "STRAIGHT":
        image.alpha_mode = "STRAIGHT"


def find_empty_uv(
    pixels: np.ndarray, map_type: str
) -> tuple[float, float] | None:
    """Find a texel that leaves the wall unchanged, far from any detail.

    Crack is blended by its alpha, so empty means transparent. Dirt
    multiplies the wall, so empty means white.

    Args:
        pixels: Array from :func:`image_pixels`.
        map_type: Crack or Dirt.

    Returns:
        UV of the texel, or None when the texture has no empty spot.
    """
    if map_type == "Crack":
        is_empty = pixels[..., 3] <= EMPTY_CRACK_ALPHA
    else:
        is_empty = pixels[..., :3].min(axis=2) >= EMPTY_DIRT_BRIGHTNESS
    if not is_empty.any():
        return None
    height, width = is_empty.shape
    # Summed-area table: the number of empty pixels in any square comes
    # from its four corners.
    table = np.zeros((height + 1, width + 1), dtype=np.int64)
    table[1:, 1:] = is_empty.cumsum(axis=0).cumsum(axis=1)
    for radius in EMPTY_SPOT_RADII:
        side = 2 * radius + 1
        if side > height or side > width:
            continue
        empty_count = (
            table[side:, side:]
            - table[:-side, side:]
            - table[side:, :-side]
            + table[:-side, :-side]
        )
        rows, columns = np.nonzero(empty_count == side * side)
        if len(rows):
            return (
                (columns[0] + radius + 0.5) / width,
                (rows[0] + radius + 0.5) / height,
            )
    return None


def _measure_visible_rect(
    pixels: np.ndarray, rect: Rect, role: str
) -> Rect | None:
    height, width = pixels.shape[:2]
    left, right = max(0, round(rect[0] * width)), round(rect[2] * width)
    bottom, top = max(0, round(rect[1] * height)), round(rect[3] * height)
    tile = pixels[bottom:top, left:right]
    if role == "CRACK":
        is_visible = tile[..., 3] > VISIBLE_CRACK_ALPHA
    else:
        is_visible = tile[..., :3].min(axis=2) < VISIBLE_DIRT_BRIGHTNESS
    columns = np.flatnonzero(is_visible.any(axis=0))
    rows = np.flatnonzero(is_visible.any(axis=1))
    if not len(columns):
        return None
    return (
        (left + int(columns[0])) / width,
        (bottom + int(rows[0])) / height,
        (left + int(columns[-1]) + 1) / width,
        (bottom + int(rows[-1]) + 1) / height,
    )


def visible_bounds(
    image: bpy.types.Image,
    rect: Rect,
    role: str,
    pixels: np.ndarray | None = None,
) -> Rect | None:
    """Return the part of a tile that shows something.

    Only Crack and Dirt have a neutral colour. Tiles of other textures are
    returned unchanged.

    Args:
        image: Texture of the tile.
        rect: Bounds of the tile.
        role: Role of the tile.
        pixels: Pixels of the image, when the caller already has them.

    Returns:
        Trimmed bounds, or None when the tile is empty.
    """
    if role not in ("CRACK", "DIRT"):
        return rect
    key = (image.name, image.alpha_mode, tuple(image.size), role, rect)
    if key not in _visible_rect_cache:
        if pixels is None:
            pixels = image_pixels(image)
        if pixels is None:
            return rect
        _visible_rect_cache[key] = _measure_visible_rect(pixels, rect, role)
    return _visible_rect_cache[key]


def forget_visible_bounds() -> None:
    """Measure tiles again, because textures may have been reloaded."""
    _visible_rect_cache.clear()


def bf2_addon_key() -> str | None:
    """Return the module name of the enabled BF2 add-on.

    The name depends on the repository the add-on was installed from.
    """
    for key in bpy.context.preferences.addons.keys():  # noqa: SIM118
        if key.rpartition(".")[2] == BF2_ADDON_NAME:
            return key
    return None


def mod_dirs() -> list[str]:
    """Return the mod folders set in the preferences of the BF2 add-on."""
    key = bf2_addon_key()
    if key is None:
        return []
    preferences = bpy.context.preferences.addons[key].preferences
    return [
        entry.mod_directory
        for entry in preferences.mod_directories
        if entry.mod_directory
    ]


def material_map_image(
    material: bpy.types.Material, map_type: str
) -> bpy.types.Image | None:
    """Return the image of a BF2 map.

    An image that no node of the material shows is loaded from the mod.
    """
    slot = STATICMESH_MAP_TYPES.index(map_type)
    texture_path = getattr(material, f"texture_slot_{slot}", "")
    if not texture_path:
        return None
    texture_key = get_texture_key(texture_path)
    for image in node_images(material):
        if is_image_of(image, texture_key):
            return image
    for mod_dir in mod_dirs():
        path = os.path.join(mod_dir, texture_path)
        if os.path.isfile(path):
            return bpy.data.images.load(path, check_existing=True)
    return None


def material_empty_uv(
    material: bpy.types.Material, map_type: str
) -> tuple[float, float] | None:
    """Return the UV of an empty texel in the Dirt or Crack map.

    Returns None when the texture is missing or has no empty spot.
    """
    image = material_map_image(material, map_type)
    if image is None:
        return None
    if map_type == "Crack":
        use_straight_alpha(image)
    key = (map_type, image.name, image.filepath, tuple(image.size))
    if key not in _empty_uv_cache:
        pixels = image_pixels(image)
        if pixels is None:
            return None
        _empty_uv_cache[key] = find_empty_uv(pixels, map_type)
    return _empty_uv_cache[key]


def _is_color_map_of(image: bpy.types.Image, texture_key: str) -> bool:
    name = image.filepath or image.name
    stem = os.path.splitext(get_texture_key(name))[0]
    return (
        bool(stem)
        and layout_key(name) == texture_key
        and not stem.endswith(NORMAL_MAP_SUFFIXES)
    )


def palette_image(
    context: bpy.types.Context, palette: PRPaletteEntry
) -> bpy.types.Image | None:
    """Return the colour texture of a palette.

    The texture shown in a UV Editor wins, then the one named exactly like
    the palette, then any of its map variants.
    """
    texture_key = palette.texture_key
    shown = [
        area.spaces.active.image
        for area in context.screen.areas
        if area.type == "IMAGE_EDITOR" and area.spaces.active.image
    ]
    loaded = list(bpy.data.images)
    exact = [
        image
        for image in loaded
        if get_texture_key(image.filepath or image.name) == texture_key
    ]
    for image in (*shown, *exact, *loaded):
        if _is_color_map_of(image, texture_key):
            return image
    return None
