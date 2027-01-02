"""Controls shared by the sidebars of the UV Editor and the 3D View."""

import bpy

from ..core.i18n import translate
from ..core.library import current_palette
from ..operators.ops_decal import is_placing
from ..properties import PRStaticTexturerSettings, get_settings
from .uv_overlay import state


def draw_uniform_scale(
    layout: bpy.types.UILayout, settings: PRStaticTexturerSettings
) -> None:
    """Draw the switch and the value of the common texture scale."""
    row = layout.row(align=True)
    row.prop(settings, "uniform_scale", toggle=True, icon="FIXED_SIZE")
    value = row.row(align=True)
    value.active = settings.uniform_scale
    value.prop(settings, "tile_px_per_m")


def draw_detail_tools(
    layout: bpy.types.UILayout, context: bpy.types.Context
) -> None:
    """Draw the tools for hiding overlays and placing details."""
    _draw_clear_buttons(layout)
    _draw_detail_picker(layout, context)
    _draw_place_button(layout, get_settings(context))


def _draw_clear_buttons(layout: bpy.types.UILayout) -> None:
    column = layout.column(align=True)
    column.label(text=translate("Bez brudu / pęknięć (puste UV)"))
    row = column.row(align=True)
    for layers, text, icon in (
        ("DIRT", "Bez _di", "NONE"),
        ("CRACK", "Bez _cr", "NONE"),
        ("BOTH", "Bez obu", "X"),
    ):
        operator = row.operator(
            "prst.clear_detail_maps", text=translate(text), icon=icon
        )
        operator.layers = layers


def _draw_detail_picker(
    layout: bpy.types.UILayout, context: bpy.types.Context
) -> None:
    palette = current_palette(context)
    # In the tile editor borders move with the mouse, and every move would
    # render the thumbnails again.
    if palette is None or state.active:
        return
    region = palette.active_region()
    if region is None:
        return
    column = layout.column(align=True)
    column.label(text=region.name, icon="IMAGE_DATA")
    column.template_icon_view(
        palette, "tile", show_labels=True, scale=6.0, scale_popup=5.0
    )


def _draw_place_button(
    layout: bpy.types.UILayout, settings: PRStaticTexturerSettings
) -> None:
    column = layout.column(align=True)
    button = column.row()
    button.scale_y = 1.4
    if is_placing():
        text = translate("Kliknij powierzchnię w 3D (Esc)")
        icon = "RESTRICT_SELECT_OFF"
    else:
        text = translate("Umieść detal jako plane")
        icon = "MESH_PLANE"
    button.operator(
        "prst.place_detail", text=text, icon=icon, depress=is_placing()
    )
    row = column.row(align=True)
    row.prop(settings, "decal_px_per_m")
    row.prop(settings, "decal_offset")
    column.prop(settings, "decal_mode", text="")
