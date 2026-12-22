"""Per-texture region library shared by all .blend files, plus palette lookup."""

import os
import re

import bpy

from .palette_store import layout_key, load_palette_json, save_palette_json

_pending_scenes = set()


def library_dir() -> str:
    package = __package__.rpartition(".")[0]
    try:
        return bpy.utils.extension_path_user(package, path="palettes", create=True)
    except (ValueError, AttributeError):
        path = os.path.join(bpy.utils.user_resource("CONFIG"), "pr_static_texturer")
        os.makedirs(path, exist_ok=True)
        return path


def library_path(texture_key: str) -> str:
    stem = os.path.splitext(layout_key(texture_key))[0]
    return os.path.join(library_dir(), re.sub(r"[^\w\-.]", "_", stem) + ".json")


def fill_regions(palette, regions) -> None:
    palette.regions.clear()
    for data in regions:
        reg = palette.regions.add()
        for key, value in data.items():
            setattr(reg, key, value)
    palette.active_region_index = 0


def save_to_library(palette) -> None:
    path = library_path(palette.texture_key)
    try:
        save_palette_json(path, palette.texture_key, [r.to_dict() for r in palette.regions])
        palette.lib_stamp = str(os.stat(path).st_mtime_ns)
    except OSError as exc:
        print(f"[PR Static Texturer] cannot save {path}: {exc}")


def sync_from_library(palette) -> None:
    """Load the library version if it changed since this .blend last saw it."""
    path = library_path(palette.texture_key)
    try:
        stamp = str(os.stat(path).st_mtime_ns)
    except OSError:
        if len(palette.regions):
            save_to_library(palette)
        return
    if stamp == palette.lib_stamp:
        return
    try:
        _, regions = load_palette_json(path)
    except (OSError, ValueError) as exc:
        print(f"[PR Static Texturer] cannot read {path}: {exc}")
        return
    fill_regions(palette, regions)
    palette.lib_stamp = stamp


def find_palette(settings, image_or_name):
    name = image_or_name
    if not isinstance(name, str):
        name = image_or_name.filepath or image_or_name.name
    key = layout_key(name)
    for index, pal in enumerate(settings.palettes):
        if layout_key(pal.texture_key) == key:
            return index, pal
    return -1, None


def palette_for(context, image_or_name):
    """Find or create the palette of a texture, make it active and load saved tiles."""
    settings = context.scene.pr_static_texturer
    image = None if isinstance(image_or_name, str) else image_or_name
    name = image_or_name if image is None else (image.filepath or image.name)
    index, pal = find_palette(settings, name)
    if pal is None:
        pal = settings.palettes.add()
        pal.texture_key = layout_key(name)
        index = len(settings.palettes) - 1
    settings.active_palette_index = index
    if image is not None and image.size[0]:
        pal.tex_w, pal.tex_h = image.size[0], image.size[1]
    sync_from_library(pal)
    return pal


def current_palette(context):
    """Palette of the texture shown in the UV editor, otherwise the active one."""
    settings = context.scene.pr_static_texturer
    space = context.space_data
    if space is not None and space.type == "IMAGE_EDITOR" and space.image is not None:
        index, pal = find_palette(settings, space.image)
        if pal is not None:
            return pal
    index = settings.active_palette_index
    return settings.palettes[index] if 0 <= index < len(settings.palettes) else None


def _flush():
    for name in list(_pending_scenes):
        scene = bpy.data.scenes.get(name)
        if scene is not None:
            settings = scene.pr_static_texturer
            index = settings.active_palette_index
            if 0 <= index < len(settings.palettes):
                save_to_library(settings.palettes[index])
    _pending_scenes.clear()
    return None


def schedule_save(scene) -> None:
    """Debounced save for edits made through panel fields."""
    _pending_scenes.add(scene.name)
    if not bpy.app.timers.is_registered(_flush):
        bpy.app.timers.register(_flush, first_interval=1.0)
