"""Operators that manage palettes, their tiles and JSON files."""

import os

import bpy
from bpy.props import EnumProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ExportHelper, ImportHelper

from ..core.bf2_compat import find_material_image
from ..core.i18n import register_classes, translate, unregister_classes
from ..core.library import fill_regions, palette_for, save_to_library
from ..core.palette_store import (
    FALLBACK_TEXTURE_KEY,
    layout_key,
    load_palette_json,
    role_from_name,
    sample_average_color,
    save_palette_json,
)
from ..properties import get_active_palette, get_settings
from ..ui.uv_overlay import tag_redraw_uv_editors

EXAMPLE_TEXTURE_NAME = "mecity_01_de.dds"


def _shown_image(context: bpy.types.Context) -> bpy.types.Image | None:
    """Return the image in the UV Editor or of the active material."""
    space = context.space_data
    if space and space.type == "IMAGE_EDITOR" and space.image:
        return space.image
    obj = context.active_object
    return find_material_image(obj.active_material) if obj else None


class PRST_OT_palette_add(bpy.types.Operator):
    """Add a palette for a texture given by name."""

    bl_idname = "prst.palette_add"
    bl_label = "Nowa paleta"
    bl_description = (
        "Dodaj nową paletę (z nazwy aktywnego obrazu w UV Editorze "
        "lub ręcznie)"
    )
    bl_options = {"REGISTER", "UNDO"}

    texture_name: StringProperty(
        name="Nazwa tekstury",
        default="",
    )

    def invoke(
        self, context: bpy.types.Context, _event: bpy.types.Event
    ) -> set[str]:
        """Ask for the name, suggesting the texture in use."""
        if not self.texture_name:
            image = _shown_image(context)
            if image is not None:
                self.texture_name = layout_key(image.filepath or image.name)
            else:
                self.texture_name = EXAMPLE_TEXTURE_NAME
        return context.window_manager.invoke_props_dialog(self)

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Add the palette, or activate the one that exists."""
        palette = palette_for(context, layout_key(self.texture_name))
        self.report(
            {"INFO"},
            translate("Aktywna paleta: {0}").format(palette.texture_key),
        )
        return {"FINISHED"}


class PRST_OT_palette_remove(bpy.types.Operator):
    """Remove the active palette from the scene, not from the library."""

    bl_idname = "prst.palette_remove"
    bl_label = "Usuń paletę"
    bl_description = (
        "Usuń paletę z listy w tej scenie. Kafelki zapisane dla tekstury "
        "zostają na dysku"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        """Allow the tool when there is a palette."""
        return get_active_palette(context) is not None

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Remove the palette and activate the one that takes its place."""
        settings = get_settings(context)
        index = settings.active_palette_index
        settings.palettes.remove(index)
        last_index = max(0, len(settings.palettes) - 1)
        settings.active_palette_index = min(index, last_index)
        return {"FINISHED"}


class PRST_OT_palette_save_json(bpy.types.Operator, ExportHelper):
    """Save the tiles of the active palette to a chosen file."""

    bl_idname = "prst.palette_save_json"
    bl_label = "Zapisz paletę JSON"
    bl_description = "Zapisz wszystkie regiony aktywnej palety do pliku JSON"

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        """Allow the tool when there is a palette."""
        return get_active_palette(context) is not None

    def invoke(
        self, context: bpy.types.Context, event: bpy.types.Event
    ) -> set[str]:
        """Ask for the file, suggesting the one used last."""
        palette = get_active_palette(context)
        if palette.json_path:
            self.filepath = bpy.path.abspath(palette.json_path)
        else:
            stem = os.path.splitext(palette.texture_key)[0] or "palette"
            self.filepath = f"{stem}.pr_palette.json"
        return super().invoke(context, event)

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Write the file."""
        palette = get_active_palette(context)
        regions = [region.to_dict() for region in palette.regions]
        try:
            path = save_palette_json(
                self.filepath, palette.texture_key, regions
            )
        except OSError as error:
            self.report(
                {"ERROR"},
                translate("Nie udało się zapisać JSON: {0}").format(error),
            )
            return {"CANCELLED"}
        palette.json_path = path
        self.report(
            {"INFO"},
            translate("Zapisano {0} regionów → {1}").format(
                len(regions), os.path.basename(path)
            ),
        )
        return {"FINISHED"}


class PRST_OT_palette_load_json(bpy.types.Operator, ImportHelper):
    """Replace the tiles of a palette with tiles from a file."""

    bl_idname = "prst.palette_load_json"
    bl_label = "Wczytaj paletę JSON"
    bl_description = "Wczytaj definicję regionów palety z pliku JSON"

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.json", options={"HIDDEN"})

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Read the file into the palette of its texture."""
        try:
            texture_key, regions = load_palette_json(self.filepath)
        except (OSError, ValueError) as error:
            self.report(
                {"ERROR"}, translate("Błąd odczytu JSON: {0}").format(error)
            )
            return {"CANCELLED"}

        palette = palette_for(
            context, texture_key or os.path.basename(self.filepath)
        )
        palette.json_path = os.path.abspath(self.filepath)
        fill_regions(palette, regions)
        save_to_library(palette)
        tag_redraw_uv_editors()
        self.report(
            {"INFO"},
            translate("Wczytano {0} regionów dla '{1}'.").format(
                len(regions), palette.texture_key
            ),
        )
        return {"FINISHED"}


class PRST_OT_region_add_manual(bpy.types.Operator):
    """Add a tile that covers the whole texture."""

    bl_idname = "prst.region_add_manual"
    bl_label = "Dodaj pusty region"
    bl_description = "Dodaj nowy kafelek obejmujący całą teksturę"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Add the tile, creating a palette when there is none."""
        palette = get_active_palette(context)
        if palette is None:
            palette = palette_for(context, FALLBACK_TEXTURE_KEY)
        region = palette.regions.add()
        region.name = f"Region_{len(palette.regions)}"
        region.role = role_from_name(palette.texture_key)
        palette.active_region_index = len(palette.regions) - 1
        save_to_library(palette)
        return {"FINISHED"}


class PRST_OT_region_select(bpy.types.Operator):
    """Make a tile active; used by rows of the tile list."""

    bl_idname = "prst.region_select"
    bl_label = "Wybierz kafelek"
    bl_description = "Ustaw ten kafelek jako aktywny"
    bl_options = {"INTERNAL"}

    region_index: IntProperty(default=0)

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Activate the tile with the given index."""
        palette = get_active_palette(context)
        if palette is None or not (
            0 <= self.region_index < len(palette.regions)
        ):
            return {"CANCELLED"}
        palette.active_region_index = self.region_index
        return {"FINISHED"}


class PRST_OT_region_remove(bpy.types.Operator):
    """Delete the active tile."""

    bl_idname = "prst.region_remove"
    bl_label = "Usuń region"
    bl_description = "Usuń wybrany kafelek"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        """Allow the tool when the palette has tiles."""
        palette = get_active_palette(context)
        return palette is not None and len(palette.regions) > 0

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Delete the tile and activate the one that takes its place."""
        palette = get_active_palette(context)
        index = palette.active_region_index
        palette.regions.remove(index)
        last_index = max(0, len(palette.regions) - 1)
        palette.active_region_index = min(index, last_index)
        save_to_library(palette)
        tag_redraw_uv_editors()
        return {"FINISHED"}


class PRST_OT_region_move(bpy.types.Operator):
    """Move the active tile up or down the list."""

    bl_idname = "prst.region_move"
    bl_label = "Przesuń region"
    bl_description = "Przesuń wybrany kafelek w górę lub w dół listy"
    bl_options = {"REGISTER", "UNDO"}

    direction: EnumProperty(items=[("UP", "Góra", ""), ("DOWN", "Dół", "")])

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        """Allow the tool when there are at least two tiles."""
        palette = get_active_palette(context)
        return palette is not None and len(palette.regions) > 1

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Swap the tile with its neighbour."""
        palette = get_active_palette(context)
        index = palette.active_region_index
        target = index - 1 if self.direction == "UP" else index + 1
        if 0 <= target < len(palette.regions):
            palette.regions.move(index, target)
            palette.active_region_index = target
            save_to_library(palette)
        return {"FINISHED"}


class PRST_OT_region_sample_color(bpy.types.Operator):
    """Set the colour mark of a tile from its texture."""

    bl_idname = "prst.region_sample_color"
    bl_label = "Pobierz kolor z obrazu"
    bl_description = (
        "Próbkuj średni kolor RGB regionu z obrazu w UV Editorze lub materiału"
    )
    bl_options = {"REGISTER", "UNDO"}

    region_index: IntProperty(default=-1)

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Sample the colour; a negative index means the active tile."""
        palette = get_active_palette(context)
        if palette is None:
            return {"CANCELLED"}
        if self.region_index >= 0:
            index = self.region_index
        else:
            index = palette.active_region_index
        if index >= len(palette.regions):
            return {"CANCELLED"}
        image = _shown_image(context)
        if image is None:
            self.report(
                {"WARNING"},
                translate(
                    "Otwórz teksturę w UV Editorze lub podepnij ją "
                    "w materiale."
                ),
            )
            return {"CANCELLED"}
        region = palette.regions[index]
        color = sample_average_color(image, region.bounds())
        if color is None:
            self.report(
                {"WARNING"},
                translate("Nie udało się odczytać pikseli obrazu."),
            )
            return {"CANCELLED"}
        region.color_hint = color
        return {"FINISHED"}


CLASSES = (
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


def register() -> None:
    """Register the operators."""
    register_classes(CLASSES)


def unregister() -> None:
    """Unregister the operators."""
    unregister_classes(CLASSES)
