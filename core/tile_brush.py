"""Laying a tile on faces together with all UV channels that depend on it."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import bmesh
import bpy

from .bf2_compat import (
    BASE_UV_INDEX,
    DETAIL_UV_INDEX,
    DIRT_UV_INDEX,
    BF2MaterialInfo,
    ensure_uv_layer,
    inspect_bf2_material,
)
from .subdivide import select_only, subdivide_walls
from .textures import material_empty_uv, material_map_image, palette_image
from .uniform import (
    WHOLE_TEXTURE,
    TilePlan,
    cut_walls,
    find_walls,
    plan_tile,
    write_uniform_uv,
)
from .uv_math import (
    Faces,
    FlatPatch,
    TileMapping,
    apply_swatch,
    collapse_uv,
    copy_uv,
    group_same_side_faces,
    is_collapsed,
    project_tile,
)

if TYPE_CHECKING:
    from ..properties import (
        PRPaletteEntry,
        PRPaletteRegion,
        PRStaticTexturerSettings,
    )

MIN_TILE_HEIGHT = 0.05  # metres


def material_of_faces(
    obj: bpy.types.Object, faces: Faces
) -> bpy.types.Material | None:
    """Return the material of the first face, or the active material."""
    slots = obj.material_slots
    if faces and faces[0].material_index < len(slots):
        material = slots[faces[0].material_index].material
        if material is not None:
            return material
    return obj.active_material


def _texture_size(
    context: bpy.types.Context, palette: PRPaletteEntry
) -> tuple[int, int] | None:
    if palette.tex_w and palette.tex_h:
        return palette.tex_w, palette.tex_h
    image = palette_image(context, palette)
    if image is None or not all(image.size):
        return None
    return tuple(image.size)


@dataclass(frozen=True)
class TileBrush:
    """A tile with the projection settings, ready to be laid on faces.

    Attributes:
        settings: Settings of the scene.
        palette: Palette of the tile.
        region: The tile.
        plan: Size of the tile at the common scale, or None when the tile
            keeps its own fit mode.
    """

    settings: PRStaticTexturerSettings
    palette: PRPaletteEntry
    region: PRPaletteRegion
    plan: TilePlan | None = None

    @classmethod
    def for_region(
        cls,
        context: bpy.types.Context,
        palette: PRPaletteEntry,
        region: PRPaletteRegion,
    ) -> TileBrush:
        """Prepare a tile using the settings of the current scene."""
        settings = context.scene.pr_static_texturer
        plan = None
        if settings.uniform_scale and region.role != "BASE":
            texture_size = _texture_size(context, palette)
            if texture_size is not None:
                plan = plan_tile(
                    region.bounds(),
                    texture_size,
                    settings.tile_px_per_m,
                    region.fit_mode,
                    region.padding,
                    settings.projection_scale(),
                )
        return cls(settings, palette, region, plan)

    @property
    def tile_size(self) -> tuple[float, float]:
        """Width and height of one repeat in metres, before scaling."""
        region, palette = self.region, self.palette
        if self._texture_aspect is None:
            return region.world_width, region.world_height
        u0, v0, u1, v1 = region.bounds()
        pixel_width = max(1e-6, (u1 - u0) * palette.tex_w)
        proportion = (v1 - v0) * palette.tex_h / pixel_width
        height = max(MIN_TILE_HEIGHT, region.world_width * proportion)
        return region.world_width, height

    @property
    def _texture_aspect(self) -> float | None:
        palette = self.palette
        if self.region.auto_aspect and palette.tex_w and palette.tex_h:
            return palette.tex_w / palette.tex_h
        return None

    def apply(
        self, bm: bmesh.types.BMesh, obj: bpy.types.Object, faces: Faces
    ) -> int:
        """Lay the tile on faces.

        The role of the tile decides which UV channel is written. A Detail
        tile also updates the other channels, as the user set them. The
        lightmap channel is never touched.

        Args:
            bm: Mesh of the object.
            obj: Object with the faces.
            faces: Faces to texture.

        Returns:
            Number of textured faces, counted after cuts.

        Raises:
            TooManyCutsError: The tile is too small for a wall.
        """
        info = inspect_bf2_material(material_of_faces(obj, faces))
        rotation = self.settings.proj_rotation_deg
        match self.region.role:
            case "BASE":
                self._lay_base(bm, obj, faces)
                return len(faces)
            case "DIRT":
                # Dirt stays upright: grime gathers at the bottom of walls.
                return self._lay_overlay(bm, obj, faces, DIRT_UV_INDEX, 0.0)
            case "CRACK":
                index = info.crack_uv_index() if info else DIRT_UV_INDEX
                return self._lay_overlay(bm, obj, faces, index, rotation)
            case _:
                return self._lay_detail(bm, obj, faces, info)

    def _lay_base(
        self, bm: bmesh.types.BMesh, obj: bpy.types.Object, faces: Faces
    ) -> None:
        uv_layer = ensure_uv_layer(bm, BASE_UV_INDEX)
        if self.settings.swatch_mode == "CENTER":
            apply_swatch(
                faces, uv_layer, obj.matrix_world, self.region.bounds()
            )
        else:
            self._project_without_cuts(
                obj, faces, uv_layer, self.settings.proj_rotation_deg
            )
        self.settings.active_swatch_region_name = self.region.name

    def _lay_overlay(
        self,
        bm: bmesh.types.BMesh,
        obj: bpy.types.Object,
        faces: Faces,
        uv_index: int,
        rotation_deg: float,
    ) -> int:
        """Lay a Dirt or Crack tile on its own channel."""
        uv_layer = ensure_uv_layer(bm, uv_index)
        if self.plan is None:
            self._project_without_cuts(obj, faces, uv_layer, rotation_deg)
            return len(faces)
        walls = self._lay_at_common_scale(
            bm, obj, faces, uv_layer, rotation_deg
        )
        return sum(len(wall.faces) for wall in walls)

    def _project_without_cuts(
        self,
        obj: bpy.types.Object,
        faces: Faces,
        uv_layer: bmesh.types.BMLayerItem,
        rotation_deg: float,
    ) -> None:
        region = self.region
        fit_mode = region.fit_mode
        mapping = TileMapping(
            region.bounds(),
            "FIT" if fit_mode == "TILE_SUBDIVIDE" else fit_mode,
            (region.world_width, region.world_height),
            rotation_deg,
            padding=region.padding,
            texture_aspect=self._texture_aspect,
        )
        for group in group_same_side_faces(faces, obj.matrix_world):
            project_tile(group, uv_layer, obj.matrix_world, mapping)

    def _lay_at_common_scale(
        self,
        bm: bmesh.types.BMesh,
        obj: bpy.types.Object,
        faces: Faces,
        uv_layer: bmesh.types.BMLayerItem,
        rotation_deg: float,
    ) -> list[FlatPatch]:
        walls = self.cut_at_common_scale(bm, obj, faces, rotation_deg)
        for wall in walls:
            write_uniform_uv(wall, uv_layer, obj.matrix_world, self.plan)
        return walls

    def cut_at_common_scale(
        self,
        bm: bmesh.types.BMesh,
        obj: bpy.types.Object,
        faces: Faces,
        rotation_deg: float,
    ) -> list[FlatPatch]:
        """Cut walls for this tile at the common scale and select them.

        Raises:
            TooManyCutsError: The tile is too small for a wall.
        """
        walls = find_walls(
            faces,
            obj.matrix_world,
            self.plan,
            rotation_deg,
            self.settings.projection_offset(),
        )
        walls = cut_walls(bm, walls, obj.matrix_world, self.plan)
        select_only(bm, (face for wall in walls for face in wall.faces))
        return walls

    def _lay_detail(
        self,
        bm: bmesh.types.BMesh,
        obj: bpy.types.Object,
        faces: Faces,
        info: BF2MaterialInfo | None,
    ) -> int:
        """Lay a Detail tile and bring the other channels in line."""
        detail_layer = ensure_uv_layer(bm, DETAIL_UV_INDEX)
        if self.plan is not None:
            walls = self._lay_at_common_scale(
                bm,
                obj,
                faces,
                detail_layer,
                self.settings.proj_rotation_deg,
            )
            groups = [wall.faces for wall in walls]
        else:
            groups = self._project_detail(bm, obj, faces, detail_layer)
        for group in groups:
            self._sync_base(bm, obj, group)
            if info and info.has_dirt:
                self._sync_dirt(bm, obj, group)
            if info and (info.has_crack or info.has_ncrack):
                self._sync_crack(bm, obj, group, info.crack_uv_index())
        return sum(len(group) for group in groups)

    def _project_detail(
        self,
        bm: bmesh.types.BMesh,
        obj: bpy.types.Object,
        faces: Faces,
        uv_layer: bmesh.types.BMLayerItem,
    ) -> list[list[bmesh.types.BMFace]]:
        settings, region = self.settings, self.region
        fit_mode = region.fit_mode
        if settings.auto_subdivide_override:
            fit_mode = "TILE_SUBDIVIDE"
        scale = settings.projection_scale()
        mapping = TileMapping(
            region.bounds(),
            fit_mode,
            self.tile_size,
            settings.proj_rotation_deg,
            settings.projection_offset(),
            scale,
            region.padding,
            self._texture_aspect,
        )
        if fit_mode != "TILE_SUBDIVIDE":
            groups = group_same_side_faces(faces, obj.matrix_world)
            for group in groups:
                project_tile(group, uv_layer, obj.matrix_world, mapping)
            return groups

        width, height = self.tile_size
        walls = subdivide_walls(
            bm,
            faces,
            obj.matrix_world,
            (width * scale[0], height * scale[1]),
            settings.proj_rotation_deg,
        )
        for wall in walls:
            project_tile(
                wall.faces, uv_layer, obj.matrix_world, mapping, wall.anchor
            )
        return [wall.faces for wall in walls]

    def _find_swatch(self) -> PRPaletteRegion | None:
        """Return the colour used last, or the first one there is."""
        settings = self.settings
        active = settings.active_palette()
        palettes = [active] if active is not None else []
        palettes += [p for p in settings.palettes if p != active]
        for palette in palettes:
            swatches = [r for r in palette.regions if r.role == "BASE"]
            for swatch in swatches:
                if swatch.name == settings.active_swatch_region_name:
                    return swatch
            if swatches:
                return swatches[0]
        return None

    def _sync_base(
        self, bm: bmesh.types.BMesh, obj: bpy.types.Object, faces: Faces
    ) -> None:
        settings = self.settings
        mode = settings.uv0_sync_mode
        if mode == "SKIP":
            return
        uv_layer = ensure_uv_layer(bm, BASE_UV_INDEX)
        if mode == "MATCH_UV1":
            copy_uv(faces, ensure_uv_layer(bm, DETAIL_UV_INDEX), uv_layer)
        elif mode == "FIT_FULL":
            mapping = TileMapping(
                WHOLE_TEXTURE, rotation_deg=settings.proj_rotation_deg
            )
            project_tile(faces, uv_layer, obj.matrix_world, mapping)
        elif mode == "ACTIVE_SWATCH":
            swatch = self._find_swatch()
            if swatch is not None:
                apply_swatch(
                    faces,
                    uv_layer,
                    obj.matrix_world,
                    swatch.bounds(),
                    settings.swatch_mode,
                    settings.swatch_padding,
                )

    def _sync_dirt(
        self, bm: bmesh.types.BMesh, obj: bpy.types.Object, faces: Faces
    ) -> None:
        mode = self.settings.uv2_dirt_sync_mode
        self._sync_overlay(bm, obj, faces, "Dirt", DIRT_UV_INDEX, mode, 0.0)

    def _sync_crack(
        self,
        bm: bmesh.types.BMesh,
        obj: bpy.types.Object,
        faces: Faces,
        uv_index: int,
    ) -> None:
        # BF2 takes the tangents from UV1, so cracks must be rotated exactly
        # like the detail and never mirrored.
        self._sync_overlay(
            bm,
            obj,
            faces,
            "Crack",
            uv_index,
            self.settings.crack_sync_mode,
            self.settings.proj_rotation_deg,
        )

    def _sync_overlay(
        self,
        bm: bmesh.types.BMesh,
        obj: bpy.types.Object,
        faces: Faces,
        map_type: str,
        uv_index: int,
        mode: str,
        rotation_deg: float,
    ) -> None:
        """Update Dirt or Crack under a new Detail tile.

        Faces on which the user has hidden the map stay hidden.
        """
        if mode == "SKIP":
            return
        uv_layer = ensure_uv_layer(bm, uv_index)
        material = material_of_faces(obj, faces)
        visible = [face for face in faces if not is_collapsed(face, uv_layer)]
        if mode == "EMPTY":
            empty_uv = material_empty_uv(material, map_type)
            if empty_uv is not None:
                collapse_uv(visible, uv_layer, empty_uv)
        elif mode == "MATCH_UV1":
            copy_uv(visible, ensure_uv_layer(bm, DETAIL_UV_INDEX), uv_layer)
        else:
            image = None
            if self.settings.uniform_scale and material is not None:
                image = material_map_image(material, map_type)
            self._lay_whole_texture(
                obj, visible, uv_layer, image, rotation_deg
            )

    def _lay_whole_texture(
        self,
        obj: bpy.types.Object,
        faces: Faces,
        uv_layer: bmesh.types.BMLayerItem,
        image: bpy.types.Image | None,
        rotation_deg: float,
    ) -> None:
        """Lay a whole Dirt or Crack texture on a wall.

        With an image the texture gets the common scale, otherwise it is
        stretched over the wall.
        """
        world_matrix = obj.matrix_world
        if image is None or not all(image.size):
            mapping = TileMapping(WHOLE_TEXTURE, rotation_deg=rotation_deg)
            project_tile(faces, uv_layer, world_matrix, mapping)
            return
        plan = plan_tile(
            WHOLE_TEXTURE, tuple(image.size), self.settings.tile_px_per_m
        )
        for wall in find_walls(faces, world_matrix, plan, rotation_deg):
            write_uniform_uv(wall, uv_layer, world_matrix, plan)
