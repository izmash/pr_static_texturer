"""Polish / English texts. Polish is the source, lang/en.json holds the English versions.

Labels and tooltips are read by Blender only while a class is registered, so register_class() puts them
in the current language. Everything drawn or reported later goes through _t().
"""

import json
import os
from pathlib import Path

import bpy

LANGUAGES = ("pl", "en")
_FILE = Path(__file__).resolve().parents[1] / "lang" / "en.json"
_language = "pl"
_table = {}


def _system():
    """Polish when Blender or the system is in Polish, English otherwise."""
    if (bpy.app.translations.locale or "").startswith("pl"):
        return "pl"
    try:
        import ctypes
        return "pl" if ctypes.windll.kernel32.GetUserDefaultUILanguage() & 0x3FF == 0x15 else "en"
    except (AttributeError, OSError):
        return "pl" if os.environ.get("LANG", "").lower().startswith("pl") else "en"


def resolve(choice):
    return choice if choice in LANGUAGES else _system()


def language():
    return _language


def set_language(choice):
    global _language, _table
    _language = resolve(choice)
    _table = json.loads(_FILE.read_text("utf-8")) if _language == "en" else {}


def _t(text):
    return _table.get(text, text)


def _items(items):
    return [(item[0], _t(item[1]), _t(item[2]), *item[3:]) for item in items]


def _localize(cls):
    # The Polish originals are kept, so the language can be changed any number of times.
    source = cls.__dict__.get("_prst_source")
    if source is None:
        texts = {k: cls.__dict__[k] for k in ("bl_label", "bl_description") if k in cls.__dict__}
        props = {k: dict(p.keywords) for k, p in cls.__annotations__.items() if hasattr(p, "keywords")}
        source = cls._prst_source = (texts, props)
    for key, text in source[0].items():
        setattr(cls, key, _t(text))
    for name, keywords in source[1].items():
        target = cls.__annotations__[name].keywords
        for key in ("name", "description"):
            if key in keywords:
                target[key] = _t(keywords[key])
        if isinstance(keywords.get("items"), (list, tuple)):
            target["items"] = _items(keywords["items"])


def register_class(cls):
    _localize(cls)
    bpy.utils.register_class(cls)
