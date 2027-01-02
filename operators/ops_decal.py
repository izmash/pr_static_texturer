"""Operators for overlays: hiding dirt and cracks, placing details."""

import traceback
from collections.abc import Sequence
from dataclasses import dataclass

import bmesh
import bpy
import gpu
from bpy.props import EnumProperty
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Vector

from ..core.bf2_compat import ensure_uv_layer, inspect_bf2_material
from ..core.decal import (
    DecalError,
    Placement,
    detail_size,
    make_patch,
    make_plane,
    rect_corners,
    surface_under_ray,
    uses_patch,
)
from ..core.i18n import register_classes, translate, unregister_classes
from ..core.library import current_palette, find_palette
from ..core.mesh_access import MeshEdit, edit_mesh, target_meshes
from ..core.palette_store import Rect
from ..core.textures import (
    forget_visible_bounds,
    material_empty_uv,
    palette_image,
    use_straight_alpha,
    visible_bounds,
)
from ..core.uv_math import collapse_uv, compute_face_basis
from ..properties import (
    PRPaletteEntry,
    PRPaletteRegion,
    get_active_palette,
    get_active_region,
    get_settings,
)

MAPS_BY_LAYERS = {
    "BOTH": ("Dirt", "Crack"),
    "DIRT": ("Dirt",),
    "CRACK": ("Crack",),
}

STATUS_TEXT = (
    "KLIK: umieść   |   Shift+klik: umieść i kontynuuj   |   "
    "Ctrl+kółko: rozmiar   |   R: obrót 90°   |   "
    "Shift+kółko: obrót 15°   |   Esc / PPM: koniec"
)

WHEEL_SCALE_STEP = 1.1
WHEEL_ROTATION_STEP = 15.0
KEY_ROTATION_STEP = 90.0
WHEEL_EVENTS = {"WHEELUPMOUSE", "WHEELDOWNMOUSE"}
MOVE_EVENTS = {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}

OUTLINE_COLOR = (0.25, 1.0, 0.35, 1.0)
# The overlay cannot multiply colours, so dirt is shown half transparent.
DIRT_PREVIEW_OPACITY = 0.65


class PRST_OT_clear_detail_maps(bpy.types.Operator):
    """Hide dirt or cracks by moving UVs to an empty spot."""

    bl_idname = "prst.clear_detail_maps"
    bl_label = "Bez brudu i pęknięć"
    bl_description = (
        "Ustaw UV ścian na pustym miejscu tekstury (białe w _di, "
        "przezroczyste w _cr), żeby warstwa była niewidoczna. "
        "Edit Mode: zaznaczone ściany, Object Mode: całe obiekty"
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

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Clear the chosen maps on the selected faces or objects."""
        objects = target_meshes(context)
        if not objects:
            self.report({"WARNING"}, translate("Zaznacz obiekt lub ściany."))
            return {"CANCELLED"}
        face_count = 0
        has_faces = False
        unusable_textures: set[str] = set()
        for obj in objects:
            with edit_mesh(obj) as edit:
                has_faces |= bool(edit.faces)
                cleared_count = self._clear(obj, edit, unusable_textures)
                edit.is_changed = cleared_count > 0
                face_count += cleared_count
        self._report_result(face_count, has_faces, unusable_textures)
        return {"FINISHED"} if face_count else {"CANCELLED"}

    def _clear(
        self,
        obj: bpy.types.Object,
        edit: MeshEdit,
        unusable_textures: set[str],
    ) -> int:
        """Clear the maps of one object.

        Args:
            obj: Object to change.
            edit: Its opened mesh.
            unusable_textures: Collects names of textures that are missing
                or have no empty spot.

        Returns:
            Number of changed faces.
        """
        faces_by_slot: dict[int, list[bmesh.types.BMFace]] = {}
        for face in edit.faces:
            faces_by_slot.setdefault(face.material_index, []).append(face)

        jobs = []
        for slot_index, faces in faces_by_slot.items():
            if slot_index >= len(obj.material_slots):
                continue
            material = obj.material_slots[slot_index].material
            info = inspect_bf2_material(material)
            if info is None:
                continue
            for map_type in MAPS_BY_LAYERS[self.layers]:
                if map_type not in info.maps:
                    continue
                empty_uv = material_empty_uv(material, map_type)
                if empty_uv is None:
                    texture_name = info.maps[map_type].rpartition("/")[2]
                    unusable_textures.add(texture_name)
                else:
                    channel = info.channel_for(map_type)
                    jobs.append((faces, channel, empty_uv))

        # New layers invalidate earlier handles, so create them all first.
        for _, channel, _ in jobs:
            ensure_uv_layer(edit.bm, channel)
        changed_faces = set()
        for faces, channel, empty_uv in jobs:
            collapse_uv(faces, ensure_uv_layer(edit.bm, channel), empty_uv)
            changed_faces.update(faces)
        return len(changed_faces)

    def _report_result(
        self, face_count: int, has_faces: bool, unusable_textures: set[str]
    ) -> None:
        if unusable_textures:
            level = "WARNING"
            text = translate(
                "Brak pustego miejsca lub pliku tekstury: {0}"
            ).format(", ".join(sorted(unusable_textures)))
        elif not has_faces:
            level = "WARNING"
            text = translate("Zaznacz ściany.")
        elif not face_count:
            level = "INFO"
            text = translate(
                "Materiał nie używa tych tekstur, nie ma czego czyścić."
            )
        else:
            level = "INFO"
            map_names = translate(" i ").join(MAPS_BY_LAYERS[self.layers])
            text = translate("Wyczyszczono {0} na {1} ścianach.").format(
                map_names, face_count
            )
        self.report({level}, text)


@dataclass(frozen=True)
class _Preview:
    """Detail drawn under the mouse before it is placed."""

    image_name: str
    rect: Rect
    corners: Sequence[Vector]
    opacity: float


@dataclass
class _PlacementSession:
    """State shared by the running placement tool and its drawing."""

    should_stop: bool = False
    preview: _Preview | None = None


@dataclass(frozen=True)
class _Target:
    """Everything needed to draw or create the detail under the mouse."""

    wall: bpy.types.Object
    palette: PRPaletteEntry
    region: PRPaletteRegion
    image: bpy.types.Image
    rect: Rect
    placement: Placement
    is_patch: bool


_session: _PlacementSession | None = None


def is_placing() -> bool:
    """Return whether the placement tool is waiting for a click."""
    return _session is not None


def _contains(region: bpy.types.Region, x: int, y: int) -> bool:
    return (
        region.width > 1
        and region.height > 1
        and region.x <= x < region.x + region.width
        and region.y <= y < region.y + region.height
    )


def _view_under_mouse(
    context: bpy.types.Context, event: bpy.types.Event
) -> tuple[bpy.types.Area, bpy.types.Region] | None:
    """Return the 3D View under the mouse, unless a sidebar covers it."""
    for area in context.screen.areas:
        if area.type != "VIEW_3D":
            continue
        regions = [
            region
            for region in area.regions
            if _contains(region, event.mouse_x, event.mouse_y)
        ]
        if len(regions) == 1 and regions[0].type == "WINDOW":
            return area, regions[0]
    return None


class PRST_OT_place_detail(bpy.types.Operator):
    """Place the active tile on a clicked surface as its own object.

    The tool keeps running until the user places a detail without Shift or
    cancels it. Pressing the button again also stops it.
    """

    bl_idname = "prst.place_detail"
    bl_label = "Umieść detal jako plane"
    bl_description = (
        "Kliknij powierzchnię w widoku 3D, aby położyć na niej wybrany "
        "kafelek jako osobny obiekt, w proporcjach i rozmiarze z tekstury"
    )
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        """Allow the tool when a tile is active or the tool is running."""
        return is_placing() or get_active_region(context) is not None

    def invoke(
        self, context: bpy.types.Context, _event: bpy.types.Event
    ) -> set[str]:
        """Start the tool, or stop it when it is running."""
        global _session
        if _session is not None:
            _session.should_stop = True
            return {"CANCELLED"}
        problem = self._find_problem(context)
        if problem:
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}

        self.edited_object_name = ""
        if context.mode != "OBJECT":
            if context.mode == "EDIT_MESH":
                self.edited_object_name = context.edit_object.name
            bpy.ops.object.mode_set(mode="OBJECT")
        forget_visible_bounds()
        self.rotation_deg = 0.0
        self.placed_count = 0
        _session = _PlacementSession()
        self.draw_handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_preview, (_session,), "WINDOW", "POST_VIEW"
        )
        context.workspace.status_text_set(translate(STATUS_TEXT))
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    @staticmethod
    def _find_problem(context: bpy.types.Context) -> str:
        """Activate the shown palette and return why it cannot be used."""
        settings = get_settings(context)
        palette = current_palette(context)
        if palette is None or not palette.regions:
            return translate("Wybierz kafelek z listy.")
        index, _ = find_palette(settings, palette.texture_key)
        settings.active_palette_index = index
        if palette_image(context, palette) is None:
            return translate("Otwórz {0} w UV Editorze.").format(
                palette.texture_key
            )
        if all(area.type != "VIEW_3D" for area in context.screen.areas):
            return translate("W tym układzie okna nie ma widoku 3D.")
        return ""

    def _finish(self, context: bpy.types.Context) -> set[str]:
        global _session
        bpy.types.SpaceView3D.draw_handler_remove(self.draw_handle, "WINDOW")
        _session = None
        context.workspace.status_text_set(None)
        context.window.cursor_modal_restore()
        for area in context.screen.areas:
            area.tag_redraw()
            if area.type == "VIEW_3D":
                area.header_text_set(None)
        if self.placed_count:
            return {"FINISHED"}
        objects = context.view_layer.objects
        edited = objects.get(self.edited_object_name)
        if edited is not None and objects.active == edited:
            bpy.ops.object.mode_set(mode="EDIT")
        return {"CANCELLED"}

    def modal(
        self, context: bpy.types.Context, event: bpy.types.Event
    ) -> set[str]:
        """Handle an event; an error ends the tool instead of hanging it."""
        try:
            return self._handle_event(context, event)
        except Exception as error:  # noqa: BLE001
            traceback.print_exc()
            self._finish(context)
            self.report(
                {"ERROR"},
                translate("Umieszczanie przerwane: {0}").format(error),
            )
            return {"CANCELLED"}

    def _handle_event(
        self, context: bpy.types.Context, event: bpy.types.Event
    ) -> set[str]:
        is_press = event.value == "PRESS"
        if (
            _session is None
            or _session.should_stop
            or context.mode != "OBJECT"
            or (is_press and event.type == "ESC")
        ):
            return self._finish(context)
        view = _view_under_mouse(context, event)
        if view is None:
            self._hide_preview(context)
            return {"PASS_THROUGH"}
        if is_press and event.type == "RIGHTMOUSE":
            return self._finish(context)

        area, region = view
        is_handled = True
        if event.type in MOVE_EVENTS:
            is_handled = False
        elif is_press and event.type == "LEFTMOUSE":
            target = self._find_target(context, area, region, event)
            is_placed = target is not None and self._place(context, target)
            if is_placed and not event.shift:
                return self._finish(context)
        elif not self._adjust(context, event):
            return {"PASS_THROUGH"}  # view navigation keeps working
        context.window.cursor_modal_set("CROSSHAIR")
        target = self._find_target(context, area, region, event)
        self._show_preview(context, area, target)
        return {"RUNNING_MODAL"} if is_handled else {"PASS_THROUGH"}

    def _adjust(
        self, context: bpy.types.Context, event: bpy.types.Event
    ) -> bool:
        """Resize or rotate the detail; return whether the event did it."""
        is_wheel = event.type in WHEEL_EVENTS
        is_wheel_up = event.type == "WHEELUPMOUSE"
        if is_wheel and event.ctrl:
            # Fewer pixels per metre make the detail larger.
            factor = 1 / WHEEL_SCALE_STEP if is_wheel_up else WHEEL_SCALE_STEP
            get_settings(context).decal_px_per_m *= factor
            return True
        if is_wheel and event.shift:
            step = WHEEL_ROTATION_STEP if is_wheel_up else -WHEEL_ROTATION_STEP
        elif event.type == "R" and event.value == "PRESS":
            step = KEY_ROTATION_STEP
        else:
            return False
        self.rotation_deg = (self.rotation_deg + step) % 360.0
        return True

    def _find_target(
        self,
        context: bpy.types.Context,
        area: bpy.types.Area,
        view: bpy.types.Region,
        event: bpy.types.Event,
    ) -> _Target | None:
        settings = get_settings(context)
        palette, region = (
            get_active_palette(context),
            get_active_region(context),
        )
        if region is None:
            return None
        image = palette_image(context, palette)
        if image is None or not image.size[0]:
            return None
        if region.role == "CRACK":
            use_straight_alpha(image)
        rect = visible_bounds(image, region.bounds(), region.role)
        if rect is None:
            return None
        view_3d = area.spaces.active.region_3d
        mouse = (event.mouse_x - view.x, event.mouse_y - view.y)
        hit = surface_under_ray(
            context,
            view3d_utils.region_2d_to_origin_3d(view, view_3d, mouse),
            view3d_utils.region_2d_to_vector_3d(view, view_3d, mouse),
        )
        if hit is None:
            return None
        placement = Placement(
            center=hit.location,
            axes=compute_face_basis(hit.normal, self.rotation_deg),
            size=detail_size(image, rect, settings.decal_px_per_m),
            # A detail over another one goes a step higher, so they do not
            # flicker.
            offset=settings.decal_offset * (1 + hit.details_above),
        )
        return _Target(
            wall=hit.obj,
            palette=palette,
            region=region,
            image=image,
            rect=rect,
            placement=placement,
            is_patch=uses_patch(settings.decal_mode, region.role),
        )

    @staticmethod
    def _hide_preview(context: bpy.types.Context) -> None:
        """Clean up after the mouse has left the 3D View."""
        if _session.preview is not None:
            _session.preview = None
            for area in context.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()
        context.window.cursor_modal_restore()

    @staticmethod
    def _show_preview(
        context: bpy.types.Context,
        area: bpy.types.Area,
        target: _Target | None,
    ) -> None:
        area.tag_redraw()
        if target is None:
            _session.preview = None
            area.header_text_set(
                translate(
                    "Najedź na powierzchnię (albo wybierz inny kafelek, "
                    "jeśli ten jest pusty)"
                )
            )
            return
        is_dirt = target.region.role == "DIRT"
        _session.preview = _Preview(
            image_name=target.image.name,
            rect=target.rect,
            corners=target.placement.corners(),
            opacity=DIRT_PREVIEW_OPACITY if is_dirt else 1.0,
        )
        kind = translate(
            "łatka ze ściany" if target.is_patch else "osobny plane"
        )
        width, height = target.placement.size
        pixels_per_metre = get_settings(context).decal_px_per_m
        area.header_text_set(
            f"{target.region.name}:  {width:.2f} × {height:.2f} m   "
            f"({pixels_per_metre:.0f} px/m, {kind})"
        )

    def _place(self, context: bpy.types.Context, target: _Target) -> bool:
        """Create the detail and return whether it was possible."""
        covers_dirt = False
        try:
            if target.is_patch:
                obj, covers_dirt = make_patch(
                    context,
                    target.wall,
                    target.palette.texture_key,
                    target.region,
                    target.rect,
                    target.placement,
                )
            else:
                obj = make_plane(
                    context,
                    target.wall,
                    target.image,
                    target.region,
                    target.rect,
                    target.placement,
                )
        except DecalError as error:
            self.report({"WARNING"}, str(error))
            return False
        self.placed_count += 1
        self._report_placed(obj, covers_dirt, target.placement.size)
        bpy.ops.ed.undo_push(message=translate("Umieść detal"))
        return True

    def _report_placed(
        self,
        obj: bpy.types.Object,
        covers_dirt: bool,
        size: tuple[float, float],
    ) -> None:
        if covers_dirt:
            level = "WARNING"
            text = translate(
                "'{0}': ściana ma tu własny brud, krawędź łatki może być "
                "widoczna. Pomaga 'Bez _di' na tej ścianie."
            ).format(obj.name)
        elif not getattr(obj.data.materials[0], "is_bf2_material", False):
            level = "WARNING"
            text = translate(
                "'{0}': materiał tylko do podglądu. Do eksportu ustaw "
                "ścieżkę moda w dodatku BF2."
            ).format(obj.name)
        else:
            level = "INFO"
            text = translate(
                "Umieszczono '{0}' ({1:.2f} × {2:.2f} m)."
            ).format(obj.name, *size)
        self.report({level}, text)


def _draw_preview(session: _PlacementSession) -> None:
    preview = session.preview
    if preview is None:
        return
    image = bpy.data.images.get(preview.image_name)
    if image is None:
        return
    points = [tuple(corner) for corner in preview.corners]
    gpu.state.depth_test_set("LESS_EQUAL")
    try:
        gpu.state.blend_set("ALPHA_PREMULT")
        shader = gpu.shader.from_builtin("IMAGE_COLOR")
        batch = batch_for_shader(
            shader,
            "TRIS",
            {"pos": points, "texCoord": rect_corners(preview.rect)},
            indices=((0, 1, 2), (0, 2, 3)),
        )
        shader.bind()
        shader.uniform_sampler("image", gpu.texture.from_image(image))
        shader.uniform_float("color", (preview.opacity,) * 4)
        batch.draw(shader)

        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE")
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        batch = batch_for_shader(
            shader,
            "LINES",
            {"pos": points},
            indices=((0, 1), (1, 2), (2, 3), (3, 0)),
        )
        shader.bind()
        shader.uniform_float("color", OUTLINE_COLOR)
        batch.draw(shader)
    finally:
        gpu.state.blend_set("NONE")
        gpu.state.depth_test_set("NONE")


CLASSES = (PRST_OT_clear_detail_maps, PRST_OT_place_detail)


def register() -> None:
    """Register the operators."""
    register_classes(CLASSES)


def unregister() -> None:
    """Unregister the operators."""
    unregister_classes(CLASSES)
