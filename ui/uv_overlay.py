"""Tile frames and help drawn over the texture in the UV Editor."""

from collections.abc import Sequence
from dataclasses import dataclass, fields
from typing import NamedTuple

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from ..core.i18n import translate
from ..core.library import find_palette
from ..core.palette_store import Rect
from ..properties import (
    PRPaletteEntry,
    PRPaletteRegion,
    PRStaticTexturerSettings,
    get_settings,
)

ScreenBox = tuple[float, float, float, float]
Color = Sequence[float]

COLOR_BY_ROLE = {
    "DETAIL": (0.10, 0.80, 1.00),
    "BASE": (1.00, 0.80, 0.10),
    "DIRT": (1.00, 0.45, 0.10),
    "CRACK": (1.00, 0.20, 0.85),
}
NEW_TILE_COLOR = (0.25, 1.0, 0.35)
WHITE = (1.0, 1.0, 1.0)
HELP_COLOR = (0.9, 0.9, 0.9)
HELP_BACKGROUND = (0.0, 0.0, 0.0, 0.75)
CUT_LINE_COLOR = (1.0, 1.0, 1.0, 0.45)

HOVERED_FILL_ALPHA = 0.22
ACTIVE_FILL_ALPHA = 0.14

# Sizes in pixels at an interface scale of 1.
FONT_SIZE = 11
LABEL_HEIGHT = 14
MIN_LABELLED_WIDTH = 40
HELP_LINE_HEIGHT = 17
HELP_LEFT = 50

HELP_LINES = (
    "KLIK: dodaj / wybierz    PRZECIĄGNIJ: własna ramka "
    "(Shift = bez przyciągania)",
    "S / V: tnij poziomo / pionowo    2-9: równe pasy (Shift: kolumny)",
    "krawędź: przesuń    X: usuń    D: dodaj wszystkie    F: nałóż na ściany",
    "Ctrl+Z: cofnij    Esc / PPM: koniec",
)


@dataclass
class EditorState:
    """What the running tile editor wants drawn.

    Attributes:
        active: The tile editor is running.
        stop: The tile editor should finish at the next event.
        area_ptr: Address of the area in which it runs.
        hover_uv: UV under the mouse.
        hover_index: Index of the tile under the mouse.
        suggestion: Proposed tile under the mouse.
        drag: Frame the user is drawing.
        cut_x: U at which the V key would cut.
        cut_y: V at which the S key would cut.
    """

    active: bool = False
    stop: bool = False
    area_ptr: int = 0
    hover_uv: tuple[float, float] | None = None
    hover_index: int | None = None
    suggestion: Rect | None = None
    drag: Rect | None = None
    cut_x: float | None = None
    cut_y: float | None = None

    def reset(self) -> None:
        """Forget everything, as if the tile editor had never run."""
        for field in fields(self):
            setattr(self, field.name, field.default)


class _Label(NamedTuple):
    """Text waiting to be drawn above all frames."""

    x: float
    y: float
    text: str
    color: Color


state = EditorState()
_draw_handle = None


def tag_redraw_uv_editors() -> None:
    """Redraw all UV Editors soon."""
    window_manager = getattr(bpy.context, "window_manager", None)
    if window_manager is None:
        return
    for window in window_manager.windows:
        for area in window.screen.areas:
            if area.type == "IMAGE_EDITOR":
                area.tag_redraw()


def _draw_text(
    x: float, y: float, text: str, color: Color, size: float
) -> None:
    font = 0
    blf.size(font, size)
    blf.enable(font, blf.SHADOW)
    blf.shadow(font, 3, 0.0, 0.0, 0.0, 1.0)
    blf.shadow_offset(font, 1, -1)
    blf.color(font, *color[:3], 1.0)
    blf.position(font, x, y, 0.0)
    blf.draw(font, text)
    blf.disable(font, blf.SHADOW)


class _OverlayPainter:
    """Draws one frame of the overlay in one region."""

    def __init__(self, context: bpy.types.Context) -> None:
        self.region = context.region
        self.image = context.space_data.image
        self.settings: PRStaticTexturerSettings = get_settings(context)
        self.scale = context.preferences.system.ui_scale
        self.shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        self.labels: list[_Label] = []

    def draw(self, palette: PRPaletteEntry | None, is_editing: bool) -> None:
        """Draw all tiles and, in the tile editor, its tools."""
        self.shader.bind()
        if palette is not None:
            self._draw_tiles(palette, is_editing)
        if is_editing:
            self._draw_suggestion()
            if palette is not None:
                self._draw_cut_lines(palette)
            self._draw_dragged_frame()
        for label in self.labels:
            _draw_text(*label, FONT_SIZE * self.scale)
        if is_editing:
            self._draw_help()

    def _to_screen(self, rect: Rect) -> ScreenBox:
        view = self.region.view2d
        x0, y0 = view.view_to_region(rect[0], rect[1], clip=False)
        x1, y1 = view.view_to_region(rect[2], rect[3], clip=False)
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    def _fill(self, box: ScreenBox, color: Color) -> None:
        x0, y0, x1, y1 = box
        batch = batch_for_shader(
            self.shader,
            "TRIS",
            {"pos": ((x0, y0), (x1, y0), (x1, y1), (x0, y1))},
            indices=((0, 1, 2), (0, 2, 3)),
        )
        self.shader.uniform_float("color", color)
        batch.draw(self.shader)

    def _frame(self, box: ScreenBox, color: Color, width: float) -> None:
        # Filled boxes, because not every GPU backend honours line width.
        x0, y0, x1, y1 = box
        self._fill((x0, y0, x1, y0 + width), color)
        self._fill((x0, y1 - width, x1, y1), color)
        self._fill((x0, y0 + width, x0 + width, y1 - width), color)
        self._fill((x1 - width, y0 + width, x1, y1 - width), color)

    def _is_visible(self, box: ScreenBox) -> bool:
        x0, y0, x1, y1 = box
        region = self.region
        return (
            x1 >= 0 and y1 >= 0 and x0 <= region.width and y0 <= region.height
        )

    def _draw_tiles(self, palette: PRPaletteEntry, is_editing: bool) -> None:
        active_index = palette.active_region_index
        indices = list(range(len(palette.regions)))
        indices.sort(key=lambda index: index == active_index)  # active on top
        for index in indices:
            tile = palette.regions[index]
            box = self._to_screen(tile.bounds())
            if self._is_visible(box):
                is_hovered = is_editing and index == state.hover_index
                is_active = index == active_index
                self._draw_tile(tile, box, is_active, is_hovered)

    def _draw_tile(
        self,
        tile: PRPaletteRegion,
        box: ScreenBox,
        is_active: bool,
        is_hovered: bool,
    ) -> None:
        x0, y0, x1, y1 = box
        color = COLOR_BY_ROLE[tile.role]
        if is_hovered:
            self._fill(box, (*color, HOVERED_FILL_ALPHA))
        elif is_active:
            self._fill(box, (*color, ACTIVE_FILL_ALPHA))
        inner_box = (x0 + 1, y0 + 1, x1 - 1, y1 - 1)
        text = tile.name
        if is_active:
            self._frame(inner_box, (*WHITE, 1.0), 3 * self.scale)
            color = WHITE
            text = f"{tile.name}  {tile.fit_mode}"
        else:
            self._frame(inner_box, (*color, 0.95), 2 * self.scale)
        label_height = LABEL_HEIGHT * self.scale
        has_room = (
            y1 - y0 > label_height
            and x1 - x0 > MIN_LABELLED_WIDTH * self.scale
        )
        if self.settings.show_uv_labels and has_room:
            self.labels.append(_Label(x0 + 6, y1 - label_height, text, color))

    def _draw_suggestion(self) -> None:
        if state.suggestion is None:
            return
        box = self._to_screen(state.suggestion)
        self._fill(box, (*NEW_TILE_COLOR, 0.18))
        self._frame(box, (*NEW_TILE_COLOR, 0.9), 2 * self.scale)
        self.labels.append(
            _Label(
                box[0] + 6,
                box[3] - LABEL_HEIGHT * self.scale,
                translate("+ kliknij, aby dodać"),
                NEW_TILE_COLOR,
            )
        )

    def _draw_cut_lines(self, palette: PRPaletteEntry) -> None:
        index = state.hover_index
        if index is None or index >= len(palette.regions):
            return
        x0, y0, x1, y1 = self._to_screen(palette.regions[index].bounds())
        view = self.region.view2d
        if state.cut_y is not None:
            y = view.view_to_region(0.0, state.cut_y, clip=False)[1]
            if y0 + 3 < y < y1 - 3:
                self._fill((x0, y - 1, x1, y + 1), CUT_LINE_COLOR)
        if state.cut_x is not None:
            x = view.view_to_region(state.cut_x, 0.0, clip=False)[0]
            if x0 + 3 < x < x1 - 3:
                self._fill((x - 1, y0, x + 1, y1), CUT_LINE_COLOR)

    def _draw_dragged_frame(self) -> None:
        if state.drag is None:
            return
        box = self._to_screen(state.drag)
        self._fill(box, (*NEW_TILE_COLOR, 0.22))
        self._frame(box, (*NEW_TILE_COLOR, 1.0), 2 * self.scale)
        u0, v0, u1, v1 = state.drag
        width = round((u1 - u0) * self.image.size[0])
        height = round((v1 - v0) * self.image.size[1])
        self.labels.append(
            _Label(
                box[0] + 4,
                box[3] + 6,
                f"{width} x {height} px",
                NEW_TILE_COLOR,
            )
        )

    def _draw_help(self) -> None:
        lines = [translate(line) for line in HELP_LINES]
        line_height = HELP_LINE_HEIGHT * self.scale
        font_size = FONT_SIZE * self.scale
        left, bottom = HELP_LEFT * self.scale, 8
        blf.size(0, font_size)
        width = max(blf.dimensions(0, line)[0] for line in lines) + 20
        top = bottom + line_height * len(lines) + 10
        self._fill((left, bottom, left + width, top), HELP_BACKGROUND)
        for number, line in enumerate(lines, start=1):
            y = top - line_height * number + 2
            _draw_text(left + 10, y, line, HELP_COLOR, font_size)


def _draw_overlay() -> None:
    context = bpy.context
    space, area = context.space_data, context.area
    if space is None or context.region is None:
        return
    if space.type != "IMAGE_EDITOR" or space.image is None:
        return
    settings = get_settings(context)
    is_editing = (
        state.active
        and area is not None
        and area.as_pointer() == state.area_ptr
    )
    if not is_editing and not settings.show_uv_overlay:
        return
    _, palette = find_palette(settings, space.image)
    gpu.state.blend_set("ALPHA")
    try:
        _OverlayPainter(context).draw(palette, is_editing)
    finally:
        gpu.state.blend_set("NONE")


def register() -> None:
    """Start drawing in all UV Editors."""
    global _draw_handle
    if _draw_handle is None:
        _draw_handle = bpy.types.SpaceImageEditor.draw_handler_add(
            _draw_overlay, (), "WINDOW", "POST_PIXEL"
        )
    tag_redraw_uv_editors()


def unregister() -> None:
    """Stop drawing."""
    global _draw_handle
    state.reset()
    if _draw_handle is not None:
        bpy.types.SpaceImageEditor.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    tag_redraw_uv_editors()
