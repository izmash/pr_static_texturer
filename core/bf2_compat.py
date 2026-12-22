"""Compatibility layer matching marekzajac97/bf2-blender (io_scene_bf2) conventions."""

from collections import OrderedDict
import os
from dataclasses import dataclass
from typing import Dict, Optional, Set, Tuple

STATICMESH_MAP_TYPES: Tuple[str, ...] = (
    "Base",
    "Detail",
    "Dirt",
    "Crack",
    "NDetail",
    "NCrack",
)

VALID_STATICMESH_TECHNIQUES: Set[str] = {
    "Base",
    "BaseDetail",
    "BaseDetailNDetail",
    "BaseDetailCrack",
    "BaseDetailCrackNCrack",
    "BaseDetailCrackNDetail",
    "BaseDetailCrackNDetailNCrack",
    "BaseDetailDirt",
    "BaseDetailDirtNDetail",
    "BaseDetailDirtCrack",
    "BaseDetailDirtCrackNCrack",
    "BaseDetailDirtCrackNDetail",
    "BaseDetailDirtCrackNDetailNCrack",
}

LIGHTMAP_UV_INDEX = 4
LIGHTMAP_UV_NAME = f"UV{LIGHTMAP_UV_INDEX}"


@dataclass(frozen=True)
class BF2MaterialInfo:
    """Snapshot of a Blender material's BF2 StaticMesh configuration."""

    name: str
    is_bf2_static: bool
    has_io_scene_bf2_props: bool
    technique: str
    technique_valid: bool
    maps: OrderedDict
    uv_mapping: Dict[str, int]
    required_uv_channels: Set[int]
    has_dirt: bool
    has_crack: bool
    has_ndetail: bool
    has_ncrack: bool

    def channel_for(self, map_type: str) -> Optional[int]:
        return self.uv_mapping.get(map_type)

    def crack_uv_index(self) -> int:
        """Crack/NCrack sits on UV3 when Dirt is present, otherwise UV2."""
        return 3 if self.has_dirt else 2

    def uv_name_for(self, map_type: str) -> Optional[str]:
        idx = self.channel_for(map_type)
        return f"UV{idx}" if idx is not None else None


def get_staticmesh_uv_channel_mapping(map_types) -> Dict[str, int]:
    """Match io_scene_bf2.core.material.get_staticmesh_uv_channel_mapping exactly."""
    map_set = set(map_types)
    has_dirt = "Dirt" in map_set
    mapping: Dict[str, int] = {}
    for map_type in map_types:
        if map_type == "Base":
            mapping[map_type] = 0
        elif map_type in ("Detail", "NDetail"):
            mapping[map_type] = 1
        elif map_type == "Dirt":
            mapping[map_type] = 2
        elif map_type in ("Crack", "NCrack"):
            mapping[map_type] = 3 if has_dirt else 2
    return mapping


def get_texture_key(filepath: str) -> str:
    """Normalize a texture path or filename into a stable dictionary key."""
    if not filepath:
        return ""
    norm = filepath.replace("\\", "/").strip()
    base = os.path.basename(norm)
    return base.lower()


def inspect_bf2_material(material) -> Optional[BF2MaterialInfo]:
    """Inspect a Blender material for io_scene_bf2 StaticMesh properties."""
    if material is None:
        return None

    has_props = (
        hasattr(material, "is_bf2_material")
        and hasattr(material, "bf2_shader")
        and hasattr(material, "texture_slot_0")
    )

    maps = OrderedDict()
    is_bf2_static = False
    technique = ""
    technique_valid = False

    if has_props:
        is_bf2_static = bool(
            getattr(material, "is_bf2_material", False)
            and getattr(material, "bf2_shader", "") == "STATICMESH"
        )
        for idx, map_type in enumerate(STATICMESH_MAP_TYPES):
            slot_val = getattr(material, f"texture_slot_{idx}", "")
            if slot_val:
                maps[map_type] = slot_val
        technique = "".join(maps.keys())
        technique_valid = technique in VALID_STATICMESH_TECHNIQUES

    if not maps:
        # Graceful fallback when working without io_scene_bf2 enabled yet:
        # treat material as having Base + Detail so user can still prototype UVs.
        uv_mapping = get_staticmesh_uv_channel_mapping(("Base", "Detail"))
    else:
        uv_mapping = get_staticmesh_uv_channel_mapping(maps.keys())

    return BF2MaterialInfo(
        name=material.name,
        is_bf2_static=is_bf2_static,
        has_io_scene_bf2_props=has_props,
        technique=technique,
        technique_valid=technique_valid,
        maps=maps,
        uv_mapping=uv_mapping,
        required_uv_channels=set(uv_mapping.values()),
        has_dirt="Dirt" in maps,
        has_crack="Crack" in maps,
        has_ndetail="NDetail" in maps,
        has_ncrack="NCrack" in maps,
    )


def ensure_uv_layer(mesh, index: int):
    """Return UV{index} layer on a Blender Mesh, creating it if missing (never touches UV4)."""
    name = f"UV{index}"
    layer = mesh.uv_layers.get(name)
    if layer is None:
        layer = mesh.uv_layers.new(name=name)
    return layer


def ensure_uv_layer_bm(bm, index: int):
    """Return UV{index} BMLayerItem on a BMesh, creating it if missing."""
    name = f"UV{index}"
    layer = bm.loops.layers.uv.get(name)
    if layer is None:
        layer = bm.loops.layers.uv.new(name)
    return layer


def get_active_image_for_material(material, map_type: str = "Detail"):
    """Try to resolve the Image datablock matching a BF2 map slot inside material nodes."""
    if material is None or not material.use_nodes or material.node_tree is None:
        return None
    info = inspect_bf2_material(material)
    target_key = get_texture_key(info.maps.get(map_type, "")) if info else ""

    fallback = None
    for node in material.node_tree.nodes:
        if node.type == "TEX_IMAGE" and node.image is not None:
            img = node.image
            if fallback is None:
                fallback = img
            if target_key and (
                get_texture_key(img.filepath) == target_key
                or get_texture_key(img.name) == target_key
            ):
                return img
    return fallback
