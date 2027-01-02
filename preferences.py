"""Add-on preferences: language of the interface."""

from collections.abc import Callable

import bpy
from bpy.props import EnumProperty

from .core import i18n

_language_listener: Callable[[], float | None] | None = None


def _notify_language_listener(
    _preferences: bpy.types.AddonPreferences, _context: bpy.types.Context
) -> None:
    timers = bpy.app.timers
    if _language_listener is None or timers.is_registered(_language_listener):
        return
    # A timer, because Blender still draws the classes at this moment and
    # they must not disappear.
    timers.register(_language_listener, first_interval=0.0)


class PRST_AddonPreferences(bpy.types.AddonPreferences):
    """Settings shown under Edit > Preferences > Add-ons."""

    bl_idname = __package__

    language: EnumProperty(
        name="Język / Language",
        description="Język przycisków, opisów i podpowiedzi dodatku",
        items=[
            (
                "AUTO",
                "Auto",
                "Polski, gdy Blender albo system jest po polsku, "
                "w innym razie angielski",
            ),
            ("pl", "Polski", "Polski"),
            ("en", "English", "English"),
        ],
        default="AUTO",
        update=_notify_language_listener,
    )

    def draw(self, _context: bpy.types.Context) -> None:
        """Draw the language switch."""
        self.layout.row().prop(self, "language", expand=True)


def chosen_language() -> str:
    """Return the language choice of the user: AUTO, pl or en."""
    addon = bpy.context.preferences.addons.get(__package__)
    if addon is None:
        return "AUTO"
    return getattr(addon.preferences, "language", "AUTO")


def set_language_listener(
    listener: Callable[[], float | None] | None,
) -> None:
    """Set the timer function started after the user changes the language.

    Args:
        listener: Function following the rules of ``bpy.app.timers``, or
            None to stop listening.
    """
    global _language_listener
    _language_listener = listener


def register() -> None:
    """Register the preferences."""
    i18n.register_class(PRST_AddonPreferences)


def unregister() -> None:
    """Unregister the preferences."""
    bpy.utils.unregister_class(PRST_AddonPreferences)
