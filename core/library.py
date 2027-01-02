"""Tile library: one JSON file per texture, shared by all .blend files.

A *palette* holds the tiles of one texture inside a scene. The library keeps
the same tiles on disk, so every scene that uses the texture gets them.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

import bpy

from .palette_store import layout_key, load_palette_json, save_palette_json

if TYPE_CHECKING:
    from ..properties import PRPaletteEntry, PRStaticTexturerSettings

SAVE_DELAY_SECONDS = 1.0

_scenes_to_save: set[str] = set()


def _log(message: str) -> None:
    print(f"[PR Static Texturer] {message}")


def library_dir() -> str:
    """Return the folder of the tile library, creating it when needed."""
    package = __package__.rpartition(".")[0]
    try:
        return bpy.utils.extension_path_user(
            package, path="palettes", create=True
        )
    except (ValueError, AttributeError):  # installed as a legacy add-on
        config_dir = bpy.utils.user_resource("CONFIG")
        path = os.path.join(config_dir, "pr_static_texturer")
        os.makedirs(path, exist_ok=True)
        return path


def library_path(texture_key: str) -> str:
    """Return the library file of a texture."""
    stem = os.path.splitext(layout_key(texture_key))[0]
    file_name = re.sub(r"[^\w\-.]", "_", stem) + ".json"
    return os.path.join(library_dir(), file_name)


def _modification_stamp(path: str) -> str:
    return str(os.stat(path).st_mtime_ns)


def fill_regions(
    palette: PRPaletteEntry, regions: Iterable[dict[str, Any]]
) -> None:
    """Replace the tiles of a palette with tiles stored as dictionaries."""
    palette.regions.clear()
    for values in regions:
        region = palette.regions.add()
        for name, value in values.items():
            setattr(region, name, value)
    palette.active_region_index = 0


def save_to_library(palette: PRPaletteEntry) -> None:
    """Write the tiles of a palette to the library.

    Errors go to the console, because a failed save must not stop the tool
    that changed the tiles.
    """
    path = library_path(palette.texture_key)
    regions = [region.to_dict() for region in palette.regions]
    try:
        save_palette_json(path, palette.texture_key, regions)
        palette.lib_stamp = _modification_stamp(path)
    except OSError as error:
        _log(f"cannot save {path}: {error}")


def sync_from_library(palette: PRPaletteEntry) -> None:
    """Load the library tiles if they changed since this scene read them."""
    path = library_path(palette.texture_key)
    try:
        stamp = _modification_stamp(path)
    except OSError:  # not in the library yet
        if len(palette.regions):
            save_to_library(palette)
        return
    if stamp == palette.lib_stamp:
        return
    try:
        _, regions = load_palette_json(path)
    except (OSError, ValueError) as error:
        _log(f"cannot read {path}: {error}")
        return
    fill_regions(palette, regions)
    palette.lib_stamp = stamp


def _texture_name(image_or_name: bpy.types.Image | str) -> str:
    if isinstance(image_or_name, str):
        return image_or_name
    return image_or_name.filepath or image_or_name.name


def find_palette(
    settings: PRStaticTexturerSettings, image_or_name: bpy.types.Image | str
) -> tuple[int, PRPaletteEntry | None]:
    """Find the palette of a texture.

    Returns:
        Index and palette, or ``(-1, None)`` when the scene has none.
    """
    key = layout_key(_texture_name(image_or_name))
    for index, palette in enumerate(settings.palettes):
        if layout_key(palette.texture_key) == key:
            return index, palette
    return -1, None


def palette_for(
    context: bpy.types.Context, image_or_name: bpy.types.Image | str
) -> PRPaletteEntry:
    """Activate the palette of a texture and load its saved tiles.

    The palette is created when the scene does not have it yet.
    """
    settings = context.scene.pr_static_texturer
    index, palette = find_palette(settings, image_or_name)
    if palette is None:
        palette = settings.palettes.add()
        palette.texture_key = layout_key(_texture_name(image_or_name))
        index = len(settings.palettes) - 1
    settings.active_palette_index = index
    if not isinstance(image_or_name, str) and image_or_name.size[0]:
        palette.tex_w, palette.tex_h = image_or_name.size
    sync_from_library(palette)
    return palette


def current_palette(context: bpy.types.Context) -> PRPaletteEntry | None:
    """Return the palette of the texture in the UV Editor or the active one."""
    settings = context.scene.pr_static_texturer
    space = context.space_data
    if space is not None and space.type == "IMAGE_EDITOR" and space.image:
        _, palette = find_palette(settings, space.image)
        if palette is not None:
            return palette
    return settings.active_palette()


def _save_waiting_scenes() -> None:
    for scene_name in _scenes_to_save:
        scene = bpy.data.scenes.get(scene_name)
        if scene is None:
            continue
        palette = scene.pr_static_texturer.active_palette()
        if palette is not None:
            save_to_library(palette)
    _scenes_to_save.clear()


def schedule_save(scene: bpy.types.Scene) -> None:
    """Save the active palette soon.

    Panel fields change many times while the user drags them, so the save
    waits a moment and covers all changes at once.
    """
    _scenes_to_save.add(scene.name)
    if not bpy.app.timers.is_registered(_save_waiting_scenes):
        bpy.app.timers.register(
            _save_waiting_scenes, first_interval=SAVE_DELAY_SECONDS
        )
