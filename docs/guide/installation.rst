Installation
============

You need:

* Blender 4.2 or newer,
* the `BF2 Blender Tools <https://github.com/marekzajac97/bf2-blender>`_
  add-on, which imports and exports BF2 files,
* an unpacked mod folder, for example ``pr_repo``, with the textures you want
  to use.

.. note::

   Install BF2 Blender Tools first. Without it you can still prepare UVs, but
   there are no BF2 materials and no export.

Install the add-on
------------------

#. Open the `project page <https://github.com/izmash/pr_static_texturer>`_ and
   click :guilabel:`Code` > :guilabel:`Download ZIP`.
#. In Blender open :menuselection:`Edit --> Preferences --> Add-ons`.
#. Click the arrow in the upper right corner and choose
   :guilabel:`Install from Disk…`, then pick the ZIP file.
#. Tick **PR Static Texturer** in the list.

Point Blender to your mod
-------------------------

Open the settings of BF2 Blender Tools in the same window and add your mod
folder. Both add-ons look for textures there.

Choose the language
-------------------

The interface is in English and Polish. :guilabel:`Auto` picks Polish when
Blender or Windows is in Polish. To change it, open
:menuselection:`Edit --> Preferences --> Add-ons --> PR Static Texturer` and
use :guilabel:`Język / Language`. It works at once.

Where to find it
----------------

Open the **UV Editing** workspace: the UV Editor is on the left and the 3D
View on the right. Press :kbd:`N` in both and choose the **PR Statics** tab.

Next: :doc:`first_wall`.
