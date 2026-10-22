// Doładowanie w tle: serwer pokazał część strony tylko z cache (bez czekania na DeepL,
// Jisho, kanjiapi) i oznaczył ją data-deferred="<adres pełnej wersji>". Pobieramy pełną
// stronę i podmieniamy element o tym samym id. Kliknięcia (readings.js) działają dalej,
// bo są podpięte do całego dokumentu.
document.querySelectorAll('[data-deferred]').forEach(async (el) => {
  try {
    const resp = await fetch(el.dataset.deferred);
    if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
    const fresh = new DOMParser().parseFromString(await resp.text(), 'text/html').getElementById(el.id);
    if (!fresh) throw new Error('brak fragmentu');
    el.replaceWith(document.importNode(fresh, true));
  } catch (e) {
    el.querySelectorAll('[data-deferred-status]').forEach((status) => {
      status.textContent = 'Nie udało się doładować - odśwież stronę, żeby spróbować jeszcze raz.';
    });
  }
});
