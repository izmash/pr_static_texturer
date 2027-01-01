"""Blender PropertyGroups for PR Static Texturer."""

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    FloatProperty,
    FloatVectorProperty,
    IntProperty,
    StringProperty,
)
from bpy.types import PropertyGroup

from .core.i18n import register_class
from .core import library


def _tag_uv_redraw(self, context):
    wm = getattr(context, "window_manager", None)
    if wm is None:
        return
    for window in wm.windows:
        for area in window.screen.areas:
            if area.type == "IMAGE_EDITOR":
                area.tag_redraw()


def _region_edited(self, context):
    _tag_uv_redraw(self, context)
    scene = getattr(context, "scene", None)
    if scene is not None:
        library.schedule_save(scene)


class PRPaletteRegion(PropertyGroup):
    name: StringProperty(
        name="Nazwa",
        description="Nazwa kafelka / trimu / koloru na palecie",
        default="Region",
        update=_region_edited,
    )
    role: EnumProperty(
        name="Rola",
        description="Warstwa BF2 StaticMesh, do której należy ten region",
        items=[
            ("DETAIL", "Detail / Trim (UV1)", "Główna tekstura detalu lub paska trim (_de.dds)"),
            ("BASE", "Base / Kolor (UV0)", "Swatch koloru lub paleta bazowa (_c.dds)"),
            ("DIRT", "Dirt (UV2)", "Warstwa brudu / AO (_di.dds)"),
            ("CRACK", "Crack (UV2/UV3)", "Pęknięcia lub kalkomanie (_cr.dds)"),
        ],
        default="DETAIL",
        update=_region_edited,
    )
    fit_mode: EnumProperty(
        name="Tryb projekcji",
        description="Sposób dopasowania zaznaczonych ścian do regionu",
        items=[
            ("FIT", "Fit (1:1)", "Dopasuj granice zaznaczenia bezpośrednio do regionu palety"),
            ("TRIM_U", "Trim U (pasek poz.)", "Powtarzaj U w metrach, dopasuj V do wysokości paska"),
            ("TRIM_V", "Trim V (pasek pion.)", "Powtarzaj V w metrach, dopasuj U do szerokości paska"),
            ("TILE_SUBDIVIDE", "Tile + Subdivide", "Potnij płaską ścianę na kafelki i powtarzaj wnętrze palety bez rozciągania"),
        ],
        default="FIT",
        update=_region_edited,
    )
    u0: FloatProperty(name="U0", default=0.0, min=-10.0, max=10.0, precision=4, update=_region_edited)
    v0: FloatProperty(name="V0", default=0.0, min=-10.0, max=10.0, precision=4, update=_region_edited)
    u1: FloatProperty(name="U1", default=1.0, min=-10.0, max=10.0, precision=4, update=_region_edited)
    v1: FloatProperty(name="V1", default=1.0, min=-10.0, max=10.0, precision=4, update=_region_edited)
    world_width: FloatProperty(
        name="Szer. kafelka (m)",
        description="Szerokość jednego powtórzenia w metrach (dla TRIM_U i TILE_SUBDIVIDE)",
        default=2.0,
        min=0.05,
        soft_max=20.0,
        unit="LENGTH",
    )
    world_height: FloatProperty(
        name="Wys. kafelka (m)",
        description="Wysokość jednego powtórzenia w metrach (dla TRIM_V i TILE_SUBDIVIDE)",
        default=2.0,
        min=0.05,
        soft_max=20.0,
        unit="LENGTH",
    )
    auto_aspect: BoolProperty(
        name="Zachowaj proporcje",
        description="Długość powtórzenia wynika z proporcji kafelka w teksturze (bez rozciągania)",
        default=True,
        update=_region_edited,
    )
    padding: FloatProperty(
        name="Margines",
        description="Lekkie wsunięcie UV do środka regionu, żeby mipmapy nie wyciekały z sąsiednich pól",
        default=0.005,
        min=0.0,
        max=0.45,
        precision=4,
    )
    color_hint: FloatVectorProperty(
        name="Kolor",
        subtype="COLOR",
        size=3,
        min=0.0,
        max=1.0,
        default=(0.75, 0.75, 0.75),
    )

    def bounds(self):
        u0, u1 = (self.u0, self.u1) if self.u0 <= self.u1 else (self.u1, self.u0)
        v0, v1 = (self.v0, self.v1) if self.v0 <= self.v1 else (self.v1, self.v0)
        return (u0, v0, u1, v1)

    def to_dict(self):
        u0, v0, u1, v1 = self.bounds()
        return {
            "name": self.name,
            "role": self.role,
            "fit_mode": self.fit_mode,
            "u0": float(u0),
            "v0": float(v0),
            "u1": float(u1),
            "v1": float(v1),
            "world_width": float(self.world_width),
            "world_height": float(self.world_height),
            "padding": float(self.padding),
            "color_hint": [float(c) for c in self.color_hint],
            "auto_aspect": bool(self.auto_aspect),
        }


def _tile_items(self, context):
    from .ui.thumbnails import tile_items

    return tile_items(self, context)


def _get_tile(self):
    return self.active_region_index


def _set_tile(self, value):
    self.active_region_index = value


class PRPaletteEntry(PropertyGroup):
    texture_key: StringProperty(
        name="Tekstura",
        description="Znormalizowana nazwa pliku tekstury (np. mecity_01_de.dds)",
        default="palette.dds",
    )
    json_path: StringProperty(
        name="Plik JSON",
        description="Ścieżka do pliku JSON z zapisanymi regionami",
        subtype="FILE_PATH",
        default="",
    )
    regions: CollectionProperty(type=PRPaletteRegion)
    tex_w: IntProperty(default=0)
    tex_h: IntProperty(default=0)
    lib_stamp: StringProperty(default="")
    active_region_index: IntProperty(name="Aktywny region", default=0, min=0, update=_tag_uv_redraw)
    tile: EnumProperty(
        name="Kafelek",
        description="Wybierz kafelek z miniatur",
        items=_tile_items,
        get=_get_tile,
        set=_set_tile,
    )


class PRStaticTexturerSettings(PropertyGroup):
    palettes: CollectionProperty(type=PRPaletteEntry)
    active_palette_index: IntProperty(name="Aktywna paleta", default=0, min=0, update=_tag_uv_redraw)

    # Transform controls (TrenchBroom-style)
    proj_rotation_deg: FloatProperty(
        name="Obrót (°)",
        description="Obrót projekcji planarnej (stosowany równolegle dla UV1 i Crack/NCrack)",
        default=0.0,
        min=-360.0,
        max=360.0,
        step=1500,
    )
    proj_offset_u: FloatProperty(
        name="Offset U",
        description="Przesunięcie tekstury w poziomie (U)",
        default=0.0,
        soft_min=-2.0,
        soft_max=2.0,
        precision=3,
    )
    proj_offset_v: FloatProperty(
        name="Offset V",
        description="Przesunięcie tekstury w pionie (V)",
        default=0.0,
        soft_min=-2.0,
        soft_max=2.0,
        precision=3,
    )
    proj_scale_u: FloatProperty(
        name="Skala U",
        description="Skala projekcji w poziomie (U)",
        default=1.0,
        min=0.05,
        soft_max=10.0,
        precision=3,
    )
    proj_scale_v: FloatProperty(
        name="Skala V",
        description="Skala projekcji w pionie (V)",
        default=1.0,
        min=0.05,
        soft_max=10.0,
        precision=3,
    )
    uniform_scale: BoolProperty(
        name="Stała skala",
        description=(
            "Każdy kafelek ma tę samą gęstość px/m na każdej ścianie, także brud i pęknięcia (kolor bez zmian). "
            "Ściana większa od kafelka jest cięta, a na mniejszej widać tylko jego część. "
            "Wyłącz, gdy kafelek ma wypełnić całą ścianę, np. drzwi lub okno"
        ),
        default=False,
    )
    tile_px_per_m: FloatProperty(
        name="px/m",
        description="Ile pikseli tekstury przypada na metr. Statiki PR mają zwykle około 100 px/m; mniej = większy wzór",
        default=100.0,
        min=5.0,
        max=2000.0,
        precision=0,
    )
    auto_subdivide_override: BoolProperty(
        name="Auto-Subdivide zawsze",
        description="Wymuś cięcie płaskich ścian na kafelki nawet jeśli region nie ma trybu Tile + Subdivide",
        default=False,
    )

    # Sync behavior for other StaticMesh UV layers
    uv0_sync_mode: EnumProperty(
        name="UV0 (Base)",
        description="Jak ustawiać kanał Base (UV0) przy nakładaniu regionu Detail (UV1)",
        items=[
            ("MATCH_UV1", "Kopiuj z UV1", "Dopasuj UV0 dokładnie tak samo jak UV1"),
            ("FIT_FULL", "Dopasuj 0–1", "Projekcja planarnej ściany na pełny kwadrat 0..1"),
            ("ACTIVE_SWATCH", "Aktywny Swatch", "Przypisz ostatni wybrany kolor Base z listy swatchy"),
            ("SKIP", "Nie ruszaj", "Pozostaw UV0 bez zmian"),
        ],
        default="SKIP",
    )
    uv2_dirt_sync_mode: EnumProperty(
        name="UV2 (Dirt)",
        description="Jak ustawiać kanał Dirt (UV2), jeśli materiał go używa",
        items=[
            ("FIT_FULL", "Pionowo 0–1", "Dopasuj ścianę pionowo do 0..1 (brud przy ziemi)"),
            ("MATCH_UV1", "Kopiuj z UV1", "Dopasuj UV2 dokładnie tak samo jak UV1"),
            ("SKIP", "Nie ruszaj", "Pozostaw UV2 bez zmian"),
            ("EMPTY", "Pusty (bez brudu)", "Ustaw UV2 na białym miejscu tekstury _di"),
        ],
        default="FIT_FULL",
    )
    crack_sync_mode: EnumProperty(
        name="Crack (UV2/UV3)",
        description="Synchronizacja kanału Crack/NCrack z zachowaniem orientacji stycznych UV1",
        items=[
            ("LOCK_ORIENTATION", "Blokuj orientację UV1", "Projekcja 0–1 z dokładnie tym samym obrotem i bez mirroru jak UV1"),
            ("MATCH_UV1", "Kopiuj z UV1", "Skopiuj dokładne współrzędne z UV1"),
            ("SKIP", "Nie ruszaj", "Pozostaw kanał Crack bez zmian"),
            ("EMPTY", "Pusty (bez pęknięć)", "Ustaw UV na przezroczystym miejscu tekstury _cr"),
        ],
        default="LOCK_ORIENTATION",
    )

    # Details placed as separate planes
    decal_px_per_m: FloatProperty(
        name="px/m",
        description="Gęstość tekstury umieszczanego detalu. Statiki PR mają zwykle około 100 px/m; mniej = większy detal",
        default=100.0,
        min=5.0,
        max=2000.0,
        precision=0,
    )
    decal_offset: FloatProperty(
        name="Odstęp",
        description="Odsunięcie od ściany, żeby detal nie migotał (z-fighting)",
        default=0.01,
        min=0.0,
        soft_max=0.1,
        precision=3,
        unit="LENGTH",
    )
    decal_mode: EnumProperty(
        name="Rodzaj",
        description="Jak zbudować umieszczany detal",
        items=[
            ("AUTO", "Automatycznie", "_di: łatka ze ściany, pozostałe: osobny plane"),
            ("PLANE", "Osobny plane (Alpha Test)", "Czworokąt z własnym materiałem Base, ostro wycięty według alfy"),
            ("PATCH", "Łatka ze ściany", "Kopia fragmentu ściany z jej materiałem i podmienionym UV _di / _cr"),
        ],
        default="AUTO",
    )

    # Small-prop swatch controls
    swatch_mode: EnumProperty(
        name="Tryb Swatch",
        description="Jak przypisać kolor na UV0 dla małych propów",
        items=[
            ("CENTER", "Punkt środkowy", "Ściąga wszystkie UV0 do środka koloru (zero krwawienia mipmap)"),
            ("FIT", "Dopasuj z marginesem", "Rozciąga UV0 wewnątrz kwadratu koloru z paddingiem"),
        ],
        default="FIT",
    )
    swatch_padding: FloatProperty(
        name="Padding Swatch",
        description="Margines od brzegu koloru w trybie „Dopasuj z marginesem”",
        default=0.02,
        min=0.0,
        max=0.45,
        precision=2,
    )
    active_swatch_region_name: StringProperty(
        name="Domyślny Swatch",
        default="",
    )

    # UV Editor overlay
    show_uv_overlay: BoolProperty(
        name="Ramki w UV Editorze",
        description="Rysuj ramki regionów na teksturze pokazanej w UV Editorze",
        default=True,
        update=_tag_uv_redraw,
    )
    show_uv_labels: BoolProperty(
        name="Nazwy ramek",
        description="Pokazuj etykiety nazw na ramkach w UV Editorze",
        default=True,
        update=_tag_uv_redraw,
    )
    detect_sensitivity: FloatProperty(
        name="Czułość",
        description="Wyższa wartość proponuje drobniejszy podział tekstury",
        default=0.5,
        min=0.05,
        max=1.0,
        precision=2,
        subtype="FACTOR",
    )
    grid_cols: IntProperty(
        name="Kolumny",
        description="Liczba kolumn równej siatki kafelków",
        default=4,
        min=1,
        max=32,
    )
    grid_rows: IntProperty(
        name="Wiersze",
        description="Liczba wierszy równej siatki kafelków",
        default=4,
        min=1,
        max=32,
    )

    # Validation report
    last_validation_summary: StringProperty(
        name="Ostatnia walidacja",
        default="Nie sprawdzono jeszcze.",
    )
    last_validation_ok: BoolProperty(default=True)


def get_settings(context) -> PRStaticTexturerSettings:
    return context.scene.pr_static_texturer


def get_active_palette(context):
    settings = get_settings(context)
    idx = settings.active_palette_index
    if 0 <= idx < len(settings.palettes):
        return settings.palettes[idx]
    return None


def get_active_region(context):
    pal = get_active_palette(context)
    if pal is None:
        return None
    idx = pal.active_region_index
    if 0 <= idx < len(pal.regions):
        return pal.regions[idx]
    return None


_classes = (
    PRPaletteRegion,
    PRPaletteEntry,
    PRStaticTexturerSettings,
)


def register():
    for cls in _classes:
        register_class(cls)
    bpy.types.Scene.pr_static_texturer = bpy.props.PointerProperty(
        type=PRStaticTexturerSettings
    )


def unregister():
    if hasattr(bpy.types.Scene, "pr_static_texturer"):
        del bpy.types.Scene.pr_static_texturer
    for cls in reversed(_classes):
        bpy.utils.unregister_class(cls)
