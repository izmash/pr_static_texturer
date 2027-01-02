Solving problems
================

"Pick a texture in the UV Editor (it must have a file)"
   The texture was not found. Check the mod folder in the settings of BF2
   Blender Tools.

Keys do nothing in the tile editor
   The mouse must be over the texture, not over the sidebar.

The pattern is stretched
   Turn on :guilabel:`Uniform scale` and apply the tile again.

A door or a window is cut off
   Turn :guilabel:`Uniform scale` off for that tile.

"The tile is too small for such a large wall"
   The wall would fall into thousands of pieces. Lower :guilabel:`px/m`, or use
   a strip as wide as the texture.

Graffiti has a lighter rectangle around it
   The wall has its own dirt there. Click :guilabel:`No _di` on that wall.

"Preview-only material"
   Its texture lies outside the mod folder, so BF2 would not find it. Set the
   mod folder in BF2 Blender Tools and place the detail again.

Two details flicker where they overlap
   Increase :guilabel:`Offset` for one of them.

The check reports "rotated" or "mirrored"
   The cracks are turned against the detail, which breaks the light. Apply the
   Detail tile again with the default crack setting.

While placing a detail you see only a green frame
   Turn on overlays in the 3D View, the button with two circles in its header.
