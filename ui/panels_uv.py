"""Sidebar of the UV Editor: tiles of the shown texture."""

import bpy

from ..core.i18n import register_classes, translate, unregister_classes
from ..core.library import find_palette
from ..core.palette_store import role_from_name
from ..properties import (
    PRPaletteRegion,
    PRStaticTexturerSettings,
    get_settings,
)
from .detail_tools import draw_detail_tools, draw_uniform_scale
from .uv_overlay import state

LAYER_NAME_BY_ROLE = {
    "DETAIL": "Detail (UV1)",
    "BASE": "Base (UV0)",
    "DIRT": "Dirt (UV2)",
    "CRACK": "Crack (UV2/3)",
}


class PRST_PT_uv_editor_palette(bpy.types.Panel):
    """Main panel: finding, editing and applying tiles."""

    bl_label = "Kafelki tekstury"
    bl_idname = "PRST_PT_uv_editor_palette"
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = "PR Statics"

    def draw(self, context: bpy.types.Context) -> None:
        """Draw the panel."""
        layout = self.layout
        settings = get_settings(context)
        image = context.space_data.image
        palette = None
        if image is None:
            layout.label(
                text=translate("Wybierz teksturę z listy u góry"), icon="INFO"
            )
        else:
            _, palette = find_palette(settings, image)
            role = role_from_name(image.filepath or image.name)
            tile_count = len(palette.regions) if palette is not None else 0
            layout.label(
                text=translate("{0} · kafelków: {1}").format(
                    LAYER_NAME_BY_ROLE[role], tile_count
                ),
                icon="TEXTURE",
            )
        self._draw_editor_tools(layout, settings)
        region = palette.active_region() if palette is not None else None
        if region is not None:
            self._draw_tile(
                layout, settings, region, palette.active_region_index
            )
            draw_detail_tools(layout, context)

    @staticmethod
    def _draw_editor_tools(
        layout: bpy.types.UILayout, settings: PRStaticTexturerSettings
    ) -> None:
        button = layout.column()
        button.scale_y = 1.6
        if state.active:
            text, icon = translate("Zakończ edycję (Esc)"), "CHECKMARK"
        else:
            text, icon = translate("Edytuj kafelki"), "GREASEPENCIL"
        button.operator(
            "prst.region_editor", text=text, icon=icon, depress=state.active
        )
        column = layout.column(align=True)
        column.operator("prst.regions_auto_detect", icon="VIEWZOOM")
        column.operator("prst.regions_from_mesh_uvs", icon="MOD_UVPROJECT")
        layout.prop(settings, "detect_sensitivity", slider=True)

        row = layout.row(align=True)
        row.prop(
            settings,
            "show_uv_overlay",
            text=translate("Ramki"),
            toggle=True,
            icon="OVERLAY",
        )
        row.prop(
            settings,
            "show_uv_labels",
            text=translate("Nazwy"),
            toggle=True,
            icon="FONT_DATA",
        )

    @staticmethod
    def _draw_tile(
        layout: bpy.types.UILayout,
        settings: PRStaticTexturerSettings,
        region: PRPaletteRegion,
        region_index: int,
    ) -> None:
        box = layout.box()
        box.prop(region, "name", text="")
        row = box.row(align=True)
        row.prop(region, "role", text="")
        row.prop(region, "fit_mode", text="")
        draw_uniform_scale(box, settings)
        has_own_size = not settings.uniform_scale or region.role == "BASE"
        if region.fit_mode != "FIT" and has_own_size:
            box.prop(region, "auto_aspect")
            row = box.row(align=True)
            if region.fit_mode == "TILE_SUBDIVIDE" or not region.auto_aspect:
                row.prop(region, "world_width")
            if not region.auto_aspect:
                row.prop(region, "world_height")
        button = box.row()
        button.scale_y = 1.3
        operator = button.operator(
            "prst.apply_region",
            text=translate("Nałóż na zaznaczone ściany"),
            icon="UV_SYNC_SELECT",
        )
        operator.region_index = region_index


class PRST_PT_uv_editor_advanced(bpy.types.Panel):
    """Even grids and JSON files."""

    bl_label = "Zaawansowane"
    bl_idname = "PRST_PT_uv_editor_advanced"
    bl_space_type = "IMAGE_EDITOR"
    bl_region_type = "UI"
    bl_category = "PR Statics"
    bl_parent_id = "PRST_PT_uv_editor_palette"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context: bpy.types.Context) -> None:
        """Draw the panel."""
        layout = self.layout
        settings = get_settings(context)
        row = layout.row(align=True)
        row.prop(settings, "grid_cols", text=translate("Kol."))
        row.prop(settings, "grid_rows", text=translate("Wier."))
        row.operator(
            "prst.regions_generate_grid",
            text=translate("Siatka"),
            icon="GRID",
        )
        row = layout.row(align=True)
        row.operator(
            "prst.palette_load_json",
            icon="FILE_FOLDER",
            text=translate("Wczytaj JSON"),
        )
        row.operator(
            "prst.palette_save_json",
            icon="FILE_TICK",
            text=translate("Zapisz JSON"),
        )
        layout.operator("prst.regions_clear", icon="TRASH")


CLASSES = (PRST_PT_uv_editor_palette, PRST_PT_uv_editor_advanced)


def register() -> None:
    """Register the panels."""
    register_classes(CLASSES)


def unregister() -> None:
    """Unregister the panels."""
    unregister_classes(CLASSES)
