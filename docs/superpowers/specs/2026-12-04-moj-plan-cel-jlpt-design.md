# „Mój plan”: cel JLPT, termin egzaminu i harmonogram

Stan na 4.12.2026. Krótki projekt (średnia funkcja). Zatwierdzony 4.12.2026
(z kalendarzem zamiast listy terminów).

## Po co

Zakładka „Mój plan” sama wybiera poziom „na teraz” z pokrycia kanji, ale nie wie,
do czego się przygotowujesz i na kiedy. Cel: wybierasz poziom JLPT, termin egzaminu
(pierwsza niedziela lipca lub grudnia) i zaznaczasz poziomy już zaliczone. Plan
odpowiada na dwa pytania:

1. Do którego poziomu WaniKani trzeba dojść, żeby znać kanji celu, i czy zdążysz.
2. Jaka gramatyka jest następna i ile punktów tygodniowo trzeba robić do egzaminu.

Plan liczy w obie strony: tempo **potrzebne** do wybranej daty oraz Twoje **obecne**
tempo, z ostrzeżeniem, gdy się nie spinają.

## Cele

- Wybór celu (N5–N1) i terminu egzaminu z listy najbliższych terminów.
- Ręczne oznaczanie poziomów jako zaliczone („done”).
- Odliczanie: ile dni i tygodni zostało do egzaminu.
- Kanji: na którym poziomie WaniKani znasz 80%, 90% i 100% kanji celu, ile poziomów
  zostało, potrzebne tempo (dni na poziom) i Twoje tempo.
- Gramatyka: kolejka punktów od najniższego niezaliczonego poziomu do celu, w kolejności
  nauki (jak na liście gramatyki: lekcje Bunpro), z podziałem na tygodnie do egzaminu.

## Poza zakresem

- Istniejące sekcje „Mojego planu” (pokrycie kanji, „gramatyka na teraz”, „prawie gotowe”)
  zostają bez zmian, pod nową sekcją. Czy je połączyć, zdecydujemy po użyciu.
- Słownictwo, czytanie i słuchanie w harmonogramie.
- Przypomnienia i bot Discord.
- Terminy zapisów na egzamin.

## Czego unikamy

- Udawanej pewności: gdy nie ma danych o tempie, plan mówi to wprost. Nie liczy średniej
  z historii poziomów z wieloletnimi przerwami.
- Stawiania 100% kanji jako warunku: ostatnie kanji N3 są dopiero na poziomie 51 WaniKani.
  Progi 80% i 90% są głównymi kamieniami milowymi, 100% to informacja.

## Ograniczenia

- Tylko dane lokalne: `data/cache/wk_progress.json` (poziom WaniKani każdego kanji, Twój
  poziom), `progress.db` (`levels_history`), `grammar_srs.db` (punkty w powtórkach).
  Strona nie czeka na API.
- Nowe klasy Tailwinda: `npm run build:css` (test `test_static_css.py` przypomni).
- Testy bez sieci, na fałszywych danych (`tests/fakes.py`).

## Podejścia

1. **Wybrane:** nowy moduł obliczeń `japanese_app/goal.py`, ustawienia w pliku
   `data/cache/plan_goal.json`, nowa sekcja na górze `/plan`, formularz `POST /plan/cel`.
2. Ciasteczko (jak przełącznik trybu czytelności): odrzucone, bo ustawienia znikałyby
   przy innej przeglądarce, a bot ich nie odczyta.
3. Osobna podstrona `/cel`: odrzucone, bo funkcja ma być w zakładce „Mój plan”.

## Projekt

### Ustawienia

`data/cache/plan_goal.json`: `{"target": "N3", "exam_date": "2026-12-06", "done": ["N5"]}`.
Bez pliku sekcja pokazuje tylko formularz „Wybierz cel”. Walidacja: poziomy z
`JLPT_LEVELS`, data w formacie ISO, dzisiaj lub później (zapisana data, która już minęła,
zostaje w pliku).

### Terminy egzaminu i kalendarz

- `exam_dates(today, n=4)`: pierwsze niedziele lipca i grudnia, dzisiaj lub później.
  Na dziś: 6.12.2026, 4.07.2027, 5.12.2027, 2.07.2028. `is_exam_day(d)` sprawdza datę.
- Datę wybiera się w **kalendarzu**: widok miesiąca ze strzałkami
  poprzedni/następny, pierwsze niedziele lipca i grudnia na różowo (sakura), wybrany dzień
  wyraźnie zaznaczony, dni przeszłe nieaktywne. Można wybrać dowolny przyszły dzień
  (np. własny termin próbny) - różowe dni to podpowiedź, nie ograniczenie.
- Kalendarz rysuje mały skrypt `static/js/exam-calendar.js` (zwykły JavaScript, bez
  bibliotek); wynik trafia do ukrytego pola formularza. Bez JavaScriptu działa zwykłe
  pole daty. Pod kalendarzem skróty: przyciski z najbliższymi terminami JLPT.

### Kanji

- Kanji poziomu celu (lista JLPT) mapowane na poziom WaniKani. Kanji spoza WaniKani
  (np. 254 w N1) nie wchodzą do progów, ale pokazujemy ich liczbę.
- Próg p (80%, 90%, 100%) = najniższy poziom WaniKani L, do którego włącznie mieści się
  co najmniej `ceil(p * liczba kanji w WK)` kanji celu.
- Ile poziomów zostało: `L - Twój poziom + 1` (trzeba przejść poziom L). Gdy już jesteś
  dalej, próg jest odhaczony.
- Potrzebne tempo: dni do egzaminu / pozostałe poziomy. Poniżej 7 dni na poziom
  (najszybsze tempo WaniKani od poziomu 3): ostrzeżenie, że się nie da, i podpowiedź
  późniejszego terminu.
- Twoje tempo: średnia z ostatnich maks. 3 ukończonych poziomów, przejściowych w ciągu
  180 dni, z pominięciem poziomów dłuższych niż 60 dni (przerwy). Bez takich poziomów:
  „Za mało danych - tempo pokaże się po ukończeniu poziomu N”. Z tempem: prognozowana
  data dojścia do progu i porównanie z datą egzaminu.

### Gramatyka

- Kolejka: dla każdego poziomu od N5 do celu, pomijając zaliczone, punkty z
  `GrammarService.by_level()` w kolejności z pliku, bez punktów w powtórkach.
- Na tydzień: `ceil(liczba punktów / tygodnie do egzaminu)`, też jako „ok. X dziennie”.
- Widok: „Ten tydzień” i „Następny tydzień” z linkami do punktów i znaczkiem czytelności
  (istniejący `readability_badge`); dalsze tygodnie zwinięte jako zakresy (poziom, lekcja,
  liczba punktów).
- Harmonogram nie ma własnego stanu: punkt dodany do powtórek wypada z kolejki, więc
  „ten tydzień” sam się przesuwa.
- Ponad 25 punktów tygodniowo: ostrzeżenie (późniejszy termin albo oznaczenie poziomów
  jako zaliczonych).

### Po egzaminie

Gdy data egzaminu minęła: komunikat „Egzamin D.MM za Tobą - gdy przyjdą wyniki, zaznacz
poziom jako zaliczony i wybierz kolejny termin”. Odliczanie i harmonogram znikają do
czasu wyboru nowej daty.

### Szkic sekcji

```
Mój cel: JLPT N3 · egzamin D.MM.RRRR (za N dni, T tyg.)           [Zmień]
  N5 ✓ zaliczone   N4 –   N3 ● cel   N2 –   N1 –

Kanji N3 w WaniKani (jesteś na poziomie L)
  80% → poziom A  (zostało X poziomów, potrzeba ~D dni/poziom)
  90% → poziom B  (zostało Y poziomów, potrzeba ~E dni/poziom)
  100% → poziom 51 (kilka rzadkich znaków)
  Twoje tempo: za mało danych - pokaże się po ukończeniu poziomu L

Gramatyka: P punktów do egzaminu (N4 + N3) → ok. T tygodniowo (D dziennie)
  Ten tydzień:      ~て  ·  ~ている  ·  ...  (T)
  Następny tydzień: ...  (T)
  Później:          N4 (…) · N3 (…)
```

## Do decyzji wykonawcy

- Wygląd zgodny z istniejącymi kartami (`bg-white rounded-xl`, kolory sakura/emerald).
- Zapis pliku ustawień atomowo (plik tymczasowy + zamiana).
- Testy: jednostkowe dla terminów, progów, tempa i kolejki gramatyki; testy stron dla
  `POST /plan/cel` i wyświetlania sekcji (z celem, bez celu, po egzaminie).

---

## Zmiana 2 (4.12.2026, zatwierdzona): plan dnia i ładniejszy wybór celu

**Po co:** listy „Ten tydzień / Następny tydzień” były długie, a pod nimi stara „Gramatyka
na teraz” polecała inny poziom. Potrzebne są konkrety na każdy dzień i czytelniejszy
widok; wybór celu „wyglądał topornie”.

**Plan dnia** (zamiast list tygodniowych), najdalej 7 dni, nie dalej niż do egzaminu:
- „Zrób dziś” (duża karta), „Jutro” (karta), dalej zwinięte wiersze dni 3–7
  („pn 7.12 · 2 nowe · ok. 4 powtórki”, rozwinięcie pokazuje tytuły). Dzień egzaminu:
  „Egzamin JLPT N3 - powodzenia!” i koniec listy.
- Nowa gramatyka: `ceil(punkty na początku dnia / dni do egzaminu)` dziennie, kolejno z kolejki.
  Punkty z kolejki dodane dziś do powtórek zostają w „Dziś” z ✓ (data dodania z
  `grammar_srs.added_at`), więc lista nie dolewa kolejnych. Przy każdym punkcie przycisk
  „Nauczone → powtórki” (istniejący `POST /powtorki/dodaj`, powrót do planu).
- Powtórki gramatyki na dzień: prognoza jak w WaniKani przy dobrych odpowiedziach (etapy i
  przerwy z `srs.INTERVALS`), z punktami zaplanowanymi na kolejne dni (dodane w południe,
  dzisiejsze - teraz). Opis „ok. N”. Dziś także „czeka teraz: N” z linkiem do sesji.
- WaniKani tylko dziś, z ostatniego pomiaru: recenzje czekające, nowe lekcje wg
  `progress.plan.recommended_lessons` (Apprentice), godzina pomiaru. Bez pomiaru - bez wiersza.
- Pod dniami: „Po tym tygodniu: N4 (…) · N3 (…)”; ostrzeżenie, gdy > 25 nowych tygodniowo.

**Nagłówek celu:** jedna karta - tytuł, odliczanie, chipy poziomów, jedna linia kanji
(najbliższy nieosiągnięty próg z potrzebnym tempem), szczegóły kanji zwinięte; przycisk
„Zmień cel” rozwija formularz. Przy ustawionym celu stare sekcje (pokrycie kanji, gramatyka
na teraz, prawie gotowe, następny poziom) są zwinięte w „Więcej: gramatyka wg znanych kanji”.

**Formularz celu:** trzy kroki z nagłówkami - „Do jakiego poziomu się przygotowujesz?”
(segmentowe przyciski N5–N1, wybrany różowy), „Które poziomy masz zaliczone?” (chipy z ✓,
zielone; poziom celu nie może być zaliczony - w przeglądarce wyłączony, na serwerze
pomijany), „Kiedy egzamin?” (kalendarz w ramce + chipy terminów z „za N dni” / „za ok. N mies.”).
„Zapisz cel” i - przy istniejącym celu - „Anuluj”. Kalendarz zaznacza też dzisiejszy dzień.
Bez JavaScriptu działa (radio/checkbox/pole daty).

---

## Zmiana 3 (4.12.2026): WaniKani rozpisane na dni, „Plan na teraz” na stronie głównej

**WaniKani w planie dnia** – „komfortowo”, wg własnego tempa:
- Tempo = średnia recenzji dziennie z ostatnich 30 dni (bez dziś), liczona tylko z dni
  z recenzjami (co najmniej 10). Dzienne liczby jak na wykresie „Recenzje dziennie” w Postępie.
- Prognoza: przy pomiarze (i tak pobiera wszystkie assignmenty) zapisujemy kolejkę WaniKani –
  zaległe wg etapu i nadchodzące recenzje wg dnia i etapu na 30 dni (`raw["wk_queue"]`) – oraz
  liczbę elementów na obecnym poziomie (`raw["level_items_total"]`). Bez nowych zapytań do API.
- Symulacja dzień po dniu: robisz najwyżej tyle recenzji, ile wynosi Twoja średnia, najstarsze
  pierwsze; dobra odpowiedź przesuwa element o etap i wraca po przerwie WaniKani (4 h, 8 h, 23 h,
  47 h, tydzień, 2 tygodnie, miesiąc, 4 miesiące); to, czego nie zrobisz, przechodzi na jutro.
- Lekcje: 0, dopóki zostają zaległe („najpierw zaległe”); od dnia bez zaległych – tempo celu:
  elementy poziomu / potrzebne dni na poziom (próg 80%), najwyżej 20 dziennie; bez celu z datą – 10.
- Wynik: na każdy dzień „WaniKani: ok. N recenzji (zostanie ok. M zaległych)” i lekcje; dzień,
  w którym zaległe znikną. Gdy przy średniej nie znikną w 60 dni: uczciwie to mówimy i podajemy,
  ile dziennie trzeba, by zejść z zaległych w 2 tygodnie.
- Bez prognozy (stary pomiar) albo bez tempa: zostaje wiersz z ostatniego pomiaru.

**Strona główna – „Plan na teraz”:** ta sama karta i wielkość. Przy ustawionym celu z datą
napis „Plan na teraz”, linia „Dziś · WaniKani ok. N recenzji · gramatyka: X powtórek + Y nowe”,
przycisk „Ucz się” prowadzi do pierwszego nowego punktu z planu dnia. Bez celu – jak dotąd.

**„Kanji JLPT, które znasz”** w „Moim planie” zostaje widoczne (nie jest zwijane).

## Zmiana 4 (4.12.2026): poprawki po obejrzeniu

- Strona główna: zamiast różowego „Dziś” – poziom celu („N3”, jak w dawnej karcie), obok
  „WaniKani ok. N recenzji”; nowy przycisk „WaniKani” (wanikani.com/dashboard, nowa karta).
- Tempo kanji po ludzku: „Żeby zdążyć przed egzaminem: N poziomów w D dni, czyli 1 poziom
  co ok. X dni (teraz robisz 1 poziom w ok. Y dni)”. Dni: od 10 bez ułamka, niżej „6,6 dnia”.
- Pomiar bez kolejki (stary): „Zrób dziś” i strona główna podają dziś najwyżej Twoją średnią
  („ok. N recenzji z M zaległych · bez nowych lekcji - najpierw zaległe”), a nie wszystkie
  czekające; rozpisanie na kolejne dni po nowym pomiarze. Otwarcie „Mojego planu” robi nowy
  pomiar w tle, gdy ostatni ma ponad godzinę (jak panel Postęp).

## Zmiana 5 (4.12.2026): odhaczanie WaniKani na dziś

- Pomiar zapisuje też lekcje dzień po dniu (`raw["lessons_by_day"]`, dzień rozpoczęcia elementu);
  recenzje dziś – z `raw["reviews_by_day"]` (ta sama miara co średnia).
- Plan dnia liczy zrobione przed pomiarem: dziś do zrobienia = Twoja średnia minus zrobione,
  lekcje = plan minus zrobione. Wiersz WaniKani w „Zrób dziś” ma kółko jak punkty gramatyki:
  „Zrobione dziś: X z ok. N recenzji” → zielone ✓ i „na dziś zrobione”, gdy recenzje i lekcje
  z planu są zrobione. Obok link „WaniKani →” i „Sprawdź teraz” (nowy pomiar w tle, strona
  odświeża się sama, gdy się skończy).
- Strona główna: „WaniKani X z ok. N recenzji”, a po zrobieniu „WaniKani na dziś zrobione ✓”;
  otwarcie strony głównej też robi nowy pomiar w tle, gdy ostatni ma ponad godzinę.
- Przycisk „WaniKani” bez strzałki ↗ (wyglądała jak emoji).

## Zmiana 6 (4.12.2026): „Na dziś zrobione” dopiero, gdy zrobione wszystko

- „Na dziś zrobione - świetnie!” – tylko gdy: nowa gramatyka z planu jest w powtórkach, żadna
  powtórka gramatyki nie czeka i WaniKani na dziś zrobione (bez pomiaru WaniKani nie blokuje).
  W „Zrób dziś” – zielony pasek pod nagłówkiem; na stronie głównej zamiast listy części.
- Każda część osobno z ✓: „WaniKani na dziś zrobione ✓”, „powtórki gramatyki zrobione ✓”,
  „nowa gramatyka na dziś zrobiona ✓” (strona główna). W „Zrób dziś” powtórki gramatyki mają
  kółko jak WaniKani: „na dziś zrobione”, a gdy kolejne wypadają jeszcze dziś – „zrobione”
  i „Kolejne dziś o 22:00”; „Nowa gramatyka” – „na dziś zrobiona”.

## Zmiana 7 (4.12.2026): kanji razem z niższymi poziomami, progi bez rozwijania, karty obok siebie

- Listy JLPT (Waller) mają tylko nowe kanji poziomu: N5 79, N4 166, N3 367, N2 367, N1 1232.
  Egzamin obejmuje też niższe poziomy, więc cel liczy kanji razem: N3 = 612, N2 = 979, N1 = 2211
  (także gdy niższy poziom jest zaliczony). Progi 80/90/100% i lekcje WaniKani liczą się z całości.
- „Kanji JLPT, które znasz” (poprawione po uwagach): przy każdym poziomie „znasz X z 612 (Y%)”
  razem z niższymi (pasek też), pod spodem „dochodzi nowych: 367, znasz z nich Z”. Poziom
  „na teraz” bez zmian – liczony z nowych kanji poziomu (co najmniej 60%), co mówi opis sekcji.
- Progi 80/90/100% wypisane od razu (bez „Kanji i tempo - szczegóły”).
- Od szerokości `lg` „Mój cel” i „Zrób dziś” stoją obok siebie (równa wysokość), „Jutro” i „Dalej”
  pod nimi; formularz „Zmień cel” w tej połowie układa się w jedną kolumnę.

## Zmiana 8 (5.12.2026): karta celu

- Poziom WaniKani („jesteś na poziomie L WaniKani”) – niebieska plakietka (inny kolor niż róż celu).
- „Zmień cel” zawsze na dole karty „Mój cel” (karta ma wysokość „Zrób dziś”), z większym odstępem.
- „Kanji JLPT, które znasz” bez „na teraz” (logika poziomu „na teraz” dla „Gramatyki na teraz” bez
  zmian). Wiersz: poziom (cel – różowy), pasek, pod nim „dochodzi nowych: …”, po prawej
  „znasz X z 612 (Y%)”; cały wiersz klikalny (podświetlenie), krótszy opis.
- Chipy poziomów bez słów „zaliczone” i „cel”: wystarczą ✓ i kolor, opis w podpowiedzi.

## Zmiana 9 (5.12.2026): kafelki progów, polskie nazwy punktów

- Karta „Mój cel”: „Kanji do N3 (z N5 i N4)” z paskiem „znasz X z 612 (Y%)”, pod nim poziom WaniKani,
  a progi 80/90/100% jako trzy kafelki obok siebie („Po ukończeniu poziomu WaniKani znasz:” –
  „80% kanji / poziom A / zostało N poziomów / żeby zdążyć: 1 poziom co ok. D dni”). Kafelki
  wypełniają pustą przestrzeń karty; na wąskim ekranie jeden pod drugim.
- „Kanji JLPT, które znasz”: zamiast „dochodzi nowych: …” – „nowe kanji N3: znasz Z z 367”.
- Plan dnia, „Gramatyka na teraz” i karta przeglądarki punktu pokazują polską nazwę wzorca
  (`label`: „Verb” → „Czasownik”) i krótkie znaczenie, a nie surowy tytuł z Bunpro.

## Zmiana 10 (5.12.2026): pewność progów 80/90% i plan pod wybrany próg

- Kafelki 80% i 90% mają opis zapasu („solidne minimum”, „z zapasem”) i ocenę, czy zdążysz:
  bez Twojego tempa z potrzebnych dni na poziom – 14+ „spokojnie”, 10–14 „realnie”, 7–10 „na granicy”,
  poniżej 7 „nie da się”; z Twoim tempem – „spokojnie” (tempo ≤ 80% potrzebnego), „realnie”,
  „trzeba przyspieszyć”. 100% bez oceny (informacja).
- Kliknięcie kafelka 80% albo 90% (`POST /plan/pewnosc`, `confidence` w `plan_goal.json`, domyślnie 80)
  ustawia, pod który próg liczy się plan: lekcje WaniKani (tempo do poziomu z kafelka) i nowa gramatyka –
  do egzaminu 80% albo 90% punktów z zakresu (razem z nauczonymi), reszta „po egzaminie”.
  Zmiana celu w formularzu nie gubi wyboru.
- Norma gramatyki z ułamkiem (np. 1,4 dziennie) daje raz 1, raz 2 punkty (stały dla dnia ciąg złotego
  podziału), średnio tyle, ile trzeba; co najmniej 1 dziennie, dopóki coś zostało. Stopka „Dalej”:
  „N punktów gramatyki do egzaminu (plan pod 80%) · ok. 1–2 dziennie (9 tygodniowo) · … · po egzaminie”.

## Zmiana 11 (7.12.2026): zaliczony poziom nie wyrzuca gramatyki z planu

- „Zaliczony” = masz certyfikat, a nie „znasz całą gramatykę”. Gramatyka zaliczonych poziomów zostaje
  w planie (zastępuje „pomijając zaliczone” z pierwszej wersji); ✓ przy poziomie to tylko informacja.
  Kanji liczyły się z niższymi poziomami już wcześniej (Zmiana 7).
- 80/90% dotyczy tylko gramatyki poziomu celu (pierwsze punkty w kolejności lekcji); niższe poziomy
  w całości. „Po egzaminie” to ostatnie punkty poziomu celu. Stopka: „479 punktów gramatyki do egzaminu
  (N5 i N4 w całości, N3 w 80%)”.
- Ostrzeżenie „ponad 25 tygodniowo” podpowiada późniejszy termin (przy 90% także plan pod 80%), a nie
  oznaczanie poziomów jako zaliczonych.
