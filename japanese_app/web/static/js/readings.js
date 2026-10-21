// Czytania kanji (ruby.wk-kanji): kliknięcie lub Enter/spacja pokazuje/chowa;
// przycisk #toggle-readings pokazuje/chowa wszystkie naraz.
function toggleReading(ruby) {
  ruby.classList.toggle('show');
  ruby.setAttribute('aria-pressed', ruby.classList.contains('show'));
}
document.querySelectorAll('ruby.wk-kanji').forEach((ruby) => {
  ruby.addEventListener('click', () => toggleReading(ruby));
  ruby.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      toggleReading(ruby);
    }
  });
});
const toggleAll = document.getElementById('toggle-readings');
if (toggleAll) {
  toggleAll.addEventListener('click', () => {
    const rubies = document.querySelectorAll('ruby.wk-kanji');
    const showAll = [...rubies].some((r) => !r.classList.contains('show'));
    rubies.forEach((r) => {
      r.classList.toggle('show', showAll);
      r.setAttribute('aria-pressed', showAll);
    });
    toggleAll.textContent = showAll ? 'Schowaj wszystkie' : 'Pokaż wszystkie';
  });
}
