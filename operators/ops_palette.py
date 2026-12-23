"""Operators for managing palettes, their region list and JSON files."""

import os

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from ..core.i18n import _t, register_class
from ..core.bf2_compat import get_active_image_for_material
from ..core.library import fill_regions, palette_for, save_to_library
from ..core.palette_store import (
    layout_key,
    load_palette_json,
    role_from_name,
    sample_average_color_from_image,
    save_palette_json,
)
from ..properties import get_active_palette, get_settings
from ..ui.uv_overlay import tag_redraw_uv_editors


def _active_uv_editor_image(context):
    space = context.space_data
    if space and space.type == "IMAGE_EDITOR" and space.image is not None:
        return space.image
    obj = context.active_object
    if obj and obj.active_material:
        return get_active_image_for_material(obj.active_material, "Detail")
    return None


class PRST_OT_palette_add(bpy.types.Operator):
    bl_idname = "prst.palette_add"
    bl_label = "Nowa paleta"
    bl_description = "Dodaj nową paletę (z nazwy aktywnego obrazu w UV Editorze lub ręcznie)"
    bl_options = {"REGISTER", "UNDO"}

    texture_name: StringProperty(
        name="Nazwa tekstury",
        default="",
    )

    def invoke(self, context, event):
        img = _active_uv_editor_image(context)
        if img and not self.texture_name:
            self.texture_name = layout_key(img.filepath or img.name)
        elif not self.texture_name:
            self.texture_name = "mecity_01_de.dds"
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context):
        pal = palette_for(context, layout_key(self.texture_name))
        self.report({"INFO"}, _t("Aktywna paleta: {0}").format(pal.texture_key))
        return {"FINISHED"}


class PRST_OT_palette_remove(bpy.types.Operator):
    bl_idname = "prst.palette_remove"
    bl_label = "Usuń paletę"
    bl_description = "Usuń paletę z listy w tej scenie. Kafelki zapisane dla tekstury zostają na dysku"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return get_active_palette(context) is not None

    def execute(self, context):
        settings = get_settings(context)
        idx = settings.active_palette_index
        settings.palettes.remove(idx)
        settings.active_palette_index = max(0, min(idx, len(settings.palettes) - 1))
        return {"FINISHED"}


class PRST_OT_palette_save_json(bpy.types.Operator, ExportHelper):
    bl_idname = "prst.palette_save_json"
    bl_label = "Zapisz paletę JSON"
    bl_description = "Zapisz wszystkie regiony aktywnej palety do pliku JSON"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    @classmethod
    def poll(cls, context):
        return get_active_palette(context) is not None

    def invoke(self, context, event):
        pal = get_active_palette(context)
        if pal.json_path:
            self.filepath = bpy.path.abspath(pal.json_path)
        else:
            stem = os.path.splitext(pal.texture_key)[0] or "palette"
            self.filepath = f"{stem}.pr_palette.json"
        return super().invoke(context, event)

    def execute(self, context):
        pal = get_active_palette(context)
        regions = [r.to_dict() for r in pal.regions]
        try:
            saved = save_palette_json(self.filepath, pal.texture_key, regions)
        except OSError as exc:
            self.report({"ERROR"}, _t("Nie udało się zapisać JSON: {0}").format(exc))
            return {"CANCELLED"}
        pal.json_path = saved
        self.report({"INFO"}, _t("Zapisano {0} regionów → {1}").format(len(regions), os.path.basename(saved)))
        return {"FINISHED"}


class PRST_OT_palette_load_json(bpy.types.Operator, ImportHelper):
    bl_idname = "prst.palette_load_json"
    bl_label = "Wczytaj paletę JSON"
    bl_description = "Wczytaj definicję regionów palety z pliku JSON"
    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context):
        try:
            tex_key, regions = load_palette_json(self.filepath)
        except (OSError, ValueError) as exc:
            self.report({"ERROR"}, _t("Błąd odczytu JSON: {0}").format(exc))
            return {"CANCELLED"}

        pal = palette_for(context, tex_key or os.path.basename(self.filepath))
        pal.json_path = os.path.abspath(self.filepath)
        fill_regions(pal, regions)
        save_to_library(pal)
        tag_redraw_uv_editors()
        self.report({"INFO"}, _t("Wczytano {0} regionów dla '{1}'.").format(len(regions), pal.texture_key))
        return {"FINISHED"}


class PRST_OT_region_add_manual(bpy.types.Operator):
    bl_idname = "prst.region_add_manual"
    bl_label = "Dodaj pusty region"
    bl_description = "Dodaj nowy kafelek obejmujący całą teksturę"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        pal = get_active_palette(context)
        if pal is None:
            pal = palette_for(context, "palette.dds")
        reg = pal.regions.add()
        reg.name = f"Region_{len(pal.regions)}"
        reg.role = role_from_name(pal.texture_key)
        pal.active_region_index = len(pal.regions) - 1
        save_to_library(pal)
        return {"FINISHED"}


class PRST_OT_region_select(bpy.types.Operator):
    bl_idname = "prst.region_select"
    bl_label = "Wybierz kafelek"
    bl_description = "Ustaw ten kafelek jako aktywny"
    bl_options = {"INTERNAL"}

    region_index: IntProperty(default=0)

    def execute(self, context):
        pal = get_active_palette(context)
        if pal is None or not 0 <= self.region_index < len(pal.regions):
            return {"CANCELLED"}
        pal.active_region_index = self.region_index
        return {"FINISHED"}


class PRST_OT_region_remove(bpy.types.Operator):
    bl_idname = "prst.region_remove"
    bl_label = "Usuń region"
    bl_description = "Usuń wybrany kafelek"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        pal = get_active_palette(context)
        return pal is not None and len(pal.regions) > 0

    def execute(self, context):
        pal = get_active_palette(context)
        idx = pal.active_region_index
        pal.regions.remove(idx)
        pal.active_region_index = max(0, min(idx, len(pal.regions) - 1))
        save_to_library(pal)
        tag_redraw_uv_editors()
        return {"FINISHED"}


class PRST_OT_region_move(bpy.types.Operator):
    bl_idname = "prst.region_move"
    bl_label = "Przesuń region"
    bl_description = "Przesuń wybrany kafelek w górę lub w dół listy"
    bl_options = {"REGISTER", "UNDO"}

    direction: EnumProperty(items=[("UP", "Góra", ""), ("DOWN", "Dół", "")])

    @classmethod
    def poll(cls, context):
        pal = get_active_palette(context)
        return pal is not None and len(pal.regions) > 1

    def execute(self, context):
        pal = get_active_palette(context)
        idx = pal.active_region_index
        target = idx - 1 if self.direction == "UP" else idx + 1
        if 0 <= target < len(pal.regions):
            pal.regions.move(idx, target)
            pal.active_region_index = target
            save_to_library(pal)
        return {"FINISHED"}


class PRST_OT_region_sample_color(bpy.types.Operator):
    bl_idname = "prst.region_sample_color"
    bl_label = "Pobierz kolor z obrazu"
    bl_description = "Próbkuj średni kolor RGB regionu z obrazu w UV Editorze lub materiału"
    bl_options = {"REGISTER", "UNDO"}

    region_index: IntProperty(default=-1)

    def execute(self, context):
        pal = get_active_palette(context)
        if pal is None or not pal.regions:
            return {"CANCELLED"}
        idx = self.region_index if self.region_index >= 0 else pal.active_region_index
        if not (0 <= idx < len(pal.regions)):
            return {"CANCELLED"}
        img = _active_uv_editor_image(context)
        if img is None:
            self.report({"WARNING"}, _t("Otwórz teksturę w UV Editorze lub podepnij ją w materiale."))
            return {"CANCELLED"}
        reg = pal.regions[idx]
        avg = sample_average_color_from_image(img, reg.bounds())
        if avg is None:
            self.report({"WARNING"}, _t("Nie udało się odczytać pikseli obrazu."))
            return {"CANCELLED"}
        reg.color_hint = avg
        return {"FINISHED"}


_classes = (
    PRST_OT_palette_add,
    PRST_OT_palette_remove,
    PRST_OT_palette_save_json,
    PRST_OT_palette_load_json,
    PRST_OT_region_add_manual,
    PRST_OT_region_select,
    PRST_OT_region_remove,
    PRST_OT_region_move,
    PRST_OT_region_sample_color,
)


def register():
    for cls in _classes:
        register_class(cls)


def unregister():
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
