"""Configuration of the Sphinx documentation."""

import importlib.util
import sys
import tomllib
from pathlib import Path

DOCS_DIR = Path(__file__).resolve().parent
ADDON_DIR = DOCS_DIR.parent
PACKAGE = "pr_static_texturer"

sys.path.insert(0, str(DOCS_DIR / "_ext"))

import blender_stubs  # noqa: E402

blender_stubs.install()


def _import_addon() -> None:
    """Import the add-on whatever its folder is called.

    The repository itself is the package, and a clone may have any name.
    """
    spec = importlib.util.spec_from_file_location(
        PACKAGE,
        ADDON_DIR / "__init__.py",
        submodule_search_locations=[str(ADDON_DIR)],
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[PACKAGE] = module
    spec.loader.exec_module(module)


_import_addon()
_manifest = tomllib.loads(
    (ADDON_DIR / "blender_manifest.toml").read_text("utf-8")
)

project = _manifest["name"]
author = "izmash"
project_copyright = "2026, izmash"
release = version = _manifest["version"]

extensions = [
    "sphinx.ext.autodoc",
    "sphinx.ext.autosummary",
    "sphinx.ext.napoleon",
    "sphinx.ext.viewcode",
    "addon_docs",
]
templates_path = ["_templates"]
exclude_patterns = ["_build"]

autosummary_generate = True
autodoc_default_options = {
    "members": True,
    "member-order": "bysource",
    "show-inheritance": False,
}
autodoc_typehints = "signature"
autodoc_typehints_format = "short"
python_use_unqualified_type_names = True
napoleon_numpy_docstring = False
napoleon_use_ivar = True
add_module_names = False

html_theme = "furo"
html_title = f"{project} {release}"
