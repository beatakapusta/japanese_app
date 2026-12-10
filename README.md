# japanese_app

Lokalna aplikacja webowa do nauki japonskiego JLPT z wbudowanym translatorem
WaniKani -> polski.

Co umie:

- **Gramatyka** podzielona na poziomy JLPT (N5–N1) – po polsku, z przykladami,
  z linkami do Bunpro do dalszych cwiczen.
- **Kanji** dla kazdego poziomu JLPT – listy "nowego" JLPT Jonathana Wallera
  (tanos.co.uk, de facto standard od 2010 r.) pobierane z [kanjiapi.dev](https://kanjiapi.dev),
  szczegoly (czytania on/kun, znaczenia, liczba kresek) takze z kanjiapi.dev,
  przykladowe slowa z [Jisho.org](https://jisho.org).
- **Wyszukiwarka** – przeszukuje lokalna baze gramatyki i Jisho jednoczesnie.
- **Twoj postep z WaniKani** (wymaga `WANIKANI_API_TOKEN`) – kanji na listach
  JLPT sa pokolorowane wg Twojego etapu SRS (znane = Guru+, Apprentice, do lekcji,
  zablokowane, spoza WaniKani), z licznikiem "znasz X z Y". W przykladach
  gramatyki furigana pojawia sie tylko nad kanji, ktorych jeszcze nie znasz.
  Dane pobieraja sie w tle (co 6h lub przyciskiem "Odswiez") do
  `data/cache/wk_progress.json`.
- **Moj plan** (`/plan`) – laczy kanji z WaniKani z gramatyka: pokazuje, jaki
  procent kanji kazdego poziomu JLPT znasz, wybiera poziom "na teraz"
  (najwyzszy z pokryciem >= 60%) i poleca punkty gramatyki, ktorych przyklady
  przeczytasz w calosci. Sekcja "prawie gotowe" pokazuje punkty, ktorym brakuje
  1-2 kanji, razem z poziomem WaniKani tych znakow. Na liscie gramatyki kazdy
  punkt ma znaczek "czytasz X%".
  - **Mój cel** (góra strony): wybierasz poziom JLPT, termin egzaminu w kalendarzu
    (pierwsze niedziele lipca i grudnia na różowo) i zaznaczasz poziomy zaliczone.
    Plan pokazuje odliczanie, poziom WaniKani, na którym znasz 80% / 90% / 100% kanji celu
    (razem z niższymi poziomami - egzamin N3 obejmuje kanji N5 i N4, razem 612),
    potrzebne tempo (1 poziom co ile dni, żeby zdążyć; poniżej 7 - ostrzeżenie) i Twoje tempo z ostatnich
    ukończonych poziomów (bez przerw dłuższych niż 60 dni).
    Kafelki 80% i 90% mówią, czy zdążysz („spokojnie”, „realnie”, „na granicy”, „nie da się”);
    kliknięcie jednego z nich liczy plan pod ten próg: lekcje WaniKani i 80% albo 90% gramatyki poziomu
    celu do egzaminu (niższe poziomy w całości). Zaliczony poziom = certyfikat, jego gramatyka zostaje w planie.
  - **Zrób dziś / Jutro / Dalej** – plan na 7 dni (nie dalej niż do egzaminu): WaniKani na dziś
    z ostatniego pomiaru (recenzje, ile nowych lekcji wg liczby Apprentice), powtórki gramatyki
    (czekające teraz i prognoza na każdy dzień przy dobrych odpowiedziach) i nowa gramatyka -
    równo rozłożona do egzaminu, od N5 (także z zaliczonych poziomów), w kolejności lekcji.
    „Nauczone → powtórki” dodaje punkt prosto z planu; dodane dziś zostają w „Zrób dziś” z ✓.
    WaniKani dzień po dniu: Twoja średnia recenzji z dni nauki (ostatnie 30 dni, jak w panelu
    Postęp) i kolejka recenzji z pomiaru (zaległe + nadchodzące) - plan liczy, kiedy znikną
    zaległe (nowe recenzje dochodzą codziennie), do tego czasu bez nowych lekcji, potem lekcje
    w tempie celu. Pokrycie kanji JLPT zostaje widoczne, dobór gramatyki wg znanych kanji jest
    zwinięty niżej. Na stronie głównej karta „Plan na teraz” streszcza dzisiejszy plan
    (z przyciskiem „WaniKani”). Plan odhacza WaniKani na dziś (zrobione recenzje i lekcje z pomiaru,
    „Sprawdź teraz”); otwarcie planu lub strony głównej robi nowy pomiar, gdy ostatni ma ponad godzinę.
    Ustawienia: `data/cache/plan_goal.json`.
- **Powtorki gramatyki** (`/powtorki`) – na stronie punktu klikasz "Nauczone -
  dodaj do powtorek". Punkt wraca w odstepach jak w WaniKani (od razu, 4 h, 8 h,
  1 dzien, 2 dni, tydzien, 2 tygodnie, miesiac, 4 miesiace; blad cofa o 2 etapy)
  jako zdanie z luka do uzupelnienia po japonsku. Cwiczenia z Bunpro podaja slowo
  do odmiany i wymagana forme, a "prawie dobre" odpowiedzi daja podpowiedz zamiast
  bledu. Dla wlasnych punktow luka jest wyznaczana po wzorcu; gdy sie nie da -
  pytanie "co znaczy ten wzorzec" z samoocena. Postep: `data/cache/grammar_srs.db`.
- **WaniKani translator** – dostepny w UI i z terminala (`translate_wanikani.py`).
  Tlumaczy znaczenia i mnemoniki na polski (DeepL) i wpisuje je w
  user synonyms / meaning note / reading note.
- **Import gramatyki z Bunpro** – w UI (`/grammar/import`) i z terminala
  (`import_grammar.py`): ~945 punktow N5–N1 z tlumaczeniem DeepL.

Wszystko dziala lokalnie w przegladarce. Wystarczy `python run.py`.

## Klucze API – co i skad

| Co | Wymagany? | Skad | Bezplatne? |
|---|---|---|---|
| **WaniKani Personal Access Token** | translator + bot | <https://www.wanikani.com/settings/personal_access_tokens> | tak (do limitu konta) |
| **DeepL API key** | tylko translator | <https://www.deepl.com/account/summary> | tak (Free, 500 000 zn./mc) |
| **Discord Bot Token** | tylko bot motywujacy | <https://discord.com/developers/applications> &rarr; New Application &rarr; Bot | tak |
| **Discord User ID** | tylko bot motywujacy | Discord Settings &rarr; Advanced &rarr; Developer Mode, prawy klik avatara &rarr; Copy User ID | – |
| **Jisho.org** | nie (brak klucza) | – | tak |
| **kanjiapi.dev** | nie (brak klucza) | – | tak |
| **Bunpro** | nie | (linki publiczne) | tak |

> Bunpro nie ma publicznego API. Tresc gramatyki trzymamy lokalnie w
> `data/grammar/*.json` (kuratorowany zestaw N5–N1 + to, co zaimportujesz
> z publicznych stron Bunpro - patrz nizej). Z UI linkujemy do Bunpro do
> dalszego cwiczenia.

### Tworzenie tokenu WaniKani – krok po kroku

1. Zaloguj sie na <https://www.wanikani.com>.
2. Wejdz w **Account &rarr; API Tokens** (lub bezposrednio
   <https://www.wanikani.com/settings/personal_access_tokens>).
3. Kliknij **Generate a new token**.
4. Zaznacz uprawnienia: `study_materials:create`, `study_materials:update`.
5. Skopiuj token (juz go nie zobaczysz powtornie) i wklej do `.env` jako
   `WANIKANI_API_TOKEN`.

### Tworzenie klucza DeepL – krok po kroku

1. Zaloz konto na <https://www.deepl.com/pro-api> (DeepL API Free wystarczy).
2. Po zalogowaniu wejdz w **Account &rarr; Account Summary** lub
   <https://www.deepl.com/account/summary>.
3. W sekcji **Authentication Key for DeepL API** skopiuj klucz.
4. Wklej do `.env` jako `DEEPL_API_KEY`.
5. Klucze konta Free koncza sie na `:fx` – aplikacja sama wykrywa, ze ma uderzac
   na `api-free.deepl.com`.

## Instalacja

```powershell
cd <sciezka-do-projektu>\japanese_app
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
notepad .env   # uzupelnij klucze - tylko jak chcesz uzywac translatora
```

## Testy

```powershell
pip install -r requirements-dev.txt
python -m pytest
```

Testy (`tests/`) dzialaja bez internetu i bez kluczy API - WaniKani, DeepL,
Bunpro, Jisho i kanjiapi.dev sa zastapione sztucznymi odpowiednikami
(`tests/fakes.py`), a kazda proba polaczenia z siecia konczy test bledem.
Kazdy test pracuje na tymczasowej kopii `data/`, wiec nie rusza Twoich danych
ani zaimportowanej gramatyki.

## Style (Tailwind)

Gotowy CSS jest w repo (`japanese_app/web/static/css/tailwind.css`), wiec do
uruchomienia aplikacji Node nie jest potrzebny. Dopiero gdy dopiszesz w
szablonach nowe klasy Tailwinda, przebuduj go (Node.js):

```powershell
npm install
npm run build:css
```

Test `tests/test_static_css.py` przypomni o przebudowie, jesli w szablonie
pojawi sie klasa, ktorej nie ma w zbudowanym CSS.

## Uruchomienie

```powershell
python run.py
```

Skrypt:

- startuje serwer Flask na <http://127.0.0.1:5000>,
- po sekundzie otwiera Twoja domyslna przegladarke,
- pokazuje w terminalu czy translator jest aktywny (zalezy od tokenow w `.env`).

Aby zatrzymac aplikacje – Ctrl+C w terminalu.

## Struktura projektu

```
japanese_app/
├── run.py                  # entry: python run.py     -> webapp na :5000
├── bot.py                  # entry: python bot.py     -> Discord bot motywujacy
├── translate_wanikani.py   # CLI: translator WaniKani -> PL
├── import_grammar.py       # CLI: import gramatyki z Bunpro
├── tests/                  # pytest: python -m pytest
├── requirements.txt
├── .env.example
├── README.md
├── data/
│   ├── grammar/            # JSON z gramatyka per JLPT (N5-N1)
│   ├── kanji/              # cache list kanji per JLPT
│   └── cache/              # cache HTTP/DeepL + SQLite progress.db (snapshoty)
└── japanese_app/           # paczka Pythona
    ├── config.py           # ladowanie .env
    ├── grammar.py          # loader/wyszukiwarka gramatyki
    ├── wk_progress.py      # Twoj postep kanji z WaniKani (cache + odswiezanie w tle)
    ├── furigana.py         # dopasowanie czytan kana do blokow kanji
    ├── recommend.py        # plan: pokrycie kanji JLPT + czytelnosc gramatyki
    ├── srs.py              # powtorki gramatyki: etapy i terminy (SQLite)
    ├── reviews.py          # pytania do powtorek (zdanie z luka / znaczenie)
    ├── grammar_importer.py # import z Bunpro (__NEXT_DATA__) + tlumaczenie
    ├── jobs.py             # wspolna baza zadan w tle (translator, import)
    ├── throttle.py         # wspolny limiter zapytan HTTP
    ├── jisho.py            # klient Jisho
    ├── kanji.py            # klient kanjiapi.dev
    ├── translator/         # silnik WaniKani -> DeepL (Tlumaczenia)
    │   ├── wanikani.py     # rozszerzony klient: + summary, level_progressions, assignments
    │   ├── deepl_client.py
    │   ├── cache.py
    │   └── pipeline.py
    ├── translator_runner.py
    ├── progress/           # sledzenie postepow (bot i panel "Postep")
    │   ├── snapshot.py     # zbiera stan z WK (SRS, accuracy)
    │   ├── store.py        # SQLite store
    │   ├── analytics.py    # ETA poziomu, velocity, streak
    │   ├── collector.py    # pomiary w tle z aplikacji webowej (co 6 h)
    │   ├── dashboard.py    # dane do panelu postepu (tylko z bazy)
    │   └── plan.py         # generator planu dziennego/tygodniowego
    ├── discord_bot/        # bot motywujacy
    │   ├── runner.py       # discord.py: slash commands + scheduled tasks
    │   └── messages.py     # pula motywacyjnych cytatow PL/JP
    └── web/                # Flask app + szablony + CSS
        ├── app.py
        ├── routes.py
        ├── templates/
        └── static/
```

## Ekrany aplikacji

- **Strona glowna** – kafelki dla N5–N1 z liczba kanji i punktow gramatyki,
  szybkie wejscia w gramatyke, kanji i translator.
- **JLPT &lt;poziom&gt;** – przeglad: 80 pierwszych kanji + 12 pierwszych punktow
  gramatyki + linki do pelnych list.
- **Lista kanji** – wszystkie kanji danego poziomu w formie siatki.
- **Karta kanji** – znak + on'yomi/kun'yomi + znaczenia + liczba kresek +
  przykladowe slowa z Jisho.
- **Lista gramatyki** – wszystkie punkty z poziomu jako karty.
- **Karta gramatyki** – tytul + konstrukcja + znaczenie + dluzsze wyjasnienie po
  polsku + przyklady (jp / kana / pl) + link do Bunpro.
- **Wyszukiwarka** – pasek na gorze, jednoczesnie szuka w lokalnej gramatyce, na listach
  slowek JLPT (juz pobranych poziomach) i na Jisho. Polskie zapytanie ("jesc") DeepL
  tlumaczy na angielskie do szukania w slownikach. Filtr na liscie gramatyki korzysta
  z tej samej wyszukiwarki (romaji "temo", znaki pelnej szerokosci).
- **Translator** – formularz: poziomy WaniKani, typy elementow, co
  aktualizowac (synonyms / meaning note / reading note), dry-run, force.
  Po kliknieciu **Uruchom** uruchamia sie w tle, podstrona
  `/translator/jobs/<id>` na zywo pokazuje logi (poll co 1.5s) i statystyki.
- **Sprawdzane znaki** (strona glowna) – kazde kanji, ktorego czytanie albo znaczenie
  podejrzalas (klik w znak w testach, przykladach gramatyki i powtorkach), trafia na
  liste fiszek: znak, czytanie, znaczenie (slowo w formie slownikowej z Jisho, kanji
  z kanjiapi.dev; po polsku przez DeepL). "Znam juz" usuwa z listy. Dane w
  `data/cache/lookups.db`.
- **Testy JLPT** (`/testy`) – zadania w formacie czesci 言語知識 egzaminu, 4 odpowiedzi
  do wyboru: 漢字読み (czytanie kanji), 表記 (zapis znakami), 文脈規定 (slowo pasujace
  do luki) i 文法形式の判断 (gramatyka). Test "krotki" (5 pytan z kazdego rodzaju) albo
  "jak na egzaminie" (tyle zadan, ile na prawdziwym tescie danego poziomu).
  - Pytania ukladaja sie za kazdym razem od nowa: slownictwo i zdania (Tatoeba)
    z [OpenJLPT](https://github.com/evanclan/OpenJLPT), gramatyka z punktow w aplikacji.
  - Bledne odpowiedzi to pulapki jak na egzaminie: dluga samogloska, っ, dzwiecznosc
    (せんせい / せんぜい / せんせ), kanji o tym samym czytaniu (会う / 合う).
  - Wynik zapisuje sie w `data/cache/exams.db`: punkty za kazdy rodzaj zadan,
    tlumaczenie zdan, link do Jisho albo do punktu gramatyki z "Dodaj do powtorek".
  - **Zglos pytanie** – gdy pasuje wiecej niz jedna odpowiedz albo zdanie jest dziwne;
    takie pytanie juz nie wroci.
  - **N5: czytanie i sluchanie** (読解, 聴解) – czytanki i nagrania z
    [JLPTSuccess](https://github.com/gauravhq/JLPTSuccess) (oryginalne teksty autorow
    projektu, CC BY-SA 4.0; glosy VOICEVOX). Liczba zadan jak na egzaminie (もんだい1-4
    w sluchaniu), w もんだい3/4 odpowiedzi czyta glos przegladarki; w wyniku transkrypcja.
  - **N4: czytanie i sluchanie** – 10 czytanek i nagrania z JLPTSuccess (JLPT N4 Tutor,
    CC BY 4.0, nagrania z syntezatora gTTS). Nagran jest duzo mniej niz na egzaminie,
    a zepsute (dwie takie same odpowiedzi, odpowiedzi po angielsku) sa pomijane; czytanki
    w wyniku tlumaczone z japonskiego. N3–N1 – w oficjalnych arkuszach.
  - Dane OpenJLPT i JLPTSuccess pobieraja sie przy pierwszym uzyciu do `data/cache/`
    (z ustalonych commitow, nie trafiaja do repozytorium). Bez internetu dziala test
    z samej gramatyki.
- **Slownictwo** (`/jlpt/N5/slowka` ... `/jlpt/N1/slowka`, link na stronie poziomu) –
  slowa z OpenJLPT (N5–N1, razem ok. 8800) stronami po 60: zapis, czytanie, czesc mowy,
  polskie znaczenie i zdanie przykladowe z Tatoeby (tlumaczenie na klikniecie).
  Szukanie po zapisie, czytaniu, romaji (`taberu`), po angielsku albo po polsku
  (przez DeepL: "jesc" -> "eat"); pod wynikami - ile pasuje na innych poziomach. Na zielono
  slowa, ktorych wszystkie kanji znasz z WaniKani. Polskie znaczenia tlumaczy DeepL
  dla ogladanej strony (w tle, potem z cache) - limit schodzi tylko na otwarte strony.
- **Oficjalne arkusze JLPT** (`/testy/oficjalne`) – darmowe arkusze cwiczeniowe
  organizatora egzaminu (公式問題集, tom 1 i 2, N5–N1): zeszyt PDF obok karty odpowiedzi,
  nagrania do sluchania przy kazdym もんだい, wynik liczony z oficjalnym kluczem
  (正答表 czytany z PDF przez `pypdf`). Pliki pobieraja sie z jlpt.jp na zadanie do
  `data/cache/jlpt_official/` – tylko do uzytku wlasnego, nie udostepniaj ich dalej.
- **Postęp** (`/postep`) – panel: poziom WaniKani i dni na nim, prognoza awansu,
  recenzje czekajace, seria dni, tempo z 7 dni, skutecznosc; wykresy etapow SRS
  w czasie, recenzji dziennie i dni na poziom (najechanie pokazuje liczby, pod
  kazdym wykresem jest tabela) oraz podsumowanie powtorek gramatyki.
  Pomiar robi sie sam co 6 h, dopoki dziala `run.py` (albo bot - wspolna baza
  `data/cache/progress.db`), przy otwarciu panelu, gdy ostatni ma ponad godzine,
  mozna tez kliknac **Zmierz teraz**. Historia poziomow pobiera sie z WaniKani od razu.
  Recenzje dziennie: kazdy pomiar zapisuje, ile elementow mialo ostatnia recenzje
  w kazdym z ostatnich 14 dni (z dat statystyk WaniKani), wiec dni bez pomiaru
  tez maja liczby (po dluzszej przerwie - "co najmniej").

## Rozszerzanie bazy gramatyki

Pliki `data/grammar/n5.json`, `n4.json`, ..., `n1.json` to zwykle JSON-y. Format:

```json
{
  "level": "N5",
  "points": [
    {
      "id": "n5-100",
      "title": "~ばかり (only / just)",
      "structure": "Verb-ta + ばかり",
      "meaning": "Krotkie znaczenie",
      "explanation": "Dluzsze wytlumaczenie po polsku, akapity oddzielone\\n\\n.",
      "examples": [
        {"jp": "...", "kana": "...", "pl": "..."}
      ],
      "bunpro_url": "https://bunpro.jp/grammar_points/ばかり"
    }
  ]
}
```

Po zapisaniu pliku wystarczy odswiezyc strone (lub przeladowac aplikacje).
Nie trzeba zadnych baz danych ani kompilacji.

## Import gramatyki z Bunpro

Bunpro jest aplikacja Next.js - kazda strona ma swoje dane w JSON-ie
`<script id="__NEXT_DATA__">`. Importer czyta ten JSON:

- lista `https://bunpro.jp/grammar_points` - tytul, poziom JLPT, znaczenie, lekcja,
- (opcja `--details`) strona punktu - struktura (etykiety po polsku, kolory jak w Bunpro:
  niebieski glowny punkt, pomaranczowe zasady tworzenia, przekreslone koncowki -
  pole `structure_html`; ikonka "i" przy "Konstrukcja" otwiera legende zapisu), objasnienie,
  do 8 zdan przykladowych (furigana rozbita na `jp` + `kana`, z nagraniem), a takze
  szczegoly (czesc mowy, rodzaj, rejestr), uwaga, podobne punkty z opisem roznicy,
  linki do artykulow i strony w podrecznikach (na stronie punktu w aplikacji:
  "Szczegoly", "Uwaga", "Podobne punkty", "Wiecej materialow").

```powershell
python import_grammar.py --levels N5 --limit 5 --no-translate --dry-run   # test
python import_grammar.py --details                                        # wszystko
python import_grammar.py --uzupelnij       # dociaga nowe dane do juz zaimportowanych
```

`--uzupelnij` nie zmienia znaczen, objasnien ani tlumaczen (takze poprawionych
recznie) - tylko dopisuje brakujace dane. Przerwany mozna uruchomic ponownie:
pomija punkty, ktore juz uzupelnil w biezacej wersji (`ENRICH_VERSION` - gdy
dochodzi nowy rodzaj danych, np. kolory struktur, wszystkie punkty przechodza raz jeszcze).
Przed zmianami kopiuje pliki poziomow do `data/grammar/imported/kopie/` (3 ostatnie
kopie na poziom). Struktury maja tez odnosniki do innych punktow
(`/jlpt/bunpro/<slug>` - punkt w aplikacji albo strona Bunpro).

- **Osobny folder:** zaimportowane punkty trafiaja do `data/grammar/imported/`,
  ktory jest w `.gitignore` - tresci Bunpro sa tylko do uzytku wlasnego i nie
  trafiaja do repozytorium. Wlasne punkty w `data/grammar/*.json` zostaja nietkniete.
- **Duplikaty:** gdy Bunpro ma ten sam wzorzec co wlasny punkt (np. は), zostaje
  wlasny opis, a zdania przykladowe z Bunpro sa do niego dokladane.
- **DeepL:** import tlumaczy tylko krotkie znaczenia (~30K znakow dla calosci).
  Objasnienia i zdania tlumacza sie przy pierwszym otwarciu punktu i zostaja
  w cache - placisz tylko za to, co czytasz. Zdania w 1. osobie DeepL tlumaczy
  w formie zenskiej (`TRANSLATION_SPEAKER_GENDER=female`, mozna zmienic na `male`).
- **Jakosc tlumaczen:**
  - Tlumaczenia gramatyki ida przez glosariusz DeepL (`GRAMMAR_GLOSSARY` w
    `grammar_importer.py`): topic -> temat, subject -> podmiot, particle -> partykula itd.
    Glosariusz tworzy sie w DeepL sam przy pierwszym tlumaczeniu, a jego ID zapisuje sie
    w `data/cache/deepl_glossaries.json`. Gdy DeepL go nie przyjmie, tlumaczenie idzie
    bez niego (ostrzezenie w logu).
  - Zdania przykladowe ida do DeepL razem z japonskim oryginalem jako kontekstem.
  - Znaczenia, w ktorych DeepL zostawil angielski, importer tlumaczy drugi raz
    (z objasnieniem w kontekscie), a te, ktore dalej sa po angielsku, wypisuje w logu
    do recznej poprawki.
  - Angielskie linijki struktur tlumaczy przy imporcie z `--details`. Stale naglowki
    ("Examples:", "More common patterns:") tlumaczy slownik przy wyswietlaniu.
  - Recznie poprawione nazwy lekcji mozna trzymac w `data/grammar/imported/lekcje.json`
    (`{"Lekcja 16: ...": "Lekcja 16: ..."}`) - maja pierwszenstwo przed DeepL.

## Translator – jak dziala

Z UI (`/translator`) albo z terminala:

```powershell
python translate_wanikani.py --levels current --dry-run   # podglad aktualnego poziomu
python translate_wanikani.py --levels 1-3
python translate_wanikani.py --usage                      # zuzycie DeepL
```

1. Pobiera **wszystkie subjects** (radikaly, kanji, vocabulary,
   kana_vocabulary) z opcjonalnym filtrem po poziomach.
2. Pobiera istniejace **study_materials** uzytkownika i mapuje je po
   `subject_id`.
3. Pomija elementy wycofane z WaniKani (`hidden_at`) i tlumaczy tylko to, co
   faktycznie zostanie zapisane (np. przy `only_if_empty` nie tlumaczy notatek,
   ktore juz masz). Dla kazdego elementu tlumaczy DeepL-em:
   - listę `meanings` &rarr; `meaning_synonyms` (deduplikacja, max 8 × 64 zn.);
     kazde znaczenie idzie razem z japonskim zapisem (`船: "ship"`), zeby DeepL
     wybral wlasciwy sens ("statek", nie "wysylac"). W kontekscie DeepL dostaje
     tez dwa zdania z zakladki **Context** WaniKani i **porownanie z Jisho**:
     sens ze slownika JMdict z tym samym angielskim slowem (引き分け "draw" ->
     "draw (in competition); tie game", czyli remis, nie rysowanie). Blad Jisho
     nie zatrzymuje tlumaczenia. Strategia synonimow `fix`
     (domyslna) usuwa tylko angielskie resztki, polskie synonimy zostaja,
   - `meaning_mnemonic` + `meaning_hint` &rarr; `meaning_note` (max 500 zn.),
   - `reading_mnemonic` + `reading_hint` &rarr; `reading_note` (max 500 zn.).
   Notatki dostaja w kontekscie polskie znaczenia (nowe albo Twoje z WaniKani),
   zeby mnemonika uzywala tych samych slow. Bez HTML z mnemonik, bez spacji przed
   przecinkiem i powtorzen ("remis lub remis"); za dluga notatka jest ucinana na
   koncu zdania. "Radical" to po polsku **klucz**: tlumacz sam zamienia "radykal"
   (i "rodnik") na "klucz" w tej samej formie ("w tym radykale" -> "w tym kluczu") -
   darmowe konto DeepL ma tylko jeden glosariusz (gramatyka), wiec osobnego dla
   WaniKani nie da sie zalozyc. Zle znaczniki z WaniKani (`<reading>car</kanji>`)
   sa poprawiane przed wyslaniem.
4. DeepL: `tag_handling=xml`, `ignore_tags=ja,reading` – japonski tekst
   w mnemonikach nie jest tlumaczony, a angielskie nazwy w `<radical>`, `<kanji>`,
   `<vocabulary>` juz tak. Po tlumaczeniu znaczniki sa usuwane (notatki WaniKani
   to zwykly tekst).
5. Wynik leci jako `POST /study_materials` (nowy) albo `PUT /study_materials/{id}`.

Cache DeepL zapisuje sie w `data/cache/deepl_cache.json`, a fingerprinty
wpisanych elementow w `data/cache/translator/applied.json`. Drugie uruchomienie
nie marnuje limitu DeepL ani zapytan WaniKani. Na starcie translator pokazuje
zuzycie DeepL i przerywa prace, gdy limit jest wyczerpany.

## Limity i koszty

- **WaniKani**: 60 zapytan/min – aplikacja sama throttle'uje (55 req/min).
- **DeepL Free**: 500 000 znakow / miesiac – jeden komplet mnemonikow to czesto
  kilka tysiecy znakow. Zacznij od jednego poziomu w trybie dry-run. Translator
  WaniKani zatrzymuje sie, gdy zostaje 50 000 znakow (rezerwa na tlumaczenie
  gramatyki, `DEEPL_RESERVE`), a na starcie zadania loguje szacunkowy koszt.
  Strona translatora pokazuje zuzycie; `DEEPL_RESET_DAY` w `.env` (dzien
  odnowienia limitu z deepl.com -> Usage) dodaje date odnowienia do komunikatow.
- **kanjiapi.dev** i **Jisho** – brak limitow oficjalnych, aplikacja
  throttle'uje delikatnie i cache'uje wszystko lokalnie.

## Discord bot motywujacy

Dodatkowy entry point: `python bot.py`.

Bot:

- Co 6 godzin robi snapshot Twojego stanu z WaniKani (poziom, SRS distribution,
  accuracy, liczniki recenzji/lekcji/Guru) do `data/cache/progress.db` (SQLite).
  Komendy (`/status` itd.) tylko czytaja - nie dopisuja snapshotow.
- **Codziennie rano (UTC z `.env`)** wysyla Ci na **DM** plan na dzien:
  ile recenzji do oczyszczenia, ile rekomendowanych lekcji (zaleznie od liczby
  Apprentice), ETA biezacego poziomu, motywacja po polsku z japonskim cytatem.
- **Codziennie wieczorem** wysyla podsumowanie i przypomnienie, jesli zalegle
  recenzje sie nawarstwily.
- Liczy **ETA poziomu** na podstawie SRS stage'ow Twoich kanji – sumuje czasy
  do Guru z 90-percentyla (taki jest prog WaniKani na awans). Bierze pod uwage
  Twoja accuracy i kanji jeszcze zablokowane kluczami.
- Liczy **velocity** z roznic licznikow miedzy snapshotami: recenzje/dzien,
  lekcje/dzien, elementy, ktore doszly do Guru, oraz **streak** - kolejne dni
  z co najmniej jedna recenzja.

### Slash commandy

| Komenda | Co robi |
|---|---|
| `/status` | Aktualny stan: poziom, SRS, ETA, kanji do awansu |
| `/plan dzien` | Plan na dzis (recenzje + lekcje + akcje) |
| `/plan tydzien` | Cele na tydzien |
| `/predict` | Szczegoly predykcji konca poziomu (data, pewnosc, ile zablokowanych) |
| `/stats` | Statystyki ostatnich 7 dni (rec/dzien, accuracy, streak) |
| `/streak` | Twoj aktualny streak |
| `/motivation` | Losowy cytat motywacyjny |
| `/whoami` | Asystent przedstawia sie i pokazuje co umie |

Wszystkie odpowiedzi sa **ephemeral** (widzi je tylko piszacy).

### Imie i osobowosc Twojego asystenta

Asystent ma trzy elementy konfigurowalne w `.env`:

```dotenv
ASSISTANT_NAME=Sensei
ASSISTANT_TITLE=Twoj asystent nauki japonskiego
ASSISTANT_EMOJI=🦊
```

Pojawiaja sie:

- jako stopka kazdej wiadomosci (np. `🦊 Sensei - Twoj asystent nauki japonskiego`),
- w tytule porannego planu (`おはよう! 🦊 Sensei przedstawia plan na 2026-04-30`),
- w wieczornym podsumowaniu,
- w odpowiedziach komend `/streak`, `/motivation`, `/whoami`.

Mozesz wpisac cokolwiek - imie, ksywke, postac z anime. Po zmianie zrestartuj
bota.

Pamietaj, ze **nazwa wlasciwa bota** (ta widoczna na liscie znajomych Discord
i w awatarach) ustawia sie raz na zawsze w **Discord Developer Portal &rarr;
Bot &rarr; Username**. Mozesz tam tez wgrac avatar.

### Setup Discord (krok po kroku)

1. **Stworz aplikacje na Discordzie**:
   - <https://discord.com/developers/applications> &rarr; **New Application**.
   - Nazwa np. `WaniKani Sensei`.
2. **Stworz bota**:
   - W aplikacji **Bot** &rarr; **Add Bot**.
   - Skopiuj **token** (pojawia sie raz – zapisz!).
   - Wlacz **Message Content Intent** nie jest potrzebny, bo uzywamy tylko
     slash commands. Mozna pozostawic wylaczone.
3. **Zaproszenie bota na serwer (opcjonalne)**:
   - **OAuth2 &rarr; URL Generator**.
   - Scopes: `bot` + `applications.commands`.
   - Permissions: `Send Messages`, `Use Slash Commands`.
   - Wklej wygenerowany URL w przegladarke i zaproś bota na swoj serwer.
   - Bez serwera tez zadzialaja – DM-y i tak dziala (aplikacja musi tylko
     istniec).
4. **Twoj Discord User ID**:
   - Discord &rarr; **Settings &rarr; Advanced** &rarr; włacz **Developer Mode**.
   - Klik prawym na Twoj awatar &rarr; **Copy User ID**.
   - Bot pisze na to konto i tylko z niego przyjmuje komendy.
5. **`.env`**:

   ```dotenv
   WANIKANI_API_TOKEN=...
   DISCORD_BOT_TOKEN=...
   DISCORD_USER_ID=123456789012345678
   # Opcjonalnie:
   DISCORD_GUILD_ID=987654321098765432   # rejestracja slashy szybsza
   DAILY_MORNING_HOUR_UTC=7              # Polska 9:00 zima / 9:00 lato
   DAILY_EVENING_HOUR_UTC=18             # Polska 20:00 lato
   ```

6. **Uruchom**:

   ```powershell
   python bot.py
   ```

   W konsoli zobaczysz `Zalogowano jako WaniKani Sensei...` i informacje o
   synchronizacji slash commands. Pierwszy snapshot zlapie sie zaraz po starcie.

### Predykcja konca poziomu - jak to liczy

Dla kazdego kanji w Twoim aktualnym poziomie (lista z `subjects`, bo kanji
zablokowane nie maja jeszcze assignmentu):

1. Sprawdza `srs_stage` i `available_at` (kiedy nastepna recenzja).
2. Liczy czas do Guru (stage 5): czekanie do najblizszej recenzji + interwaly
   kolejnych etapow:
   - Apprentice 1 → 2: 4h
   - Apprentice 2 → 3: 8h
   - Apprentice 3 → 4: 23h
   - Apprentice 4 → Guru 1: 47h
   (poziomy 1-2 maja przyspieszone interwaly: 2h / 4h / 8h / 23h).
3. Kanji zablokowane: czas do Guru najwolniejszego klucza skladowego
   + pelna sciezka Apprentice.
4. Jesli accuracy `< 100%` – dzieli oczekiwany czas przez accuracy
   (srednia skutecznosci znaczen i czytan).
5. Sortuje kanji po czasie i bierze 90 percentyl – tyle WaniKani potrzebuje
   na awans poziomu.

Pewnosc predykcji:

- **high** – malo zablokowanych radikali, accuracy ≥ 80%
- **medium** – accuracy < 80%
- **low** – wiecej niz 30% kanji jest jeszcze zablokowanych

## Co dorobic / pomysly

Aktualny plan z priorytetami: [PLAN.md](PLAN.md).

- Pelne listy slownictwa per JLPT (Jisho ma tag `#jlpt-nX`).
- Tryb fiszek (SRS) na bazie gramatyki + kanji.
- Eksport gramatyki do Anki / CSV.

## Licencja danych

- Gramatyka w `data/grammar/*.json` – wlasna kompilacja edukacyjna.
- Kanji – kanjiapi.dev (licencja Apache-2.0).
- Slowa / przyklady – Jisho.org (na ich warunkach API).
- WaniKani – wlasnosc Tofugu (uzywamy oficjalnego API).
- DeepL – tlumaczenia maszynowe (na warunkach DeepL).
- Testy JLPT – slownictwo i zdania z [OpenJLPT](https://github.com/evanclan/OpenJLPT)
  (CC BY-SA 4.0), ktore korzysta z JMdict i KANJIDIC2 (EDRDG), list JLPT Jonathana
  Wallera i zdan z Tatoeby (CC BY 2.0 FR). Dane pobieraja sie lokalnie, a strony testow
  pokazuja to przypisanie autorstwa.
- Czytanki i nagrania N5 – [JLPTSuccess](https://github.com/gauravhq/JLPTSuccess)
  (tresci CC BY-SA 4.0); nagrania wygenerowane glosami VOICEVOX (postacie podane przy
  tescie, np. VOICEVOX:春日部つむぎ).
- Czytanki i nagrania N4 – JLPTSuccess, "JLPT N4 Tutor" (tresci CC BY 4.0); nagrania
  z syntezatora mowy gTTS.
- Listy slowek – OpenJLPT (jak wyzej, CC BY-SA 4.0); polskie znaczenia z DeepL.
- Oficjalne arkusze – © The Japan Foundation / Japan Educational Exchanges and Services
  (jlpt.jp); aplikacja tylko pobiera je na Twoj komputer do wlasnej nauki.
