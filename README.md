# PR Static Texturer 0.6.2

**Polski** · [English](README.en.md)

Teksturowanie statików BF2 / Project Reality kafelkami z trim sheetów i palet
(Blender 4.2+, testowane na 5.3.1, zgodne z kanałami UV io_scene_bf2).

## Układ okna
Zakładka **UV Editing**: po lewej UV Editor, po prawej widok 3D.
W obu `N` -> **PR Statics**.

## Język
Przyciski, opisy i podpowiedzi są po polsku i angielsku. *Auto* wybiera polski, gdy Blender albo system jest po polsku.
Zmiana: **Edit > Preferences > Add-ons > PR Static Texturer > Język / Language**, działa od razu.
Angielskie teksty są w `lang/en.json`.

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

**Stała skala** (przycisk nad **Nałóż**) daje każdemu kafelkowi tę samą gęstość **px/m** na każdej ścianie, bez względu
na tryb. Statiki PR mają zwykle około 100 px/m.
- Ściana większa od kafelka jest cięta na powtórzenia. Kafelki na całą szerokość lub wysokość tekstury powtarzają się
  w tym kierunku bez cięcia, więc dają mniej trójkątów.
- Na mniejszej ścianie widać część kafelka od lewego dolnego rogu; przesuniesz ją przez *Offset U / V*.
- Brud i pęknięcia dostają tę samą skalę. Kolor (`_c`) zostaje bez zmian.
- Wyłącz ją dla kafelków, które mają wypełnić ścianę: drzwi, okien, szyldów.
- Zanim wypróbujesz inny kafelek na tej samej ścianie, cofnij poprzedni (Ctrl+Z), bo cięcia zostają.

## Bez brudu i pęknięć
**Bez _di / Bez _cr / Bez obu** ustawia UV ścian na pustym miejscu tekstury (białe w `_di`,
przezroczyste w `_cr`), więc warstwa znika bez zmiany materiału. Edit Mode: zaznaczone ściany,
Object Mode: całe obiekty. Wyczyszczone ściany zostają czyste przy nakładaniu kolejnych kafelków;
żeby przywrócić brud, nałóż na nie kafelek `_di` / `_cr`. Opcja *Pusty* w synchronizacji UV2 / Crack
robi to samo automatycznie dla każdej nowej ściany.

## Detal jako osobny plane
Wybierz kafelek z miniatur lub listy w widoku 3D (nazwę zmienisz w polu pod listą; plakat, znak, graffiti), **Umieść detal jako plane** i kliknij powierzchnię w 3D.

| Akcja | Sterowanie |
|---|---|
| Umieść / umieść i kontynuuj | klik / Shift+klik |
| Rozmiar | Ctrl+kółko |
| Obrót 90° / 15° | R / Shift+kółko |
| Koniec | Esc lub PPM |

Plane jest przycięty do widocznej części kafelka. Klik ignoruje wcześniej postawione detale,
a detal położony na innym dostaje większy odstęp, żeby nie migotał.
Rozmiar wynika z pikseli kafelka i gęstości **px/m** (statiki PR: zwykle około 100).
- `_cr`: osobny plane z materiałem *Base* + Alpha Test, wycięty według alfy.
- `_di`: łatka skopiowana ze ściany z podmienionym UV brudu, bo `_di` nie ma alfy i tylko mnoży kolor ściany.
  Materiał ściany musi mieć tę teksturę w slocie Dirt.

Detale powstają bez UV4 (lightmapy).

Obrót, offset, skala i synchronizacja UV0/UV2/UV3 są w widoku 3D. UV4 (lightmapa) nie jest ruszane.
Dla małych propów: panel **Color Swatches**.

## Licencja

Kod dodatku jest na licencji [MIT](LICENSE). Nie obejmuje ona plików Battlefield 2 i Project Reality (tekstur, modeli),
które mają własne warunki.
