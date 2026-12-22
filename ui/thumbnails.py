"""Tile thumbnails for picking a detail; Blender keeps no copy of dynamic enum strings."""

import bpy
import bpy.utils.previews
import numpy as np

from ..core.textures import image_pixels, palette_image, visible_bounds

_SIZE = 128
_LIMIT = 600
_previews = None
_items = {}


def _thumbnail(pixels, bounds, role):
    """Tile in its own proportions, centred on dark grey."""
    height, width = pixels.shape[:2]
    u0, v0, u1, v1 = bounds
    x0, y0 = min(width - 1, max(0, round(u0 * width))), min(height - 1, max(0, round(v0 * height)))
    crop = pixels[y0:max(y0 + 1, round(v1 * height)), x0:max(x0 + 1, round(u1 * width))]
    h, w = crop.shape[:2]
    scale = _SIZE / max(w, h)
    tw, th = max(1, int(w * scale)), max(1, int(h * scale))
    xs = np.minimum((np.arange(tw) / scale).astype(int), w - 1)
    ys = np.minimum((np.arange(th) / scale).astype(int), h - 1)
    small = crop[ys][:, xs]
    # Only _cr uses alpha as transparency; on _de it is gloss.
    alpha = small[..., 3:4] if role == "CRACK" else 1.0
    canvas = np.full((_SIZE, _SIZE, 4), (0.18, 0.18, 0.18, 1.0), np.float32)
    ox, oy = (_SIZE - tw) // 2, (_SIZE - th) // 2
    canvas[oy:oy + th, ox:ox + tw, :3] = small[..., :3] * alpha + 0.18 * (1.0 - alpha)
    return canvas.ravel()


def tile_items(palette, context):
    """Enum items (one per tile, value = tile index) of a palette."""
    image = palette_image(context, palette) if context is not None and context.screen else None
    if len(_previews) > _LIMIT:
        _previews.clear()
    pixels = None
    items = []
    for index, region in enumerate(palette.regions):
        icon = 0
        if image is not None and image.size[0]:
            key = f"{image.name}|{image.alpha_mode}|{region.role}|{region.bounds()}"
            if key not in _previews:
                pixels = image_pixels(image) if pixels is None else pixels
                if pixels is not None:
                    bounds = visible_bounds(image, region.bounds(), region.role, pixels) or region.bounds()
                    preview = _previews.new(key)
                    preview.image_size = (_SIZE, _SIZE)
                    preview.image_pixels_float.foreach_set(_thumbnail(pixels, bounds, region.role))
            icon = _previews[key].icon_id if key in _previews else 0
        items.append((str(index), region.name, region.name, icon, index))
    _items[palette.texture_key] = items
    return items


def register():
    global _previews
    _previews = bpy.utils.previews.new()


def unregister():
    global _previews
    _items.clear()
    if _previews is not None:
        bpy.utils.previews.remove(_previews)
        _previews = None
