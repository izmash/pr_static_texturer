"""PR Static Texturer: trim sheet texturing of BF2 StaticMeshes in Blender.

Blender imports this package and calls :func:`register` and
:func:`unregister`. Every other module registers its own classes.
"""

import bpy

from . import preferences, properties
from .core import i18n
from .operators import (
    ops_apply,
    ops_decal,
    ops_detect,
    ops_palette,
    ops_validate,
)
from .ui import panels_uv, panels_view3d, thumbnails, uv_overlay

# Order matters: properties come first and parent panels before children.
MODULES = (
    properties,
    ops_palette,
    ops_detect,
    ops_apply,
    ops_decal,
    ops_validate,
    thumbnails,
    uv_overlay,
    panels_view3d,
    panels_uv,
)

LANGUAGE_RETRY_SECONDS = 0.5


def change_language() -> float | None:
    """Register every class again with texts in the chosen language.

    Runs as a Blender timer.

    Returns:
        Seconds until the next attempt when a running tool has to finish
        first, otherwise None.
    """
    choice = preferences.chosen_language()
    if i18n.resolve_language(choice) == i18n.current_language():
        return None
    if uv_overlay.state.active or ops_decal.is_placing():
        return LANGUAGE_RETRY_SECONDS
    _unregister_modules()
    i18n.set_language(choice)
    _register_modules()
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            area.tag_redraw()
    return None


def register() -> None:
    """Add the whole add-on to Blender."""
    preferences.register()
    i18n.set_language(preferences.chosen_language())
    preferences.set_language_listener(change_language)
    _register_modules()


def unregister() -> None:
    """Remove the whole add-on from Blender."""
    preferences.set_language_listener(None)
    if bpy.app.timers.is_registered(change_language):
        bpy.app.timers.unregister(change_language)
    _unregister_modules()
    preferences.unregister()


def _register_modules() -> None:
    for module in MODULES:
        module.register()


def _unregister_modules() -> None:
    for module in reversed(MODULES):
        module.unregister()


if __name__ == "__main__":
    register()
