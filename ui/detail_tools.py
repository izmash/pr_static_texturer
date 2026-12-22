"""Dirt / Crack buttons shared by the UV Editor and 3D View sidebars."""

from ..operators.ops_decal import PRST_OT_place_detail
from ..properties import get_settings


def draw_detail_tools(layout, context):
    settings = get_settings(context)
    col = layout.column(align=True)
    col.label(text="Bez brudu / pęknięć (puste UV)")
    row = col.row(align=True)
    row.operator("prst.clear_detail_maps", text="Bez _di").layers = "DIRT"
    row.operator("prst.clear_detail_maps", text="Bez _cr").layers = "CRACK"
    row.operator("prst.clear_detail_maps", text="Bez obu", icon="X").layers = "BOTH"

    active = PRST_OT_place_detail.running is not None
    col = layout.column(align=True)
    big = col.row()
    big.scale_y = 1.4
    big.operator(
        "prst.place_detail",
        text="Kliknij powierzchnię w 3D (Esc)" if active else "Umieść detal jako plane",
        icon="RESTRICT_SELECT_OFF" if active else "MESH_PLANE",
        depress=active,
    )
    row = col.row(align=True)
    row.prop(settings, "decal_px_per_m")
    row.prop(settings, "decal_offset")
    col.prop(settings, "decal_mode", text="")
