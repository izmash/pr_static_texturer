"""3D View sidebar panels ('PR Statics') for applying trims, swatches, and validating BF2 UVs."""

import bpy
from bpy.types import Panel, UIList

from ..core.i18n import _t, register_class
from ..core.bf2_compat import inspect_bf2_material
from ..properties import get_active_palette, get_active_region, get_settings
from ..core.textures import palette_image
from .detail_tools import draw_detail_tools, draw_uniform_scale
from .thumbnails import tile_icon
from .uv_overlay import state


class PRST_UL_palettes(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            row.label(text=item.texture_key, icon="TEXTURE")
            row.label(text=str(len(item.regions)))
        else:
            layout.alignment = "CENTER"
            layout.label(text=item.texture_key, icon="TEXTURE")


class PRST_UL_regions(UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname, index):
        if self.layout_type in {"DEFAULT", "COMPACT"}:
            row = layout.row(align=True)
            # In the tile editor edges move all the time, so thumbnails would be rebuilt constantly.
            icon_id = 0 if state.active else tile_icon(palette_image(context, data), item)
            if icon_id:
                row.template_icon(icon_id, scale=2.0)
            else:
                sub = row.row(align=True)
                sub.scale_x = 0.55
                sub.prop(item, "color_hint", text="")
            row = row.row(align=True)
            if icon_id:
                # Blender selects list rows only by their first line, so the name is a full-height button.
                row.scale_y = 2.0
                op = row.operator(
                    "prst.region_select", text=item.name, depress=index == data.active_region_index
                )
                op.region_index = index
            else:
                row.prop(item, "name", text="", emboss=False)
            row.label(text=item.role[:3])
            op = row.operator("prst.apply_region", text="", icon="CHECKMARK")
            op.region_index = index
        else:
            layout.alignment = "CENTER"
            layout.label(text=item.name)


class PRST_PT_view3d_main(Panel):
    bl_label = "PR Static Texturer"
    bl_idname = "PRST_PT_view3d_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PR Statics"

    def draw(self, context):
        layout = self.layout
        settings = get_settings(context)

        # Active material BF2 summary
        obj = context.active_object
        box = layout.box()
        if obj and obj.type == "MESH":
            info = inspect_bf2_material(obj.active_material)
            if info is None:
                box.label(text=_t("Brak aktywnego materiału"), icon="INFO")
            elif info.is_bf2_static:
                tech = info.technique if info.technique_valid else _t("NIEPOPRAWNA ({0})").format(info.technique)
                box.label(text=f"BF2: {tech}", icon="MATERIAL")
                chan_str = " | ".join(f"{k}:UV{v}" for k, v in info.uv_mapping.items())
                box.label(text=chan_str)
            else:
                hint = (
                    _t("Nie jest StaticMesh (io_scene_bf2)")
                    if info.has_io_scene_bf2_props
                    else _t("Tryb bez io_scene_bf2 (UV0/UV1)")
                )
                box.label(text=hint, icon="INFO")
        else:
            box.label(text=_t("Zaznacz siatkę StaticMesh"), icon="MESH_CUBE")

        # Palette selector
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
        col = row.column(align=True)
        col.operator("prst.palette_add", icon="ADD", text="")
        col.operator("prst.palette_remove", icon="REMOVE", text="")
        col.separator()
        col.operator("prst.palette_load_json", icon="FILE_FOLDER", text="")
        col.operator("prst.palette_save_json", icon="FILE_TICK", text="")

        pal = get_active_palette(context)
        if pal is None:
            layout.label(text=_t("Kafelki ustawiasz w UV Editorze (PR Statics)"), icon="INFO")
            layout.operator("prst.regions_from_mesh_uvs", icon="MOD_UVPROJECT")
            return

        # Regions list
        row = layout.row()
        row.template_list(
            "PRST_UL_regions",
            "",
            pal,
            "regions",
            pal,
            "active_region_index",
            rows=5,
        )
        col = row.column(align=True)
        col.operator("prst.region_add_manual", icon="ADD", text="")
        col.operator("prst.region_remove", icon="REMOVE", text="")
        col.separator()
        op_up = col.operator("prst.region_move", icon="TRIA_UP", text="")
        op_up.direction = "UP"
        op_dn = col.operator("prst.region_move", icon="TRIA_DOWN", text="")
        op_dn.direction = "DOWN"

        reg = get_active_region(context)
        if reg is not None:
            layout.prop(reg, "name")
            draw_uniform_scale(layout, settings)
            apply_row = layout.row(align=True)
            apply_row.scale_y = 1.3
            op_apply = apply_row.operator("prst.apply_region", text=_t("Nałóż: {0}").format(reg.name), icon="UV_SYNC_SELECT")
            op_apply.region_index = pal.active_region_index

            rot_row = layout.row(align=True)
            op_l = rot_row.operator("prst.rotate_sync", text="-90°", icon="LOOP_BACK")
            op_l.delta_deg = -90.0
            op_r = rot_row.operator("prst.rotate_sync", text="+90°", icon="LOOP_FORWARDS")
            op_r.delta_deg = 90.0
            rot_row.operator("prst.subdivide_only", text=_t("Potnij"), icon="MOD_MULTIRES")


class PRST_PT_view3d_details(Panel):
    bl_label = "Detale _di / _cr"
    bl_idname = "PRST_PT_view3d_details"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PR Statics"
    bl_parent_id = "PRST_PT_view3d_main"

    def draw(self, context):
        draw_detail_tools(self.layout, context)


class PRST_PT_view3d_projection(Panel):
    bl_label = "Projekcja & Synchronizacja UV"
    bl_idname = "PRST_PT_view3d_projection"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PR Statics"
    bl_parent_id = "PRST_PT_view3d_main"
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        settings = get_settings(context)

        col = layout.column(align=True)
        col.prop(settings, "proj_rotation_deg")
        row = col.row(align=True)
        row.prop(settings, "proj_scale_u")
        row.prop(settings, "proj_scale_v")
        row = col.row(align=True)
        row.prop(settings, "proj_offset_u")
        row.prop(settings, "proj_offset_v")
        col.prop(settings, "auto_subdivide_override")

        layout.separator()
        col = layout.column(align=True)
        col.prop(settings, "uv0_sync_mode")
        col.prop(settings, "uv2_dirt_sync_mode")
        col.prop(settings, "crack_sync_mode")
        layout.label(text=_t("UV4 (Lightmap) jest zawsze chroniony."), icon="LOCKED")


class PRST_PT_view3d_swatches(Panel):
    bl_label = "Color Swatches (Małe propy → UV0)"
    bl_idname = "PRST_PT_view3d_swatches"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PR Statics"
    bl_parent_id = "PRST_PT_view3d_main"

    def draw(self, context):
        layout = self.layout
        settings = get_settings(context)
        pal = get_active_palette(context)

        row = layout.row(align=True)
        row.prop(settings, "swatch_mode", text="")
        row.prop(settings, "swatch_padding", text="Pad")

        if pal is None:
            return
        swatches = [(i, r) for i, r in enumerate(pal.regions) if r.role == "BASE"]
        if not swatches:
            layout.label(text=_t("Brak regionów o roli BASE w aktywnej palecie."), icon="INFO")
            return

        grid = layout.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for idx, reg in swatches:
            row = grid.row(align=True)
            sub = row.row(align=True)
            sub.scale_x = 0.4
            sub.prop(reg, "color_hint", text="")
            op = row.operator("prst.apply_swatch", text=reg.name)
            op.region_index = idx


class PRST_PT_view3d_validate(Panel):
    bl_label = "Walidacja BF2"
    bl_idname = "PRST_PT_view3d_validate"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "PR Statics"
    bl_parent_id = "PRST_PT_view3d_main"

    def draw(self, context):
        layout = self.layout
        settings = get_settings(context)
        layout.operator("prst.validate_mesh", icon="CHECKMARK")
        icon = "INFO" if settings.last_validation_ok else "ERROR"
        layout.label(text=_t(settings.last_validation_summary), icon=icon)


_classes = (
    PRST_UL_palettes,
    PRST_UL_regions,
    PRST_PT_view3d_main,
    PRST_PT_view3d_details,
    PRST_PT_view3d_projection,
    PRST_PT_view3d_swatches,
    PRST_PT_view3d_validate,
)


def register():
    for cls in _classes:
        register_class(cls)


def unregister():
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
