// Czytania kanji (ruby.wk-kanji): kliknięcie lub Enter/spacja pokazuje/chowa;
// przycisk #toggle-readings pokazuje/chowa wszystkie naraz.
// Pojedyncze kanji bez furigany (.kanji-lookup): kliknięcie otwiera okienko z czytaniami
// i znaczeniem. Każde podejrzane czytanie trafia na listę "Sprawdzone znaki" (strona główna).
const LOOKUP_URL = document.body.dataset.lookupUrl;
const KANJI_URL = document.body.dataset.kanjiUrl || '';

function recordLookup(payload) {
  if (!LOOKUP_URL) return Promise.reject(new Error('no lookup url'));
  return fetch(LOOKUP_URL, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
}

function rubyBase(ruby) {
  return [...ruby.childNodes].filter((n) => n.nodeName !== 'RT').map((n) => n.textContent).join('').trim();
}

function toggleReading(ruby) {
  const shown = ruby.classList.toggle('show');
  ruby.setAttribute('aria-pressed', shown);
  if (shown && !ruby.dataset.recorded) {
    ruby.dataset.recorded = '1';
    const rt = ruby.querySelector('rt');
    recordLookup({ kind: 'word', text: rubyBase(ruby), reading: rt ? rt.textContent : '' }).catch(() => {});
  }
}

function toggleAllReadings(button) {
  const rubies = document.querySelectorAll('ruby.wk-kanji');
  const showAll = [...rubies].some((r) => !r.classList.contains('show'));
  rubies.forEach((r) => {
    r.classList.toggle('show', showAll);
    r.setAttribute('aria-pressed', showAll);
  });
  button.textContent = showAll ? 'Schowaj wszystkie' : 'Pokaż wszystkie';
}

// --- okienko z czytaniem pojedynczego kanji ---
let kanjiPop = null;
function closeKanjiPop() {
  if (kanjiPop) kanjiPop.remove();
  kanjiPop = null;
}
function line(label, value) {
  const row = document.createElement('div');
  row.className = 'kanji-pop-row';
  const l = document.createElement('span');
  l.className = 'kanji-pop-label';
  l.textContent = label;
  const v = document.createElement('span');
  v.textContent = value || '–';
  row.append(l, v);
  return row;
}
async function showKanji(span) {
  closeKanjiPop();
  const ch = span.textContent.trim();
  const pop = document.createElement('div');
  pop.className = 'kanji-pop';
  pop.setAttribute('role', 'dialog');
  pop.setAttribute('aria-label', `Kanji ${ch}`);
  const big = document.createElement('div');
  big.className = 'kanji-pop-char font-jp';
  big.textContent = ch;
  const body = document.createElement('div');
  body.className = 'kanji-pop-body';
  body.textContent = 'Sprawdzam…';
  pop.append(big, body);
  document.body.appendChild(pop);
  kanjiPop = pop;
  const rect = span.getBoundingClientRect();
  const left = Math.min(window.scrollX + rect.left, window.scrollX + document.documentElement.clientWidth - pop.offsetWidth - 8);
  pop.style.left = `${Math.max(8, left)}px`;
  pop.style.top = `${window.scrollY + rect.bottom + 6}px`;
  try {
    const data = await (await recordLookup({ kind: 'kanji', text: ch })).json();
    if (kanjiPop !== pop) return;
    body.replaceChildren(
      line('on', (data.on || []).join('、')),
      line('kun', (data.kun || []).join('、')),
      line('znaczenie', data.meaning),
    );
    if (KANJI_URL) {
      const more = document.createElement('a');
      more.href = KANJI_URL.replace(/X$/, encodeURIComponent(ch));
      more.className = 'kanji-pop-more';
      more.textContent = 'Więcej o znaku →';
      body.append(more);
    }
  } catch (e) {
    body.textContent = 'Nie udało się pobrać czytania.';
  }
}
// Zdarzenia na całym dokumencie (nie na pojedynczych znakach) - działają też w treści
// doładowanej później (deferred.js podmienia fragmenty strony).
document.addEventListener('click', (event) => {
  const lookup = event.target.closest('.kanji-lookup');
  if (lookup) {
    showKanji(lookup);
    return;
  }
  if (kanjiPop && !kanjiPop.contains(event.target)) closeKanjiPop();
  const ruby = event.target.closest('ruby.wk-kanji');
  if (ruby) toggleReading(ruby);
  const toggleAll = event.target.closest('#toggle-readings');
  if (toggleAll) toggleAllReadings(toggleAll);
});
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape') {
    closeKanjiPop();
    return;
  }
  if ((event.key !== 'Enter' && event.key !== ' ') || !event.target.closest) return;
  const lookup = event.target.closest('.kanji-lookup');
  const ruby = event.target.closest('ruby.wk-kanji');
  if (lookup) {
    event.preventDefault();
    showKanji(lookup);
  } else if (ruby) {
    event.preventDefault();
    toggleReading(ruby);
  }
});
