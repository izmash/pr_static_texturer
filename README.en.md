# PR Static Texturer 0.6.2

[Polski](README.md) · **English**

Texturing BF2 / Project Reality statics with tiles from trim sheets and palettes
(Blender 4.2+, tested on 5.3.1, matches the UV channels of io_scene_bf2).

## Window layout
**UV Editing** tab: UV Editor on the left, 3D view on the right.
In both press `N` -> **PR Statics**.

## Language
Buttons, descriptions and tooltips are in Polish and English. *Auto* picks Polish when Blender or the system is in Polish.
To change it: **Edit > Preferences > Add-ons > PR Static Texturer > Język / Language**, it works at once.
The English texts are in `lang/en.json`.

## Working with tiles (UV Editor)
1. Pick a texture from the list at the top of the UV Editor.
2. **Detect all tiles** or **Tiles from a textured model**.
3. Correct them with **Edit tiles**:

| Action | Control |
|---|---|
| Add the suggested (green) tile | click |
| Your own frame | drag (Shift = no snapping) |
| Cut horizontally / vertically at the cursor | S / V |
| Split into 2-9 even strips / columns | 2-9 / Shift+2-9 |
| Move a border (together with the neighbour) | drag the edge |
| Delete | X |
| Add all suggestions | D |
| Apply to the selected faces | F |
| Undo / finish | Ctrl+Z / Esc or RMB |

Name, role and mode are set automatically. The role comes from the end of the file name:
`_de`/`_deb` = Detail (UV1), `_c` = Base (UV0), `_di` = Dirt (UV2), `_cr` = Crack (UV2/UV3).

Tiles are saved automatically **for the texture**, not for the .blend file
(`extensions/.user/user_default/pr_static_texturer/palettes`). The variants
`_woodland`, `_snow`, `_desert` etc. use the same tiles.

## Applying
Edit Mode, select faces, pick a tile, **Apply** (or F in the editor).
- *Trim U / Trim V*: the strip repeats along the wall; "Keep proportions" prevents stretching.
- *Fit*: the tile is stretched over the selection.
- *Tile + Subdivide*: cuts the wall into repeats of the given width in metres (good for large walls).

**Uniform scale** (the button above **Apply**) gives every tile the same **px/m** density on every wall, whatever its
mode. PR statics usually have about 100 px/m.
- A wall larger than the tile is cut into repeats. Tiles as wide or as high as the texture repeat in that direction
  without cuts, so they cost fewer triangles.
- A smaller wall shows part of the tile from its bottom left corner; move it with *Offset U / V*.
- Dirt and cracks get the same scale. Colour (`_c`) stays as it is.
- Turn it off for tiles that should fill a wall: doors, windows, shop signs.
- Undo (Ctrl+Z) before you try another tile on the same wall, because the cuts stay.

## No dirt and cracks
**No _di / No _cr / Neither** puts the face UVs on an empty spot of the texture (white in `_di`,
transparent in `_cr`), so the layer disappears without changing the material. Edit Mode: selected faces,
Object Mode: whole objects. Cleared faces stay clean when further tiles are applied;
to bring the dirt back, apply a `_di` / `_cr` tile to them. The *Empty* option in the UV2 / Crack sync
does the same automatically for every new wall.

## Detail as a separate plane
Pick a tile (poster, sign, graffiti) from the thumbnails or from the list in the 3D view; its name can be changed in the field under the list.
Press **Place detail as plane** and click a surface in 3D.

| Action | Control |
|---|---|
| Place / place and continue | click / Shift+click |
| Size | Ctrl+wheel |
| Rotate 90° / 15° | R / Shift+wheel |
| Finish | Esc or RMB |

The plane is trimmed to the visible part of the tile. The click ignores details placed earlier,
and a detail put on another one gets a larger offset, so it does not flicker.
The size follows the pixels of the tile and the density in **px/m** (PR statics: usually about 100).
- `_cr`: a separate plane with a *Base* + Alpha Test material, cut out by alpha.
- `_di`: a patch copied from the wall with replaced dirt UVs, because `_di` has no alpha and only multiplies the wall colour.
  The wall material must have this texture in the Dirt slot.

Details are created without UV4 (lightmaps).

Rotation, offset, scale and the UV0/UV2/UV3 sync are in the 3D view. UV4 (lightmap) is never touched.
For small props: the **Color Swatches** panel.

## Licence

The add-on code is under the [MIT](LICENSE) licence. It does not cover Battlefield 2 and Project Reality files (textures, models),
which have their own terms.
