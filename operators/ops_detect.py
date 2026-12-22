"""UV Editor region editor (click / drag / split) plus one-shot detection operators."""

import bmesh
import bpy
import numpy as np

from ..core.bf2_compat import get_active_image_for_material, inspect_bf2_material
from ..core.library import current_palette, find_palette, palette_for, save_to_library
from ..core.palette_store import infer_fit_mode, layout_key, role_from_name
from ..core.region_detect import (
    generate_grid_rects,
    island_rects,
    match_tiles,
    overlap_area,
    rect_area,
    snap_line,
    suggest_regions,
)
from ..properties import get_settings
from ..ui.uv_overlay import state, tag_redraw_uv_editors

_PREFIX = {"DETAIL": "Trim", "BASE": "Kolor", "DIRT": "Brud", "CRACK": "Dekal"}
_DIGITS = {
    "TWO": 2, "THREE": 3, "FOUR": 4, "FIVE": 5, "SIX": 6, "SEVEN": 7, "EIGHT": 8, "NINE": 9,
}
_DIGITS.update({f"NUMPAD_{n}": n for n in range(2, 10)})


def _show_rgb(image, role):
    """On _de textures alpha is gloss; straight alpha would make the preview near black."""
    if role == "DETAIL" and image.alpha_mode == "STRAIGHT":
        image.alpha_mode = "CHANNEL_PACKED"


def _editor_image(context):
    """Image shown in the UV editor, or the Detail map of the active material."""
    space = context.space_data
    if space is not None and space.type == "IMAGE_EDITOR" and space.image is not None:
        return space.image
    obj = context.active_object
    if obj and obj.active_material:
        image = get_active_image_for_material(obj.active_material, "Detail")
        if image is not None and space is not None and space.type == "IMAGE_EDITOR":
            space.image = image
        return image
    return None


def _pixels(image):
    """(H, W, 4) float array, row 0 at the bottom. None if the image has no data."""
    width, height = image.size
    if not width or not height:
        return None
    channels = image.channels
    buf = np.empty(width * height * channels, dtype=np.float32)
    image.pixels.foreach_get(buf)
    arr = buf.reshape(height, width, channels)
    if channels == 4:
        return arr
    out = np.ones((height, width, 4), dtype=np.float32)
    out[..., : min(3, channels)] = arr[..., : min(3, channels)]
    return out


def _next_name(palette, role):
    used = {r.name for r in palette.regions}
    number = 1
    while f"{_PREFIX[role]}_{number:02d}" in used:
        number += 1
    return f"{_PREFIX[role]}_{number:02d}"


def _set_bounds(region, rect, pixels):
    region.u0, region.v0, region.u1, region.v1 = rect
    if pixels is None:
        return
    height, width = pixels.shape[:2]
    x0, x1 = int(rect[0] * width), max(int(rect[0] * width) + 1, int(rect[2] * width))
    y0, y1 = int(rect[1] * height), max(int(rect[1] * height) + 1, int(rect[3] * height))
    colour = pixels[y0:y1:4, x0:x1:4, :3].reshape(-1, 3).mean(axis=0)
    region.color_hint = [float(max(0.0, min(1.0, c))) for c in colour]


def _add_region(palette, rect, role, pixels):
    name = _next_name(palette, role)
    region = palette.regions.add()
    region.name = name
    region.role = role
    region.fit_mode = infer_fit_mode(rect)
    _set_bounds(region, rect, pixels)
    palette.active_region_index = len(palette.regions) - 1
    return region


def _add_missing(palette, rects, role, pixels):
    """Add rectangles that are not already covered by a region."""
    added = 0
    existing = [r.bounds() for r in palette.regions]
    for rect in rects:
        area = rect_area(rect)
        if area <= 0.0 or any(overlap_area(rect, other) > 0.3 * area for other in existing):
            continue
        _add_region(palette, rect, role, pixels)
        added += 1
    return added


class PRST_OT_region_editor(bpy.types.Operator):
    bl_idname = "prst.region_editor"
    bl_label = "Edytuj kafelki na teksturze"
    bl_description = (
        "Klik dodaje podpowiedziany kafelek, przeciągnięcie rysuje własny, "
        "S / V dzieli, X usuwa, F nakłada na zaznaczone ściany, Esc kończy"
    )
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.area is not None and context.area.type == "IMAGE_EDITOR"

    # ------------------------------------------------------------ lifecycle
    def invoke(self, context, event):
        if state.active:  # second press of the button closes the editor
            state.stop = True
            tag_redraw_uv_editors()
            return {"CANCELLED"}
        image = _editor_image(context)
        if image is None:
            self.report({"WARNING"}, "Wybierz teksturę z listy w UV Editorze.")
            return {"CANCELLED"}
        self.area = context.area
        if not self._load(context, image):
            self.report({"WARNING"}, f"Nie można odczytać pikseli '{image.name}' (brak pliku?).")
            return {"CANCELLED"}
        space = context.space_data
        self.old_channels = space.display_channels
        try:  # hide the alpha channel: on _de textures it is gloss, not transparency
            space.display_channels = "COLOR"
        except TypeError:
            pass
        state.reset()
        state.active = True
        state.area_ptr = self.area.as_pointer()
        self.press = None
        self.edge = None
        context.window_manager.modal_handler_add(self)
        tag_redraw_uv_editors()
        return {"RUNNING_MODAL"}

    def _load(self, context, image):
        pixels = _pixels(image)
        if pixels is None:
            return False
        self.image = image
        self.image_name = image.name
        self.pixels = pixels
        self.role = role_from_name(image.filepath or image.name)
        _show_rgb(image, self.role)
        self.history = []
        self.sensitivity = None
        self.tiles = []
        palette_for(context, image)
        self._refresh_tiles(context)
        return True

    def _refresh_tiles(self, context):
        value = get_settings(context).detect_sensitivity
        if value != self.sensitivity:
            self.sensitivity = value
            self.tiles = suggest_regions(self.pixels, self.role, value)

    def _finish(self, context):
        state.reset()
        try:
            self.area.spaces.active.display_channels = self.old_channels
        except (ReferenceError, AttributeError, TypeError):
            pass
        context.window.cursor_modal_restore()
        tag_redraw_uv_editors()
        return {"FINISHED"}

    # ------------------------------------------------------------ helpers
    def _palette(self, context):
        _, palette = find_palette(get_settings(context), self.image)
        return palette if palette is not None else palette_for(context, self.image)

    def _push(self, palette):
        self.history.append([r.to_dict() for r in palette.regions])
        del self.history[:-50]

    def _view(self):
        region = next((r for r in self.area.regions if r.type == "WINDOW"), None)
        return region

    def _inside(self, view, event):
        x, y = event.mouse_x, event.mouse_y
        if not (view.x <= x < view.x + view.width and view.y <= y < view.y + view.height):
            return False
        return not any(
            r.type != "WINDOW" and r.width > 1 and r.height > 1
            and r.x <= x < r.x + r.width and r.y <= y < r.y + r.height
            for r in self.area.regions
        )

    def _uv(self, view, mouse):
        u, v = view.view2d.region_to_view(mouse[0], mouse[1])
        return max(0.0, min(1.0, u)), max(0.0, min(1.0, v))

    def _screen(self, view, u, v):
        return view.view2d.view_to_region(u, v, clip=False)

    def _radius(self, view):
        """Snapping radius: 8 screen pixels expressed in texture pixels."""
        width = self.pixels.shape[1]
        span = abs(self._screen(view, 1.0, 0.0)[0] - self._screen(view, 0.0, 0.0)[0])
        return max(2.0, min(24.0, 8.0 * width / max(1.0, span)))

    def _snap(self, view, palette, axis, value, lo, hi, snap=True, skip=()):
        """Snap a U (axis 'x') or V (axis 'y') value to region borders or texture edges."""
        height, width = self.pixels.shape[:2]
        size, across = (width, height) if axis == "x" else (height, width)
        value = max(0.0, min(1.0, value))
        if not snap:
            return round(value * size) / size
        radius = self._radius(view)
        borders = [0.0, 1.0]
        for i, reg in enumerate(palette.regions):
            if i not in skip:
                u0, v0, u1, v1 = reg.bounds()
                borders += [u0, u1] if axis == "x" else [v0, v1]
        nearest = min(borders, key=lambda b: abs(b - value))
        if abs(nearest - value) * size <= radius:
            return nearest
        return snap_line(self.pixels, axis, value * size, lo * across, hi * across, radius) / size

    def _region_at(self, palette, uv):
        hits = []
        for i, reg in enumerate(palette.regions):
            u0, v0, u1, v1 = reg.bounds()
            if u0 <= uv[0] <= u1 and v0 <= uv[1] <= v1:
                hits.append((rect_area((u0, v0, u1, v1)), i))
        return min(hits)[1] if hits else None

    def _suggestion_at(self, palette, uv):
        hits = [t for t in self.tiles if t[0] <= uv[0] <= t[2] and t[1] <= uv[1] <= t[3]]
        if not hits:
            return None
        tile = min(hits, key=rect_area)
        covered = sum(overlap_area(tile, r.bounds()) for r in palette.regions)
        return tile if covered < 0.5 * rect_area(tile) else None

    def _edge_at(self, view, palette, mouse):
        """(axis, coordinate) of a region border under the mouse."""
        for i, reg in enumerate(palette.regions):
            u0, v0, u1, v1 = reg.bounds()
            x0, y0 = self._screen(view, u0, v0)
            x1, y1 = self._screen(view, u1, v1)
            # borders lying on the image edge stay put
            if x0 <= mouse[0] <= x1:
                for v, sy in ((v0, y0), (v1, y1)):
                    if 0.0005 < v < 0.9995 and abs(mouse[1] - sy) <= 4:
                        return "y", v
            if y0 <= mouse[1] <= y1:
                for u, sx in ((u0, x0), (u1, x1)):
                    if 0.0005 < u < 0.9995 and abs(mouse[0] - sx) <= 4:
                        return "x", u
        return None

    def _edge_members(self, palette, axis, value):
        """Every region side lying on that line, so neighbours move together."""
        members = []
        for i, reg in enumerate(palette.regions):
            keys = ("u0", "u1") if axis == "x" else ("v0", "v1")
            for key in keys:
                if abs(getattr(reg, key) - value) < 1e-4:
                    members.append((i, key))
        return members

    def _split(self, view, palette, index, axis, cursor_uv):
        reg = palette.regions[index]
        u0, v0, u1, v1 = reg.bounds()
        if axis == "y":
            cut = self._snap(view, palette, "y", cursor_uv[1], u0, u1, skip=(index,))
            if not v0 + 0.002 < cut < v1 - 0.002:
                return
            keep, new = (u0, cut, u1, v1), (u0, v0, u1, cut)
        else:
            cut = self._snap(view, palette, "x", cursor_uv[0], v0, v1, skip=(index,))
            if not u0 + 0.004 < cut < u1 - 0.004:
                return
            keep, new = (u0, v0, cut, v1), (cut, v0, u1, v1)
        self._apply_split(palette, index, [keep, new])

    def _apply_split(self, palette, index, rects):
        self._push(palette)
        reg = palette.regions[index]
        role = reg.role
        reg.fit_mode = infer_fit_mode(rects[0])
        _set_bounds(reg, rects[0], self.pixels)
        for rect in rects[1:]:
            _add_region(palette, rect, role, self.pixels)
        save_to_library(palette)

    # ------------------------------------------------------------ events
    def modal(self, context, event):
        try:
            return self._modal(context, event)
        except Exception as exc:  # never leave a dead modal handler behind
            import traceback
            traceback.print_exc()
            self._finish(context)
            self.report({"ERROR"}, f"Edytor kafelków przerwany: {exc}")
            return {"CANCELLED"}

    def _modal(self, context, event):
        if state.stop or not any(a == self.area for a in context.screen.areas) or self.area.type != "IMAGE_EDITOR":
            return self._finish(context)
        shown = self.area.spaces.active.image
        if shown is None:
            return {"PASS_THROUGH"}
        if shown.name != self.image_name:  # user picked another texture
            if not self._load(context, shown):
                return self._finish(context)
        view = self._view()
        if view is None:
            return {"PASS_THROUGH"}

        inside = self._inside(view, event)
        mouse = (event.mouse_x - view.x, event.mouse_y - view.y)
        if not inside and self.press is None:
            if state.hover_uv is not None:
                state.hover_uv = None
                state.hover_index = None
                state.suggestion = None
                context.window.cursor_modal_restore()
                tag_redraw_uv_editors()
            return {"PASS_THROUGH"}

        palette = self._palette(context)
        uv = self._uv(view, mouse)
        snap = not event.shift

        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            self._refresh_tiles(context)
            self._hover(context, view, palette, mouse, uv, snap)
            tag_redraw_uv_editors()
            return {"PASS_THROUGH"}

        if event.type == "LEFTMOUSE":
            if event.value == "PRESS":
                self.press = mouse
                edge = self._edge_at(view, palette, mouse)
                self.edge = None
                if edge is not None:
                    self._push(palette)
                    self.edge = (edge[0], edge[1], self._edge_members(palette, *edge))
            elif event.value == "RELEASE" and self.press is not None:
                self._release(context, view, palette, mouse, uv)
                self._hover(context, view, palette, mouse, uv, snap)
                tag_redraw_uv_editors()
            return {"RUNNING_MODAL"}

        if event.value != "PRESS":
            return {"PASS_THROUGH"}

        if event.type in {"ESC", "RIGHTMOUSE", "RET", "NUMPAD_ENTER"}:
            return self._finish(context)

        if event.type == "Z" and event.ctrl:
            if self.history:
                index = palette.active_region_index
                palette.regions.clear()
                for data in self.history.pop():
                    reg = palette.regions.add()
                    for key, value in data.items():
                        setattr(reg, key, value)
                palette.active_region_index = max(0, min(index, len(palette.regions) - 1))
                save_to_library(palette)
                tag_redraw_uv_editors()
            return {"RUNNING_MODAL"}

        if event.ctrl or event.alt or event.oskey:
            return {"PASS_THROUGH"}

        hovered = self._region_at(palette, uv)
        handled = True
        if event.type in {"S", "V"} and not event.shift:
            if hovered is not None:
                self._split(view, palette, hovered, "y" if event.type == "S" else "x", uv)
        elif event.type in _DIGITS:
            if hovered is not None:
                count = _DIGITS[event.type]
                u0, v0, u1, v1 = palette.regions[hovered].bounds()
                if event.shift:  # columns
                    step = (u1 - u0) / count
                    rects = [(u0 + i * step, v0, u0 + (i + 1) * step, v1) for i in range(count)]
                else:  # stacked strips
                    step = (v1 - v0) / count
                    rects = [(u0, v0 + i * step, u1, v0 + (i + 1) * step) for i in reversed(range(count))]
                self._apply_split(palette, hovered, rects)
        elif event.type in {"X", "DEL"}:
            if hovered is not None:
                self._push(palette)
                palette.regions.remove(hovered)
                palette.active_region_index = max(0, min(hovered, len(palette.regions) - 1))
                save_to_library(palette)
        elif event.type == "D":
            self._push(palette)
            added = _add_missing(palette, self.tiles, self.role, self.pixels)
            save_to_library(palette)
            self.report({"INFO"}, f"Dodano {added} kafelków.")
        elif event.type == "F":
            if hovered is not None:
                palette.active_region_index = hovered
                bpy.ops.prst.apply_region("EXEC_DEFAULT", True, region_index=hovered)
        else:
            handled = False

        if not handled:
            return {"PASS_THROUGH"}
        self._hover(context, view, palette, mouse, uv, snap)
        tag_redraw_uv_editors()
        return {"RUNNING_MODAL"}

    def _hover(self, context, view, palette, mouse, uv, snap):
        state.hover_uv = uv
        state.cut_x = state.cut_y = None
        state.drag = None
        cursor = "CROSSHAIR"
        if self.press is not None:
            if self.edge is not None:
                axis, value, members = self.edge
                new = self._snap(
                    view, palette, axis, uv[0] if axis == "x" else uv[1],
                    uv[1] - 0.02 if axis == "x" else uv[0] - 0.2,
                    uv[1] + 0.02 if axis == "x" else uv[0] + 0.2,
                    snap, skip={i for i, _ in members},
                )
                for i, key in members:
                    setattr(palette.regions[i], key, new)
                self.edge = (axis, new, members)
                cursor = "MOVE_X" if axis == "x" else "MOVE_Y"
            elif abs(mouse[0] - self.press[0]) + abs(mouse[1] - self.press[1]) > 5:
                state.drag = self._drag_rect(view, palette, self.press, uv, snap)
            state.hover_index = None
            state.suggestion = None
        else:
            edge = self._edge_at(view, palette, mouse)
            if edge is not None:
                cursor = "MOVE_X" if edge[0] == "x" else "MOVE_Y"
            state.hover_index = self._region_at(palette, uv)
            state.suggestion = None if state.hover_index is not None else self._suggestion_at(palette, uv)
            if state.hover_index is not None:
                u0, v0, u1, v1 = palette.regions[state.hover_index].bounds()
                state.cut_y = self._snap(view, palette, "y", uv[1], u0, u1, skip=(state.hover_index,))
                state.cut_x = self._snap(view, palette, "x", uv[0], v0, v1, skip=(state.hover_index,))
        context.window.cursor_modal_set(cursor)

    def _drag_rect(self, view, palette, press, uv, snap):
        start = self._uv(view, press)
        u0, u1 = sorted((start[0], uv[0]))
        v0, v1 = sorted((start[1], uv[1]))
        x0 = self._snap(view, palette, "x", u0, v0, v1, snap)
        x1 = self._snap(view, palette, "x", u1, v0, v1, snap)
        y0 = self._snap(view, palette, "y", v0, u0, u1, snap)
        y1 = self._snap(view, palette, "y", v1, u0, u1, snap)
        return (x0, y0, x1, y1)

    def _release(self, context, view, palette, mouse, uv):
        press, self.press = self.press, None
        moved = abs(mouse[0] - press[0]) + abs(mouse[1] - press[1]) > 5
        state.drag = None
        if self.edge is not None:
            edge, self.edge = self.edge, None
            if moved:
                for i, _ in edge[2]:
                    reg = palette.regions[i]
                    _set_bounds(reg, reg.bounds(), self.pixels)
                save_to_library(palette)
                return
            self.history.pop()  # plain click on a border: nothing changed
        if moved:
            rect = self._drag_rect(view, palette, press, uv, True)
            height, width = self.pixels.shape[:2]
            if (rect[2] - rect[0]) * width >= 4 and (rect[3] - rect[1]) * height >= 4:
                self._push(palette)
                _add_region(palette, rect, self.role, self.pixels)
                save_to_library(palette)
            return
        index = self._region_at(palette, uv)
        if index is not None:
            palette.active_region_index = index
            return
        tile = self._suggestion_at(palette, uv)
        if tile is not None:
            self._push(palette)
            _add_region(palette, tile, self.role, self.pixels)
            save_to_library(palette)


class PRST_OT_regions_auto_detect(bpy.types.Operator):
    bl_idname = "prst.regions_auto_detect"
    bl_label = "Wykryj wszystkie kafelki"
    bl_description = "Zaproponuj kafelki dla całej tekstury (istniejące regiony zostają)"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        image = _editor_image(context)
        pixels = _pixels(image) if image is not None else None
        if pixels is None:
            self.report({"WARNING"}, "Wybierz teksturę w UV Editorze (musi mieć plik).")
            return {"CANCELLED"}
        role = role_from_name(image.filepath or image.name)
        _show_rgb(image, role)
        palette = palette_for(context, image)
        rects = suggest_regions(pixels, role, get_settings(context).detect_sensitivity)
        added = _add_missing(palette, rects, role, pixels)
        save_to_library(palette)
        tag_redraw_uv_editors()
        self.report({"INFO"}, f"Dodano {added} kafelków z '{image.name}'.")
        return {"FINISHED"}


class PRST_OT_regions_from_mesh_uvs(bpy.types.Operator):
    bl_idname = "prst.regions_from_mesh_uvs"
    bl_label = "Kafelki z oteksturowanego modelu"
    bl_description = "Dodaj te kafelki tekstury, których używa aktywny, już oteksturowany statik"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        obj = context.edit_object if context.mode == "EDIT_MESH" else context.active_object
        if obj is None or obj.type != "MESH":
            self.report({"WARNING"}, "Zaznacz oteksturowany obiekt (Mesh).")
            return {"CANCELLED"}
        image = _editor_image(context)
        if image is None:
            self.report({"WARNING"}, "Wybierz teksturę w UV Editorze lub podepnij ją w materiale.")
            return {"CANCELLED"}
        role = role_from_name(image.filepath or image.name)
        channels = {"BASE": ["UV0"], "DETAIL": ["UV1"], "DIRT": ["UV2"], "CRACK": ["UV3", "UV2"]}[role]
        map_type = {"BASE": "Base", "DETAIL": "Detail", "DIRT": "Dirt", "CRACK": "Crack"}[role]

        # Only materials that really use this texture, when io_scene_bf2 tells us.
        key = layout_key(image.filepath or image.name)
        slots, crack_channel = set(), None
        for index, slot in enumerate(obj.material_slots):
            info = inspect_bf2_material(slot.material)
            if info and map_type in info.maps and layout_key(info.maps[map_type]) == key:
                slots.add(index)
                if role == "CRACK":
                    crack_channel = f"UV{info.crack_uv_index()}"
        if crack_channel:
            channels = [crack_channel]

        if obj.mode == "EDIT":
            bm = bmesh.from_edit_mesh(obj.data)
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)
        try:
            uv_name = next((n for n in channels if n in bm.loops.layers.uv.keys()), None)
            if uv_name is None:
                self.report({"WARNING"}, f"'{obj.name}' nie ma warstwy {' / '.join(channels)}.")
                return {"CANCELLED"}
            layer = bm.loops.layers.uv[uv_name]
            faces = [f for f in bm.faces if not slots or f.material_index in slots]
            faces_uv, corners = [], {}
            for i, face in enumerate(faces):
                points = []
                for loop in face.loops:
                    u, v = loop[layer].uv
                    points.append((u, v))
                    corners.setdefault((loop.vert.index, round(u, 4), round(v, 4)), []).append(i)
                faces_uv.append(points)
        finally:
            if obj.mode != "EDIT":
                bm.free()

        adjacency = [set() for _ in faces_uv]
        for group in corners.values():
            for i in group:
                adjacency[i].update(group)
        used = island_rects(faces_uv, adjacency)
        pixels = _pixels(image)
        if pixels is not None:
            tiles = suggest_regions(pixels, role, get_settings(context).detect_sensitivity)
            used = match_tiles(used, tiles)
        if not used:
            self.report({"WARNING"}, f"Brak wysp UV na {uv_name}.")
            return {"CANCELLED"}
        palette = palette_for(context, image)
        added = _add_missing(palette, used, role, pixels)
        save_to_library(palette)
        tag_redraw_uv_editors()
        self.report({"INFO"}, f"Dodano {added} kafelków używanych przez '{obj.name}' ({uv_name}).")
        return {"FINISHED"}


class PRST_OT_regions_generate_grid(bpy.types.Operator):
    bl_idname = "prst.regions_generate_grid"
    bl_label = "Generuj siatkę N×M"
    bl_description = "Zastąp kafelki równą siatką"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = get_settings(context)
        image = _editor_image(context)
        if image is None:
            self.report({"WARNING"}, "Wybierz teksturę w UV Editorze.")
            return {"CANCELLED"}
        palette = palette_for(context, image)
        pixels = _pixels(image)
        palette.regions.clear()
        role = role_from_name(image.filepath or image.name)
        for rect in generate_grid_rects(settings.grid_cols, settings.grid_rows):
            _add_region(palette, rect, role, pixels)
        save_to_library(palette)
        tag_redraw_uv_editors()
        return {"FINISHED"}


class PRST_OT_regions_clear(bpy.types.Operator):
    bl_idname = "prst.regions_clear"
    bl_label = "Wyczyść kafelki"
    bl_description = "Usuń wszystkie kafelki tej tekstury (Ctrl+Z cofa)"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        palette = current_palette(context)
        return palette is not None and len(palette.regions) > 0

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        palette = current_palette(context)
        palette.regions.clear()
        palette.active_region_index = 0
        save_to_library(palette)
        tag_redraw_uv_editors()
        return {"FINISHED"}


_classes = (
    PRST_OT_region_editor,
    PRST_OT_regions_auto_detect,
    PRST_OT_regions_from_mesh_uvs,
    PRST_OT_regions_generate_grid,
    PRST_OT_regions_clear,
)


def register():
    for cls in _classes:
        bpy.utils.register_class(cls)


def unregister():
    state.reset()
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
