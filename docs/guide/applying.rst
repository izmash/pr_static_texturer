Applying tiles
==============

Select faces in Edit Mode, or whole objects in Object Mode, pick a tile and
click :guilabel:`Apply`. The lightmap channel (UV4) is never touched.

Uniform scale
-------------

:guilabel:`Uniform scale` gives every tile the same number of pixels per
metre, so bricks have one size on the whole building. PR statics usually have
about 100 px/m. A smaller number makes the pattern larger.

* A wall larger than its tile is cut into repeats. A strip as wide as the
  texture repeats along the wall without cuts.
* A smaller wall shows only a part of the tile. Move it with
  :guilabel:`Offset U` and :guilabel:`Offset V`.
* Dirt and cracks get the same scale. Colour stays as it is.

Turn it off for tiles that should fill a whole wall: doors, windows and shop
signs.

.. tip::

   Undo (:kbd:`Ctrl` + :kbd:`Z`) before you try another tile on the same wall,
   because the cuts stay.

Fit modes
---------

With :guilabel:`Uniform scale` turned off, every tile fits the wall in its own
way:

Fit
   Stretches the tile over the selection.

Trim U, Trim V
   Repeats a strip along the wall. The height of the strip matches the wall, so
   the pattern is larger on higher walls. :guilabel:`Keep proportions` prevents
   stretching.

Tile + Subdivide
   Cuts the wall into repeats of the given width in metres.

Rotation, scale and the other channels
--------------------------------------

Open **Projection & UV sync** in the 3D View to rotate, scale and move the
texture, and to decide what happens to the other channels when you apply a
Detail tile:

=======================  =====================================================
Setting                  What it does
=======================  =====================================================
UV0 (Base)               left alone by default, so the colour stays
UV2 (Dirt)               laid over the wall, upright
Crack (UV2/UV3)          laid over the wall, rotated exactly like the detail
=======================  =====================================================

Each can also copy the detail, stay unchanged or, for dirt and cracks, be
empty. Cracks must not be rotated against the detail, because BF2 takes the
light direction from UV1.

Colours of small props
----------------------

The **Color Swatches** panel recolours an object without touching its details.
Choose the ``_c`` texture in the list of textures and click a colour. Props
with different colours then still share one material.
