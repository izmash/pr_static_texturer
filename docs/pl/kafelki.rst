Kafelki
=======

*Kafelek* to prostokąt na teksturze: pas cegły, kolor albo plakat.

Wykryj wszystkie kafelki
   Przeszukuje całą teksturę. Większa :guilabel:`Czułość` daje mniejsze
   kafelki. Te, które już masz, zostają.

Kafelki z oteksturowanego modelu
   Dodaje kafelki, których używa gotowy statik.

Edytuj kafelki
   Pozwala dodawać, ciąć i przesuwać kafelki ręcznie.

Edycja ręczna
-------------

Trzymaj mysz nad teksturą. Podpowiedzi świecą na zielono.

==============================================  ============================
Akcja                                           Sterowanie
==============================================  ============================
Dodaj podpowiedziany kafelek                    klik
Własna ramka                                    przeciągnij
Bez przyciągania                                trzymaj :kbd:`Shift`
Przetnij poziomo / pionowo                      :kbd:`S` / :kbd:`V`
Podziel na 2-9 równych pasów                    :kbd:`2` - :kbd:`9`
Podziel na 2-9 równych kolumn                   :kbd:`Shift` + :kbd:`2` - :kbd:`9`
Przesuń granicę razem z sąsiadem                przeciągnij krawędź
Usuń                                            :kbd:`X`
Dodaj wszystkie podpowiedzi                     :kbd:`D`
Nałóż na zaznaczone ściany                      :kbd:`F`
Cofnij                                          :kbd:`Ctrl` + :kbd:`Z`
Zakończ                                         :kbd:`Esc` lub prawy przycisk
==============================================  ============================

Role
----

Rola mówi, do którego kanału UV trafia kafelek. Wynika z końcówki nazwy pliku:

==================  ========  ======================================
Końcówka nazwy      Rola      Kanał UV
==================  ========  ======================================
``_c``              Base      UV0, kolor
``_de``, ``_deb``   Detail    UV1, materiał
``_di``             Dirt      UV2, brud i graffiti
``_cr``, ``_crb``   Crack     UV3, a w materiale bez brudu UV2
==================  ========  ======================================

Kafelki zapisują się same, osobno dla każdej tekstury, i widzi je każdy plik
.blend. Warianty ``_woodland``, ``_snow`` czy ``_desert`` korzystają z kafelków
podstawowej tekstury. Żeby przekazać je komuś, użyj :guilabel:`Zapisz JSON` i
:guilabel:`Wczytaj JSON` w panelu **Zaawansowane**.
