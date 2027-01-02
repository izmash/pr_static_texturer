"""UV channel and material conventions shared with the BF2 add-on.

They follow ``io_scene_bf2`` from marekzajac97/bf2-blender, so a static
textured here exports without changes.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

import bmesh
import bpy

STATICMESH_MAP_TYPES = (
    "Base",
    "Detail",
    "Dirt",
    "Crack",
    "NDetail",
    "NCrack",
)

VALID_STATICMESH_TECHNIQUES = frozenset(
    {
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
)

BASE_UV_INDEX = 0
DETAIL_UV_INDEX = 1
DIRT_UV_INDEX = 2
CRACK_UV_INDEX_WITHOUT_DIRT = 2
CRACK_UV_INDEX_WITH_DIRT = 3
LIGHTMAP_UV_INDEX = 4


def uv_layer_name(index: int) -> str:
    """Return the name the BF2 add-on expects for a UV channel."""
    return f"UV{index}"


LIGHTMAP_UV_NAME = uv_layer_name(LIGHTMAP_UV_INDEX)


@dataclass(frozen=True)
class BF2MaterialInfo:
    """Snapshot of the BF2 StaticMesh settings of a Blender material.

    Attributes:
        name: Name of the material.
        is_bf2_static: The material is switched to a BF2 StaticMesh.
        has_io_scene_bf2_props: The BF2 add-on is enabled.
        maps: Texture path of every used map, in slot order.
        uv_mapping: UV channel of every used map.
    """

    name: str
    is_bf2_static: bool
    has_io_scene_bf2_props: bool
    maps: dict[str, str] = field(default_factory=dict)
    uv_mapping: dict[str, int] = field(default_factory=dict)

    @property
    def technique(self) -> str:
        """Names of the used maps joined the way BF2 shaders are named."""
        return "".join(self.maps)

    @property
    def technique_valid(self) -> bool:
        """Whether BF2 has a shader for this set of maps."""
        return self.technique in VALID_STATICMESH_TECHNIQUES

    @property
    def required_uv_channels(self) -> set[int]:
        """UV channels the mesh must have."""
        return set(self.uv_mapping.values())

    @property
    def has_dirt(self) -> bool:
        """Whether a Dirt texture is set."""
        return "Dirt" in self.maps

    @property
    def has_crack(self) -> bool:
        """Whether a Crack texture is set."""
        return "Crack" in self.maps

    @property
    def has_ncrack(self) -> bool:
        """Whether a normal map of cracks is set."""
        return "NCrack" in self.maps

    def channel_for(self, map_type: str) -> int | None:
        """Return the UV channel of a map, or None when it is not used."""
        return self.uv_mapping.get(map_type)

    def crack_uv_index(self) -> int:
        """Return the UV channel of Crack, which Dirt moves one further."""
        return _crack_uv_index(self.has_dirt)


def _crack_uv_index(has_dirt: bool) -> int:
    return (
        CRACK_UV_INDEX_WITH_DIRT if has_dirt else CRACK_UV_INDEX_WITHOUT_DIRT
    )


def staticmesh_uv_channels(map_types: Iterable[str]) -> dict[str, int]:
    """Return the UV channel of every map, as ``io_scene_bf2`` assigns it."""
    used = list(map_types)
    crack_index = _crack_uv_index("Dirt" in used)
    channels = {
        "Base": BASE_UV_INDEX,
        "Detail": DETAIL_UV_INDEX,
        "NDetail": DETAIL_UV_INDEX,
        "Dirt": DIRT_UV_INDEX,
        "Crack": crack_index,
        "NCrack": crack_index,
    }
    return {name: channels[name] for name in used if name in channels}


def get_texture_key(filepath: str) -> str:
    """Return the lower-case file name of a texture path."""
    return (
        (filepath or "").replace("\\", "/").strip().rpartition("/")[2].lower()
    )


def has_bf2_properties(material: bpy.types.Material) -> bool:
    """Return whether the BF2 add-on has added its settings to materials."""
    return all(
        hasattr(material, name)
        for name in ("is_bf2_material", "bf2_shader", "texture_slot_0")
    )


def inspect_bf2_material(
    material: bpy.types.Material | None,
) -> BF2MaterialInfo | None:
    """Read the BF2 StaticMesh settings of a material.

    A material without BF2 maps is treated as Base + Detail, so UVs can be
    prepared before the BF2 add-on is set up.
    """
    if material is None:
        return None
    has_properties = has_bf2_properties(material)
    maps = {}
    is_bf2_static = False
    if has_properties:
        is_bf2_static = bool(
            material.is_bf2_material and material.bf2_shader == "STATICMESH"
        )
        for index, map_type in enumerate(STATICMESH_MAP_TYPES):
            texture_path = getattr(material, f"texture_slot_{index}", "")
            if texture_path:
                maps[map_type] = texture_path
    return BF2MaterialInfo(
        name=material.name,
        is_bf2_static=is_bf2_static,
        has_io_scene_bf2_props=has_properties,
        maps=maps,
        uv_mapping=staticmesh_uv_channels(maps or ("Base", "Detail")),
    )


def ensure_uv_layer(
    bm: bmesh.types.BMesh, index: int
) -> bmesh.types.BMLayerItem:
    """Return a UV channel of a BMesh, creating it when it is missing.

    Creating a layer invalidates layer handles obtained earlier.
    """
    layers = bm.loops.layers.uv
    name = uv_layer_name(index)
    return layers.get(name) or layers.new(name)


def find_material_image(
    material: bpy.types.Material | None, map_type: str = "Detail"
) -> bpy.types.Image | None:
    """Return the image of a BF2 map shown by the nodes of a material.

    Falls back to the first image of the node tree.
    """
    if material is None or not material.use_nodes or not material.node_tree:
        return None
    info = inspect_bf2_material(material)
    wanted = get_texture_key(info.maps.get(map_type, ""))
    images = node_images(material)
    for image in images:
        if wanted and is_image_of(image, wanted):
            return image
    return images[0] if images else None


def node_images(material: bpy.types.Material) -> list[bpy.types.Image]:
    """Return the images used by the nodes of a material."""
    if material.node_tree is None:
        return []
    return [
        node.image
        for node in material.node_tree.nodes
        if node.type == "TEX_IMAGE" and node.image is not None
    ]


def is_image_of(image: bpy.types.Image, texture_key: str) -> bool:
    """Return whether an image was made from the given texture file."""
    return texture_key in (
        get_texture_key(image.filepath),
        get_texture_key(image.name),
    )
