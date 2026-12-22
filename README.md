# PR Static Texturer 0.3.0

Teksturowanie statików BF2 / Project Reality kafelkami z trim sheetów i palet
(Blender 4.2+, testowane na 5.3.1, zgodne z kanałami UV io_scene_bf2).

## Układ okna
Zakładka **UV Editing**: po lewej UV Editor, po prawej widok 3D.
W obu `N` -> **PR Statics**.

## Praca z kafelkami (UV Editor)
1. Wybierz teksturę z listy u góry UV Editora.
2. **Wykryj wszystkie kafelki** albo **Kafelki z oteksturowanego modelu**.
3. Popraw przez **Edytuj kafelki**:

| Akcja | Sterowanie |
|---|---|
| Dodaj podpowiedziany (zielony) kafelek | klik |
| Własna ramka | przeciągnij (Shift = bez przyciągania) |
| Przetnij poziomo / pionowo w miejscu kursora | S / V |
| Podziel na 2-9 równych pasów / kolumn | 2-9 / Shift+2-9 |
| Przesuń granicę (razem z sąsiadem) | przeciągnij krawędź |
| Usuń | X |
| Dodaj wszystkie podpowiedzi | D |
| Nałóż na zaznaczone ściany | F |
| Cofnij / zakończ | Ctrl+Z / Esc lub PPM |

Nazwa, rola i tryb ustawiają się same. Rolę wyznacza końcówka nazwy pliku:
`_de`/`_deb` = Detail (UV1), `_c` = Base (UV0), `_di` = Dirt (UV2), `_cr` = Crack (UV2/UV3).

Kafelki zapisują się automatycznie **dla tekstury**, nie dla pliku .blend
(`extensions/.user/user_default/pr_static_texturer/palettes`). Warianty
`_woodland`, `_snow`, `_desert` itd. korzystają z tych samych kafelków.

## Nakładanie
Edit Mode, zaznacz ściany, wybierz kafelek, **Nałóż** (lub F w edytorze).
- *Trim U / Trim V*: pasek powtarza się wzdłuż ściany; "Zachowaj proporcje" pilnuje, żeby się nie rozciągał.
- *Fit*: kafelek rozciągnięty na zaznaczenie.
- *Tile + Subdivide*: tnie ścianę na powtórzenia o zadanej szerokości w metrach (dobre na duże ściany).

Obrót, offset, skala i synchronizacja UV0/UV2/UV3 są w widoku 3D. UV4 (lightmapa) nie jest ruszane.
Dla małych propów: panel **Color Swatches**.
