"""Add-on preferences: language of the interface."""

import bpy
from bpy.props import EnumProperty

from .core import i18n

on_language_change = None  # set by the package, registers everything again in the new language


def _language_changed(self, context):
    if on_language_change is not None and not bpy.app.timers.is_registered(on_language_change):
        # Not from here: classes must not disappear while Blender is still drawing them.
        bpy.app.timers.register(on_language_change, first_interval=0.0)


class PRST_AddonPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    language: EnumProperty(
        name="Język / Language",
        description="Język przycisków, opisów i podpowiedzi dodatku",
        items=[
            ("AUTO", "Auto", "Polski, gdy Blender albo system jest po polsku, w innym razie angielski"),
            ("pl", "Polski", "Polski"),
            ("en", "English", "English"),
        ],
        default="AUTO",
        update=_language_changed,
    )

    def draw(self, context):
        self.layout.row().prop(self, "language", expand=True)


def chosen_language():
    addon = bpy.context.preferences.addons.get(__package__)
    return getattr(addon.preferences, "language", "AUTO") if addon is not None else "AUTO"


def register():
    i18n.register_class(PRST_AddonPreferences)


def unregister():
    bpy.utils.unregister_class(PRST_AddonPreferences)
