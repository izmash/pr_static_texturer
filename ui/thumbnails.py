"""Thumbnails of tiles for the lists and the detail picker."""

import bpy
import bpy.utils.previews
import numpy as np

from ..core.palette_store import Rect
from ..core.textures import image_pixels, palette_image, visible_bounds
from ..properties import PRPaletteEntry, PRPaletteRegion

THUMBNAIL_PIXELS = 128
MAX_THUMBNAILS = 600
BACKGROUND_GREY = 0.18

_previews: bpy.utils.previews.ImagePreviewCollection | None = None

# Blender keeps no copy of the strings of dynamic enum items, so the lists
# given to it must stay alive here.
_items_by_texture: dict[str, list[tuple]] = {}


def _crop(pixels: np.ndarray, rect: Rect) -> np.ndarray:
    """Return the pixels of a tile, at least one in each direction."""
    height, width = pixels.shape[:2]
    left = min(width - 1, max(0, round(rect[0] * width)))
    bottom = min(height - 1, max(0, round(rect[1] * height)))
    right = max(left + 1, round(rect[2] * width))
    top = max(bottom + 1, round(rect[3] * height))
    return pixels[bottom:top, left:right]


def _render_thumbnail(pixels: np.ndarray, rect: Rect, role: str) -> np.ndarray:
    """Return a tile in its own proportions, centred on dark grey."""
    tile = _crop(pixels, rect)
    tile_height, tile_width = tile.shape[:2]
    scale = THUMBNAIL_PIXELS / max(tile_width, tile_height)
    width = max(1, int(tile_width * scale))
    height = max(1, int(tile_height * scale))
    columns = (np.arange(width) / scale).astype(int)
    rows = (np.arange(height) / scale).astype(int)
    small = tile[np.minimum(rows, tile_height - 1)]
    small = small[:, np.minimum(columns, tile_width - 1)]

    # Only _cr uses alpha as transparency; on _de it is gloss.
    alpha = small[..., 3:4] if role == "CRACK" else 1.0
    canvas = np.full(
        (THUMBNAIL_PIXELS, THUMBNAIL_PIXELS, 4), BACKGROUND_GREY, np.float32
    )
    canvas[..., 3] = 1.0
    left = (THUMBNAIL_PIXELS - width) // 2
    bottom = (THUMBNAIL_PIXELS - height) // 2
    canvas[bottom : bottom + height, left : left + width, :3] = small[
        ..., :3
    ] * alpha + BACKGROUND_GREY * (1.0 - alpha)
    return canvas.ravel()


def tile_icon(image: bpy.types.Image | None, region: PRPaletteRegion) -> int:
    """Return the icon number of a tile, 0 when its texture is missing."""
    if image is None or not image.size[0]:
        return 0
    rect = region.bounds()
    key = f"{image.name}|{image.alpha_mode}|{region.role}|{rect}"
    if key not in _previews:
        pixels = image_pixels(image)
        if pixels is None:
            return 0
        visible = visible_bounds(image, rect, region.role, pixels)
        preview = _previews.new(key)
        preview.image_size = (THUMBNAIL_PIXELS, THUMBNAIL_PIXELS)
        preview.image_pixels_float.foreach_set(
            _render_thumbnail(pixels, visible or rect, region.role)
        )
    return _previews[key].icon_id


def tile_items(
    palette: PRPaletteEntry, context: bpy.types.Context | None
) -> list[tuple]:
    """Return enum items with the tiles of a palette.

    The value of an item is the index of its tile.
    """
    image = None
    if context is not None and context.screen:
        image = palette_image(context, palette)
    if len(_previews) > MAX_THUMBNAILS:
        _previews.clear()
    items = [
        (str(index), region.name, region.name, tile_icon(image, region), index)
        for index, region in enumerate(palette.regions)
    ]
    # An open menu still points at the strings of the previous list, so the
    # list is replaced only when something really changes.
    previous = _items_by_texture.get(palette.texture_key)
    if previous == items:
        return previous
    _items_by_texture[palette.texture_key] = items
    return items


def register() -> None:
    """Create the thumbnail storage."""
    global _previews
    _previews = bpy.utils.previews.new()


def unregister() -> None:
    """Free all thumbnails."""
    global _previews
    _items_by_texture.clear()
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None
