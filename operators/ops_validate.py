"""Validation operator checking BF2 UV layers, lightmap safety, and Crack/Detail tangent sync."""

import bmesh
import bpy

from ..core.i18n import _t, register_class
from ..core.bf2_compat import LIGHTMAP_UV_NAME, inspect_bf2_material
from ..core.uv_math import check_crack_detail_tangent_alignment
from ..properties import get_settings


class PRST_OT_validate_mesh(bpy.types.Operator):
    bl_idname = "prst.validate_mesh"
    bl_label = "Sprawdź UV i materiały BF2"
    bl_description = (
        "Sprawdź wymagane warstwy UV0–UV3 wg io_scene_bf2, obecność UV4 (Lightmap) "
        "oraz zgodność obrotu/mirroru Crack/NCrack względem UV1 (Detail Normal)"
    )

    def execute(self, context):
        settings = get_settings(context)
        if context.mode == "EDIT_MESH":
            objs = [o for o in context.objects_in_mode if o.type == "MESH"]
        else:
            objs = [o for o in context.selected_objects if o.type == "MESH"]
        if not objs and context.active_object and context.active_object.type == "MESH":
            objs = [context.active_object]

        if not objs:
            self.report({"WARNING"}, _t("Zaznacz przynajmniej jedną siatkę (Mesh)."))
            return {"CANCELLED"}

        issues = []
        notes = []

        for obj in objs:
            mesh = obj.data
            uv_names = set(mesh.uv_layers.keys())
            if LIGHTMAP_UV_NAME not in uv_names:
                notes.append(_t("{0}: brak {1} (można wygenerować przy eksporcie)").format(obj.name, LIGHTMAP_UV_NAME))

            used_mats = [s.material for s in obj.material_slots if s.material is not None]
            if not used_mats:
                notes.append(_t("{0}: brak przypisanych materiałów").format(obj.name))
                continue

            # Check duplicate BF2 material names (e.g. foo.001)
            seen_base = {}
            for mat in used_mats:
                info = inspect_bf2_material(mat)
                if info and info.is_bf2_static:
                    if not info.technique_valid:
                        issues.append(_t(
                            "{0}/{1}: niepoprawna kombinacja map ({2})"
                        ).format(obj.name, mat.name, info.technique))
                    for req in sorted(info.required_uv_channels):
                        req_name = f"UV{req}"
                        if req_name not in uv_names:
                            issues.append(_t("{0}/{1}: brak warstwy {2}").format(obj.name, mat.name, req_name))

                base_name = mat.name.split(".")[0]
                if base_name in seen_base and seen_base[base_name] != mat.name:
                    issues.append(_t(
                        "{0}: możliwy duplikat materiału '{1}' / '{2}'"
                    ).format(obj.name, seen_base[base_name], mat.name))
                seen_base[base_name] = mat.name

            # Check Crack vs Detail tangent alignment when both layers exist
            for slot_idx, slot in enumerate(obj.material_slots):
                mat = slot.material
                if mat is None:
                    continue
                info = inspect_bf2_material(mat)
                if not (info and info.has_ncrack):
                    continue
                det_name = "UV1"
                crk_name = f"UV{info.crack_uv_index()}"
                if det_name not in uv_names or crk_name not in uv_names:
                    continue

                if obj.mode == "EDIT":
                    bm = bmesh.from_edit_mesh(mesh)
                    det_l = bm.loops.layers.uv.get(det_name)
                    crk_l = bm.loops.layers.uv.get(crk_name)
                    faces = [f for f in bm.faces if f.material_index == slot_idx]
                    res = check_crack_detail_tangent_alignment(faces, det_l, crk_l)
                else:
                    bm = bmesh.new()
                    bm.from_mesh(mesh)
                    det_l = bm.loops.layers.uv.get(det_name)
                    crk_l = bm.loops.layers.uv.get(crk_name)
                    faces = [f for f in bm.faces if f.material_index == slot_idx]
                    res = check_crack_detail_tangent_alignment(faces, det_l, crk_l)
                    bm.free()

                if res["mirrored"] > 0 or res["rotated"] > 0:
                    issues.append(
                        f"{obj.name}/{mat.name}: {crk_name} vs {det_name} "
                        f"(rotated={res['rotated']}, mirrored={res['mirrored']})"
                    )

        if issues:
            summary = _t("Problemy ({0}): ").format(len(issues)) + " | ".join(issues[:2])
            if len(issues) > 2:
                summary += f" (+{len(issues) - 2})"
            settings.last_validation_ok = False
            settings.last_validation_summary = summary
            self.report({"WARNING"}, " ; ".join(issues))
        else:
            extra = f" | Info: {len(notes)}" if notes else ""
            settings.last_validation_ok = True
            settings.last_validation_summary = _t("OK ({0} obiektów){1}").format(len(objs), extra)
            self.report({"INFO"}, settings.last_validation_summary)

        return {"FINISHED"}


_classes = (PRST_OT_validate_mesh,)


def register():
    for cls in _classes:
        register_class(cls)


def unregister():
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
