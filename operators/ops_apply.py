"""Operators for applying trim sheets, synced BF2 multi-UVs, swatches, and subdivides."""

import bmesh
import bpy
from bpy.props import FloatProperty, IntProperty

from ..core.i18n import _t, register_class
from ..core.bf2_compat import ensure_uv_layer_bm, inspect_bf2_material
from ..core.decal import is_collapsed
from ..core.library import current_palette
from ..core.subdivide import subdivide_coplanar_patches
from ..core.textures import material_empty_uv, material_map_image, palette_image
from ..core.uniform import TooManyCuts, split_patches, tile_plan, write_uv
from ..core.uv_math import (
    apply_region_uv,
    apply_swatch_uv,
    copy_uv_layer_values,
    group_normal_aligned_faces,
)
from ..properties import get_active_palette, get_settings


def _iter_target_mesh_objects(context):
    """Return mesh objects to operate on (Edit object in Edit Mode, selected meshes otherwise)."""
    if context.mode == "EDIT_MESH":
        objs = [o for o in context.objects_in_mode if o.type == "MESH"]
        if not objs and context.edit_object and context.edit_object.type == "MESH":
            objs = [context.edit_object]
        return objs, True
    return [o for o in context.selected_objects if o.type == "MESH"], False


def _find_swatch_region(context, preferred_name: str):
    """Find a BASE swatch region by name across palettes."""
    settings = get_settings(context)
    pal = get_active_palette(context)
    search_order = []
    if pal is not None:
        search_order.append(pal)
    for p in settings.palettes:
        if p != pal:
            search_order.append(p)

    for p in search_order:
        if preferred_name:
            for r in p.regions:
                if r.role == "BASE" and r.name == preferred_name:
                    return r
        for r in p.regions:
            if r.role == "BASE":
                return r
    return None


def _material_for_faces(obj, faces):
    """Material of the first face (or active material fallback)."""
    mat = None
    if faces and obj.material_slots:
        mi = faces[0].material_index
        if 0 <= mi < len(obj.material_slots):
            mat = obj.material_slots[mi].material
    if mat is None:
        mat = obj.active_material
    return mat


def _get_bf2_info_for_faces(obj, faces):
    return inspect_bf2_material(_material_for_faces(obj, faces))


def _set_empty(faces, uv_layer, point):
    if point is None:
        return
    for face in faces:
        for loop in face.loops:
            loop[uv_layer].uv = point


def _texture_info(palette, region):
    """(width/height of the texture, world height of one tile) for aspect-correct mapping."""
    if not (region.auto_aspect and palette.tex_w and palette.tex_h):
        return None, region.world_height
    u0, v0, u1, v1 = region.bounds()
    ratio = ((v1 - v0) * palette.tex_h) / max(1e-6, (u1 - u0) * palette.tex_w)
    return palette.tex_w / palette.tex_h, max(0.05, region.world_width * ratio)


def _uniform_plan(context, palette, region):
    """How to lay the region at the common density, or None when every tile keeps its own fit mode."""
    settings = get_settings(context)
    if not settings.uniform_scale:
        return None
    size = (palette.tex_w, palette.tex_h)
    if not all(size):
        image = palette_image(context, palette)
        size = tuple(image.size) if image is not None else (0, 0)
    if not all(size):
        return None
    return tile_plan(
        region.bounds(), size, settings.tile_px_per_m, region.fit_mode, region.padding,
        (settings.proj_scale_u, settings.proj_scale_v),
    )


def _apply_uniform(context, bm, faces, uv_layer, world_matrix, plan, rotation_deg):
    """Lay a tile at the common density; returns the (possibly cut) flat patches."""
    settings = get_settings(context)
    patches = split_patches(
        bm, faces, world_matrix, plan, rotation_deg, (settings.proj_offset_u, settings.proj_offset_v)
    )
    for cells, u_axis, v_axis, anchor in patches:
        write_uv(cells, uv_layer, world_matrix, plan, u_axis, v_axis, anchor)
    for face in bm.faces:
        face.select = False
    for cells, *_ in patches:
        for face in cells:
            face.select = True
    bm.select_flush_mode()
    return [cells for cells, *_ in patches]


def _sync_whole_texture(settings, material, map_type, faces, uv_layer, world_matrix, rotation_deg):
    """Dirt / Crack under a new tile: the whole texture, stretched over the wall or at the common density."""
    image = material_map_image(material, map_type) if settings.uniform_scale and material is not None else None
    if faces and image is not None and all(image.size):
        plan = tile_plan((0.0, 0.0, 1.0, 1.0), image.size, settings.tile_px_per_m)
        for cells, u_axis, v_axis, anchor in split_patches(None, faces, world_matrix, plan, rotation_deg, cut=False):
            write_uv(cells, uv_layer, world_matrix, plan, u_axis, v_axis, anchor)
        return
    apply_region_uv(
        faces, uv_layer, world_matrix, bounds=(0.0, 0.0, 1.0, 1.0), fit_mode="FIT", rotation_deg=rotation_deg
    )


def _apply_detail_and_sync(context, obj, bm, target_faces, region, palette):
    """Apply region to UV1 (Detail) and synchronize UV0 / UV2 / UV3 without touching UV4."""
    settings = get_settings(context)
    info = _get_bf2_info_for_faces(obj, target_faces)
    world_matrix = obj.matrix_world

    uv1_layer = ensure_uv_layer_bm(bm, 1)
    fit_mode = region.fit_mode
    tex_aspect, tile_height = _texture_info(palette, region)
    do_subdivide = (fit_mode == "TILE_SUBDIVIDE") or settings.auto_subdivide_override
    plan = _uniform_plan(context, palette, region)

    if plan is not None:
        cells = _apply_uniform(
            context, bm, target_faces, uv1_layer, world_matrix, plan, settings.proj_rotation_deg
        )
        groups = [(g, None) for g in cells if g]
        effective_mode = "UNIFORM"
    elif do_subdivide:
        _, patch_meta = subdivide_coplanar_patches(
            bm,
            target_faces,
            world_matrix,
            tile_width=region.world_width * settings.proj_scale_u,
            tile_height=tile_height * settings.proj_scale_v,
            rotation_deg=settings.proj_rotation_deg,
        )
        groups = [
            (m["faces"], m["anchor_uv"]) for m in patch_meta if m["faces"]
        ]
        effective_mode = "TILE_SUBDIVIDE"
    else:
        grouped = group_normal_aligned_faces(target_faces, world_matrix)
        groups = [(g, None) for g in grouped if g]
        effective_mode = fit_mode

    all_affected_faces = []
    for g_faces, anchor_uv in groups:
        if plan is None:
            apply_region_uv(
                g_faces,
                uv1_layer,
                world_matrix,
                bounds=region.bounds(),
                fit_mode=effective_mode,
                world_width=region.world_width,
                world_height=tile_height,
                tex_aspect=tex_aspect,
                rotation_deg=settings.proj_rotation_deg,
                offset_u=settings.proj_offset_u,
                offset_v=settings.proj_offset_v,
                scale_u=settings.proj_scale_u,
                scale_v=settings.proj_scale_v,
                padding=region.padding,
                tile_anchor_uv=anchor_uv,
            )

        # --- Sync UV0 (Base) ---
        if settings.uv0_sync_mode != "SKIP":
            uv0_layer = ensure_uv_layer_bm(bm, 0)
            if settings.uv0_sync_mode == "MATCH_UV1":
                copy_uv_layer_values(g_faces, uv1_layer, uv0_layer)
            elif settings.uv0_sync_mode == "FIT_FULL":
                apply_region_uv(
                    g_faces,
                    uv0_layer,
                    world_matrix,
                    bounds=(0.0, 0.0, 1.0, 1.0),
                    fit_mode="FIT",
                    rotation_deg=settings.proj_rotation_deg,
                )
            elif settings.uv0_sync_mode == "ACTIVE_SWATCH":
                swatch = _find_swatch_region(context, settings.active_swatch_region_name)
                if swatch is not None:
                    apply_swatch_uv(
                        g_faces,
                        uv0_layer,
                        bounds=swatch.bounds(),
                        padding=settings.swatch_padding,
                        mode=settings.swatch_mode,
                        world_matrix=world_matrix,
                    )

        # --- Sync UV2 (Dirt) if material has Dirt ---
        if info and info.has_dirt and settings.uv2_dirt_sync_mode != "SKIP":
            uv2_layer = ensure_uv_layer_bm(bm, 2)
            # Walls cleared with "Bez _di" stay clean when a new tile is applied.
            dirty = [f for f in g_faces if not is_collapsed(f, uv2_layer)]
            if settings.uv2_dirt_sync_mode == "EMPTY":
                _set_empty(dirty, uv2_layer, material_empty_uv(_material_for_faces(obj, g_faces), "Dirt"))
            elif settings.uv2_dirt_sync_mode == "MATCH_UV1":
                copy_uv_layer_values(dirty, uv1_layer, uv2_layer)
            elif settings.uv2_dirt_sync_mode == "FIT_FULL":
                # Keep Dirt upright (0 deg) so bottom-wall grime stays at the bottom.
                _sync_whole_texture(
                    settings, _material_for_faces(obj, g_faces), "Dirt", dirty, uv2_layer, world_matrix, 0.0
                )

        # --- Sync Crack/NCrack (UV3 if Dirt exists, else UV2) ---
        if info and (info.has_crack or info.has_ncrack) and settings.crack_sync_mode != "SKIP":
            crack_idx = info.crack_uv_index()
            crack_layer = ensure_uv_layer_bm(bm, crack_idx)
            cracked = [f for f in g_faces if not is_collapsed(f, crack_layer)]
            if settings.crack_sync_mode == "EMPTY":
                _set_empty(cracked, crack_layer, material_empty_uv(_material_for_faces(obj, g_faces), "Crack"))
            elif settings.crack_sync_mode == "MATCH_UV1":
                copy_uv_layer_values(cracked, uv1_layer, crack_layer)
            elif settings.crack_sync_mode == "LOCK_ORIENTATION":
                # CRITICAL BF2 RULE: identical rotation & zero mirroring relative to UV1!
                _sync_whole_texture(
                    settings, _material_for_faces(obj, g_faces), "Crack", cracked, crack_layer, world_matrix,
                    settings.proj_rotation_deg,
                )

        all_affected_faces.extend(g_faces)

    return len(all_affected_faces), effective_mode


class PRST_OT_apply_region(bpy.types.Operator):
    bl_idname = "prst.apply_region"
    bl_label = "Nałóż region na zaznaczenie"
    bl_description = (
        "Projekcja TrenchBroom-style wybranego regionu na zaznaczone ściany "
        "(z synchronizacją UV0–UV3 i ochroną UV4 Lightmap)"
    )
    bl_options = {"REGISTER", "UNDO"}

    region_index: IntProperty(default=-1)

    def execute(self, context):
        pal = current_palette(context)
        if pal is None or not pal.regions:
            self.report({"WARNING"}, _t("Brak palety lub regionów do nałożenia."))
            return {"CANCELLED"}

        idx = self.region_index if self.region_index >= 0 else pal.active_region_index
        if not (0 <= idx < len(pal.regions)):
            return {"CANCELLED"}
        region = pal.regions[idx]
        pal.active_region_index = idx

        objs, is_edit = _iter_target_mesh_objects(context)
        if not objs:
            self.report({"WARNING"}, _t("Zaznacz obiekt siatki (Object Mode) lub ściany (Edit Mode)."))
            return {"CANCELLED"}

        settings = get_settings(context)
        uniform = region.role != "BASE" and _uniform_plan(context, pal, region) is not None
        if settings.uniform_scale and region.role != "BASE" and not uniform:
            self.report({"WARNING"}, _t("Nie znam rozmiaru tekstury, więc kafelek jest nałożony bez stałej skali."))
        total_faces = 0
        skipped = 0

        for obj in objs:
            if is_edit:
                bm = bmesh.from_edit_mesh(obj.data)
                target_faces = [f for f in bm.faces if f.select]
            else:
                bm = bmesh.new()
                bm.from_mesh(obj.data)
                target_faces = list(bm.faces)

            if not target_faces:
                if not is_edit:
                    bm.free()
                continue

            info = _get_bf2_info_for_faces(obj, target_faces)
            world_matrix = obj.matrix_world

            if uniform:
                try:
                    total_faces += self._apply_at_density(context, obj, bm, target_faces, region, pal, info)
                except TooManyCuts:
                    skipped += 1
                    if not is_edit:
                        bm.free()
                    continue
            elif region.role == "BASE":
                uv0_layer = ensure_uv_layer_bm(bm, 0)
                if settings.swatch_mode == "CENTER":
                    apply_swatch_uv(target_faces, uv0_layer, bounds=region.bounds(), mode="CENTER")
                else:
                    tex_aspect, _ = _texture_info(pal, region)
                    for group in group_normal_aligned_faces(target_faces, world_matrix):
                        apply_region_uv(
                            group,
                            uv0_layer,
                            world_matrix,
                            bounds=region.bounds(),
                            fit_mode=region.fit_mode if region.fit_mode != "TILE_SUBDIVIDE" else "FIT",
                            world_width=region.world_width,
                            world_height=region.world_height,
                            rotation_deg=settings.proj_rotation_deg,
                            padding=region.padding,
                            tex_aspect=tex_aspect,
                        )
                settings.active_swatch_region_name = region.name
                total_faces += len(target_faces)
            elif region.role == "DIRT":
                if info and not info.has_dirt and info.is_bf2_static:
                    self.report({"WARNING"}, _t("{0}: materiał '{1}' nie ma slotu Dirt (używam UV2).").format(obj.name, info.name))
                uv2_layer = ensure_uv_layer_bm(bm, 2)
                for group in group_normal_aligned_faces(target_faces, world_matrix):
                    apply_region_uv(
                        group,
                        uv2_layer,
                        world_matrix,
                        bounds=region.bounds(),
                        fit_mode=region.fit_mode if region.fit_mode != "TILE_SUBDIVIDE" else "FIT",
                        world_width=region.world_width,
                        world_height=region.world_height,
                        rotation_deg=0.0,
                        padding=region.padding,
                        tex_aspect=_texture_info(pal, region)[0],
                    )
                total_faces += len(target_faces)
            elif region.role == "CRACK":
                crack_idx = info.crack_uv_index() if info else 2
                crack_layer = ensure_uv_layer_bm(bm, crack_idx)
                for group in group_normal_aligned_faces(target_faces, world_matrix):
                    apply_region_uv(
                        group,
                        crack_layer,
                        world_matrix,
                        bounds=region.bounds(),
                        fit_mode=region.fit_mode if region.fit_mode != "TILE_SUBDIVIDE" else "FIT",
                        world_width=region.world_width,
                        world_height=region.world_height,
                        # Lock tangent rotation to UV1 so NCrack normal map stays valid!
                        rotation_deg=settings.proj_rotation_deg,
                        padding=region.padding,
                        tex_aspect=_texture_info(pal, region)[0],
                    )
                total_faces += len(target_faces)
            else:
                count, _ = _apply_detail_and_sync(context, obj, bm, target_faces, region, pal)
                total_faces += count

            if is_edit:
                bmesh.update_edit_mesh(obj.data)
            else:
                bm.to_mesh(obj.data)
                bm.free()
                obj.data.update()

        if skipped:
            self.report({"WARNING"}, _t(
                "Pominięto obiekty: {0}. Kafelek jest za mały na tak dużą ścianę i pociąłby ją na tysiące części; "
                "zmniejsz px/m albo użyj kafelka na całą szerokość tekstury."
            ).format(skipped))
            if total_faces == 0:
                return {"CANCELLED"}
        if total_faces == 0:
            self.report({"WARNING"}, _t("Nie znaleziono zaznaczonych face'ów."))
            return {"CANCELLED"}

        self.report({"INFO"}, _t(
            "Nałożono '{0}' ({1}) na {2} face'ów (UV4 nietknięte)."
        ).format(region.name, region.role, total_faces))
        return {"FINISHED"}

    def _apply_at_density(self, context, obj, bm, faces, region, palette, info):
        if region.role not in {"DIRT", "CRACK"}:
            return _apply_detail_and_sync(context, obj, bm, faces, region, palette)[0]
        if region.role == "DIRT":
            if info and not info.has_dirt and info.is_bf2_static:
                self.report({"WARNING"}, _t("{0}: materiał '{1}' nie ma slotu Dirt (używam UV2).").format(obj.name, info.name))
            index, rotation = 2, 0.0
        else:
            index, rotation = (info.crack_uv_index() if info else 2), get_settings(context).proj_rotation_deg
        layer = ensure_uv_layer_bm(bm, index)
        plan = _uniform_plan(context, palette, region)
        return sum(len(g) for g in _apply_uniform(context, bm, faces, layer, obj.matrix_world, plan, rotation))


class PRST_OT_apply_swatch(bpy.types.Operator):
    bl_idname = "prst.apply_swatch"
    bl_label = "Zmień kolor (UV0)"
    bl_description = "Szybkie przemalowanie małego propa — zmienia wyłącznie UV0 (zero nowych draw calli)"
    bl_options = {"REGISTER", "UNDO"}

    region_index: IntProperty(default=-1)

    def execute(self, context):
        pal = get_active_palette(context)
        if pal is None or not (0 <= self.region_index < len(pal.regions)):
            return {"CANCELLED"}
        reg = pal.regions[self.region_index]
        settings = get_settings(context)

        objs, is_edit = _iter_target_mesh_objects(context)
        if not objs:
            self.report({"WARNING"}, _t("Zaznacz obiekt propa lub face'y."))
            return {"CANCELLED"}

        changed = 0
        for obj in objs:
            if is_edit:
                bm = bmesh.from_edit_mesh(obj.data)
                target_faces = [f for f in bm.faces if f.select]
            else:
                bm = bmesh.new()
                bm.from_mesh(obj.data)
                target_faces = list(bm.faces)

            if target_faces:
                uv0 = ensure_uv_layer_bm(bm, 0)
                apply_swatch_uv(
                    target_faces,
                    uv0,
                    bounds=reg.bounds(),
                    padding=settings.swatch_padding,
                    mode=settings.swatch_mode,
                    world_matrix=obj.matrix_world,
                )
                changed += len(target_faces)

            if is_edit:
                bmesh.update_edit_mesh(obj.data)
            else:
                bm.to_mesh(obj.data)
                bm.free()
                obj.data.update()

        settings.active_swatch_region_name = reg.name
        self.report({"INFO"}, _t("Swatch '{0}' → UV0 na {1} face'ach.").format(reg.name, changed))
        return {"FINISHED"}


class PRST_OT_rotate_sync(bpy.types.Operator):
    bl_idname = "prst.rotate_sync"
    bl_label = "Obróć projekcję"
    bl_description = "Zmień obrót projekcji i ponownie nałóż aktywny region (synchronizując Crack/NCrack)"
    bl_options = {"REGISTER", "UNDO"}

    delta_deg: FloatProperty(default=90.0)

    def execute(self, context):
        settings = get_settings(context)
        settings.proj_rotation_deg = (settings.proj_rotation_deg + self.delta_deg) % 360.0
        bpy.ops.prst.apply_region()
        return {"FINISHED"}


class PRST_OT_subdivide_only(bpy.types.Operator):
    bl_idname = "prst.subdivide_only"
    bl_label = "Potnij ściany pod kafelek"
    bl_description = "Potnij zaznaczone płaskie ściany na siatkę zgodną z rozmiarem aktywnego regionu"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "EDIT_MESH" and get_active_palette(context) is not None

    def execute(self, context):
        pal = get_active_palette(context)
        if not (0 <= pal.active_region_index < len(pal.regions)):
            return {"CANCELLED"}
        reg = pal.regions[pal.active_region_index]
        settings = get_settings(context)

        obj = context.edit_object
        bm = bmesh.from_edit_mesh(obj.data)
        selected = [f for f in bm.faces if f.select]
        if not selected:
            self.report({"WARNING"}, _t("Zaznacz płaskie ściany w Edit Mode."))
            return {"CANCELLED"}

        plan = _uniform_plan(context, pal, reg)
        if plan is not None:
            try:
                patches = split_patches(
                    bm, selected, obj.matrix_world, plan, settings.proj_rotation_deg,
                    (settings.proj_offset_u, settings.proj_offset_v),
                )
            except TooManyCuts:
                self.report({"WARNING"}, _t("Kafelek jest za mały na tak dużą ścianę; zmniejsz px/m."))
                return {"CANCELLED"}
            out_faces = [f for cells, *_ in patches for f in cells]
            for face in out_faces:
                face.select = True
            bm.select_flush_mode()
        else:
            out_faces, _ = subdivide_coplanar_patches(
                bm,
                selected,
                obj.matrix_world,
                tile_width=reg.world_width * settings.proj_scale_u,
                tile_height=reg.world_height * settings.proj_scale_v,
                rotation_deg=settings.proj_rotation_deg,
            )
        bmesh.update_edit_mesh(obj.data)
        self.report({"INFO"}, _t("Pocięto zaznaczenie na {0} face'ów.").format(len(out_faces)))
        return {"FINISHED"}


_classes = (
    PRST_OT_apply_region,
    PRST_OT_apply_swatch,
    PRST_OT_rotate_sync,
    PRST_OT_subdivide_only,
)


def register():
    for cls in _classes:
        register_class(cls)


def unregister():
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
