"""Region frames drawn over the texture in the Image / UV Editor."""

import blf
import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from ..core.i18n import _t
from ..core.library import find_palette
from ..properties import get_settings

_ROLE_COLORS = {
    "DETAIL": (0.10, 0.80, 1.00),
    "BASE": (1.00, 0.80, 0.10),
    "DIRT": (1.00, 0.45, 0.10),
    "CRACK": (1.00, 0.20, 0.85),
}
_GREEN = (0.25, 1.0, 0.35)

_HELP = (
    "KLIK: dodaj / wybierz    PRZECIĄGNIJ: własna ramka (Shift = bez przyciągania)",
    "S / V: tnij poziomo / pionowo    2-9: równe pasy (Shift: kolumny)",
    "krawędź: przesuń    X: usuń    D: dodaj wszystkie    F: nałóż na ściany",
    "Ctrl+Z: cofnij    Esc / PPM: koniec",
)


class _State:
    """What the running region editor wants drawn."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.active = False
        self.stop = False
        self.area_ptr = 0
        self.hover_uv = None
        self.hover_index = None
        self.suggestion = None
        self.drag = None
        self.cut_x = None
        self.cut_y = None


state = _State()
_draw_handle = None


def tag_redraw_uv_editors():
    wm = getattr(bpy.context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        for area in window.screen.areas:
            if area.type == "IMAGE_EDITOR":
                area.tag_redraw()


def _quad(shader, x0, y0, x1, y1, color):
    batch = batch_for_shader(
        shader, "TRIS", {"pos": ((x0, y0), (x1, y0), (x1, y1), (x0, y1))},
        indices=((0, 1, 2), (0, 2, 3)),
    )
    shader.uniform_float("color", color)
    batch.draw(shader)


def _frame(shader, box, color, width):
    # Quads instead of lines: line width is not honoured by every GPU backend.
    x0, y0, x1, y1 = box
    _quad(shader, x0, y0, x1, y0 + width, color)
    _quad(shader, x0, y1 - width, x1, y1, color)
    _quad(shader, x0, y0 + width, x0 + width, y1 - width, color)
    _quad(shader, x1 - width, y0 + width, x1, y1 - width, color)


def _label(x, y, text, color, size):
    blf.size(0, size)
    blf.enable(0, blf.SHADOW)
    blf.shadow(0, 3, 0.0, 0.0, 0.0, 1.0)
    blf.shadow_offset(0, 1, -1)
    blf.color(0, color[0], color[1], color[2], 1.0)
    blf.position(0, x, y, 0.0)
    blf.draw(0, text)
    blf.disable(0, blf.SHADOW)


def _screen_box(view2d, rect):
    x0, y0 = view2d.view_to_region(rect[0], rect[1], clip=False)
    x1, y1 = view2d.view_to_region(rect[2], rect[3], clip=False)
    return (min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))


def _draw_callback():
    context = bpy.context
    space, region, area = context.space_data, context.region, context.area
    if space is None or region is None or space.type != "IMAGE_EDITOR":
        return
    editing = state.active and area is not None and area.as_pointer() == state.area_ptr
    settings = get_settings(context)
    if not editing and not settings.show_uv_overlay:
        return
    if space.image is None:
        return
    _, palette = find_palette(settings, space.image)
    view2d = region.view2d
    scale = context.preferences.system.ui_scale
    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")
    try:
        shader.bind()
        labels = []
        if palette is not None:
            active = palette.active_region_index
            order = sorted(range(len(palette.regions)), key=lambda i: i == active)
            for i in order:
                reg = palette.regions[i]
                box = _screen_box(view2d, reg.bounds())
                x0, y0, x1, y1 = box
                if x1 < 0 or y1 < 0 or x0 > region.width or y0 > region.height:
                    continue
                color = _ROLE_COLORS.get(reg.role, (0.8, 0.8, 0.8))
                hovered = editing and i == state.hover_index
                fill = 0.22 if hovered else (0.14 if i == active else 0.0)
                if fill:
                    _quad(shader, *box, (*color, fill))
                inner = (x0 + 1, y0 + 1, x1 - 1, y1 - 1)
                if i == active:
                    _frame(shader, inner, (1.0, 1.0, 1.0, 1.0), 3 * scale)
                else:
                    _frame(shader, inner, (*color, 0.95), 2 * scale)
                if settings.show_uv_labels and y1 - y0 > 14 * scale and x1 - x0 > 40 * scale:
                    text = reg.name if i != active else f"{reg.name}  {reg.fit_mode}"
                    labels.append((x0 + 6, y1 - 14 * scale, text, (1.0, 1.0, 1.0) if i == active else color))

        if editing:
            if state.suggestion is not None:
                box = _screen_box(view2d, state.suggestion)
                _quad(shader, *box, (*_GREEN, 0.18))
                _frame(shader, box, (*_GREEN, 0.9), 2 * scale)
                labels.append((box[0] + 6, box[3] - 14 * scale, _t("+ kliknij, aby dodać"), _GREEN))
            if state.hover_index is not None and palette is not None and state.hover_index < len(palette.regions):
                x0, y0, x1, y1 = _screen_box(view2d, palette.regions[state.hover_index].bounds())
                if state.cut_y is not None:
                    y = view2d.view_to_region(0.0, state.cut_y, clip=False)[1]
                    if y0 + 3 < y < y1 - 3:
                        _quad(shader, x0, y - 1, x1, y + 1, (1.0, 1.0, 1.0, 0.45))
                if state.cut_x is not None:
                    x = view2d.view_to_region(state.cut_x, 0.0, clip=False)[0]
                    if x0 + 3 < x < x1 - 3:
                        _quad(shader, x - 1, y0, x + 1, y1, (1.0, 1.0, 1.0, 0.45))
            if state.drag is not None:
                box = _screen_box(view2d, state.drag)
                _quad(shader, *box, (*_GREEN, 0.22))
                _frame(shader, box, (*_GREEN, 1.0), 2 * scale)
                w, h = space.image.size
                text = f"{round((state.drag[2] - state.drag[0]) * w)} x {round((state.drag[3] - state.drag[1]) * h)} px"
                labels.append((box[0] + 4, box[3] + 6, text, _GREEN))

        for x, y, text, color in labels:
            _label(x, y, text, color, 11 * scale)

        if editing:
            line = 17 * scale
            texts = [_t(t) for t in _HELP]
            height = line * len(texts) + 10
            blf.size(0, 11 * scale)
            width = max(blf.dimensions(0, t)[0] for t in texts) + 20
            left = 50 * scale
            _quad(shader, left, 8, left + width, 8 + height, (0.0, 0.0, 0.0, 0.75))
            for n, text in enumerate(texts):
                _label(left + 10, 8 + height - line * (n + 1) + 2, text, (0.9, 0.9, 0.9), 11 * scale)
    finally:
        gpu.state.blend_set("NONE")


def register():
    global _draw_handle
    if _draw_handle is None:
        _draw_handle = bpy.types.SpaceImageEditor.draw_handler_add(_draw_callback, (), "WINDOW", "POST_PIXEL")
    tag_redraw_uv_editors()


def unregister():
    global _draw_handle
    state.reset()
    if _draw_handle is not None:
        bpy.types.SpaceImageEditor.draw_handler_remove(_draw_handle, "WINDOW")
        _draw_handle = None
    tag_redraw_uv_editors()
