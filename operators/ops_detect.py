"""Tile editor for the UV Editor and operators that find tiles."""

import contextlib
import traceback
from collections.abc import Collection, Sequence
from dataclasses import dataclass

import bmesh
import bpy
import numpy as np

from ..core.bf2_compat import (
    BASE_UV_INDEX,
    CRACK_UV_INDEX_WITH_DIRT,
    CRACK_UV_INDEX_WITHOUT_DIRT,
    DETAIL_UV_INDEX,
    DIRT_UV_INDEX,
    find_material_image,
    inspect_bf2_material,
    uv_layer_name,
)
from ..core.i18n import register_classes, translate, unregister_classes
from ..core.library import (
    current_palette,
    fill_regions,
    find_palette,
    palette_for,
    save_to_library,
)
from ..core.mesh_access import read_bmesh
from ..core.palette_store import (
    Rect,
    clamp,
    infer_fit_mode,
    layout_key,
    role_from_name,
)
from ..core.region_detect import (
    generate_grid_rects,
    island_rects,
    match_tiles,
    overlap_area,
    rect_area,
    snap_line,
    suggest_regions,
)
from ..core.textures import image_pixels
from ..properties import PRPaletteEntry, PRPaletteRegion, get_settings
from ..ui.uv_overlay import state, tag_redraw_uv_editors

Point = tuple[float, float]

NAME_PREFIX_BY_ROLE = {
    "DETAIL": "Trim",
    "BASE": "Kolor",
    "DIRT": "Brud",
    "CRACK": "Dekal",
}
MAP_TYPE_BY_ROLE = {
    "DETAIL": "Detail",
    "BASE": "Base",
    "DIRT": "Dirt",
    "CRACK": "Crack",
}
UV_CHANNELS_BY_ROLE = {
    "DETAIL": (DETAIL_UV_INDEX,),
    "BASE": (BASE_UV_INDEX,),
    "DIRT": (DIRT_UV_INDEX,),
    "CRACK": (CRACK_UV_INDEX_WITH_DIRT, CRACK_UV_INDEX_WITHOUT_DIRT),
}

NUMBER_NAMES = (
    "TWO",
    "THREE",
    "FOUR",
    "FIVE",
    "SIX",
    "SEVEN",
    "EIGHT",
    "NINE",
)
PART_COUNT_BY_KEY = {
    name: count for count, name in enumerate(NUMBER_NAMES, start=2)
} | {f"NUMPAD_{count}": count for count in range(2, 10)}

MOVE_EVENTS = {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}
FINISH_EVENTS = {"ESC", "RIGHTMOUSE", "RET", "NUMPAD_ENTER"}

MAX_UNDO_STEPS = 50
MAX_COVERED_SHARE = 0.3

# Distances on the screen, in pixels.
DRAG_DISTANCE = 5
BORDER_GRAB_DISTANCE = 4
SNAP_DISTANCE = 8.0

MIN_TILE_PIXELS = 4
SAME_LINE_TOLERANCE = 1e-4
IMAGE_EDGE_TOLERANCE = 0.0005
# Smallest part left by a cut, as a share of the texture.
MIN_CUT_HEIGHT = 0.002
MIN_CUT_WIDTH = 0.004


def _hide_gloss(image: bpy.types.Image, role: str) -> None:
    """Show the colours of a _de texture, whose alpha is gloss."""
    if role == "DETAIL" and image.alpha_mode == "STRAIGHT":
        image.alpha_mode = "CHANNEL_PACKED"


def _image_to_edit(context: bpy.types.Context) -> bpy.types.Image | None:
    """Return the image in the UV Editor.

    An empty editor gets the Detail map of the active material.
    """
    space = context.space_data
    is_image_editor = space is not None and space.type == "IMAGE_EDITOR"
    if is_image_editor and space.image is not None:
        return space.image
    obj = context.active_object
    if obj is None:
        return None
    image = find_material_image(obj.active_material)
    if image is not None and is_image_editor:
        space.image = image
    return image


def _next_name(palette: PRPaletteEntry, role: str) -> str:
    """Return the first free name such as Trim_01."""
    used_names = {region.name for region in palette.regions}
    prefix = translate(NAME_PREFIX_BY_ROLE[role])
    number = 1
    while f"{prefix}_{number:02d}" in used_names:
        number += 1
    return f"{prefix}_{number:02d}"


def _set_bounds(
    region: PRPaletteRegion, rect: Rect, pixels: np.ndarray | None
) -> None:
    """Move a tile and refresh its colour mark."""
    region.set_bounds(rect)
    if pixels is None:
        return
    height, width = pixels.shape[:2]
    left, bottom = int(rect[0] * width), int(rect[1] * height)
    right = max(left + 1, int(rect[2] * width))
    top = max(bottom + 1, int(rect[3] * height))
    sample = pixels[bottom:top:4, left:right:4, :3]
    color = sample.reshape(-1, 3).mean(axis=0)
    region.color_hint = [clamp(float(c), 0.0, 1.0) for c in color]


def _add_region(
    palette: PRPaletteEntry, rect: Rect, role: str, pixels: np.ndarray | None
) -> None:
    """Add a tile with a free name and make it active."""
    name = _next_name(palette, role)
    region = palette.regions.add()
    region.name = name
    region.role = role
    region.fit_mode = infer_fit_mode(rect)
    _set_bounds(region, rect, pixels)
    palette.active_region_index = len(palette.regions) - 1


def _add_missing(
    palette: PRPaletteEntry,
    rects: Sequence[Rect],
    role: str,
    pixels: np.ndarray | None,
) -> int:
    """Add tiles where there are none yet and return their number."""
    existing = [region.bounds() for region in palette.regions]
    added_count = 0
    for rect in rects:
        area = rect_area(rect)
        is_covered = any(
            overlap_area(rect, other) > MAX_COVERED_SHARE * area
            for other in existing
        )
        if area > 0.0 and not is_covered:
            _add_region(palette, rect, role, pixels)
            added_count += 1
    return added_count


def _split_evenly(rect: Rect, count: int, is_columns: bool) -> list[Rect]:
    """Split a tile into columns, or into strips from the top down."""
    u0, v0, u1, v1 = rect
    if is_columns:
        step = (u1 - u0) / count
        return [
            (u0 + i * step, v0, u0 + (i + 1) * step, v1) for i in range(count)
        ]
    step = (v1 - v0) / count
    return [
        (u0, v0 + i * step, u1, v0 + (i + 1) * step)
        for i in reversed(range(count))
    ]


def _find_region_at(palette: PRPaletteEntry, uv: Point) -> int | None:
    """Return the index of the smallest tile under a point."""
    hits = []
    for index, region in enumerate(palette.regions):
        rect = region.bounds()
        if rect[0] <= uv[0] <= rect[2] and rect[1] <= uv[1] <= rect[3]:
            hits.append((rect_area(rect), index))
    return min(hits)[1] if hits else None


@dataclass(frozen=True)
class _Border:
    """Line between tiles that the user can drag.

    Attributes:
        axis: ``x`` for a vertical line, ``y`` for a horizontal one.
        position: U or V of the line.
        sides: Tile index and property name of every side on the line.
    """

    axis: str
    position: float
    sides: tuple[tuple[int, str], ...] = ()


def _find_sides(
    palette: PRPaletteEntry, axis: str, position: float
) -> tuple[tuple[int, str], ...]:
    """Return all tile sides on a line, so that neighbours move together."""
    names = ("u0", "u1") if axis == "x" else ("v0", "v1")
    return tuple(
        (index, name)
        for index, region in enumerate(palette.regions)
        for name in names
        if abs(getattr(region, name) - position) < SAME_LINE_TOLERANCE
    )


class PRST_OT_region_editor(bpy.types.Operator):
    """Edit tiles with the mouse directly on the texture.

    The tool keeps running until the user ends it. Pressing the button again
    also stops it.
    """

    bl_idname = "prst.region_editor"
    bl_label = "Edytuj kafelki na teksturze"
    bl_description = (
        "Klik dodaje podpowiedziany kafelek, przeciągnięcie rysuje własny, "
        "S / V dzieli, X usuwa, F nakłada na zaznaczone ściany, Esc kończy"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        """Allow the tool in the UV Editor."""
        return context.area is not None and context.area.type == "IMAGE_EDITOR"

    def invoke(
        self, context: bpy.types.Context, _event: bpy.types.Event
    ) -> set[str]:
        """Start the tool, or stop it when it is running."""
        if state.active:
            state.stop = True
            tag_redraw_uv_editors()
            return {"CANCELLED"}
        image = _image_to_edit(context)
        if image is None:
            self.report(
                {"WARNING"},
                translate("Wybierz teksturę z listy w UV Editorze."),
            )
            return {"CANCELLED"}
        if not self._load_image(context, image):
            self.report(
                {"WARNING"},
                translate(
                    "Nie można odczytać pikseli '{0}' (brak pliku?)."
                ).format(image.name),
            )
            return {"CANCELLED"}

        self.area = context.area
        self.press_position: Point | None = None
        self.dragged_border: _Border | None = None
        space = context.space_data
        self.previous_channels = space.display_channels
        with contextlib.suppress(TypeError):  # image without alpha
            space.display_channels = "COLOR"
        state.reset()
        state.active = True
        state.area_ptr = self.area.as_pointer()
        context.window_manager.modal_handler_add(self)
        tag_redraw_uv_editors()
        return {"RUNNING_MODAL"}

    def _load_image(
        self, context: bpy.types.Context, image: bpy.types.Image
    ) -> bool:
        """Prepare a texture for editing; return False without pixels."""
        pixels = image_pixels(image)
        if pixels is None:
            return False
        # Only the name: undo in Blender invalidates references to images.
        self.image_name = image.name
        self.pixels = pixels
        self.role = role_from_name(image.filepath or image.name)
        _hide_gloss(image, self.role)
        self.history: list[list[dict]] = []
        self.sensitivity: float | None = None
        self.suggestions: list[Rect] = []
        palette_for(context, image)
        self._refresh_suggestions(context)
        return True

    def _refresh_suggestions(self, context: bpy.types.Context) -> None:
        """Search for tiles again after the sensitivity has changed."""
        sensitivity = get_settings(context).detect_sensitivity
        if sensitivity != self.sensitivity:
            self.sensitivity = sensitivity
            self.suggestions = suggest_regions(
                self.pixels, self.role, sensitivity
            )

    def _finish(self, context: bpy.types.Context) -> set[str]:
        state.reset()
        # The area may be gone or show another editor by now.
        with contextlib.suppress(ReferenceError, AttributeError, TypeError):
            space = self.area.spaces.active
            space.display_channels = self.previous_channels
        context.window.cursor_modal_restore()
        tag_redraw_uv_editors()
        return {"FINISHED"}

    def _remember(self, palette: PRPaletteEntry) -> None:
        """Store the tiles for Ctrl+Z."""
        self.history.append([region.to_dict() for region in palette.regions])
        del self.history[:-MAX_UNDO_STEPS]

    def _undo(self, palette: PRPaletteEntry) -> None:
        if not self.history:
            return
        index = palette.active_region_index
        fill_regions(palette, self.history.pop())
        last_index = max(0, len(palette.regions) - 1)
        palette.active_region_index = min(index, last_index)
        save_to_library(palette)

    def _is_over_view(
        self, view: bpy.types.Region, event: bpy.types.Event
    ) -> bool:
        """Return whether the mouse is over the image, not a sidebar."""
        x, y = event.mouse_x, event.mouse_y

        def contains(region: bpy.types.Region) -> bool:
            return (
                region.x <= x < region.x + region.width
                and region.y <= y < region.y + region.height
            )

        return contains(view) and not any(
            region.type != "WINDOW"
            and region.width > 1
            and region.height > 1
            and contains(region)
            for region in self.area.regions
        )

    @staticmethod
    def _to_uv(view: bpy.types.Region, position: Point) -> Point:
        u, v = view.view2d.region_to_view(*position)
        return clamp(u, 0.0, 1.0), clamp(v, 0.0, 1.0)

    @staticmethod
    def _to_screen(view: bpy.types.Region, u: float, v: float) -> Point:
        return view.view2d.view_to_region(u, v, clip=False)

    def _snap_radius(self, view: bpy.types.Region) -> float:
        """Return the snapping distance in pixels of the texture."""
        left, _ = self._to_screen(view, 0.0, 0.0)
        right, _ = self._to_screen(view, 1.0, 0.0)
        zoom = max(1.0, abs(right - left)) / self.pixels.shape[1]
        return clamp(SNAP_DISTANCE / zoom, 2.0, 24.0)

    def _snap(
        self,
        view: bpy.types.Region,
        palette: PRPaletteEntry,
        axis: str,
        position: float,
        stretch: tuple[float, float],
        skipped_regions: Collection[int] = (),
    ) -> float:
        """Move a line to a tile border or to an edge in the texture.

        Args:
            view: Region with the image.
            palette: Tiles whose borders attract the line.
            axis: ``x`` for a vertical line, ``y`` for a horizontal one.
            position: U or V of the line.
            stretch: Part of the line in which edges are searched.
            skipped_regions: Tiles whose borders are ignored.
        """
        height, width = self.pixels.shape[:2]
        size, length = (width, height) if axis == "x" else (height, width)
        low_side = 0 if axis == "x" else 1
        radius = self._snap_radius(view)
        borders = [0.0, 1.0]
        for index, region in enumerate(palette.regions):
            if index not in skipped_regions:
                rect = region.bounds()
                borders += [rect[low_side], rect[low_side + 2]]
        nearest = min(borders, key=lambda border: abs(border - position))
        if abs(nearest - position) * size <= radius:
            return nearest
        line = snap_line(
            self.pixels,
            axis,
            position * size,
            stretch[0] * length,
            stretch[1] * length,
            radius,
        )
        return line / size

    def _round_to_pixel(self, axis: str, position: float) -> float:
        size = self.pixels.shape[1 if axis == "x" else 0]
        return round(position * size) / size

    def _find_suggestion_at(
        self, palette: PRPaletteEntry, uv: Point
    ) -> Rect | None:
        """Return the smallest proposed tile under a point.

        Returns None when existing tiles already cover half of it.
        """
        hits = [
            rect
            for rect in self.suggestions
            if rect[0] <= uv[0] <= rect[2] and rect[1] <= uv[1] <= rect[3]
        ]
        if not hits:
            return None
        suggestion = min(hits, key=rect_area)
        covered_area = sum(
            overlap_area(suggestion, region.bounds())
            for region in palette.regions
        )
        if covered_area >= 0.5 * rect_area(suggestion):
            return None
        return suggestion

    def _find_border_at(
        self, view: bpy.types.Region, palette: PRPaletteEntry, mouse: Point
    ) -> _Border | None:
        """Return the tile border under the mouse.

        Borders lying on the edge of the image cannot be moved.
        """

        def can_grab(position: float, distance: float) -> bool:
            return (
                IMAGE_EDGE_TOLERANCE < position < 1.0 - IMAGE_EDGE_TOLERANCE
                and abs(distance) <= BORDER_GRAB_DISTANCE
            )

        x, y = mouse
        for region in palette.regions:
            u0, v0, u1, v1 = region.bounds()
            x0, y0 = self._to_screen(view, u0, v0)
            x1, y1 = self._to_screen(view, u1, v1)
            if x0 <= x <= x1:
                for v, border_y in ((v0, y0), (v1, y1)):
                    if can_grab(v, y - border_y):
                        return _Border("y", v)
            if y0 <= y <= y1:
                for u, border_x in ((u0, x0), (u1, x1)):
                    if can_grab(u, x - border_x):
                        return _Border("x", u)
        return None

    def _cut_tile(
        self,
        view: bpy.types.Region,
        palette: PRPaletteEntry,
        index: int,
        axis: str,
        uv: Point,
    ) -> None:
        """Cut a tile in two at the mouse."""
        u0, v0, u1, v1 = palette.regions[index].bounds()
        if axis == "y":
            cut = self._snap(view, palette, "y", uv[1], (u0, u1), (index,))
            if v0 + MIN_CUT_HEIGHT < cut < v1 - MIN_CUT_HEIGHT:
                parts = [(u0, cut, u1, v1), (u0, v0, u1, cut)]
                self._replace_tile(palette, index, parts)
        else:
            cut = self._snap(view, palette, "x", uv[0], (v0, v1), (index,))
            if u0 + MIN_CUT_WIDTH < cut < u1 - MIN_CUT_WIDTH:
                parts = [(u0, v0, cut, v1), (cut, v0, u1, v1)]
                self._replace_tile(palette, index, parts)

    def _replace_tile(
        self, palette: PRPaletteEntry, index: int, parts: Sequence[Rect]
    ) -> None:
        """Turn a tile into several; the first one keeps its name."""
        self._remember(palette)
        region = palette.regions[index]
        role = region.role
        region.fit_mode = infer_fit_mode(parts[0])
        _set_bounds(region, parts[0], self.pixels)
        for rect in parts[1:]:
            _add_region(palette, rect, role, self.pixels)
        save_to_library(palette)

    def _delete_tile(self, palette: PRPaletteEntry, index: int) -> None:
        self._remember(palette)
        palette.regions.remove(index)
        last_index = max(0, len(palette.regions) - 1)
        palette.active_region_index = min(index, last_index)
        save_to_library(palette)

    def _add_all_suggestions(self, palette: PRPaletteEntry) -> None:
        self._remember(palette)
        added_count = _add_missing(
            palette, self.suggestions, self.role, self.pixels
        )
        save_to_library(palette)
        self.report(
            {"INFO"}, translate("Dodano {0} kafelków.").format(added_count)
        )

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
                translate("Edytor kafelków przerwany: {0}").format(error),
            )
            return {"CANCELLED"}

    def _find_view(
        self, context: bpy.types.Context
    ) -> bpy.types.Region | None:
        """Return the region with the image, loading a newly shown one.

        Returns None when the tool has nothing to work on any more.
        """
        if (
            state.stop
            or all(area != self.area for area in context.screen.areas)
            or self.area.type != "IMAGE_EDITOR"
        ):
            return None
        image = self.area.spaces.active.image
        is_new_image = image is not None and image.name != self.image_name
        if is_new_image and not self._load_image(context, image):
            return None
        return next((r for r in self.area.regions if r.type == "WINDOW"), None)

    def _handle_event(
        self, context: bpy.types.Context, event: bpy.types.Event
    ) -> set[str]:
        view = self._find_view(context)
        if view is None:
            return self._finish(context)
        image = self.area.spaces.active.image
        if image is None:
            return {"PASS_THROUGH"}
        if self.press_position is None and not self._is_over_view(view, event):
            self._leave_view(context)
            return {"PASS_THROUGH"}
        if event.type in FINISH_EVENTS and event.value == "PRESS":
            return self._finish(context)

        _, palette = find_palette(get_settings(context), image)
        if palette is None:
            palette = palette_for(context, image)
        mouse = (event.mouse_x - view.x, event.mouse_y - view.y)
        if event.type in MOVE_EVENTS:
            self._refresh_suggestions(context)
            result = {"PASS_THROUGH"}
        elif event.type == "LEFTMOUSE":
            result = {"RUNNING_MODAL"}
            if not self._handle_left_button(view, palette, mouse, event.value):
                return result
        elif event.value == "PRESS" and self._handle_key(
            view, palette, mouse, event
        ):
            result = {"RUNNING_MODAL"}
        else:
            return {"PASS_THROUGH"}
        self._update_hover(context, view, palette, mouse, not event.shift)
        tag_redraw_uv_editors()
        return result

    def _handle_left_button(
        self,
        view: bpy.types.Region,
        palette: PRPaletteEntry,
        mouse: Point,
        value: str,
    ) -> bool:
        """Start or finish a click; return whether it was finished."""
        if value == "PRESS":
            self._press(view, palette, mouse)
        elif value == "RELEASE" and self.press_position is not None:
            self._release(view, palette, mouse)
            return True
        return False

    @staticmethod
    def _leave_view(context: bpy.types.Context) -> None:
        """Clean up after the mouse has left the image."""
        if state.hover_uv is None:
            return
        state.hover_uv = None
        state.hover_index = None
        state.suggestion = None
        context.window.cursor_modal_restore()
        tag_redraw_uv_editors()

    def _press(
        self, view: bpy.types.Region, palette: PRPaletteEntry, mouse: Point
    ) -> None:
        """Start a click or a drag."""
        self.press_position = mouse
        self.dragged_border = None
        border = self._find_border_at(view, palette, mouse)
        if border is not None:
            self._remember(palette)
            sides = _find_sides(palette, border.axis, border.position)
            self.dragged_border = _Border(border.axis, border.position, sides)

    def _handle_key(
        self,
        view: bpy.types.Region,
        palette: PRPaletteEntry,
        mouse: Point,
        event: bpy.types.Event,
    ) -> bool:
        """Run the command of a key; return whether the key has one."""
        key = event.type
        if key == "Z" and event.ctrl:
            self._undo(palette)
            return True
        if event.ctrl or event.alt or event.oskey:
            return False
        if key == "D":
            self._add_all_suggestions(palette)
            return True
        is_cut = key in {"S", "V"} and not event.shift
        if not is_cut and key not in {"X", "DEL", "F", *PART_COUNT_BY_KEY}:
            return False

        uv = self._to_uv(view, mouse)
        index = _find_region_at(palette, uv)
        if index is None:
            return True
        if is_cut:
            axis = "y" if key == "S" else "x"
            self._cut_tile(view, palette, index, axis, uv)
        elif key == "F":
            palette.active_region_index = index
            bpy.ops.prst.apply_region("EXEC_DEFAULT", True, region_index=index)
        elif key in PART_COUNT_BY_KEY:
            parts = _split_evenly(
                palette.regions[index].bounds(),
                PART_COUNT_BY_KEY[key],
                is_columns=event.shift,
            )
            self._replace_tile(palette, index, parts)
        else:
            self._delete_tile(palette, index)
        return True

    def _has_dragged(self, mouse: Point) -> bool:
        """Return whether the mouse moved enough since the press."""
        x, y = self.press_position
        return abs(mouse[0] - x) + abs(mouse[1] - y) > DRAG_DISTANCE

    def _update_hover(
        self,
        context: bpy.types.Context,
        view: bpy.types.Region,
        palette: PRPaletteEntry,
        mouse: Point,
        should_snap: bool,
    ) -> None:
        """Refresh everything drawn under the mouse."""
        uv = self._to_uv(view, mouse)
        state.hover_uv = uv
        state.hover_index = None
        state.suggestion = None
        state.cut_x = state.cut_y = None
        state.drag = None
        border = self.dragged_border
        if self.press_position is None:
            border = self._find_border_at(view, palette, mouse)
            self._update_tile_under_mouse(view, palette, uv)
        elif border is not None:
            self._move_border(view, palette, uv, should_snap)
        elif self._has_dragged(mouse):
            state.drag = self._dragged_rect(view, palette, uv, should_snap)
        cursor = "CROSSHAIR"
        if border is not None:
            cursor = "MOVE_X" if border.axis == "x" else "MOVE_Y"
        context.window.cursor_modal_set(cursor)

    def _update_tile_under_mouse(
        self, view: bpy.types.Region, palette: PRPaletteEntry, uv: Point
    ) -> None:
        index = _find_region_at(palette, uv)
        state.hover_index = index
        if index is None:
            state.suggestion = self._find_suggestion_at(palette, uv)
            return
        u0, v0, u1, v1 = palette.regions[index].bounds()
        skipped = (index,)
        state.cut_x = self._snap(view, palette, "x", uv[0], (v0, v1), skipped)
        state.cut_y = self._snap(view, palette, "y", uv[1], (u0, u1), skipped)

    def _move_border(
        self,
        view: bpy.types.Region,
        palette: PRPaletteEntry,
        uv: Point,
        should_snap: bool,
    ) -> None:
        """Move the dragged border, with all tiles that touch it."""
        border = self.dragged_border
        if border.axis == "x":
            position, stretch = uv[0], (uv[1] - 0.02, uv[1] + 0.02)
        else:
            position, stretch = uv[1], (uv[0] - 0.2, uv[0] + 0.2)
        if should_snap:
            moved_regions = {index for index, _ in border.sides}
            position = self._snap(
                view, palette, border.axis, position, stretch, moved_regions
            )
        else:
            position = self._round_to_pixel(border.axis, position)
        for index, name in border.sides:
            setattr(palette.regions[index], name, position)
        self.dragged_border = _Border(border.axis, position, border.sides)

    def _dragged_rect(
        self,
        view: bpy.types.Region,
        palette: PRPaletteEntry,
        uv: Point,
        should_snap: bool,
    ) -> Rect:
        """Return the frame between the press and the mouse."""
        start = self._to_uv(view, self.press_position)
        u0, u1 = sorted((start[0], uv[0]))
        v0, v1 = sorted((start[1], uv[1]))

        def adjust(axis: str, position: float) -> float:
            if not should_snap:
                return self._round_to_pixel(axis, position)
            stretch = (v0, v1) if axis == "x" else (u0, u1)
            return self._snap(view, palette, axis, position, stretch)

        return (
            adjust("x", u0),
            adjust("y", v0),
            adjust("x", u1),
            adjust("y", v1),
        )

    def _release(
        self, view: bpy.types.Region, palette: PRPaletteEntry, mouse: Point
    ) -> None:
        """Finish a click or a drag."""
        has_dragged = self._has_dragged(mouse)
        uv = self._to_uv(view, mouse)
        border, self.dragged_border = self.dragged_border, None
        if border is not None:
            if has_dragged:
                for index, _ in border.sides:
                    region = palette.regions[index]
                    _set_bounds(region, region.bounds(), self.pixels)
                save_to_library(palette)
                self.press_position = None
                return
            self.history.pop()  # a click on a border changes nothing
        if has_dragged:
            self._add_dragged_tile(view, palette, uv)
        else:
            self._click(palette, uv)
        self.press_position = None

    def _add_dragged_tile(
        self, view: bpy.types.Region, palette: PRPaletteEntry, uv: Point
    ) -> None:
        rect = self._dragged_rect(view, palette, uv, should_snap=True)
        height, width = self.pixels.shape[:2]
        is_wide_enough = (rect[2] - rect[0]) * width >= MIN_TILE_PIXELS
        is_high_enough = (rect[3] - rect[1]) * height >= MIN_TILE_PIXELS
        if is_wide_enough and is_high_enough:
            self._add_tile(palette, rect)

    def _click(self, palette: PRPaletteEntry, uv: Point) -> None:
        """Select the tile under the mouse or add the proposed one."""
        index = _find_region_at(palette, uv)
        if index is not None:
            palette.active_region_index = index
            return
        suggestion = self._find_suggestion_at(palette, uv)
        if suggestion is not None:
            self._add_tile(palette, suggestion)

    def _add_tile(self, palette: PRPaletteEntry, rect: Rect) -> None:
        self._remember(palette)
        _add_region(palette, rect, self.role, self.pixels)
        save_to_library(palette)


class PRST_OT_regions_auto_detect(bpy.types.Operator):
    """Add all proposed tiles of the texture at once."""

    bl_idname = "prst.regions_auto_detect"
    bl_label = "Wykryj wszystkie kafelki"
    bl_description = (
        "Zaproponuj kafelki dla całej tekstury (istniejące regiony zostają)"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Search the texture and keep the tiles it already has."""
        image = _image_to_edit(context)
        pixels = image_pixels(image) if image is not None else None
        if pixels is None:
            self.report(
                {"WARNING"},
                translate("Wybierz teksturę w UV Editorze (musi mieć plik)."),
            )
            return {"CANCELLED"}
        role = role_from_name(image.filepath or image.name)
        _hide_gloss(image, role)
        palette = palette_for(context, image)
        sensitivity = get_settings(context).detect_sensitivity
        rects = suggest_regions(pixels, role, sensitivity)
        added_count = _add_missing(palette, rects, role, pixels)
        save_to_library(palette)
        tag_redraw_uv_editors()
        self.report(
            {"INFO"},
            translate("Dodano {0} kafelków z '{1}'.").format(
                added_count, image.name
            ),
        )
        return {"FINISHED"}


def _find_slots_with_texture(
    obj: bpy.types.Object, image: bpy.types.Image, role: str
) -> tuple[set[int], tuple[int, ...]]:
    """Find material slots that use a texture.

    Returns:
        Indices of the slots and UV channels to look at. Without BF2
        materials there are no slots and the channels are a guess.
    """
    key = layout_key(image.filepath or image.name)
    map_type = MAP_TYPE_BY_ROLE[role]
    channels = UV_CHANNELS_BY_ROLE[role]
    slots = set()
    for index, slot in enumerate(obj.material_slots):
        info = inspect_bf2_material(slot.material)
        if info is None or map_type not in info.maps:
            continue
        if layout_key(info.maps[map_type]) == key:
            slots.add(index)
            channels = (info.channel_for(map_type),)
    return slots, channels


def _read_islands(
    bm: bmesh.types.BMesh, uv_name: str, slots: Collection[int]
) -> list[Rect]:
    """Return rectangles of UV islands on faces with the given slots."""
    uv_layer = bm.loops.layers.uv[uv_name]
    faces = [
        face for face in bm.faces if not slots or face.material_index in slots
    ]
    faces_uv = []
    faces_by_corner: dict[tuple, list[int]] = {}
    for index, face in enumerate(faces):
        corners = []
        for loop in face.loops:
            u, v = loop[uv_layer].uv
            corners.append((u, v))
            key = (loop.vert.index, round(u, 4), round(v, 4))
            faces_by_corner.setdefault(key, []).append(index)
        faces_uv.append(corners)
    adjacency: list[set[int]] = [set() for _ in faces]
    for neighbours in faces_by_corner.values():
        for index in neighbours:
            adjacency[index].update(neighbours)
    return island_rects(faces_uv, adjacency)


class PRST_OT_regions_from_mesh_uvs(bpy.types.Operator):
    """Add the tiles that an already textured static uses."""

    bl_idname = "prst.regions_from_mesh_uvs"
    bl_label = "Kafelki z oteksturowanego modelu"
    bl_description = (
        "Dodaj te kafelki tekstury, których używa aktywny, już "
        "oteksturowany statik"
    )
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Match UV islands of the active object with proposed tiles."""
        obj = context.active_object
        if obj is None or obj.type != "MESH":
            return self._cancel(
                translate("Zaznacz oteksturowany obiekt (Mesh).")
            )
        image = _image_to_edit(context)
        if image is None:
            return self._cancel(
                translate(
                    "Wybierz teksturę w UV Editorze lub podepnij ją "
                    "w materiale."
                )
            )
        role = role_from_name(image.filepath or image.name)
        slots, channels = _find_slots_with_texture(obj, image, role)
        names = [uv_layer_name(channel) for channel in channels]
        with read_bmesh(obj) as bm:
            existing_names = bm.loops.layers.uv.keys()
            uv_name = next((n for n in names if n in existing_names), None)
            if uv_name is None:
                return self._cancel(
                    translate("'{0}' nie ma warstwy {1}.").format(
                        obj.name, " / ".join(names)
                    )
                )
            used_rects = _read_islands(bm, uv_name, slots)

        pixels = image_pixels(image)
        if pixels is not None:
            sensitivity = get_settings(context).detect_sensitivity
            suggestions = suggest_regions(pixels, role, sensitivity)
            used_rects = match_tiles(used_rects, suggestions)
        if not used_rects:
            return self._cancel(
                translate("Brak wysp UV na {0}.").format(uv_name)
            )
        palette = palette_for(context, image)
        added_count = _add_missing(palette, used_rects, role, pixels)
        save_to_library(palette)
        tag_redraw_uv_editors()
        self.report(
            {"INFO"},
            translate(
                "Dodano {0} kafelków używanych przez '{1}' ({2})."
            ).format(added_count, obj.name, uv_name),
        )
        return {"FINISHED"}

    def _cancel(self, reason: str) -> set[str]:
        self.report({"WARNING"}, reason)
        return {"CANCELLED"}


class PRST_OT_regions_generate_grid(bpy.types.Operator):
    """Replace the tiles with an even grid."""

    bl_idname = "prst.regions_generate_grid"
    bl_label = "Generuj siatkę N×M"
    bl_description = "Zastąp kafelki równą siatką"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Build the grid from the numbers set in the panel."""
        settings = get_settings(context)
        image = _image_to_edit(context)
        if image is None:
            self.report(
                {"WARNING"}, translate("Wybierz teksturę w UV Editorze.")
            )
            return {"CANCELLED"}
        palette = palette_for(context, image)
        pixels = image_pixels(image)
        palette.regions.clear()
        role = role_from_name(image.filepath or image.name)
        for rect in generate_grid_rects(
            settings.grid_cols, settings.grid_rows
        ):
            _add_region(palette, rect, role, pixels)
        save_to_library(palette)
        tag_redraw_uv_editors()
        return {"FINISHED"}


class PRST_OT_regions_clear(bpy.types.Operator):
    """Delete all tiles of the texture after a confirmation."""

    bl_idname = "prst.regions_clear"
    bl_label = "Wyczyść kafelki"
    bl_description = "Usuń wszystkie kafelki tej tekstury (Ctrl+Z cofa)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context: bpy.types.Context) -> bool:
        """Allow the tool when the palette has tiles."""
        palette = current_palette(context)
        return palette is not None and len(palette.regions) > 0

    def invoke(
        self, context: bpy.types.Context, event: bpy.types.Event
    ) -> set[str]:
        """Ask for a confirmation."""
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context: bpy.types.Context) -> set[str]:
        """Delete the tiles, also from the library."""
        palette = current_palette(context)
        fill_regions(palette, [])
        save_to_library(palette)
        tag_redraw_uv_editors()
        return {"FINISHED"}


CLASSES = (
    PRST_OT_region_editor,
    PRST_OT_regions_auto_detect,
    PRST_OT_regions_from_mesh_uvs,
    PRST_OT_regions_generate_grid,
    PRST_OT_regions_clear,
)


def register() -> None:
    """Register the operators."""
    register_classes(CLASSES)


def unregister() -> None:
    """Stop the tile editor and unregister the operators."""
    state.reset()
    unregister_classes(CLASSES)
