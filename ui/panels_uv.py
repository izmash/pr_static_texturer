"""UV Editor sidebar ('PR Statics'): edit tiles of the shown texture."""

import bpy
from bpy.types import Panel

from ..core.i18n import _t, register_class
from ..core.library import find_palette
from ..core.palette_store import role_from_name
from ..properties import get_settings
from .detail_tools import draw_detail_tools, draw_uniform_scale
from .uv_overlay import state

_ROLE_LABEL = {"DETAIL": "Detail (UV1)", "BASE": "Base (UV0)", "DIRT": "Dirt (UV2)", "CRACK": "Crack (UV2/3)"}


class PRST_PT_uv_editor_palette(Panel):
    bl_label = "Kafelki tekstury"
    bl_idname = "PRST_PT_uv_editor_palette"
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = "PR Statics"

    def draw(self, context):
        layout = self.layout
        settings = get_settings(context)
        image = context.space_data.image
        if image is None:
            layout.label(text=_t("Wybierz teksturę z listy u góry"), icon="INFO")
        palette = find_palette(settings, image)[1] if image is not None else None

        if image is not None:
            role = role_from_name(image.filepath or image.name)
            count = len(palette.regions) if palette is not None else 0
            layout.label(text=_t("{0} · kafelków: {1}").format(_ROLE_LABEL[role], count), icon="TEXTURE")

        big = layout.column()
        big.scale_y = 1.6
        big.operator(
            "prst.region_editor",
            text=_t("Zakończ edycję (Esc)") if state.active else _t("Edytuj kafelki"),
            icon="CHECKMARK" if state.active else "GREASEPENCIL",
            depress=state.active,
        )
        col = layout.column(align=True)
        col.operator("prst.regions_auto_detect", icon="VIEWZOOM")
        col.operator("prst.regions_from_mesh_uvs", icon="MOD_UVPROJECT")
        layout.prop(settings, "detect_sensitivity", slider=True)

        row = layout.row(align=True)
        row.prop(settings, "show_uv_overlay", text=_t("Ramki"), toggle=True, icon="OVERLAY")
        row.prop(settings, "show_uv_labels", text=_t("Nazwy"), toggle=True, icon="FONT_DATA")

        if palette is None or not (0 <= palette.active_region_index < len(palette.regions)):
            return
        reg = palette.regions[palette.active_region_index]
        box = layout.box()
        box.prop(reg, "name", text="")
        row = box.row(align=True)
        row.prop(reg, "role", text="")
        row.prop(reg, "fit_mode", text="")
        draw_uniform_scale(box, settings)
        if reg.fit_mode != "FIT" and (not settings.uniform_scale or reg.role == "BASE"):
            box.prop(reg, "auto_aspect")
            if reg.fit_mode == "TILE_SUBDIVIDE" or not reg.auto_aspect:
                row = box.row(align=True)
                row.prop(reg, "world_width")
                if not reg.auto_aspect:
                    row.prop(reg, "world_height")
        apply = box.row()
        apply.scale_y = 1.3
        op = apply.operator("prst.apply_region", text=_t("Nałóż na zaznaczone ściany"), icon="UV_SYNC_SELECT")
        op.region_index = palette.active_region_index
        draw_detail_tools(layout, context)


class PRST_PT_uv_editor_advanced(Panel):
    bl_label = "Zaawansowane"
    bl_idname = "PRST_PT_uv_editor_advanced"
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = "PR Statics"
    bl_parent_id = "PRST_PT_uv_editor_palette"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        settings = get_settings(context)
        row = layout.row(align=True)
        row.prop(settings, "grid_cols", text=_t("Kol."))
        row.prop(settings, "grid_rows", text=_t("Wier."))
        row.operator("prst.regions_generate_grid", text=_t("Siatka"), icon="GRID")
        row = layout.row(align=True)
        row.operator("prst.palette_load_json", icon="FILE_FOLDER", text=_t("Wczytaj JSON"))
        row.operator("prst.palette_save_json", icon="FILE_TICK", text=_t("Zapisz JSON"))
        layout.operator("prst.regions_clear", icon="TRASH")


_classes = (PRST_PT_uv_editor_palette, PRST_PT_uv_editor_advanced)


def register():
    for cls in _classes:
        register_class(cls)


def unregister():
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
