Pierwsza ściana
===============

1. Ustaw materiał
-----------------

Zaznacz obiekt i utwórz materiał BF2 typu *StaticMesh*. Uzupełnij co najmniej
*Base* (``_c``) i *Detail* (``_de``). Na górze panelu **PR Statics** widać, jak
odczyta go BF2, np. ``BF2: BaseDetailDirtCrack``.

2. Znajdź kafelki
-----------------

#. W UV Editorze wybierz teksturę ``_de`` z listy na górze.
#. Kliknij :guilabel:`Wykryj wszystkie kafelki`.

Na teksturze pojawią się ramki, po jednej na każdy materiał. Jak je poprawić,
opisuje :doc:`kafelki`. Robisz to raz, bo kafelki zapisują się dla tekstury.

3. Nałóż kafelek
----------------

#. W widoku 3D naciśnij :kbd:`Tab`, a potem :kbd:`3`, żeby wybierać ściany.
#. Kliknij ścianę.
#. W panelu wybierz kafelek z listy.
#. Włącz :guilabel:`Stała skala`, żeby wzór miał wszędzie tę samą wielkość.
#. Kliknij :guilabel:`Nałóż`.

Jeśli wzór leży w złą stronę, użyj :guilabel:`-90°` i :guilabel:`+90°`.

4. Dodaj kolor
--------------

Tekstura detalu jest szara. Kolor pochodzi z ``_c``: wybierz ją na liście
tekstur, wskaż kolor i kliknij :guilabel:`Nałóż`. Detal zostaje na miejscu.

5. Sprawdź
----------

Wróć do Object Mode i kliknij :guilabel:`Sprawdź UV i materiały BF2`. Przycisk
znajduje brakujące warstwy UV i złe zestawy map.
