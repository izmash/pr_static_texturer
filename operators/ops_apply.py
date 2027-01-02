"""Operators that lay tiles and colours on faces."""

import bmesh
import bpy
from bpy.props import FloatProperty, IntProperty

from ..core.bf2_compat import (
    BASE_UV_INDEX,
    ensure_uv_layer,
    inspect_bf2_material,
)
from ..core.i18n import register_classes, translate, unregister_classes
from ..core.library import current_palette
from ..core.mesh_access import edit_mesh, target_meshes
from ..core.subdivide import subdivide_walls
from ..core.tile_brush import TileBrush, material_of_faces
from ..core.uniform import TooManyCutsError
from ..core.uv_math import Faces, apply_swatch
from ..properties import get_active_palette, get_settings


class PRST_OT_apply_region(bpy.types.Operator):
    """Lay a tile on the selected faces or objects."""

    bl_idname = "prst.apply_region"
    bl_label = "Nałóż region na zaznaczenie"
    bl_description = (
        "Projekcja TrenchBroom-style wybranego regionu na zaznaczone ściany "
        "(z synchronizacją UV0–UV3 i ochroną UV4 Lightmap)"
    )
    bl_options = {"REGISTER", "UNDO"}

    region_index: IntProperty(default=-1)

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Texture the faces; a negative index means the active tile."""
        palette = current_palette(context)
        if palette is None or not palette.regions:
            self.report(
                {"WARNING"},
                translate("Brak palety lub regionów do nałożenia."),
            )
            return {"CANCELLED"}
        if self.region_index >= 0:
            index = self.region_index
        else:
            index = palette.active_region_index
        if index >= len(palette.regions):
            return {"CANCELLED"}
        region = palette.regions[index]
        palette.active_region_index = index

        objects = target_meshes(context)
        if not objects:
            self.report(
                {"WARNING"},
                translate(
                    "Zaznacz obiekt siatki (Object Mode) lub ściany (Edit "
                    "Mode)."
                ),
            )
            return {"CANCELLED"}

        brush = TileBrush.for_region(context, palette, region)
        if (
            brush.plan is None
            and region.role != "BASE"
            and get_settings(context).uniform_scale
        ):
            self.report(
                {"WARNING"},
                translate(
                    "Nie znam rozmiaru tekstury, więc kafelek jest nałożony "
                    "bez stałej skali."
                ),
            )
        return self._apply_to_objects(brush, objects)

    def _apply_to_objects(
        self, brush: TileBrush, objects: list[bpy.types.Object]
    ) -> set[str]:
        region = brush.region
        face_count = 0
        skipped_count = 0
        for obj in objects:
            with edit_mesh(obj) as edit:
                edit.is_changed = bool(edit.faces)
                if not edit.faces:
                    continue
                if region.role == "DIRT":
                    self._warn_about_missing_dirt(obj, edit.faces)
                try:
                    face_count += brush.apply(edit.bm, obj, edit.faces)
                except TooManyCutsError:
                    edit.is_changed = False
                    skipped_count += 1

        if skipped_count:
            self.report(
                {"WARNING"},
                translate(
                    "Pominięto obiekty: {0}. Kafelek jest za mały na tak dużą "
                    "ścianę i pociąłby ją na tysiące części; zmniejsz px/m "
                    "albo użyj kafelka na całą szerokość tekstury."
                ).format(skipped_count),
            )
        elif not face_count:
            self.report(
                {"WARNING"}, translate("Nie znaleziono zaznaczonych face'ów.")
            )
        if not face_count:
            return {"CANCELLED"}
        self.report(
            {"INFO"},
            translate(
                "Nałożono '{0}' ({1}) na {2} face'ów (UV4 nietknięte)."
            ).format(region.name, region.role, face_count),
        )
        return {"FINISHED"}

    def _warn_about_missing_dirt(
        self, obj: bpy.types.Object, faces: Faces
    ) -> None:
        info = inspect_bf2_material(material_of_faces(obj, faces))
        if info and info.is_bf2_static and not info.has_dirt:
            self.report(
                {"WARNING"},
                translate(
                    "{0}: materiał '{1}' nie ma slotu Dirt (używam UV2)."
                ).format(obj.name, info.name),
            )


class PRST_OT_apply_swatch(bpy.types.Operator):
    """Recolour faces by moving only their base UVs."""

    bl_idname = "prst.apply_swatch"
    bl_label = "Zmień kolor (UV0)"
    bl_description = (
        "Szybkie przemalowanie małego propa — zmienia wyłącznie UV0 "
        "(zero nowych draw calli)"
    )
    bl_options = {"REGISTER", "UNDO"}

    region_index: IntProperty(default=-1)

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Give the faces the colour with the given index."""
        palette = get_active_palette(context)
        if palette is None or not (
            0 <= self.region_index < len(palette.regions)
        ):
            return {"CANCELLED"}
        objects = target_meshes(context)
        if not objects:
            self.report(
                {"WARNING"}, translate("Zaznacz obiekt propa lub face'y.")
            )
            return {"CANCELLED"}

        swatch = palette.regions[self.region_index]
        settings = get_settings(context)
        face_count = 0
        for obj in objects:
            with edit_mesh(obj) as edit:
                if not edit.faces:
                    continue
                apply_swatch(
                    edit.faces,
                    ensure_uv_layer(edit.bm, BASE_UV_INDEX),
                    obj.matrix_world,
                    swatch.bounds(),
                    settings.swatch_mode,
                    settings.swatch_padding,
                )
                face_count += len(edit.faces)

        settings.active_swatch_region_name = swatch.name
        self.report(
            {"INFO"},
            translate("Swatch '{0}' → UV0 na {1} face'ach.").format(
                swatch.name, face_count
            ),
        )
        return {"FINISHED"}


class PRST_OT_rotate_sync(bpy.types.Operator):
    """Rotate the projection and lay the active tile again."""

    bl_idname = "prst.rotate_sync"
    bl_label = "Obróć projekcję"
    bl_description = (
        "Zmień obrót projekcji i ponownie nałóż aktywny region "
        "(synchronizując Crack/NCrack)"
    )
    bl_options = {"REGISTER", "UNDO"}

    delta_deg: FloatProperty(default=90.0)

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Add the angle to the rotation used so far."""
        settings = get_settings(context)
        rotation = settings.proj_rotation_deg + self.delta_deg
        settings.proj_rotation_deg = rotation % 360.0
        bpy.ops.prst.apply_region()
        return {"FINISHED"}


class PRST_OT_subdivide_only(bpy.types.Operator):
    """Cut walls into tiles without changing their texture."""

    bl_idname = "prst.subdivide_only"
    bl_label = "Potnij ściany pod kafelek"
    bl_description = (
        "Potnij zaznaczone płaskie ściany na siatkę zgodną z rozmiarem "
        "aktywnego regionu"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        """Allow the tool in Edit Mode when there is a palette."""
        return (
            context.mode == "EDIT_MESH"
            and get_active_palette(context) is not None
        )

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Cut the selected faces of the active object."""
        palette = get_active_palette(context)
        region = palette.active_region()
        if region is None:
            return {"CANCELLED"}
        brush = TileBrush.for_region(context, palette, region)
        with edit_mesh(context.edit_object) as edit:
            if not edit.faces:
                edit.is_changed = False
                self.report(
                    {"WARNING"},
                    translate("Zaznacz płaskie ściany w Edit Mode."),
                )
                return {"CANCELLED"}
            try:
                face_count = self._cut(context, brush, edit.bm, edit.faces)
            except TooManyCutsError:
                edit.is_changed = False
                self.report(
                    {"WARNING"},
                    translate(
                        "Kafelek jest za mały na tak dużą ścianę; "
                        "zmniejsz px/m."
                    ),
                )
                return {"CANCELLED"}
        self.report(
            {"INFO"},
            translate("Pocięto zaznaczenie na {0} face'ów.").format(
                face_count
            ),
        )
        return {"FINISHED"}

    @staticmethod
    def _cut(
        context: bpy.types.Context,
        brush: TileBrush,
        bm: bmesh.types.BMesh,
        faces: Faces,
    ) -> int:
        """Cut faces and return their new number."""
        obj = context.edit_object
        settings = brush.settings
        if brush.plan is not None:
            walls = brush.cut_at_common_scale(
                bm, obj, faces, settings.proj_rotation_deg
            )
        else:
            scale_u, scale_v = settings.projection_scale()
            region = brush.region
            walls = subdivide_walls(
                bm,
                faces,
                obj.matrix_world,
                (region.world_width * scale_u, region.world_height * scale_v),
                settings.proj_rotation_deg,
            )
        return sum(len(wall.faces) for wall in walls)


CLASSES = (
    PRST_OT_apply_region,
    PRST_OT_apply_swatch,
    PRST_OT_rotate_sync,
    PRST_OT_subdivide_only,
)


def register() -> None:
    """Register the operators."""
    register_classes(CLASSES)


def unregister() -> None:
    """Unregister the operators."""
    unregister_classes(CLASSES)
