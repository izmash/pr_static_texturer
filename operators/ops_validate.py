"""Operator that checks UVs and materials before an export to BF2."""

from collections.abc import Iterator

import bpy

from ..core.bf2_compat import (
    DETAIL_UV_INDEX,
    LIGHTMAP_UV_NAME,
    inspect_bf2_material,
    uv_layer_name,
)
from ..core.i18n import register_classes, translate, unregister_classes
from ..core.mesh_access import read_bmesh, target_meshes
from ..core.uv_math import check_crack_orientation
from ..properties import get_settings

MAX_ISSUES_IN_PANEL = 2


def _find_material_issues(obj: bpy.types.Object) -> Iterator[str]:
    """Yield wrong map sets, missing UV channels and likely duplicates."""
    uv_names = set(obj.data.uv_layers.keys())
    name_by_stem: dict[str, str] = {}
    for slot in obj.material_slots:
        material = slot.material
        if material is None:
            continue
        info = inspect_bf2_material(material)
        if info.is_bf2_static:
            if not info.technique_valid:
                yield translate(
                    "{0}/{1}: niepoprawna kombinacja map ({2})"
                ).format(obj.name, material.name, info.technique)
            for channel in sorted(info.required_uv_channels):
                if uv_layer_name(channel) not in uv_names:
                    yield translate("{0}/{1}: brak warstwy {2}").format(
                        obj.name, material.name, uv_layer_name(channel)
                    )
        # Blender names copies "name.001".
        stem = material.name.split(".")[0]
        other_name = name_by_stem.get(stem, material.name)
        if other_name != material.name:
            yield translate(
                "{0}: możliwy duplikat materiału '{1}' / '{2}'"
            ).format(obj.name, other_name, material.name)
        name_by_stem[stem] = material.name


def _find_crack_issues(obj: bpy.types.Object) -> Iterator[str]:
    """Yield materials with cracks turned against the detail map."""
    detail_name = uv_layer_name(DETAIL_UV_INDEX)
    uv_names = set(obj.data.uv_layers.keys())
    for slot_index, slot in enumerate(obj.material_slots):
        info = inspect_bf2_material(slot.material)
        if info is None or not info.has_ncrack:
            continue
        crack_name = uv_layer_name(info.crack_uv_index())
        if not {detail_name, crack_name} <= uv_names:
            continue
        with read_bmesh(obj) as bm:
            layers = bm.loops.layers.uv
            faces = [f for f in bm.faces if f.material_index == slot_index]
            report = check_crack_orientation(
                faces, layers[detail_name], layers[crack_name]
            )
        if report.mirrored or report.rotated:
            yield (
                f"{obj.name}/{slot.material.name}: "
                f"{crack_name} vs {detail_name} "
                f"(rotated={report.rotated}, mirrored={report.mirrored})"
            )


def _count_notes(obj: bpy.types.Object) -> int:
    """Count things that are unusual but allowed.

    A missing lightmap channel can be generated during the export.
    """
    has_lightmap = LIGHTMAP_UV_NAME in obj.data.uv_layers
    has_material = any(slot.material for slot in obj.material_slots)
    return int(not has_lightmap) + int(not has_material)


class PRST_OT_validate_mesh(bpy.types.Operator):
    """Check the selected meshes against the rules of BF2."""

    bl_idname = "prst.validate_mesh"
    bl_label = "Sprawdź UV i materiały BF2"
    bl_description = (
        "Sprawdź wymagane warstwy UV0–UV3 wg io_scene_bf2, obecność UV4 "
        "(Lightmap) oraz zgodność obrotu/mirroru Crack/NCrack względem UV1 "
        "(Detail Normal)"
    )

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Check the meshes and show the result in the panel."""
        objects = target_meshes(context)
        active = context.active_object
        if not objects and active and active.type == "MESH":
            objects = [active]
        if not objects:
            self.report(
                {"WARNING"},
                translate("Zaznacz przynajmniej jedną siatkę (Mesh)."),
            )
            return {"CANCELLED"}

        issues = []
        for obj in objects:
            issues += _find_material_issues(obj)
            issues += _find_crack_issues(obj)
        settings = get_settings(context)
        settings.last_validation_ok = not issues
        if issues:
            summary = translate("Problemy ({0}): ").format(len(issues))
            summary += " | ".join(issues[:MAX_ISSUES_IN_PANEL])
            hidden_count = len(issues) - MAX_ISSUES_IN_PANEL
            if hidden_count > 0:
                summary += f" (+{hidden_count})"
            self.report({"WARNING"}, " ; ".join(issues))
        else:
            note_count = sum(_count_notes(obj) for obj in objects)
            extra = f" | Info: {note_count}" if note_count else ""
            summary = translate("OK ({0} obiektów){1}").format(
                len(objects), extra
            )
            self.report({"INFO"}, summary)
        settings.last_validation_summary = summary
        return {"FINISHED"}


CLASSES = (PRST_OT_validate_mesh,)


def register() -> None:
    """Register the operator."""
    register_classes(CLASSES)


def unregister() -> None:
    """Unregister the operator."""
    unregister_classes(CLASSES)
