// "Sprawdzam WaniKani…": pomiar idzie w tle - gdy się skończy, odświeża stronę (z nowymi liczbami).
(function () {
  const el = document.querySelector("[data-measuring-url]");
  if (!el) return;
  (function poll() {
    setTimeout(async () => {
      try {
        const state = await (await fetch(el.dataset.measuringUrl)).json();
        if (!state.running) { location.reload(); return; }
      } catch (e) { /* spróbuj ponownie */ }
      poll();
    }, 2000);
  })();
})();
