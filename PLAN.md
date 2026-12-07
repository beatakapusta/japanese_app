# Plan działania

Stan na 22.10.2026. Od góry to, co warto zrobić najpierw.

## 1. Najbliższe kroki (Twoja decyzja / sprawdzenie)

- [ ] **Uruchom aplikację od nowa** (`python run.py`) i przejrzyj zmiany z ostatniej sesji:
  - kafelki gramatyki na stronie poziomu (N5–N1),
  - „Poprzedni / Następny” na górze strony punktu,
  - nowe formatowanie wyjaśnień (listy, ramki „Uwaga”, wiersze „Forma uprzejma: …”),
  - szybkość: lokalny CSS zamiast Tailwinda z CDN, tłumaczenia doładowywane w tle.
- [ ] **Commit i push** tych zmian, gdy wszystko wygląda dobrze. Proponowany podział:
  1. Czytelniejsza gramatyka (kafelki, nawigacja, formatowanie wyjaśnień),
  2. Szybsze strony (lokalny Tailwind, bez fontu Inter, doładowanie w tle).
- [ ] **Oficjalne arkusze JLPT**: sprawdź w zwykłej przeglądarce podgląd PDF w zakładce
  arkusza - nie dało się go sprawdzić automatycznie.
- [ ] **Bot Discord**: sprawdź na żywo, czy odpowiada na komendy.

## 2. Szybkość - kolejne kroki

Serwer odpowiada w 5-100 ms; czas idzie głównie na rysowanie w przeglądarce.

- [x] **Długie strony** (1.11.2026): kafelki kanji w partiach po 240 z `content-visibility: auto`,
  jedna klasa `.kanji-tile` zamiast kilkunastu (N1: 330 -> 140 KB); lekcje na liście
  gramatyki rysowane przy przewijaniu, kafelki bez pustych znaków (N2: 243 -> 212 KB).
- [ ] **Font japoński**: Noto Sans JP z Google to dużo plików. Do rozważenia systemowy
  Yu Gothic (szybciej, ale trochę inny wygląd) - decyzja wizualna, Twoja.
- [x] **Wyszukiwarka** (1.11.2026): gramatyka od razu, słowa z Jisho i tłumaczenia DeepL
  doładowuje deferred.js (pierwsze polskie zapytanie: 3,3 s -> 0,7 s do pokazania strony).
- [x] **Nazwy lekcji na liście gramatyki** (1.11.2026): lista od razu, brakujące polskie
  nazwy z `/api/jlpt/<poziom>/lekcje` w tle.
- [x] **Cache Jisho i kanjiapi** (1.11.2026): zapis najwyżej co 5 s (`flush_if_due`) i przy wyjściu.

## 3. Nauka - pomysły na funkcje

- [ ] **Fiszki ze „Sprawdzanych znaków”**: kanji, które klikasz, wracają w powtórkach
  (jak gramatyka) - naturalny ciąg dalszy listy na stronie głównej.
- [x] **Czytanie i słuchanie N4** (JLPTSuccess, 22.10.2026) - 10 czytanek, 18 nagrań.
- [ ] **Czytanie i słuchanie N3-N1**: brak otwartych zestawów z pytaniami (sprawdzone
  22.10.2026: JLPTSuccess ma tylko N5-N4, ozaq99/JLPT_exam bez licencji). Na razie
  oficjalne arkusze. Do rozważenia: rozumienie zdań z Tatoeby przez syntezator mowy,
  czytelnia Tadoku (CC BY-NC 4.0, książeczki z nagraniami, ~N5-N3). Warto co jakiś czas
  sprawdzić, czy JLPTSuccess dodał N3.
- [x] **Słownictwo per poziom** (`/jlpt/<poziom>/slowka`, 22.10.2026).
- [ ] **Słówka w powtórkach**: dodawanie słów z listy do powtórek (jak gramatyka).
- [ ] **Eksport do Anki / CSV** (gramatyka, sprawdzane znaki).
- [ ] **Tryb czytelności** w „Moim planie” - zdecydować, czy przełącznik zostaje.
- [x] **Cel JLPT w „Moim planie”** (4.12.2026): poziom, termin z kalendarza, zaliczone poziomy,
  progi kanji WaniKani z tempem, gramatyka na tygodnie.
- [x] **Plan dnia w celu JLPT** (4.12.2026): „Zrób dziś / Jutro / Dalej” na 7 dni, „Nauczone → powtórki”
  z planu, nowy formularz celu (przyciski poziomów, chipy zaliczonych, kalendarz).
- [x] **WaniKani w planie dnia i „Plan na teraz”** (4.12.2026) - kopia sprzed zmiany:
  `../kopia-przed-plan-na-teraz/` (do usunięcia, gdy nowa wersja się sprawdzi).
- [x] **Poprawki planu** (4.12.2026): poziom celu zamiast „Dziś”, przycisk „WaniKani”,
  tempo kanji „1 poziom co ok. N dni”, ile recenzji WK dziś także przy starym pomiarze.
- [x] **Odhaczanie WaniKani na dziś** (4.12.2026): „Zrobione dziś: X z ok. N recenzji”, ✓ po zrobieniu
  (plan i strona główna), „Sprawdź teraz” z automatycznym odświeżeniem.
- [x] **„Na dziś zrobione - świetnie!”** (4.12.2026): dopiero gdy zrobione WaniKani, powtórki
  i nowa gramatyka; każda część z osobnym ✓.
- [x] **Kanji razem z niższymi poziomami** (4.12.2026): cel N3 = 612 kanji (N5+N4+N3), progi
  80/90/100% bez rozwijania, „Mój cel” i „Zrób dziś” obok siebie.
- [x] **Czytelniejsze kanji JLPT i karta celu** (5.12.2026): „znasz X z 612” + „dochodzi nowych”,
  poziom WaniKani na niebiesko, „Zmień cel” na dole karty.
- [x] **Kafelki progów kanji i polskie nazwy punktów** (5.12.2026): progi 80/90/100% obok siebie
  w karcie celu, „nowe kanji N3: znasz X z Y”, w planie „Czasownik” zamiast „Verb” z Bunpro.
- [x] **Pewność 80/90% i plan pod wybrany próg** (5.12.2026): ocena „czy zdążysz” i zapas na kafelkach,
  kliknięcie 80% albo 90% przelicza lekcje WaniKani i nową gramatykę do egzaminu.
- [x] **Zaliczony poziom zostaje w planie gramatyki** (7.12.2026): ✓ = certyfikat; N5 i N4 w całości,
  80/90% tylko z gramatyki poziomu celu.
- [ ] **Cel JLPT - do sprawdzenia w przeglądarce**: wygląd formularza i kalendarza (różowe terminy,
  dzisiejszy dzień, strzałki, skróty, „Anuluj”), karty dni na telefonie.

## 4. Porządki (wymagają Twojej zgody - usuwanie jest nieodwracalne)

- [x] `Documents/.git` - stare repozytorium w folderze nadrzędnym (1.11.2026: przemianowane
  na `Documents/.git-stary-szkic-japanese_app` - jeden commit „First draft”, wszystko jest
  już w obecnym repo; folder można usunąć).
- [ ] Stare kopie projektu i gałąź `kopia-przed-przepisaniem`.

## Do zapamiętania

- Klucze w `.env` nigdy nie trafiają do repo; zaimportowana gramatyka Bunpro
  (`data/grammar/imported/`) i pobrane arkusze JLPT zostają tylko lokalnie.
- Nowe klasy Tailwinda w szablonach -> `npm run build:css` (test przypomni).
- Limit DeepL Free: 500 000 znaków / miesiąc - tłumaczenia są w cache, więc każdy
  tekst płaci się raz.
