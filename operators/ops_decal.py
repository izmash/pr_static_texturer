"""'Empty' Dirt / Crack and placing details as separate planes with a click in the 3D view."""

import bmesh
import bpy
import gpu
from bpy.props import EnumProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader

from ..core.i18n import _t, register_class
from ..core.bf2_compat import ensure_uv_layer_bm, inspect_bf2_material
from ..core.decal import (
    DecalError,
    corners,
    detail_size,
    make_patch,
    make_plane,
    surface_under_ray,
    uses_patch,
)
from ..core.library import current_palette, find_palette
from ..core.textures import (
    forget_visible_bounds,
    material_empty_uv,
    palette_image,
    use_straight_alpha,
    visible_bounds,
)
from ..core.uv_math import compute_face_basis
from ..properties import get_active_palette, get_active_region, get_settings
from .ops_apply import _iter_target_mesh_objects

_STATUS = (
    "KLIK: umieść   |   Shift+klik: umieść i kontynuuj   |   Ctrl+kółko: rozmiar   |   "
    "R: obrót 90°   |   Shift+kółko: obrót 15°   |   Esc / PPM: koniec"
)


class PRST_OT_clear_detail_maps(bpy.types.Operator):
    bl_idname = "prst.clear_detail_maps"
    bl_label = "Bez brudu i pęknięć"
    bl_description = (
        "Ustaw UV ścian na pustym miejscu tekstury (białe w _di, przezroczyste w _cr), "
        "żeby warstwa była niewidoczna. Edit Mode: zaznaczone ściany, Object Mode: całe obiekty"
    )
    bl_options = {"REGISTER", "UNDO"}

    layers: EnumProperty(
        name="Warstwy",
        items=[
            ("BOTH", "_di i _cr", "Wyczyść brud i pęknięcia"),
            ("DIRT", "_di", "Wyczyść tylko brud"),
            ("CRACK", "_cr", "Wyczyść tylko pęknięcia / dekale"),
        ],
        default="BOTH",
    )

    def execute(self, context):
        objs, is_edit = _iter_target_mesh_objects(context)
        if not objs:
            self.report({"WARNING"}, _t("Zaznacz obiekt lub ściany."))
            return {"CANCELLED"}
        wanted = {"BOTH": ("Dirt", "Crack"), "DIRT": ("Dirt",), "CRACK": ("Crack",)}[self.layers]
        done, had_faces, failed = 0, False, set()
        for obj in objs:
            if is_edit:
                bm = bmesh.from_edit_mesh(obj.data)
            else:
                bm = bmesh.new()
                bm.from_mesh(obj.data)
            by_slot = {}
            for face in bm.faces:
                if face.select or not is_edit:
                    by_slot.setdefault(face.material_index, []).append(face)
            had_faces |= bool(by_slot)
            jobs = []
            for index, faces in by_slot.items():
                material = obj.material_slots[index].material if index < len(obj.material_slots) else None
                info = inspect_bf2_material(material)
                for map_type in wanted:
                    if info is None or map_type not in info.maps:
                        continue
                    point = material_empty_uv(material, map_type)
                    if point is None:
                        failed.add(info.maps[map_type].rpartition("/")[2])
                    else:
                        jobs.append((faces, info.channel_for(map_type), point))
            # Adding a UV layer invalidates layer handles, so create all of them first.
            for channel in {channel for _, channel, _ in jobs}:
                ensure_uv_layer_bm(bm, channel)
            changed = set()
            for faces, channel, point in jobs:
                layer = ensure_uv_layer_bm(bm, channel)
                for face in faces:
                    for loop in face.loops:
                        loop[layer].uv = point
                changed.update(faces)
            done += len(changed)
            if is_edit:
                bmesh.update_edit_mesh(obj.data)
            else:
                if changed:
                    bm.to_mesh(obj.data)
                    obj.data.update()
                bm.free()

        if failed:
            self.report({"WARNING"}, _t("Brak pustego miejsca lub pliku tekstury: {0}").format(', '.join(sorted(failed))))
        elif not had_faces:
            self.report({"WARNING"}, _t("Zaznacz ściany."))
        elif not done:
            self.report({"INFO"}, _t("Materiał nie używa tych tekstur, nie ma czego czyścić."))
        else:
            self.report({"INFO"}, _t("Wyczyszczono {0} na {1} ścianach.").format(_t(" i ").join(wanted), done))
        return {"FINISHED"} if done else {"CANCELLED"}


class PRST_OT_place_detail(bpy.types.Operator):
    bl_idname = "prst.place_detail"
    bl_label = "Umieść detal jako plane"
    bl_description = (
        "Kliknij powierzchnię w widoku 3D, aby położyć na niej wybrany kafelek "
        "jako osobny obiekt, w proporcjach i rozmiarze z tekstury"
    )
    bl_options = {"REGISTER"}

    running = None

    @classmethod
    def poll(cls, context):
        return cls.running is not None or get_active_region(context) is not None

    def invoke(self, context, event):
        cls = PRST_OT_place_detail
        if cls.running is not None:  # second press of the button
            cls.running["stop"] = True
            return {"CANCELLED"}
        settings = get_settings(context)
        palette = current_palette(context)
        if palette is None or not palette.regions:
            self.report({"WARNING"}, _t("Wybierz kafelek z listy."))
            return {"CANCELLED"}
        settings.active_palette_index = find_palette(settings, palette.texture_key)[0]
        if palette_image(context, palette) is None:
            self.report({"WARNING"}, _t("Otwórz {0} w UV Editorze.").format(palette.texture_key))
            return {"CANCELLED"}
        if not any(a.type == "VIEW_3D" for a in context.screen.areas):
            self.report({"WARNING"}, _t("W tym układzie okna nie ma widoku 3D."))
            return {"CANCELLED"}
        self.edit_object = ""
        if context.mode != "OBJECT":
            if context.mode == "EDIT_MESH":
                self.edit_object = context.edit_object.name
            bpy.ops.object.mode_set(mode="OBJECT")
        forget_visible_bounds()
        self.angle = 0.0
        self.placed = 0
        cls.running = {"stop": False, "preview": None}
        self.handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_preview, (cls.running,), "WINDOW", "POST_VIEW"
        )
        context.workspace.status_text_set(_t(_STATUS))
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _finish(self, context):
        bpy.types.SpaceView3D.draw_handler_remove(self.handle, "WINDOW")
        PRST_OT_place_detail.running = None
        context.workspace.status_text_set(None)
        context.window.cursor_modal_restore()
        for area in context.screen.areas:
            area.tag_redraw()
            if area.type == "VIEW_3D":
                area.header_text_set(None)
        if self.placed:
            return {"FINISHED"}
        obj = context.view_layer.objects.get(self.edit_object)
        if obj is not None and context.view_layer.objects.active == obj:
            bpy.ops.object.mode_set(mode="EDIT")
        return {"CANCELLED"}

    # ------------------------------------------------------------ picking
    @staticmethod
    def _view_under_mouse(context, event):
        x, y = event.mouse_x, event.mouse_y
        for area in context.screen.areas:
            if area.type != "VIEW_3D":
                continue
            hits = [r for r in area.regions if r.width > 1 and r.height > 1
                    and r.x <= x < r.x + r.width and r.y <= y < r.y + r.height]
            if len(hits) == 1 and hits[0].type == "WINDOW":  # not over a sidebar
                return area, hits[0]
        return None, None

    def _target(self, context, area, view, event):
        """Everything needed to draw or create the detail under the mouse, or None."""
        settings = get_settings(context)
        palette, region = get_active_palette(context), get_active_region(context)
        if region is None:
            return None
        image = palette_image(context, palette)
        if image is None or not image.size[0]:
            return None
        if region.role == "CRACK":
            use_straight_alpha(image)
        bounds = visible_bounds(image, region.bounds(), region.role)
        if bounds is None:
            return None
        rv3d = area.spaces.active.region_3d
        mouse = (event.mouse_x - view.x, event.mouse_y - view.y)
        origin = view3d_utils.region_2d_to_origin_3d(view, rv3d, mouse)
        direction = view3d_utils.region_2d_to_vector_3d(view, rv3d, mouse)
        surface = surface_under_ray(context, origin, direction)
        if surface is None:
            return None
        location, normal, obj, stacked = surface
        return {
            "object": obj,
            "palette": palette,
            "region": region,
            "image": image,
            "bounds": bounds,
            "center": location,
            "axes": compute_face_basis(normal, self.angle),
            "size": detail_size(image, bounds, settings.decal_px_per_m),
            # A detail over another one goes one step higher, so they do not flicker.
            "offset": settings.decal_offset * (1 + stacked),
            "patch": uses_patch(settings.decal_mode, region.role),
        }

    def _update_preview(self, context, area, target):
        running = PRST_OT_place_detail.running
        if target is None:
            running["preview"] = None
            area.header_text_set(_t("Najedź na powierzchnię (albo wybierz inny kafelek, jeśli ten jest pusty)"))
        else:
            region, size = target["region"], target["size"]
            running["preview"] = {
                "image": target["image"].name,
                "bounds": target["bounds"],
                "corners": corners(target["center"], target["axes"], size, target["offset"]),
                # The overlay cannot multiply, so dirt is previewed half transparent.
                "opacity": 0.65 if region.role == "DIRT" else 1.0,
            }
            kind = _t("łatka ze ściany") if target["patch"] else _t("osobny plane")
            area.header_text_set(
                f"{region.name}:  {size[0]:.2f} × {size[1]:.2f} m   "
                f"({get_settings(context).decal_px_per_m:.0f} px/m, {kind})"
            )
        area.tag_redraw()

    def _place(self, context, target):
        args = (target["bounds"], target["center"], target["axes"], target["size"], target["offset"])
        try:
            if target["patch"]:
                obj, covers_dirt = make_patch(
                    context, target["object"], target["palette"].texture_key, target["region"], *args
                )
            else:
                obj = make_plane(context, target["object"], target["image"], target["region"], *args)
                covers_dirt = False
        except DecalError as exc:
            self.report({"WARNING"}, str(exc))
            return False
        self.placed += 1
        width, height = target["size"]
        if covers_dirt:
            self.report(
                {"WARNING"},
                _t(
                    "'{0}': ściana ma tu własny brud, krawędź łatki może być widoczna. Pomaga 'Bez _di' na "
                    "tej ścianie."
                ).format(obj.name),
            )
        elif not getattr(obj.data.materials[0], "is_bf2_material", False):
            self.report(
                {"WARNING"},
                _t(
                    "'{0}': materiał tylko do podglądu. Do eksportu ustaw ścieżkę moda w dodatku BF2."
                ).format(obj.name),
            )
        else:
            self.report({"INFO"}, _t("Umieszczono '{0}' ({1:.2f} × {2:.2f} m).").format(obj.name, width, height))
        bpy.ops.ed.undo_push(message=_t("Umieść detal"))
        return True

    # ------------------------------------------------------------ events
    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except Exception as exc:  # never leave a dead modal handler behind
            import traceback
            traceback.print_exc()
            self._finish(context)
            self.report({"ERROR"}, _t("Umieszczanie przerwane: {0}").format(exc))
            return {"CANCELLED"}

    def _modal(self, context, event):
        running = PRST_OT_place_detail.running
        if running is None or running["stop"] or context.mode != "OBJECT":
            return self._finish(context)
        if event.type == "ESC" and event.value == "PRESS":
            return self._finish(context)
        area, view = self._view_under_mouse(context, event)
        if area is None:
            if running["preview"] is not None:
                running["preview"] = None
                for other in context.screen.areas:
                    if other.type == "VIEW_3D":
                        other.tag_redraw()
            context.window.cursor_modal_restore()
            return {"PASS_THROUGH"}
        if event.type == "RIGHTMOUSE" and event.value == "PRESS":
            return self._finish(context)

        settings = get_settings(context)
        handled = event.value == "PRESS"
        if event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"} and event.ctrl:
            factor = 1.1 if event.type == "WHEELDOWNMOUSE" else 1.0 / 1.1
            settings.decal_px_per_m *= factor
        elif event.type in {"WHEELUPMOUSE", "WHEELDOWNMOUSE"} and event.shift:
            self.angle = (self.angle + (15.0 if event.type == "WHEELUPMOUSE" else -15.0)) % 360.0
        elif event.type == "R" and event.value == "PRESS":
            self.angle = (self.angle + 90.0) % 360.0
        elif event.type == "LEFTMOUSE" and event.value == "PRESS":
            target = self._target(context, area, view, event)
            if target is not None and self._place(context, target) and not event.shift:
                return self._finish(context)
        elif event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            handled = False
        else:
            return {"PASS_THROUGH"}  # view navigation keeps working
        context.window.cursor_modal_set("CROSSHAIR")
        self._update_preview(context, area, self._target(context, area, view, event))
        return {"RUNNING_MODAL"} if handled else {"PASS_THROUGH"}


def _draw_preview(running):
    preview = running["preview"]
    image = bpy.data.images.get(preview["image"]) if preview else None
    if image is None:
        return
    points = [tuple(p) for p in preview["corners"]]
    u0, v0, u1, v1 = preview["bounds"]
    gpu.state.depth_test_set("LESS_EQUAL")
    try:
        opacity = preview["opacity"]
        gpu.state.blend_set("ALPHA_PREMULT")
        shader = gpu.shader.from_builtin("IMAGE_COLOR")
        batch = batch_for_shader(
            shader, "TRIS",
            {"pos": points, "texCoord": ((u0, v0), (u1, v0), (u1, v1), (u0, v1))},
            indices=((0, 1, 2), (0, 2, 3)),
        )
        shader.bind()
        shader.uniform_sampler("image", gpu.texture.from_image(image))
        shader.uniform_float("color", (opacity, opacity, opacity, opacity))
        batch.draw(shader)

        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE")
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        batch = batch_for_shader(shader, "LINES", {"pos": points}, indices=((0, 1), (1, 2), (2, 3), (3, 0)))
        shader.bind()
        shader.uniform_float("color", (0.25, 1.0, 0.35, 1.0))
        batch.draw(shader)
    finally:
        gpu.state.blend_set("NONE")
        gpu.state.depth_test_set("NONE")


_classes = (PRST_OT_clear_detail_maps, PRST_OT_place_detail)


def register():
    for cls in _classes:
        register_class(cls)


def unregister():
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
