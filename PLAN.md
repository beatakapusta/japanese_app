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

- [ ] **Długie strony** (N2/N1: kilkaset kafelków kanji, lista gramatyki ~240 KB):
  `content-visibility: auto` dla sekcji poza ekranem albo zwijane grupy lekcji.
  Mały koszt, wyraźny zysk na słabszym komputerze/telefonie.
- [ ] **Font japoński**: Noto Sans JP z Google to dużo plików. Do rozważenia systemowy
  Yu Gothic (szybciej, ale trochę inny wygląd) - decyzja wizualna, Twoja.
- [ ] **Wyszukiwarka**: Jisho i DeepL wciąż są odpytywane w trakcie ładowania strony
  wyników - przenieść na doładowanie w tle (jak strona kanji).
- [ ] **Nazwy lekcji na liście gramatyki**: pierwsze otwarcie poziomu czeka na DeepL
  (jedno zapytanie), potem z cache - to samo doładowanie w tle.
- [ ] **Cache Jisho** zapisuje cały plik po każdym wyszukiwaniu - zapisywać co kilka
  sekund (`flush_if_due`, jak w DeepL).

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
