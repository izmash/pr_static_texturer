"""Access to meshes that works the same in Object Mode and Edit Mode."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

import bmesh
import bpy


@dataclass
class MeshEdit:
    """Mesh opened for changes.

    Attributes:
        bm: Mesh data.
        faces: Faces the user wants to change.
        is_changed: Set it to False to leave the object as it was.
    """

    bm: bmesh.types.BMesh
    faces: list[bmesh.types.BMFace]
    is_changed: bool = True


def target_meshes(context: bpy.types.Context) -> list[bpy.types.Object]:
    """Return the mesh objects a tool should work on.

    These are the edited objects in Edit Mode and the selected ones in all
    other modes.
    """
    if context.mode == "EDIT_MESH":
        return [obj for obj in context.objects_in_mode if obj.type == "MESH"]
    return [obj for obj in context.selected_objects if obj.type == "MESH"]


@contextmanager
def read_bmesh(obj: bpy.types.Object) -> Iterator[bmesh.types.BMesh]:
    """Open the current mesh of an object without changing it."""
    if obj.mode == "EDIT":
        yield bmesh.from_edit_mesh(obj.data)
        return
    bm = bmesh.new()
    try:
        bm.from_mesh(obj.data)
        yield bm
    finally:
        bm.free()


@contextmanager
def edit_mesh(obj: bpy.types.Object) -> Iterator[MeshEdit]:
    """Open a mesh for changes and store them at the end.

    Edit Mode gives the selected faces and Object Mode all faces. Nothing is
    stored when the block raises an exception.
    """
    is_edit_mode = obj.mode == "EDIT"
    with read_bmesh(obj) as bm:
        faces = [face for face in bm.faces if face.select or not is_edit_mode]
        edit = MeshEdit(bm, faces)
        yield edit
        if not edit.is_changed:
            return
        if is_edit_mode:
            bmesh.update_edit_mesh(obj.data)
        else:
            bm.to_mesh(obj.data)
            obj.data.update()
