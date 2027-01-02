# PR Static Texturer

[Polski](README.md) · **English**

A Blender 4.2+ add-on for texturing statics of Battlefield 2 and Project Reality.
It finds the tiles on a texture, lays them on walls with one click and keeps the UV channels in line.

![House textured with the add-on](docs/images/house.jpg)

- **Tiles:** found on trim sheets and palettes, corrected with the mouse, saved for each texture.
- **Walls:** one scale in pixels per metre; large walls are cut, never stretched.
- **Dirt and cracks:** hidden with one button.
- **Details:** posters, signs and graffiti placed with a click.
- **Checks** of UVs and materials before the export.

## Documentation
**[User guide and reference](https://izmash.github.io/pr_static_texturer/)**: installation, your first wall, every button and the API.

## Installation in short
1. Install [BF2 Blender Tools](https://github.com/marekzajac97/bf2-blender) and add your mod folder there.
2. Download this repository as a ZIP and use **Edit > Preferences > Add-ons > Install from Disk…**
3. Open the **UV Editing** workspace, press `N` and choose **PR Statics**.

## For developers
Code style, project layout and building the documentation:
[Working on the code](https://izmash.github.io/pr_static_texturer/contributing.html).

## Licence

The add-on code is under the [MIT](LICENSE) licence. It does not cover Battlefield 2 and Project Reality files (textures, models),
which have their own terms.
