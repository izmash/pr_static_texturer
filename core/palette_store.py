"""Tiles of a texture as plain dictionaries and JSON files.

Rectangles are ``(u0, v0, u1, v1)`` in UV space, with V growing upwards.
"""

import json
import os
import re
from collections.abc import Iterable
from typing import Any

import bpy

Rect = tuple[float, float, float, float]
Color = tuple[float, float, float]

FORMAT_VERSION = 1
VALID_ROLES = ("DETAIL", "BASE", "DIRT", "CRACK")
VALID_FIT_MODES = ("FIT", "TRIM_U", "TRIM_V", "TILE_SUBDIVIDE")
DEFAULT_COLOR = (0.75, 0.75, 0.75)
MAX_PADDING = 0.45

# Map variants have the layout of the base texture, so they share its tiles.
VARIANT_SUFFIXES = (
    "woodland",
    "snow",
    "winter",
    "desert",
    "urban",
    "arid",
    "night",
)
COLOR_MAP_BY_NORMAL_MAP = {"deb": "de", "crb": "cr"}
ROLE_BY_SUFFIX = {"de": "DETAIL", "c": "BASE", "di": "DIRT", "cr": "CRACK"}
FALLBACK_TEXTURE_KEY = "palette.dds"

# A tile this close to both borders of the texture covers its whole span.
BORDER_TOLERANCE = 0.02
MAX_STRIP_THICKNESS = 0.85

_COLOR_SAMPLES_PER_AXIS = 8


def clamp(value: float, low: float, high: float) -> float:
    """Return the value limited to the range low..high."""
    return max(low, min(high, value))


def layout_key(filepath: str) -> str:
    """Return the name shared by all textures with the same tile layout.

    ``XP2_usa_01_deb_woodland.dds`` gives ``xp2_usa_01_de.dds``: map variants
    and normal maps are laid out like the colour texture.
    """
    file_name = (filepath or "").replace("\\", "/").rpartition("/")[2]
    file_name = re.sub(r"\.\d{3}$", "", file_name.strip().lower())
    tokens = os.path.splitext(file_name)[0].split("_")
    while len(tokens) > 1 and tokens[-1] in VARIANT_SUFFIXES:
        tokens.pop()
    tokens[-1] = COLOR_MAP_BY_NORMAL_MAP.get(tokens[-1], tokens[-1])
    stem = "_".join(tokens)
    return f"{stem}.dds" if stem else FALLBACK_TEXTURE_KEY


def role_from_name(filepath: str) -> str:
    """Return the BF2 layer a texture belongs to, judging by its suffix."""
    stem = os.path.splitext(layout_key(filepath))[0]
    return ROLE_BY_SUFFIX.get(stem.rpartition("_")[2], "DETAIL")


def spans_texture(low: float, high: float) -> bool:
    """Return whether a range covers the texture from border to border."""
    return low <= BORDER_TOLERANCE and high >= 1.0 - BORDER_TOLERANCE


def infer_fit_mode(rect: Rect) -> str:
    """Return the fit mode that suits the shape of a tile.

    Full-width strips repeat along U, full-height strips along V and all
    other tiles are fitted to the wall.
    """
    u0, v0, u1, v1 = rect
    if spans_texture(u0, u1) and v1 - v0 < MAX_STRIP_THICKNESS:
        return "TRIM_U"
    if spans_texture(v0, v1) and u1 - u0 < MAX_STRIP_THICKNESS:
        return "TRIM_V"
    return "FIT"


def sanitize_region_dict(data: dict[str, Any]) -> dict[str, Any]:
    """Return a complete tile with every value checked.

    Missing or wrong values are replaced with defaults, so files edited by
    hand or saved by older versions can be read.
    """
    u0, u1 = sorted((float(data.get("u0", 0.0)), float(data.get("u1", 1.0))))
    v0, v1 = sorted((float(data.get("v0", 0.0)), float(data.get("v1", 1.0))))
    role = data.get("role")
    fit_mode = data.get("fit_mode")
    color = data.get("color_hint")
    if not isinstance(color, (list, tuple)) or len(color) < 3:
        color = DEFAULT_COLOR
    return {
        "name": str(data.get("name", "")).strip() or "Region",
        "role": role if role in VALID_ROLES else "DETAIL",
        "fit_mode": fit_mode if fit_mode in VALID_FIT_MODES else "FIT",
        "u0": u0,
        "v0": v0,
        "u1": u1,
        "v1": v1,
        "world_width": max(0.01, float(data.get("world_width", 2.0))),
        "world_height": max(0.01, float(data.get("world_height", 2.0))),
        "padding": clamp(float(data.get("padding", 0.0)), 0.0, MAX_PADDING),
        "color_hint": [float(channel) for channel in color[:3]],
        "auto_aspect": bool(data.get("auto_aspect", True)),
    }


def save_palette_json(
    filepath: str, texture_key: str, regions: Iterable[dict[str, Any]]
) -> str:
    """Write the tiles of a texture to a JSON file.

    Returns:
        Absolute path of the file.
    """
    path = os.path.abspath(filepath)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    payload = {
        "version": FORMAT_VERSION,
        "texture": texture_key,
        "regions": [sanitize_region_dict(region) for region in regions],
    }
    with open(path, "w", encoding="utf-8") as file:
        json.dump(payload, file, indent=2, ensure_ascii=False)
    return path


def load_palette_json(filepath: str) -> tuple[str, list[dict[str, Any]]]:
    """Read the tiles of a texture from a JSON file.

    A file may also hold a bare list of tiles; its name then stands for the
    texture.

    Returns:
        Texture key and checked tiles.

    Raises:
        ValueError: The file does not hold tiles.
    """
    path = os.path.abspath(filepath)
    with open(path, encoding="utf-8") as file:
        content = json.load(file)

    if isinstance(content, list):
        texture_key = os.path.splitext(os.path.basename(path))[0].lower()
        regions = content
    elif isinstance(content, dict):
        texture_key = str(content.get("texture", "")).strip().lower()
        regions = content.get("regions", [])
    else:
        raise ValueError(
            "Invalid palette JSON format: expected an object or list."
        )
    if not isinstance(regions, list):
        raise ValueError(
            "Invalid palette JSON format: 'regions' must be a list."
        )
    return texture_key, [
        sanitize_region_dict(region)
        for region in regions
        if isinstance(region, dict)
    ]


def inset_rect(rect: Rect, padding: float) -> Rect:
    """Shrink a tile by a fraction of its size on every side.

    The inset keeps mipmaps from bleeding colours of neighbouring tiles.
    """
    if padding <= 0.0:
        return rect
    u0, v0, u1, v1 = rect
    inset_u = (u1 - u0) * padding
    inset_v = (v1 - v0) * padding
    return (u0 + inset_u, v0 + inset_v, u1 - inset_u, v1 - inset_v)


def _sample_positions(low: float, high: float, size: int) -> list[int]:
    """Return evenly spaced pixel indices inside a UV range."""
    first = int(clamp(round(low * size), 0, size - 1))
    end = int(clamp(round(high * size), first + 1, size))
    length = end - first
    count = min(_COLOR_SAMPLES_PER_AXIS, length)
    return [first + int((i + 0.5) * length / count) for i in range(count)]


def sample_average_color(image: bpy.types.Image, rect: Rect) -> Color | None:
    """Return the average colour of a tile.

    Only a small grid of pixels is read, which stays fast on large textures.

    Returns:
        Colour with channels in 0..1, or None when the image has no pixels.
    """
    width, height = image.size
    channels = image.channels
    pixels = image.pixels
    if not width or not height or channels < 3:
        return None
    if len(pixels) < width * height * channels:
        return None
    u0, v0, u1, v1 = rect
    starts = [
        (y * width + x) * channels
        for y in _sample_positions(v0, v1, height)
        for x in _sample_positions(u0, u1, width)
    ]
    red, green, blue = (
        clamp(
            sum(float(pixels[start + channel]) for start in starts)
            / len(starts),
            0.0,
            1.0,
        )
        for channel in range(3)
    )
    return red, green, blue
