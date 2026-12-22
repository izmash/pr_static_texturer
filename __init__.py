import bpy

from . import properties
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


def register():
    for mod in _modules:
        mod.register()


def unregister():
    for mod in reversed(_modules):
        mod.unregister()


if __name__ == "__main__":
    register()
