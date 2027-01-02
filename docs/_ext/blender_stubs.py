"""Stand-ins for the modules that exist only inside Blender.

Sphinx has to import the add-on to read its docstrings. The stubs give it
real classes to inherit from and remember the arguments of properties, so
that labels and tooltips can be shown in the documentation.
"""

import sys
from dataclasses import dataclass
from types import ModuleType
from typing import Any

STUBBED_MODULES = (
    "blf",
    "bmesh",
    "bmesh.types",
    "bpy",
    "bpy.props",
    "bpy.types",
    "bpy.utils",
    "bpy.utils.previews",
    "bpy_extras",
    "bpy_extras.io_utils",
    "bpy_extras.view3d_utils",
    "gpu",
    "gpu_extras",
    "gpu_extras.batch",
    "mathutils",
    "mathutils.bvhtree",
    "mathutils.geometry",
)


@dataclass
class PropertyDeclaration:
    """Remembered call such as ``bpy.props.IntProperty(default=4)``."""

    kind: str
    keywords: dict[str, Any]


class _StubObject:
    """Base of all stubbed classes; accepts any arguments."""

    def __init__(self, *_args: object, **_keywords: object) -> None:
        pass


def _stub_function(*_args: object, **_keywords: object) -> None:
    return None


class _StubModule(ModuleType):
    """Module that creates a class or a function for every name."""

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        if self.__name__ == "bpy.props":

            def value(**keywords: object) -> PropertyDeclaration:
                return PropertyDeclaration(name, keywords)

        elif name[0].isupper():
            value = type(name, (_StubObject,), {"__module__": self.__name__})
        else:
            value = _stub_function
        setattr(self, name, value)
        return value


def install() -> None:
    """Make the stubs importable."""
    for name in STUBBED_MODULES:
        module = _StubModule(name)
        module.__path__ = []
        sys.modules[name] = module
        parent, _, child = name.rpartition(".")
        if parent:
            setattr(sys.modules[parent], child, module)
