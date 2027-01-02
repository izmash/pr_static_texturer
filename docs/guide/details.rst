Dirt, cracks and details
========================

Walls without dirt or cracks
----------------------------

Not every wall needs them. Select the faces and click
:guilabel:`No _di`, :guilabel:`No _cr` or :guilabel:`Neither`. Their UVs move
to an empty spot of the texture, so the layer disappears and the material stays
the same.

Cleared walls stay clean when you apply other tiles. To bring the dirt back,
apply a ``_di`` or ``_cr`` tile to them.

Posters, signs and graffiti
---------------------------

.. image:: ../images/place.jpg
   :alt: Placing a sign on a wall

A detail is a separate object lying on the wall.

#. Pick the texture, then the tile. Click the thumbnail to see all tiles.
#. Click :guilabel:`Place detail as plane`.
#. Move the mouse over a wall. You see the detail with its size.
#. Click to place it.

==============================  ================================
Action                          Control
==============================  ================================
Place                           click
Place and continue              :kbd:`Shift` + click
Change the size                 :kbd:`Ctrl` + wheel
Rotate by 90°                   :kbd:`R`
Rotate by 15°                   :kbd:`Shift` + wheel
Finish                          :kbd:`Esc` or right click
==============================  ================================

The size follows from the texture and the density in :guilabel:`px/m`. The
plane is trimmed to the visible part of the tile. Details placed earlier do
not get in the way: a new one goes slightly above them.

Two kinds of details
--------------------

Separate plane
   Used for ``_cr``. It has its own material, cut out by the transparency of
   the texture.

Patch of the wall
   Used for ``_di``, which has no transparency and only darkens the wall. The
   add-on copies a piece of the wall and replaces its dirt. The material of the
   wall must already have this texture in the *Dirt* slot.

Details have no lightmap channel. Generate it before the export.
