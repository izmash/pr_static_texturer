import bpy

from . import preferences, properties
from .core import i18n
from .operators import ops_palette, ops_detect, ops_apply, ops_decal, ops_validate
from .ui import thumbnails, uv_overlay, panels_view3d, panels_uv


_modules = (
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


def _change_language():
    if i18n.resolve(preferences.chosen_language()) == i18n.language():
        return None
    if uv_overlay.state.active or ops_decal.PRST_OT_place_detail.running is not None:
        return 0.5  # a running tool must finish first
    for mod in reversed(_modules):
        mod.unregister()
    i18n.set_language(preferences.chosen_language())
    for mod in _modules:
        mod.register()
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            area.tag_redraw()
    return None


def register():
    preferences.register()
    i18n.set_language(preferences.chosen_language())
    preferences.on_language_change = _change_language
    for mod in _modules:
        mod.register()


def unregister():
    preferences.on_language_change = None
    if bpy.app.timers.is_registered(_change_language):
        bpy.app.timers.unregister(_change_language)
    for mod in reversed(_modules):
        mod.unregister()
    preferences.unregister()


if __name__ == "__main__":
    register()
