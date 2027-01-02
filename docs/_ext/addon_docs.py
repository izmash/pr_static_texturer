"""Sphinx extension that reads buttons and settings from the add-on.

It extends docstrings found by autodoc with the texts Blender shows to the
user, and adds the ``addon-tools`` directive, which lists all operators.
"""

import importlib
from collections.abc import Iterator
from typing import Any

from blender_stubs import PropertyDeclaration
from docutils import nodes
from docutils.statemachine import StringList
from sphinx.application import Sphinx
from sphinx.util.docutils import SphinxDirective

KIND_NAMES = {
    "BoolProperty": "switch",
    "CollectionProperty": "list",
    "EnumProperty": "choice",
    "FloatProperty": "number",
    "FloatVectorProperty": "colour",
    "IntProperty": "whole number",
    "StringProperty": "text",
}


def _english(text: str) -> str:
    from pr_static_texturer.core import i18n

    return " ".join(i18n.translate(text).split())


def _escape(text: str) -> str:
    """Keep characters such as ``_`` and ``*`` out of the markup."""
    for character in "\\*_`|":
        text = text.replace(character, f"\\{character}")
    return text


def _declarations(cls: type) -> dict[str, PropertyDeclaration]:
    return {
        name: declaration
        for name, declaration in vars(cls).get("__annotations__", {}).items()
        if isinstance(declaration, PropertyDeclaration)
    }


def _describe_property(
    name: str, declaration: PropertyDeclaration
) -> Iterator[str]:
    """Yield a definition list entry for one Blender property."""
    keywords = declaration.keywords
    kind = KIND_NAMES.get(declaration.kind, declaration.kind)
    yield f"``{name}`` ({kind})"
    parts = []
    if keywords.get("name"):
        parts.append(f"**{_escape(_english(keywords['name']))}**.")
    if keywords.get("description"):
        parts.append(_escape(_english(keywords["description"])) + ".")
    if keywords.get("default") not in (None, ""):
        parts.append(f"Default: ``{keywords['default']}``.")
    yield "   " + (" ".join(parts) or "No description.")
    items = keywords.get("items")
    if isinstance(items, (list, tuple)):
        yield ""
        for identifier, label, description, *_ in items:
            text = f"   * ``{identifier}``: {_escape(_english(label))}"
            if description:
                text += f". {_escape(_english(description))}"
            yield text
    yield ""


def _describe_class(cls: type) -> Iterator[str]:
    """Yield what Blender shows to the user for a class."""
    label = vars(cls).get("bl_label")
    if label:
        kind = "Button" if "." in cls.bl_idname else "Panel"
        yield ""
        yield f"{kind}: **{_escape(_english(label))}**"
        if kind == "Button":
            yield f"(``bpy.ops.{cls.bl_idname}``)"
    declarations = _declarations(cls)
    if declarations:
        yield ""
        yield ".. rubric:: Properties"
        yield ""
        for name, declaration in declarations.items():
            yield from _describe_property(name, declaration)


def _extend_docstring(
    _app: Sphinx,
    what: str,
    _name: str,
    obj: Any,
    _options: dict,
    lines: list[str],
) -> None:
    if what == "class":
        lines += _describe_class(obj)


def _skip_tuple_fields(
    _app: Sphinx,
    _what: str,
    _name: str,
    obj: Any,
    _skip: bool,
    _options: dict,
) -> bool | None:
    """Leave out fields of named tuples, which the class describes itself."""
    return True if type(obj).__name__ == "_tuplegetter" else None


class AddonToolsDirective(SphinxDirective):
    """List the operators of one module with their tooltips.

    The argument is the name of a module of the add-on.
    """

    required_arguments = 1

    def run(self) -> list[nodes.Node]:
        """Build the list from the registered classes."""
        module = importlib.import_module(self.arguments[0])
        lines = []
        for cls in module.CLASSES:
            tooltip = _english(vars(cls).get("bl_description", ""))
            lines += [
                f"**{_escape(_english(cls.bl_label))}**",
                f"   {_escape(tooltip)}.",
                "",
                f"   Operator: :class:`bpy.ops.{cls.bl_idname}"
                f" <{module.__name__}.{cls.__name__}>`",
                "",
            ]
        container = nodes.container()
        self.state.nested_parse(
            StringList(lines, source=module.__name__), 0, container
        )
        return container.children


def setup(app: Sphinx) -> dict[str, Any]:
    """Connect the extension to Sphinx."""
    from pr_static_texturer.core import i18n

    i18n.set_language("en")
    app.connect("autodoc-process-docstring", _extend_docstring)
    app.connect("autodoc-skip-member", _skip_tuple_fields)
    app.add_directive("addon-tools", AddonToolsDirective)
    return {"parallel_read_safe": True, "parallel_write_safe": True}
