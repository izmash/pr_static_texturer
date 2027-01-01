"""Dirt / Crack buttons shared by the UV Editor and 3D View sidebars."""

from ..core.i18n import _t
from ..core.library import current_palette
from ..operators.ops_decal import PRST_OT_place_detail
from ..properties import get_settings
from .uv_overlay import state


def draw_uniform_scale(layout, settings):
    row = layout.row(align=True)
    row.prop(settings, "uniform_scale", toggle=True, icon="FIXED_SIZE")
    sub = row.row(align=True)
    sub.active = settings.uniform_scale
    sub.prop(settings, "tile_px_per_m")


def draw_detail_tools(layout, context):
    settings = get_settings(context)
    col = layout.column(align=True)
    col.label(text=_t("Bez brudu / pęknięć (puste UV)"))
    row = col.row(align=True)
    row.operator("prst.clear_detail_maps", text=_t("Bez _di")).layers = "DIRT"
    row.operator("prst.clear_detail_maps", text=_t("Bez _cr")).layers = "CRACK"
    row.operator("prst.clear_detail_maps", text=_t("Bez obu"), icon="X").layers = "BOTH"

    palette = current_palette(context)
    # Tile edges move on every mouse event in the tile editor, thumbnails would be rebuilt each time.
    if palette is not None and not state.active and 0 <= palette.active_region_index < len(palette.regions):
        col = layout.column(align=True)
        col.label(text=palette.regions[palette.active_region_index].name, icon="IMAGE_DATA")
        col.template_icon_view(palette, "tile", show_labels=True, scale=6.0, scale_popup=5.0)

    active = PRST_OT_place_detail.running is not None
    col = layout.column(align=True)
    big = col.row()
    big.scale_y = 1.4
    big.operator(
        "prst.place_detail",
        text=_t("Kliknij powierzchnię w 3D (Esc)") if active else _t("Umieść detal jako plane"),
        icon="RESTRICT_SELECT_OFF" if active else "MESH_PLANE",
        depress=active,
    )
    row = col.row(align=True)
    row.prop(settings, "decal_px_per_m")
    row.prop(settings, "decal_offset")
    col.prop(settings, "decal_mode", text="")
