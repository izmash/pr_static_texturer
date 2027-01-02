Nakładanie
==========

Zaznacz ściany w Edit Mode albo całe obiekty w Object Mode, wybierz kafelek i
kliknij :guilabel:`Nałóż`. Kanał lightmapy (UV4) zostaje nietknięty.

Stała skala
-----------

:guilabel:`Stała skala` daje każdemu kafelkowi tyle samo pikseli na metr, więc
cegły mają jedną wielkość na całym budynku. Statiki PR mają zwykle około
100 px/m. Mniejsza liczba powiększa wzór.

* Ściana większa od kafelka jest cięta na powtórzenia. Pas na całą szerokość
  tekstury powtarza się bez cięcia.
* Na mniejszej ścianie widać część kafelka. Przesuniesz ją przez
  :guilabel:`Offset U` i :guilabel:`Offset V`.
* Brud i pęknięcia dostają tę samą skalę. Kolor zostaje bez zmian.

Wyłącz ją dla kafelków, które mają wypełnić ścianę: drzwi, okien i szyldów.

.. tip::

   Zanim wypróbujesz inny kafelek na tej samej ścianie, cofnij poprzedni
   (:kbd:`Ctrl` + :kbd:`Z`), bo cięcia zostają.

Tryby dopasowania
-----------------

Bez stałej skali każdy kafelek dopasowuje się po swojemu:

Fit
   Rozciąga kafelek na zaznaczenie.

Trim U, Trim V
   Powtarza pas wzdłuż ściany. Na wyższej ścianie wzór jest większy.

Tile + Subdivide
   Tnie ścianę na powtórzenia o podanej szerokości w metrach.

Obrót, skalę, przesunięcie i zachowanie pozostałych kanałów ustawisz w panelu
**Projekcja & Synchronizacja UV**.

Kolory małych propów
--------------------

Panel **Color Swatches** zmienia kolor obiektu bez ruszania detali. Wybierz
teksturę ``_c`` na liście tekstur i kliknij kolor.
