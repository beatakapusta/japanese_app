# Plan działania

Stan na 7.12.2026. Od góry to, co warto zrobić najpierw. Zrobione rzeczy są w historii
commitów (`git log`).

## 1. Najbliższe kroki (Twoja decyzja / sprawdzenie)

- [ ] **Znaczenia słówek 1-8 na nowo**: przejrzyj listę `data/cache/translator/sprawdzenie_znaczen.txt`
  (Twoje synonimy obok nowych, przetłumaczonych z zakładką Context i porównaniem z Jisho; 531 zgodnych,
  293 różnice) i zdecyduj, co zapisać na WaniKani. Nowe nie są lepsze w całości - propozycja: dopisać
  wybrane, nie podmieniać. Bez Twojej zgody nic się nie zmienia.
- [ ] **Zapis poprawionych notatek na WaniKani** (czeka na Twoją zgodę; kopia robi się przed zapisem):
  215 notatek „radykał” → „klucz” (darmowe konto DeepL nie przyjmuje drugiego glosariusza, więc
  tłumacz zamienia to słowo sam) i 149 notatek uciętych w połowie zdania → do ostatniego pełnego
  zdania. Bez DeepL.
- [ ] **Uruchom aplikację od nowa** (`python run.py`): tłumacz w aplikacji zacznie porównywać
  znaczenia z Jisho, porządkować notatki i pisać „klucz” zamiast „radykał”.
- [ ] **Sprawdź na WaniKani kilka notatek**: uzupełnione brakujące (poziomy 1-8) i uporządkowane
  (spacje, powtórzenia, HTML) - 7.12.2026.
- [ ] **Twoje zmiany czekają na commit**: bot Discord (`bot.py`, `japanese_app/discord_bot/runner.py`,
  `.env.example`, `requirements.txt`) i zabezpieczenia (`app.py`, `routes.py`, `tests/test_security.py`).
- [ ] **Cel JLPT - do sprawdzenia w przeglądarce**: wygląd formularza i kalendarza (różowe terminy,
  dzisiejszy dzień, strzałki, skróty, „Anuluj”), karty dni na telefonie.
- [ ] **Oficjalne arkusze JLPT**: sprawdź w zwykłej przeglądarce podgląd PDF w zakładce
  arkusza - nie dało się go sprawdzić automatycznie.
- [ ] **Bot Discord**: sprawdź na żywo, czy odpowiada na komendy.

## 2. Tłumaczenia i DeepL - dalej

- [ ] **Po awansie na poziom 9 i dalej** (teraz: poziom 8, notatki są do niego komplet): w tłumaczu
  w aplikacji brakujące notatki („tylko puste”) dla nowego poziomu i sprawdzenie znaczeń słówek
  tak jak dla 1-8. Limit DeepL: ok. 250 tys. znaków zostało do odnowienia 14.12.

## 3. Szybkość

Serwer odpowiada w 5-100 ms; czas idzie głównie na rysowanie w przeglądarce.

- [ ] **Font japoński**: Noto Sans JP z Google to dużo plików. Do rozważenia systemowy
  Yu Gothic (szybciej, ale trochę inny wygląd) - decyzja wizualna, Twoja.

## 4. Nauka - pomysły na funkcje

- [ ] **Fiszki ze „Sprawdzanych znaków”**: kanji, które klikasz, wracają w powtórkach
  (jak gramatyka) - naturalny ciąg dalszy listy na stronie głównej.
- [ ] **Słówka w powtórkach**: dodawanie słów z listy do powtórek (jak gramatyka).
- [ ] **Czytanie i słuchanie N3-N1**: brak otwartych zestawów z pytaniami (sprawdzone
  22.10.2026: JLPTSuccess ma tylko N5-N4, ozaq99/JLPT_exam bez licencji). Na razie
  oficjalne arkusze. Do rozważenia: rozumienie zdań z Tatoeby przez syntezator mowy,
  czytelnia Tadoku (CC BY-NC 4.0, książeczki z nagraniami, ~N5-N3). Warto co jakiś czas
  sprawdzić, czy JLPTSuccess dodał N3.
- [ ] **Eksport do Anki / CSV** (gramatyka, sprawdzane znaki).
- [ ] **Kanshudo (pomysł, odłożony 7.12.2026)**: lubisz ich mnemotechniki kanji. Kanshudo daje osobisty
  klucz API (konto → „My API key”), ale bez publicznej dokumentacji, a ich treści są chronione
  (bez zgody nie wolno ich używać poza stroną). Kroki: (1) przycisk „Kanshudo” na stronie kanji -
  od razu, zgodnie z zasadami; (2) mail do Kanshudo z prośbą o dokumentację API i zgodę na prywatną
  aplikację - wtedy postęp z Kanshudo obok WaniKani i ewentualnie mnemotechniki; (3) opcjonalnie
  własne pole „moja mnemotechnika” przy kanji.
- [ ] **Tryb czytelności** w „Moim planie” - zdecydować, czy przełącznik zostaje.

## 5. Porządki (wymagają Twojej zgody - usuwanie jest nieodwracalne)

- [ ] `Documents/.git-stary-szkic-japanese_app` - stare repozytorium (jeden commit „First draft”,
  wszystko jest w obecnym repo) - do usunięcia.
- [ ] `../kopia-przed-plan-na-teraz/` - kopia sprzed „Planu na teraz” - do usunięcia, gdy nowa
  wersja się sprawdzi.
- [ ] Stare kopie projektu i gałąź `kopia-przed-przepisaniem`.
- [ ] Kopie notatek WaniKani sprzed porządków (`data/cache/translator/notatki_kopia_*.json`) -
  do usunięcia, gdy notatki się sprawdzą.

## Do zapamiętania

- Klucze w `.env` nigdy nie trafiają do repo; zaimportowana gramatyka Bunpro
  (`data/grammar/imported/`) i pobrane arkusze JLPT zostają tylko lokalnie.
- Nowe klasy Tailwinda w szablonach -> `npm run build:css` (test przypomni).
- Limit DeepL Free: 500 000 znaków / miesiąc - tłumaczenia są w cache, więc każdy
  tekst płaci się raz.
- WaniKani: notatka najwyżej 500 znaków, najwyżej 8 synonimów po 64 znaki, 60 zapytań na minutę.
