"""JSON storage for irregular BF2 texture palette / trim sheet regions."""

import json
import os
import re
from typing import Any, Dict, List, Optional, Tuple

FORMAT_VERSION = 1
VALID_ROLES = ("DETAIL", "BASE", "DIRT", "CRACK")
VALID_FIT_MODES = ("FIT", "TRIM_U", "TRIM_V", "TILE_SUBDIVIDE")

# Map variants reuse the layout of the base texture, so they share one region list.
VARIANT_SUFFIXES = ("woodland", "snow", "winter", "desert", "urban", "arid", "night")
ROLE_BY_SUFFIX = {"de": "DETAIL", "c": "BASE", "di": "DIRT", "cr": "CRACK"}


def layout_key(filepath: str) -> str:
    """'.../XP2_usa_01_deb_woodland.dds' -> 'xp2_usa_01_de.dds'."""
    base = os.path.basename((filepath or "").replace("\\", "/")).strip().lower()
    base = re.sub(r"\.\d{3}$", "", base)
    tokens = os.path.splitext(base)[0].split("_")
    while len(tokens) > 1 and tokens[-1] in VARIANT_SUFFIXES:
        tokens.pop()
    tokens[-1] = {"deb": "de", "crb": "cr"}.get(tokens[-1], tokens[-1])  # normal maps
    stem = "_".join(tokens)
    return f"{stem}.dds" if stem else "palette.dds"


def role_from_name(filepath: str) -> str:
    token = os.path.splitext(layout_key(filepath))[0].split("_")[-1]
    return ROLE_BY_SUFFIX.get(token, "DETAIL")


def infer_fit_mode(rect) -> str:
    """Full-width strips tile along U, full-height strips along V, the rest fit."""
    u0, v0, u1, v1 = rect
    if u0 <= 0.02 and u1 >= 0.98 and (v1 - v0) < 0.85:
        return "TRIM_U"
    if v0 <= 0.02 and v1 >= 0.98 and (u1 - u0) < 0.85:
        return "TRIM_V"
    return "FIT"


def default_region_dict(
    name: str,
    bounds: Tuple[float, float, float, float],
    role: str = "DETAIL",
    fit_mode: str = "FIT",
    world_width: float = 2.0,
    world_height: float = 2.0,
    color_hint: Tuple[float, float, float] = (0.75, 0.75, 0.75),
    padding: float = 0.0,
    auto_aspect: bool = True,
) -> Dict[str, Any]:
    u0, v0, u1, v1 = bounds
    if u0 > u1:
        u0, u1 = u1, u0
    if v0 > v1:
        v0, v1 = v1, v0
    return {
        "name": str(name).strip() or "Region",
        "role": role if role in VALID_ROLES else "DETAIL",
        "fit_mode": fit_mode if fit_mode in VALID_FIT_MODES else "FIT",
        "u0": float(u0),
        "v0": float(v0),
        "u1": float(u1),
        "v1": float(v1),
        "world_width": max(0.01, float(world_width)),
        "world_height": max(0.01, float(world_height)),
        "padding": max(0.0, min(0.45, float(padding))),
        "color_hint": [float(c) for c in color_hint[:3]],
        "auto_aspect": bool(auto_aspect),
    }


def sanitize_region_dict(data: Dict[str, Any]) -> Dict[str, Any]:
    color = data.get("color_hint", (0.75, 0.75, 0.75))
    if not isinstance(color, (list, tuple)) or len(color) < 3:
        color = (0.75, 0.75, 0.75)
    return default_region_dict(
        name=data.get("name", "Region"),
        bounds=(
            data.get("u0", 0.0),
            data.get("v0", 0.0),
            data.get("u1", 1.0),
            data.get("v1", 1.0),
        ),
        role=data.get("role", "DETAIL"),
        fit_mode=data.get("fit_mode", "FIT"),
        world_width=data.get("world_width", 2.0),
        world_height=data.get("world_height", 2.0),
        color_hint=(color[0], color[1], color[2]),
        padding=data.get("padding", 0.0),
        auto_aspect=data.get("auto_aspect", True),
    )


def build_palette_payload(texture_key: str, regions: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "version": FORMAT_VERSION,
        "texture": texture_key,
        "regions": [sanitize_region_dict(r) for r in regions],
    }


def save_palette_json(filepath: str, texture_key: str, regions: List[Dict[str, Any]]) -> str:
    """Save a palette's regions to a JSON file."""
    abs_path = os.path.abspath(filepath)
    parent = os.path.dirname(abs_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    payload = build_palette_payload(texture_key, regions)
    with open(abs_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    return abs_path


def load_palette_json(filepath: str) -> Tuple[str, List[Dict[str, Any]]]:
    """Load regions from a JSON file. Returns (texture_key, sanitized_regions)."""
    abs_path = os.path.abspath(filepath)
    with open(abs_path, "r", encoding="utf-8") as fh:
        raw = json.load(fh)

    if isinstance(raw, list):
        texture_key = os.path.splitext(os.path.basename(abs_path))[0].lower()
        regions = [sanitize_region_dict(item) for item in raw if isinstance(item, dict)]
        return texture_key, regions

    if not isinstance(raw, dict):
        raise ValueError("Invalid palette JSON format: expected an object or list.")

    texture_key = str(raw.get("texture", "")).strip().lower()
    raw_regions = raw.get("regions", [])
    if not isinstance(raw_regions, list):
        raise ValueError("Invalid palette JSON format: 'regions' must be a list.")

    regions = [sanitize_region_dict(item) for item in raw_regions if isinstance(item, dict)]
    return texture_key, regions


def resolve_region_bounds_with_padding(
    u0: float, v0: float, u1: float, v1: float, padding: float = 0.0
) -> Tuple[float, float, float, float]:
    """Inset a UV region slightly to avoid mipmap bleeding across neighboring BF2 palette cells."""
    if padding <= 0.0:
        return (u0, v0, u1, v1)
    du = (u1 - u0) * padding
    dv = (v1 - v0) * padding
    return (u0 + du, v0 + dv, u1 - du, v1 - dv)


def sample_average_color_from_image(image, bounds: Tuple[float, float, float, float]) -> Optional[Tuple[float, float, float]]:
    """Sample average RGB color inside a normalized UV rect from a Blender Image."""
    if image is None:
        return None
    w, h = image.size[0], image.size[1]
    if w <= 0 or h <= 0:
        return None

    u0, v0, u1, v1 = bounds
    x0 = max(0, min(w - 1, int(round(u0 * w))))
    x1 = max(x0 + 1, min(w, int(round(u1 * w))))
    y0 = max(0, min(h - 1, int(round(v0 * h))))
    y1 = max(y0 + 1, min(h, int(round(v1 * h))))

    # Sample an evenly spaced grid (up to 8x8) to stay fast on large DDS textures.
    nx = min(8, x1 - x0)
    ny = min(8, y1 - y0)
    pixels = image.pixels
    channels = image.channels if hasattr(image, "channels") else 4
    if channels < 3 or len(pixels) < w * h * channels:
        return None

    r_sum = g_sum = b_sum = 0.0
    count = 0
    for iy in range(ny):
        py = y0 + int((iy + 0.5) * (y1 - y0) / ny)
        row_offset = py * w * channels
        for ix in range(nx):
            px = x0 + int((ix + 0.5) * (x1 - x0) / nx)
            idx = row_offset + px * channels
            r_sum += float(pixels[idx])
            g_sum += float(pixels[idx + 1])
            b_sum += float(pixels[idx + 2])
            count += 1

    if count == 0:
        return None
    return (
        max(0.0, min(1.0, r_sum / count)),
        max(0.0, min(1.0, g_sum / count)),
        max(0.0, min(1.0, b_sum / count)),
    )
