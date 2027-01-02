Working on the code
===================

Layout
------

===============  ============================================================
Folder           Contents
===============  ============================================================
``core``         UV maths, tiles, textures and translation
``operators``    buttons: read the scene, call ``core``, report the result
``ui``           panels, thumbnails and drawing
``lang``         English versions of the Polish texts
``docs``         this documentation
===============  ============================================================

Style
-----

The code follows :pep:`8`, :pep:`257` and :pep:`484`. Docstrings use the
Google layout. `Ruff <https://docs.astral.sh/ruff/>`_ checks all of it with
the rules in ``pyproject.toml``:

.. code-block:: console

   pip install ruff
   ruff check .
   ruff format --check .

There is one exception. Blender requires class names such as
``PRST_OT_apply_region``, which :pep:`8` would write differently.

Do not put ``from __future__ import annotations`` into modules that declare
Blender properties. It turns the declarations into text, and their labels would
no longer be translated.

Texts
-----

Labels, tooltips and messages are written in Polish and translated in
``lang/en.json``. Wrap messages in
:func:`~pr_static_texturer.core.i18n.translate`; labels and tooltips are
translated when a class is registered.

Building the documentation
--------------------------

.. code-block:: console

   pip install -r docs/requirements.txt
   cd docs
   make html

Open ``docs/_build/html/index.html``. Blender is not needed: the modules it
provides are replaced by stubs from ``docs/_ext``. The pages :doc:`tools` and
:doc:`api` are generated from the code.

Identifiers that must not change
--------------------------------

Saved files refer to names of scene properties, to ``bl_idname`` of operators
and to keys in the JSON files. Renaming them breaks scenes and palettes of
users.
