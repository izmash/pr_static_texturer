"""Texture-region analysis: tile suggestions, edge snapping and UV-island matching.

Images are numpy arrays (H, W, 4) with row 0 at the BOTTOM, as Blender stores them,
so pixel row y maps directly to V = y / H.
"""

from collections import deque

import numpy as np

MIN_SEGMENT = 16  # smallest tile side in pixels produced by splitting


def rect_area(r):
    return max(0.0, r[2] - r[0]) * max(0.0, r[3] - r[1])


def overlap_area(a, b):
    return rect_area((max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])))


def generate_grid_rects(cols, rows):
    c, r = max(1, int(cols)), max(1, int(rows))
    return [
        (col / c, row / r, (col + 1) / c, (row + 1) / r)
        for row in range(r - 1, -1, -1)
        for col in range(c)
    ]


# ---------------------------------------------------------------- guillotine
def _line_scores(sub, minseg):
    """For every horizontal cut position y of `sub` (h, w, 3): how likely a material border."""
    h = sub.shape[0]
    lum = sub.mean(axis=2)
    gx = np.abs(np.diff(lum, axis=1)).mean(axis=1) if sub.shape[1] > 1 else np.zeros(h)
    feat = np.concatenate(
        [sub.mean(axis=1) * 3.0, lum.std(axis=1)[:, None] * 3.0, gx[:, None] * 6.0], axis=1
    )
    cs = np.concatenate([np.zeros((1, feat.shape[1])), np.cumsum(feat, axis=0)])

    diff = np.abs(np.diff(sub, axis=0)).mean(axis=2)
    cover = np.zeros(h)
    mag = np.zeros(h)
    cover[1:] = (diff > 0.07).mean(axis=1)
    mag[1:] = diff.mean(axis=1)

    ys = np.arange(minseg, h - minseg + 1)
    stat = np.zeros(h)
    values = []
    # Two window sizes: periodic mortar/siding lines average out in at least one
    # of them, real material borders differ in both.
    for win in (12, 32):
        a0 = np.maximum(0, ys - win)
        b1 = np.minimum(h, ys + win)
        above = (cs[ys - 1] - cs[a0]) / np.maximum(1, ys - 1 - a0)[:, None]
        below = (cs[b1] - cs[ys + 1]) / np.maximum(1, b1 - ys - 1)[:, None]
        values.append(np.linalg.norm(above - below, axis=1))
    stat[ys] = np.minimum(values[0], values[1])
    return stat, cover, mag


def _best_cut(sub, offset, threshold, minseg):
    if sub.shape[0] < 2 * minseg:
        return None
    stat, cover, mag = _line_scores(sub, minseg)
    aligned = (np.arange(sub.shape[0]) + offset) % 64 == 0  # atlases are pow2-built
    ok = ((stat >= threshold) & (cover >= 0.55)) | (
        aligned & (stat >= threshold * 0.35) & (cover >= 0.25)
    )
    ok[:minseg] = False
    ok[sub.shape[0] - minseg + 1:] = False
    if not ok.any():
        return None
    score = np.where(ok, stat + 0.6 * cover + 1.5 * mag, -1.0)
    y = int(score.argmax())
    return y, float(score[y])


def split_guillotine(rgb, box, threshold, minseg=MIN_SEGMENT):
    """Recursively cut pixel box (x0, y0, x1, y1) along full-span material borders."""
    out = []
    stack = [box]
    while stack and len(out) + len(stack) < 400:
        x0, y0, x1, y1 = stack.pop()
        sub = rgb[y0:y1, x0:x1]
        horiz = _best_cut(sub, y0, threshold, minseg)
        vert = _best_cut(sub.transpose(1, 0, 2), x0, threshold, minseg)
        if horiz and (not vert or horiz[1] >= vert[1]):
            stack += [(x0, y0, x1, y0 + horiz[0]), (x0, y0 + horiz[0], x1, y1)]
        elif vert:
            stack += [(x0, y0, x0 + vert[0], y1), (x0 + vert[0], y0, x1, y1)]
        else:
            out.append((x0, y0, x1, y1))
    return out + stack


# ------------------------------------------------------------------- islands
def _label_boxes(mask):
    """Bounding boxes (x0, y0, x1, y1, pixel_count) of connected True areas."""
    parent = []

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    runs = []
    prev = []
    for y in range(mask.shape[0]):
        row = np.concatenate([[False], mask[y], [False]]).astype(np.int8)
        d = np.diff(row)
        cur = []
        for x0, x1 in zip(np.flatnonzero(d == 1).tolist(), np.flatnonzero(d == -1).tolist()):
            idx = len(parent)
            parent.append(idx)
            runs.append((x0, x1, y))
            cur.append((x0, x1, idx))
            for px0, px1, pidx in prev:
                if px0 < x1 and x0 < px1:
                    a, b = find(idx), find(pidx)
                    if a != b:
                        parent[a] = b
        prev = cur

    boxes = {}
    for idx, (x0, x1, y) in enumerate(runs):
        key = find(idx)
        box = boxes.get(key)
        if box is None:
            boxes[key] = [x0, y, x1, y + 1, x1 - x0]
        else:
            box[0] = min(box[0], x0)
            box[1] = min(box[1], y)
            box[2] = max(box[2], x1)
            box[3] = max(box[3], y + 1)
            box[4] += x1 - x0
    return list(boxes.values())


def _island_boxes(mask, rgb, threshold):
    height, width = mask.shape
    small = mask[: height // 2 * 2, : width // 2 * 2]
    small = small.reshape(height // 2, 2, width // 2, 2).any(axis=(1, 3))
    grown = small.copy()
    for _ in range(2):  # join letters / broken strokes of one decal
        g = grown.copy()
        g[1:] |= grown[:-1]
        g[:-1] |= grown[1:]
        g[:, 1:] |= grown[:, :-1]
        g[:, :-1] |= grown[:, 1:]
        grown = g

    boxes = []
    for x0, y0, x1, y1, count in _label_boxes(grown):
        if x1 - x0 < 8 or y1 - y0 < 8:
            continue
        fill = count / float((x1 - x0) * (y1 - y0))
        px = (x0 * 2, y0 * 2, min(width, x1 * 2), min(height, y1 * 2))
        if fill > 0.85 and (px[2] - px[0]) * (px[3] - px[1]) > 0.05 * width * height:
            boxes += split_guillotine(rgb, px, threshold)  # solid block: cut further
        else:
            boxes.append(px)
    return boxes


def suggest_regions(rgba, role="DETAIL", sensitivity=0.5):
    """Return UV rectangles (u0, v0, u1, v1) proposed for a texture of the given role."""
    height, width = rgba.shape[:2]
    rgb = rgba[..., :3]
    threshold = 0.6 - 0.4 * max(0.0, min(1.0, sensitivity))
    mask = None
    # NOTE: alpha of _de textures is gloss, not transparency - never use it there.
    if role == "CRACK":
        mask = rgba[..., 3] > 0.1
    elif role == "DIRT":
        mask = np.abs(1.0 - rgb).max(axis=2) > 0.08
    if mask is not None and 0.0 < mask.mean() < 0.9:
        boxes = _island_boxes(mask, rgb, threshold)
    else:
        boxes = split_guillotine(rgb, (0, 0, width, height), threshold)
    rects = [(x0 / width, y0 / height, x1 / width, y1 / height) for x0, y0, x1, y1 in boxes]
    rects.sort(key=lambda r: (-r[3], r[0]))
    return rects


# ------------------------------------------------------------------ snapping
def snap_line(rgba, axis, pos, lo, hi, radius):
    """Snap a pixel line to the strongest texture edge near `pos`.

    axis 'y': horizontal line searched over columns lo..hi; axis 'x': vertical line.
    """
    rgb = rgba[..., :3] if axis == "y" else rgba[..., :3].transpose(1, 0, 2)
    size = rgb.shape[0]
    pos = int(round(max(0, min(size, pos))))
    radius = max(1, int(round(radius)))
    if pos <= radius:
        return 0
    if pos >= size - radius:
        return size
    lo = max(0, min(rgb.shape[1] - 1, int(lo)))
    hi = max(lo + 1, min(rgb.shape[1], int(hi)))
    ys = np.arange(max(1, pos - radius), min(size, pos + radius + 1))
    diff = np.abs(rgb[ys, lo:hi] - rgb[ys - 1, lo:hi]).mean(axis=2)
    cover = (diff > 0.05).mean(axis=1)
    score = cover + 2.0 * diff.mean(axis=1) - 0.15 * np.abs(ys - pos) / radius
    best = int(score.argmax())
    return int(ys[best]) if cover[best] >= 0.35 else pos


# ---------------------------------------------------------- mesh UV islands
def island_rects(faces_uv, adjacency):
    """One rectangle per UV island, wrapped back into 0..1 (strips that wrap = full span)."""
    seen = [False] * len(faces_uv)
    rects = []
    for start in range(len(faces_uv)):
        if seen[start]:
            continue
        seen[start] = True
        queue = deque([start])
        points = []
        while queue:
            i = queue.popleft()
            points += faces_uv[i]
            for j in adjacency[i]:
                if not seen[j]:
                    seen[j] = True
                    queue.append(j)
        if not points:
            continue
        spans = []
        for axis in (0, 1):
            values = [p[axis] for p in points]
            low, high = min(values), max(values)
            shift = np.floor((low + high) * 0.5)
            low, high = float(low - shift), float(high - shift)
            if low < -0.02 or high > 1.02:  # crosses the border: it tiles on this axis
                spans.append((0.0, 1.0))
            else:
                spans.append((max(0.0, low), min(1.0, high)))
        rect = (spans[0][0], spans[1][0], spans[0][1], spans[1][1])
        if rect_area(rect) > 1e-5:
            rects.append(rect)
    return rects


def match_tiles(used, tiles):
    """Tiles of the atlas that the mesh islands actually use."""
    picked = []
    for rect in used:
        hits = [t for t in tiles if overlap_area(rect, t) > 0.5 * rect_area(t)]
        if not hits and tiles:
            best = max(tiles, key=lambda t: overlap_area(rect, t))
            if overlap_area(rect, best) > 0.0:
                hits = [best]
        for tile in hits:
            if tile not in picked:
                picked.append(tile)
    picked.sort(key=lambda r: (-r[3], r[0]))
    return picked
