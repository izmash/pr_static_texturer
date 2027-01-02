Your first wall
===============

This page takes you from an empty wall to a textured one. It uses a trim
sheet, one texture that holds many materials side by side.

1. Set up the material
----------------------

Select your object and create a BF2 material of the type *StaticMesh*. Fill in
at least *Base* (``_c``) and *Detail* (``_de``). The top of the **PR Statics**
panel shows how BF2 will read it, for example
``BF2: BaseDetailDirtCrack``.

2. Find the tiles
-----------------

#. In the UV Editor choose the ``_de`` texture from the list at the top.
#. Click :guilabel:`Detect all tiles`.

Frames appear on the texture, one for every material. To correct them, see
:doc:`tiles`. You do this once: tiles are saved for the texture, not for the
file you are working on.

3. Apply a tile
---------------

.. image:: ../images/panel.jpg
   :alt: PR Statics panel in the 3D View
   :width: 380px
   :align: right

#. In the 3D View press :kbd:`Tab` to enter Edit Mode, then :kbd:`3` to select
   faces.
#. Click a wall.
#. In the panel pick a tile from the list.
#. Turn on :guilabel:`Uniform scale`, so that the pattern has the same size on
   all walls.
#. Click :guilabel:`Apply`.

Does it face the wrong way? Use :guilabel:`-90°` and :guilabel:`+90°`.

4. Give it a colour
-------------------

The detail texture is grey. The colour comes from the ``_c`` texture: pick it
in the list of textures, choose a colour and click :guilabel:`Apply`. The
detail stays where it is.

5. Check it
-----------

Go back to Object Mode and click :guilabel:`Check BF2 UVs and materials`. It
finds missing UV layers and wrong sets of maps before the game does.

What next?
----------

* :doc:`applying` explains scale, fitting and large walls.
* :doc:`details` adds posters, signs and graffiti.
