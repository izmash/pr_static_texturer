"""Sidebar of the 3D View: applying tiles, colours and checks."""

import bpy

from ..core.bf2_compat import inspect_bf2_material
from ..core.i18n import register_classes, translate, unregister_classes
from ..core.textures import palette_image
from ..properties import (
    PRPaletteEntry,
    PRPaletteRegion,
    PRStaticTexturerSettings,
    get_active_palette,
    get_settings,
)
from .detail_tools import draw_detail_tools, draw_uniform_scale
from .thumbnails import tile_icon
from .uv_overlay import state


class PRST_UL_palettes(bpy.types.UIList):
    """List of palettes with the number of their tiles."""

    def draw_item(
        self,
        _context: bpy.types.Context,
        layout: bpy.types.UILayout,
        _data: PRStaticTexturerSettings,
        item: PRPaletteEntry,
        _icon: int,
        _active_data: PRStaticTexturerSettings,
        _active_property: str,
    ) -> None:
        """Draw one palette."""
        row = layout.row(align=True)
        row.label(text=item.texture_key, icon="TEXTURE")
        row.label(text=str(len(item.regions)))


class PRST_UL_regions(bpy.types.UIList):
    """List of tiles with thumbnails."""

    def draw_item(
        self,
        context: bpy.types.Context,
        layout: bpy.types.UILayout,
        data: PRPaletteEntry,
        item: PRPaletteRegion,
        _icon: int,
        _active_data: PRPaletteEntry,
        _active_property: str,
        index: int,
    ) -> None:
        """Draw one tile: thumbnail, name, role and the apply button."""
        row = layout.row(align=True)
        # In the tile editor borders move with the mouse, and every move
        # would render the thumbnails again.
        icon_id = 0
        if not state.active:
            icon_id = tile_icon(palette_image(context, data), item)
        if icon_id:
            row.template_icon(icon_id, scale=2.0)
            row = row.row(align=True)
            # Blender selects a row only by its first line, so the name is
            # a button as high as the thumbnail.
            row.scale_y = 2.0
            operator = row.operator(
                "prst.region_select",
                text=item.name,
                depress=index == data.active_region_index,
            )
            operator.region_index = index
        else:
            color = row.row(align=True)
            color.scale_x = 0.55
            color.prop(item, "color_hint", text="")
            row = row.row(align=True)
            row.prop(item, "name", text="", emboss=False)
        row.label(text=item.role[:3])
        operator = row.operator("prst.apply_region", text="", icon="CHECKMARK")
        operator.region_index = index


class _SidebarPanel:
    """Place of all panels in the sidebar of the 3D View."""

    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PR Statics"


class PRST_PT_view3d_main(_SidebarPanel, bpy.types.Panel):
    """Main panel: material, palettes, tiles and the apply button."""

    bl_label = "PR Static Texturer"
    bl_idname = "PRST_PT_view3d_main"

    def draw(self, context: bpy.types.Context) -> None:
        """Draw the panel."""
        layout = self.layout
        self._draw_material(layout.box(), context.active_object)
        settings = get_settings(context)
        self._draw_palettes(layout, settings)
        palette = settings.active_palette()
        if palette is None:
            layout.label(
                text=translate("Kafelki ustawiasz w UV Editorze (PR Statics)"),
                icon="INFO",
            )
            layout.operator("prst.regions_from_mesh_uvs", icon="MOD_UVPROJECT")
            return
        self._draw_tiles(layout, palette)
        region = palette.active_region()
        if region is not None:
            self._draw_apply_tools(layout, settings, palette, region)

    @staticmethod
    def _draw_material(
        layout: bpy.types.UILayout, obj: bpy.types.Object | None
    ) -> None:
        """Show how BF2 will read the active material."""
        if obj is None or obj.type != "MESH":
            layout.label(
                text=translate("Zaznacz siatkę StaticMesh"), icon="MESH_CUBE"
            )
            return
        info = inspect_bf2_material(obj.active_material)
        if info is None:
            layout.label(
                text=translate("Brak aktywnego materiału"), icon="INFO"
            )
        elif info.is_bf2_static:
            technique = info.technique
            if not info.technique_valid:
                technique = translate("NIEPOPRAWNA ({0})").format(technique)
            layout.label(text=f"BF2: {technique}", icon="MATERIAL")
            channels = [
                f"{map_type}:UV{channel}"
                for map_type, channel in info.uv_mapping.items()
            ]
            layout.label(text=" | ".join(channels))
        elif info.has_io_scene_bf2_props:
            layout.label(
                text=translate("Nie jest StaticMesh (io_scene_bf2)"),
                icon="INFO",
            )
        else:
            layout.label(
                text=translate("Tryb bez io_scene_bf2 (UV0/UV1)"), icon="INFO"
            )

    @staticmethod
    def _draw_palettes(
        layout: bpy.types.UILayout, settings: PRStaticTexturerSettings
    ) -> None:
        row = layout.row()
        row.template_list(
            "PRST_UL_palettes",
            "",
            settings,
            "palettes",
            settings,
            "active_palette_index",
            rows=2,
        )
        column = row.column(align=True)
        column.operator("prst.palette_add", icon="ADD", text="")
        column.operator("prst.palette_remove", icon="REMOVE", text="")
        column.separator()
        column.operator("prst.palette_load_json", icon="FILE_FOLDER", text="")
        column.operator("prst.palette_save_json", icon="FILE_TICK", text="")

    @staticmethod
    def _draw_tiles(
        layout: bpy.types.UILayout, palette: PRPaletteEntry
    ) -> None:
        row = layout.row()
        row.template_list(
            "PRST_UL_regions",
            "",
            palette,
            "regions",
            palette,
            "active_region_index",
            rows=5,
        )
        column = row.column(align=True)
        column.operator("prst.region_add_manual", icon="ADD", text="")
        column.operator("prst.region_remove", icon="REMOVE", text="")
        column.separator()
        for direction in ("UP", "DOWN"):
            operator = column.operator(
                "prst.region_move", icon=f"TRIA_{direction}", text=""
            )
            operator.direction = direction

    @staticmethod
    def _draw_apply_tools(
        layout: bpy.types.UILayout,
        settings: PRStaticTexturerSettings,
        palette: PRPaletteEntry,
        region: PRPaletteRegion,
    ) -> None:
        layout.prop(region, "name")
        draw_uniform_scale(layout, settings)
        row = layout.row(align=True)
        row.scale_y = 1.3
        operator = row.operator(
            "prst.apply_region",
            text=translate("Nałóż: {0}").format(region.name),
            icon="UV_SYNC_SELECT",
        )
        operator.region_index = palette.active_region_index

        row = layout.row(align=True)
        for angle, icon in ((-90, "LOOP_BACK"), (90, "LOOP_FORWARDS")):
            operator = row.operator(
                "prst.rotate_sync", text=f"{angle:+}°", icon=icon
            )
            operator.delta_deg = angle
        row.operator(
            "prst.subdivide_only",
            text=translate("Potnij"),
            icon="MOD_MULTIRES",
        )


class PRST_PT_view3d_details(_SidebarPanel, bpy.types.Panel):
    """Hiding overlays and placing details."""

    bl_label = "Detale _di / _cr"
    bl_idname = "PRST_PT_view3d_details"
    bl_parent_id = "PRST_PT_view3d_main"

    def draw(self, context: bpy.types.Context) -> None:
        """Draw the panel."""
        draw_detail_tools(self.layout, context)


class PRST_PT_view3d_projection(_SidebarPanel, bpy.types.Panel):
    """Rotation, scale, offset and behaviour of the other UV channels."""

    bl_label = "Projekcja & Synchronizacja UV"
    bl_idname = "PRST_PT_view3d_projection"
    bl_parent_id = "PRST_PT_view3d_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context: bpy.types.Context) -> None:
        """Draw the panel."""
        layout = self.layout
        settings = get_settings(context)
        column = layout.column(align=True)
        column.prop(settings, "proj_rotation_deg")
        row = column.row(align=True)
        row.prop(settings, "proj_scale_u")
        row.prop(settings, "proj_scale_v")
        row = column.row(align=True)
        row.prop(settings, "proj_offset_u")
        row.prop(settings, "proj_offset_v")
        column.prop(settings, "auto_subdivide_override")

        layout.separator()
        column = layout.column(align=True)
        column.prop(settings, "uv0_sync_mode")
        column.prop(settings, "uv2_dirt_sync_mode")
        column.prop(settings, "crack_sync_mode")
        layout.label(
            text=translate("UV4 (Lightmap) jest zawsze chroniony."),
            icon="LOCKED",
        )


class PRST_PT_view3d_swatches(_SidebarPanel, bpy.types.Panel):
    """Colours for small props, which change only the base UVs."""

    bl_label = "Color Swatches (Małe propy → UV0)"
    bl_idname = "PRST_PT_view3d_swatches"
    bl_parent_id = "PRST_PT_view3d_main"

    def draw(self, context: bpy.types.Context) -> None:
        """Draw the panel."""
        layout = self.layout
        settings = get_settings(context)
        row = layout.row(align=True)
        row.prop(settings, "swatch_mode", text="")
        row.prop(settings, "swatch_padding", text="Pad")

        palette = get_active_palette(context)
        if palette is None:
            return
        swatches = [
            (index, region)
            for index, region in enumerate(palette.regions)
            if region.role == "BASE"
        ]
        if not swatches:
            layout.label(
                text=translate(
                    "Brak regionów o roli BASE w aktywnej palecie."
                ),
                icon="INFO",
            )
            return
        grid = layout.grid_flow(
            row_major=True, columns=2, even_columns=True, align=True
        )
        for index, region in swatches:
            row = grid.row(align=True)
            color = row.row(align=True)
            color.scale_x = 0.4
            color.prop(region, "color_hint", text="")
            operator = row.operator("prst.apply_swatch", text=region.name)
            operator.region_index = index


class PRST_PT_view3d_validate(_SidebarPanel, bpy.types.Panel):
    """Check before an export."""

    bl_label = "Walidacja BF2"
    bl_idname = "PRST_PT_view3d_validate"
    bl_parent_id = "PRST_PT_view3d_main"

    def draw(self, context: bpy.types.Context) -> None:
        """Draw the panel."""
        layout = self.layout
        settings = get_settings(context)
        layout.operator("prst.validate_mesh", icon="CHECKMARK")
        layout.label(
            text=translate(settings.last_validation_summary),
            icon="INFO" if settings.last_validation_ok else "ERROR",
        )


CLASSES = (
    PRST_UL_palettes,
    PRST_UL_regions,
    PRST_PT_view3d_main,
    PRST_PT_view3d_details,
    PRST_PT_view3d_projection,
    PRST_PT_view3d_swatches,
    PRST_PT_view3d_validate,
)


def register() -> None:
    """Register the lists and panels."""
    register_classes(CLASSES)


def unregister() -> None:
    """Unregister the lists and panels."""
    unregister_classes(CLASSES)
