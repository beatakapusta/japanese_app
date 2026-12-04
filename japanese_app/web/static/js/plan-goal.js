// Formularz celu w "Moim planie": kalendarz terminu egzaminu (terminy JLPT - pierwsza niedziela
// lipca i grudnia - na różowo), skróty terminów, poziom celu nie może być "zaliczony", "Anuluj".
// Bez JavaScriptu formularz działa jako zwykłe radio, checkboxy i pole daty.
(function () {
  const form = document.getElementById("goal-form");
  if (!form) return;

  // --- poziom celu nie może być jednocześnie zaliczony ---
  function syncDone() {
    const target = form.querySelector('input[name="target"]:checked');
    form.querySelectorAll('input[name="done"]').forEach((box) => {
      const isTarget = target && box.value === target.value;
      if (isTarget) box.checked = false;
      box.disabled = isTarget;
    });
  }
  form.querySelectorAll('input[name="target"]').forEach((radio) => radio.addEventListener("change", syncDone));
  syncDone();

  // "Anuluj": cofa zmiany w formularzu (także datę z kalendarza) i zwija go.
  let resetCalendar = () => {};
  const cancel = form.querySelector("[data-close-goal]");
  if (cancel) {
    cancel.addEventListener("click", () => {
      form.reset();
      syncDone();
      resetCalendar();
      const details = form.closest("details");
      if (details) details.open = false;
    });
  }

  // --- kalendarz ---
  const input = document.getElementById("exam-date");
  const box = document.getElementById("exam-calendar");
  if (!input || !box) return;

  const MONTHS = ["Styczeń", "Luty", "Marzec", "Kwiecień", "Maj", "Czerwiec",
                  "Lipiec", "Sierpień", "Wrzesień", "Październik", "Listopad", "Grudzień"];
  const WEEKDAYS = ["Pn", "Wt", "Śr", "Cz", "Pt", "So", "Nd"];
  const examDays = new Set((input.dataset.examDates || "").split(",").filter(Boolean));
  const min = input.min; // dzisiaj
  const shortcuts = document.querySelectorAll("[data-exam-date]");
  const pad = (n) => String(n).padStart(2, "0");
  const iso = (y, m, d) => `${y}-${pad(m + 1)}-${pad(d)}`;
  const monthOf = (value) => {
    const [y, m] = value.split("-").map(Number);
    return new Date(y, m - 1, 1);
  };

  const initialDate = input.value;
  let view = monthOf(input.value || min);
  input.type = "hidden"; // ukryte pole: wartość ustawia kalendarz (reset() jej nie cofa)
  box.classList.remove("hidden");

  function dayClass(value) {
    const base = "w-9 h-9 mx-auto rounded-full flex items-center justify-center transition";
    if (value === input.value) return `${base} bg-sakura-600 text-white font-semibold shadow`;
    if (value < min) return `${base} text-slate-300 cursor-not-allowed`;
    if (examDays.has(value)) return `${base} bg-sakura-100 text-sakura-700 font-semibold ring-1 ring-sakura-300 hover:bg-sakura-200`;
    if (value === min) return `${base} text-slate-800 font-semibold ring-1 ring-slate-300 hover:bg-slate-100`;
    return `${base} text-slate-700 hover:bg-slate-100`;
  }

  function render() {
    const y = view.getFullYear();
    const m = view.getMonth();
    const offset = (new Date(y, m, 1).getDay() + 6) % 7; // poniedziałek = 0
    const days = new Date(y, m + 1, 0).getDate();
    const canGoBack = iso(y, m, 1) > min.slice(0, 8) + "01";
    let html = `
      <div class="flex items-center justify-between mb-2">
        <button type="button" data-nav="-1" class="w-8 h-8 rounded-full hover:bg-slate-100 text-slate-600 text-lg disabled:opacity-30"
                aria-label="Poprzedni miesiąc" ${canGoBack ? "" : "disabled"}>&lsaquo;</button>
        <span class="font-semibold text-slate-700">${MONTHS[m]} ${y}</span>
        <button type="button" data-nav="1" class="w-8 h-8 rounded-full hover:bg-slate-100 text-slate-600 text-lg"
                aria-label="Następny miesiąc">&rsaquo;</button>
      </div>
      <div class="grid grid-cols-7 gap-1 text-center text-sm">`;
    html += WEEKDAYS.map((d) => `<span class="text-xs text-slate-400 pb-1">${d}</span>`).join("");
    html += "<span></span>".repeat(offset);
    for (let d = 1; d <= days; d++) {
      const value = iso(y, m, d);
      const exam = examDays.has(value);
      const label = `${d} ${MONTHS[m].toLowerCase()} ${y}${exam ? " - termin JLPT" : ""}${value === min ? " - dziś" : ""}`;
      html += `<button type="button" data-day="${value}" class="${dayClass(value)}" aria-label="${label}"
                 ${exam ? 'title="Termin JLPT"' : ""} aria-pressed="${value === input.value}"
                 ${value < min ? "disabled" : ""}>${d}</button>`;
    }
    html += "</div>";
    if (input.value) {
      const [yy, mm, dd] = input.value.split("-").map(Number);
      html += `<p class="text-sm text-slate-600 mt-3">Wybrany termin: <strong>${dd}.${pad(mm)}.${yy}</strong>
                 <button type="button" data-clear class="ml-2 text-xs text-slate-500 hover:underline">usuń datę</button></p>`;
    } else {
      html += '<p class="text-sm text-slate-500 mt-3">Kliknij dzień albo termin poniżej.</p>';
    }
    box.innerHTML = html;
    shortcuts.forEach((button) => {
      const active = button.dataset.examDate === input.value;
      button.classList.toggle("bg-sakura-100", active);
      button.classList.toggle("border-sakura-500", active);
      button.setAttribute("aria-pressed", String(active));
    });
  }

  function select(value) {
    input.value = value;
    view = monthOf(value);
    render();
  }

  box.addEventListener("click", (event) => {
    const nav = event.target.closest("[data-nav]");
    if (nav && !nav.disabled) {
      view = new Date(view.getFullYear(), view.getMonth() + Number(nav.dataset.nav), 1);
      render();
      return;
    }
    const day = event.target.closest("[data-day]");
    if (day && !day.disabled) select(day.dataset.day);
    if (event.target.closest("[data-clear]")) {
      input.value = "";
      render();
    }
  });

  shortcuts.forEach((button) => button.addEventListener("click", () => select(button.dataset.examDate)));
  resetCalendar = () => (initialDate ? select(initialDate) : ((input.value = ""), render()));

  render();
})();
