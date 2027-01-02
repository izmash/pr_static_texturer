Finding and editing tiles
=========================

A *tile* is a rectangle on a texture: a strip of bricks, a colour or a poster.
You mark tiles in the UV Editor.

Three ways to get tiles
-----------------------

Detect all tiles
   Searches the whole texture. More :guilabel:`Sensitivity` gives smaller
   tiles. Tiles you already have stay.

Tiles from a textured model
   Adds the tiles used by a static that is already textured. Good for learning
   how PR statics were made.

Edit tiles
   Lets you add, cut and move tiles by hand.

Editing by hand
---------------

.. image:: ../images/tiles.jpg
   :alt: Tile editor in the UV Editor

Click :guilabel:`Edit tiles` and keep the mouse over the texture. Suggested
tiles light up green.

=================================================  ============================
Action                                             Control
=================================================  ============================
Add the suggested tile                             click
Draw your own frame                                drag
Draw or move without snapping                      hold :kbd:`Shift`
Cut horizontally at the mouse                      :kbd:`S`
Cut vertically at the mouse                        :kbd:`V`
Split into 2-9 even strips                         :kbd:`2` - :kbd:`9`
Split into 2-9 even columns                        :kbd:`Shift` + :kbd:`2` - :kbd:`9`
Move a border, together with the neighbour         drag the edge
Delete                                             :kbd:`X`
Add all suggestions                                :kbd:`D`
Apply to the selected faces                        :kbd:`F`
Undo                                               :kbd:`Ctrl` + :kbd:`Z`
Finish                                             :kbd:`Esc` or right click
=================================================  ============================

Names and roles
---------------

New tiles get a name, a role and a fit mode by themselves. Change the name in
the field under the list. The role says which UV channel the tile goes to, and
it follows from the end of the file name:

==================  ========  =================================
File name ends in   Role      UV channel
==================  ========  =================================
``_c``              Base      UV0, colour
``_de``, ``_deb``   Detail    UV1, material
``_di``             Dirt      UV2, dirt and graffiti
``_cr``, ``_crb``   Crack     UV3, or UV2 in a material without dirt
==================  ========  =================================

Where tiles are kept
--------------------

Tiles are saved by themselves, separately for each texture, and every .blend
file can use them. Map variants such as ``_woodland``, ``_snow`` and
``_desert`` share the tiles of the base texture.

To give your tiles to someone, use :guilabel:`Save JSON` and
:guilabel:`Load JSON` in the **Advanced** panel.
