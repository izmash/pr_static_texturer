"""Finding tiles on a texture: suggestions, edge snapping and UV islands.

Images are numpy arrays of shape (height, width, channels) with row 0 at the
bottom, as Blender stores them, so pixel row ``y`` lies at ``V = y / height``.
Rectangles are ``(u0, v0, u1, v1)`` and pixel boxes ``(x0, y0, x1, y1)``.
"""

from collections import deque
from collections.abc import Collection, Sequence

import numpy as np

from .palette_store import BORDER_TOLERANCE, Rect, clamp

Box = tuple[int, int, int, int]

MIN_TILE_PIXELS = 16
MAX_TILES = 400
ATLAS_GRID_PIXELS = 64  # atlases are built from power-of-two blocks

# Two window sizes: periodic mortar or siding lines average out in at least
# one of them, while real material borders differ in both.
COMPARED_WINDOWS = (12, 32)

MIN_DECAL_CELLS = 8  # smaller specks are noise; one cell is 2 x 2 pixels
SOLID_FILL = 0.85
LARGE_ISLAND_AREA = 0.05
MIN_ISLAND_AREA = 1e-5


def rect_area(rect: Rect) -> float:
    """Return the area of a rectangle, 0 when it is turned inside out."""
    return max(0.0, rect[2] - rect[0]) * max(0.0, rect[3] - rect[1])


def overlap_area(first: Rect, second: Rect) -> float:
    """Return the area shared by two rectangles."""
    return rect_area(
        (
            max(first[0], second[0]),
            max(first[1], second[1]),
            min(first[2], second[2]),
            min(first[3], second[3]),
        )
    )


def _reading_order(rect: Rect) -> tuple[float, float]:
    """Sort key: from the top of the texture down, then left to right."""
    return -rect[3], rect[0]


def generate_grid_rects(columns: int, rows: int) -> list[Rect]:
    """Split the whole texture into an even grid, in reading order."""
    columns, rows = max(1, int(columns)), max(1, int(rows))
    return [
        (
            column / columns,
            row / rows,
            (column + 1) / columns,
            (row + 1) / rows,
        )
        for row in reversed(range(rows))
        for column in range(columns)
    ]


def _line_features(rgb: np.ndarray) -> np.ndarray:
    """Describe every pixel row by its colour, contrast and roughness."""
    luminance = rgb.mean(axis=2)
    if rgb.shape[1] > 1:
        roughness = np.abs(np.diff(luminance, axis=1)).mean(axis=1)
    else:
        roughness = np.zeros(len(rgb))
    return np.concatenate(
        [
            rgb.mean(axis=1) * 3.0,
            luminance.std(axis=1)[:, None] * 3.0,
            roughness[:, None] * 6.0,
        ],
        axis=1,
    )


def _border_scores(
    rgb: np.ndarray, min_pixels: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Rate every horizontal line as a border between two materials.

    Returns:
        For each row: difference between the areas below and above it,
        share of the line that is an edge, and mean strength of the edge.
    """
    height = len(rgb)
    features = _line_features(rgb)
    sums = np.concatenate(
        [np.zeros((1, features.shape[1])), np.cumsum(features, axis=0)]
    )
    step = np.abs(np.diff(rgb, axis=0)).mean(axis=2)
    edge_share = np.zeros(height)
    edge_strength = np.zeros(height)
    edge_share[1:] = (step > 0.07).mean(axis=1)
    edge_strength[1:] = step.mean(axis=1)

    rows = np.arange(min_pixels, height - min_pixels + 1)
    differences = []
    for window in COMPARED_WINDOWS:
        start = np.maximum(0, rows - window)
        end = np.minimum(height, rows + window)
        before_count = np.maximum(1, rows - 1 - start)[:, None]
        after_count = np.maximum(1, end - rows - 1)[:, None]
        before = (sums[rows - 1] - sums[start]) / before_count
        after = (sums[end] - sums[rows + 1]) / after_count
        differences.append(np.linalg.norm(before - after, axis=1))
    contrast = np.zeros(height)
    contrast[rows] = np.minimum(*differences)
    return contrast, edge_share, edge_strength


def _best_cut(
    rgb: np.ndarray, offset: int, threshold: float, min_pixels: int
) -> tuple[int, float] | None:
    """Return the row and score of the best horizontal cut, if any."""
    height = len(rgb)
    if height < 2 * min_pixels:
        return None
    contrast, edge_share, edge_strength = _border_scores(rgb, min_pixels)
    on_grid = (np.arange(height) + offset) % ATLAS_GRID_PIXELS == 0
    is_clear = (contrast >= threshold) & (edge_share >= 0.55)
    is_likely = (contrast >= threshold * 0.35) & (edge_share >= 0.25)
    allowed = is_clear | (on_grid & is_likely)
    allowed[:min_pixels] = False
    allowed[height - min_pixels + 1 :] = False
    if not allowed.any():
        return None
    score = np.where(
        allowed, contrast + 0.6 * edge_share + 1.5 * edge_strength, -1.0
    )
    row = int(score.argmax())
    return row, float(score[row])


def split_by_borders(
    rgb: np.ndarray,
    box: Box,
    threshold: float,
    min_pixels: int = MIN_TILE_PIXELS,
) -> list[Box]:
    """Cut a pixel box along material borders that span it entirely."""
    finished = []
    waiting = [box]
    while waiting and len(finished) + len(waiting) < MAX_TILES:
        x0, y0, x1, y1 = waiting.pop()
        area = rgb[y0:y1, x0:x1]
        horizontal = _best_cut(area, y0, threshold, min_pixels)
        vertical = _best_cut(
            area.transpose(1, 0, 2), x0, threshold, min_pixels
        )
        if horizontal and (not vertical or horizontal[1] >= vertical[1]):
            cut = y0 + horizontal[0]
            waiting += [(x0, y0, x1, cut), (x0, cut, x1, y1)]
        elif vertical:
            cut = x0 + vertical[0]
            waiting += [(x0, y0, cut, y1), (cut, y0, x1, y1)]
        else:
            finished.append((x0, y0, x1, y1))
    return finished + waiting


class _DisjointSets:
    """Groups of numbered elements that can be joined."""

    def __init__(self) -> None:
        self._parents: list[int] = []

    def add(self) -> int:
        """Create a group with one new element and return its number."""
        self._parents.append(len(self._parents))
        return len(self._parents) - 1

    def find(self, element: int) -> int:
        """Return the element that stands for the whole group."""
        parents = self._parents
        while parents[element] != element:
            parents[element] = parents[parents[element]]
            element = parents[element]
        return element

    def join(self, first: int, second: int) -> None:
        """Merge the groups of two elements."""
        self._parents[self.find(first)] = self.find(second)


def _runs_in_row(row: np.ndarray) -> list[tuple[int, int]]:
    """Return start and end of every stretch of True values."""
    padded = np.concatenate([[False], row, [False]]).astype(np.int8)
    steps = np.diff(padded)
    starts = np.flatnonzero(steps == 1).tolist()
    ends = np.flatnonzero(steps == -1).tolist()
    return list(zip(starts, ends, strict=True))


def _connected_areas(mask: np.ndarray) -> list[tuple[Box, int]]:
    """Return the pixel box and pixel count of every connected True area."""
    groups = _DisjointSets()
    runs = []
    previous: list[tuple[int, int, int]] = []
    for y, row in enumerate(mask):
        current = []
        for x0, x1 in _runs_in_row(row):
            run = groups.add()
            runs.append((x0, x1, y))
            current.append((x0, x1, run))
            for other_x0, other_x1, other in previous:
                if other_x0 < x1 and x0 < other_x1:
                    groups.join(run, other)
        previous = current

    areas: dict[int, tuple[Box, int]] = {}
    for run, (x0, x1, y) in enumerate(runs):
        box, count = areas.get(groups.find(run), ((x0, y, x1, y + 1), 0))
        grown = (
            min(box[0], x0),
            min(box[1], y),
            max(box[2], x1),
            max(box[3], y + 1),
        )
        areas[groups.find(run)] = (grown, count + x1 - x0)
    return list(areas.values())


def _grow(mask: np.ndarray) -> np.ndarray:
    """Widen True areas by one cell in the four directions."""
    grown = mask.copy()
    grown[1:] |= mask[:-1]
    grown[:-1] |= mask[1:]
    grown[:, 1:] |= mask[:, :-1]
    grown[:, :-1] |= mask[:, 1:]
    return grown


def _decal_boxes(
    mask: np.ndarray, rgb: np.ndarray, threshold: float
) -> list[Box]:
    """Return pixel boxes of separate details lying on an empty background."""
    height, width = mask.shape
    cells = mask[: height // 2 * 2, : width // 2 * 2]
    cells = cells.reshape(height // 2, 2, width // 2, 2).any(axis=(1, 3))
    # Join letters and broken strokes that belong to one decal.
    cells = _grow(_grow(cells))

    boxes = []
    for (x0, y0, x1, y1), count in _connected_areas(cells):
        if min(x1 - x0, y1 - y0) < MIN_DECAL_CELLS:
            continue
        box = (x0 * 2, y0 * 2, min(width, x1 * 2), min(height, y1 * 2))
        area = (box[2] - box[0]) * (box[3] - box[1])
        is_solid = count / ((x1 - x0) * (y1 - y0)) > SOLID_FILL
        if is_solid and area > LARGE_ISLAND_AREA * width * height:
            boxes += split_by_borders(rgb, box, threshold)
        else:
            boxes.append(box)
    return boxes


def suggest_regions(
    rgba: np.ndarray, role: str = "DETAIL", sensitivity: float = 0.5
) -> list[Rect]:
    """Propose tiles for a texture.

    Cracks and dirt are searched for details on an empty background. Other
    textures are cut along the borders between materials.

    Args:
        rgba: Pixels of the texture.
        role: Role of the texture: DETAIL, BASE, DIRT or CRACK.
        sensitivity: 0..1, higher values give smaller tiles.

    Returns:
        Tiles in reading order.
    """
    height, width = rgba.shape[:2]
    rgb = rgba[..., :3]
    threshold = 0.6 - 0.4 * clamp(sensitivity, 0.0, 1.0)
    mask = None
    # Alpha of _de textures is gloss, not transparency: never use it there.
    if role == "CRACK":
        mask = rgba[..., 3] > 0.1
    elif role == "DIRT":
        mask = np.abs(1.0 - rgb).max(axis=2) > 0.08
    if mask is not None and 0.0 < mask.mean() < 0.9:
        boxes = _decal_boxes(mask, rgb, threshold)
    else:
        boxes = split_by_borders(rgb, (0, 0, width, height), threshold)
    rects = [
        (x0 / width, y0 / height, x1 / width, y1 / height)
        for x0, y0, x1, y1 in boxes
    ]
    return sorted(rects, key=_reading_order)


def snap_line(
    rgba: np.ndarray,
    axis: str,
    position: float,
    low: float,
    high: float,
    radius: float,
) -> int:
    """Move a pixel line to the strongest texture edge nearby.

    Args:
        rgba: Pixels of the texture.
        axis: ``y`` for a horizontal line, ``x`` for a vertical one.
        position: Place of the line in pixels.
        low: Start of the searched stretch along the line.
        high: End of the searched stretch along the line.
        radius: How far the line may move, in pixels.

    Returns:
        New place of the line, or the old one when no edge is near.
    """
    rgb = rgba[..., :3]
    if axis == "x":
        rgb = rgb.transpose(1, 0, 2)
    size, length = rgb.shape[:2]
    line = round(clamp(position, 0, size))
    reach = max(1, round(radius))
    if line <= reach:
        return 0
    if line >= size - reach:
        return size
    start = int(clamp(int(low), 0, length - 1))
    end = int(clamp(int(high), start + 1, length))
    lines = np.arange(max(1, line - reach), min(size, line + reach + 1))
    step = np.abs(rgb[lines, start:end] - rgb[lines - 1, start:end])
    strength = step.mean(axis=2)
    edge_share = (strength > 0.05).mean(axis=1)
    distance = np.abs(lines - line) / reach
    score = edge_share + 2.0 * strength.mean(axis=1) - 0.15 * distance
    best = int(score.argmax())
    return int(lines[best]) if edge_share[best] >= 0.35 else line


def _collect_island(
    start: int, adjacency: Sequence[Collection[int]], seen: set[int]
) -> list[int]:
    """Return all faces connected with the starting one."""
    seen.add(start)
    island = []
    queue = deque([start])
    while queue:
        face = queue.popleft()
        island.append(face)
        for neighbour in adjacency[face]:
            if neighbour not in seen:
                seen.add(neighbour)
                queue.append(neighbour)
    return island


def _wrapped_span(values: Sequence[float]) -> tuple[float, float]:
    """Move a UV range into 0..1; a range crossing a border tiles fully."""
    low, high = min(values), max(values)
    shift = float(np.floor((low + high) * 0.5))
    low, high = low - shift, high - shift
    if low < -BORDER_TOLERANCE or high > 1.0 + BORDER_TOLERANCE:
        return 0.0, 1.0
    return max(0.0, low), min(1.0, high)


def island_rects(
    faces_uv: Sequence[Sequence[tuple[float, float]]],
    adjacency: Sequence[Collection[int]],
) -> list[Rect]:
    """Return the rectangle of every UV island, moved into 0..1.

    Args:
        faces_uv: UV corners of every face.
        adjacency: For every face, the faces that share UV corners with it.
    """
    seen: set[int] = set()
    rects = []
    for start in range(len(faces_uv)):
        if start in seen:
            continue
        island = _collect_island(start, adjacency, seen)
        points = [point for face in island for point in faces_uv[face]]
        if not points:
            continue
        u0, u1 = _wrapped_span([u for u, _ in points])
        v0, v1 = _wrapped_span([v for _, v in points])
        rect = (u0, v0, u1, v1)
        if rect_area(rect) > MIN_ISLAND_AREA:
            rects.append(rect)
    return rects


def match_tiles(islands: Sequence[Rect], tiles: Sequence[Rect]) -> list[Rect]:
    """Return the tiles that UV islands of a mesh really use."""
    used: list[Rect] = []
    for island in islands:
        hits = [
            tile
            for tile in tiles
            if overlap_area(island, tile) > 0.5 * rect_area(tile)
        ]
        if not hits and tiles:
            best = max(tiles, key=lambda tile: overlap_area(island, tile))
            if overlap_area(island, best) > 0.0:
                hits = [best]
        used += [tile for tile in hits if tile not in used]
    return sorted(used, key=_reading_order)
