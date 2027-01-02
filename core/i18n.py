"""Polish and English texts of the interface.

Polish is the source language and ``lang/en.json`` maps every Polish text
to its English version. Blender reads labels and tooltips only while a class
is registered, so :func:`register_class` translates them at that moment.
Everything drawn or reported later goes through :func:`translate`.
"""

import ctypes
import json
import os
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import bpy

LANGUAGES = ("pl", "en")
ENGLISH_FILE = Path(__file__).resolve().parents[1] / "lang" / "en.json"

_PRIMARY_LANGUAGE_MASK = 0x3FF
_WINDOWS_POLISH = 0x15
_TRANSLATED_ATTRIBUTES = ("bl_label", "bl_description")
_TRANSLATED_KEYWORDS = ("name", "description")

_language = "pl"
_english_by_polish: dict[str, str] = {}


def _system_language() -> str:
    """Return pl when Blender or the system is in Polish, otherwise en."""
    if (bpy.app.translations.locale or "").startswith("pl"):
        return "pl"
    try:
        language_id = ctypes.windll.kernel32.GetUserDefaultUILanguage()
    except (AttributeError, OSError):  # not Windows
        is_polish = os.environ.get("LANG", "").lower().startswith("pl")
    else:
        is_polish = language_id & _PRIMARY_LANGUAGE_MASK == _WINDOWS_POLISH
    return "pl" if is_polish else "en"


def resolve_language(choice: str) -> str:
    """Turn a choice from the preferences into pl or en."""
    return choice if choice in LANGUAGES else _system_language()


def current_language() -> str:
    """Return the language in use: pl or en."""
    return _language


def set_language(choice: str) -> None:
    """Switch the language of texts translated from now on.

    Args:
        choice: pl, en, or anything else to follow the system.
    """
    global _language, _english_by_polish
    _language = resolve_language(choice)
    _english_by_polish = {}
    if _language == "en":
        _english_by_polish = json.loads(ENGLISH_FILE.read_text("utf-8"))


def translate(text: str) -> str:
    """Return a Polish source text in the current language."""
    return _english_by_polish.get(text, text)


def _translate_enum_items(items: Iterable[Sequence[Any]]) -> list[tuple]:
    return [
        (identifier, translate(name), translate(description), *rest)
        for identifier, name, description, *rest in items
    ]


def _source_texts(cls: type) -> tuple[dict[str, str], dict[str, dict]]:
    """Return the Polish texts of a class as they stand in its source.

    They are remembered on the class, so the language can be changed any
    number of times.
    """
    remembered = cls.__dict__.get("_prst_source")
    if remembered is not None:
        return remembered
    attributes = {
        name: cls.__dict__[name]
        for name in _TRANSLATED_ATTRIBUTES
        if name in cls.__dict__
    }
    keywords = {
        name: dict(declaration.keywords)
        for name, declaration in cls.__annotations__.items()
        if hasattr(declaration, "keywords")
    }
    cls._prst_source = (attributes, keywords)
    return cls._prst_source


def _translate_class(cls: type) -> None:
    attributes, keywords_by_property = _source_texts(cls)
    for name, text in attributes.items():
        setattr(cls, name, translate(text))
    for property_name, source in keywords_by_property.items():
        keywords = cls.__annotations__[property_name].keywords
        for name in _TRANSLATED_KEYWORDS:
            if name in source:
                keywords[name] = translate(source[name])
        if isinstance(source.get("items"), (list, tuple)):
            keywords["items"] = _translate_enum_items(source["items"])


def register_class(cls: type) -> None:
    """Register a Blender class with its texts in the current language."""
    _translate_class(cls)
    bpy.utils.register_class(cls)


def register_classes(classes: Iterable[type]) -> None:
    """Register Blender classes in the given order."""
    for cls in classes:
        register_class(cls)


def unregister_classes(classes: Sequence[type]) -> None:
    """Unregister Blender classes in the reverse order."""
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
