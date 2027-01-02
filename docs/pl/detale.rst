Brud, pęknięcia i detale
========================

Ściany bez brudu i pęknięć
--------------------------

Zaznacz ściany i kliknij :guilabel:`Bez _di`, :guilabel:`Bez _cr` albo
:guilabel:`Bez obu`. UV przechodzą na puste miejsce tekstury, więc warstwa
znika, a materiał zostaje ten sam. Takie ściany zostają czyste także po
nałożeniu innych kafelków. Żeby przywrócić brud, nałóż na nie kafelek ``_di``
lub ``_cr``.

Plakaty, znaki i graffiti
-------------------------

#. Wybierz teksturę, a potem kafelek. Kliknij miniaturę, żeby zobaczyć
   wszystkie.
#. Kliknij :guilabel:`Umieść detal jako plane`.
#. Najedź na ścianę. Widać detal i jego wymiary.
#. Kliknij, żeby go położyć.

==============================  ================================
Akcja                           Sterowanie
==============================  ================================
Umieść                          klik
Umieść i kontynuuj              :kbd:`Shift` + klik
Rozmiar                         :kbd:`Ctrl` + kółko
Obrót o 90°                     :kbd:`R`
Obrót o 15°                     :kbd:`Shift` + kółko
Koniec                          :kbd:`Esc` lub prawy przycisk
==============================  ================================

Detal z ``_cr`` to osobny plane wycięty według przezroczystości. Detal z
``_di`` to kopia kawałka ściany z podmienionym brudem, bo ta tekstura nie ma
przezroczystości. Materiał ściany musi mieć ją w slocie *Dirt*.

Detale nie mają kanału lightmapy. Wygeneruj go przed eksportem.
