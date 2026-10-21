// Wykresy panelu postępu: kolumny (jedna seria) i kolumny warstwowe (etapy SRS).
// Dane w atrybucie data-chart (JSON), rodzaj w data-kind="columns" | "stacked".
// Najechanie (albo Tab) na kolumnę pokazuje podpowiedź z wartościami.
(function () {
  const SVG = 'http://www.w3.org/2000/svg';
  const HEIGHT = 220;
  const M = { top: 10, right: 8, bottom: 24, left: 40 };
  const GAP = 2; // odstęp między warstwami - kolor tła
  const RADIUS = 4;
  const GRID = '#e2e8f0';
  const MUTED = '#64748b';

  const fmt = (v) => (Math.round(v * 10) / 10).toLocaleString('pl-PL');

  function niceMax(max) {
    if (max <= 0) return 4;
    const step0 = max / 4;
    const mag = 10 ** Math.floor(Math.log10(step0));
    const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= step0);
    return step * 4;
  }

  function el(name, attrs, parent) {
    const node = document.createElementNS(SVG, name);
    Object.entries(attrs).forEach(([k, v]) => node.setAttribute(k, v));
    if (parent) parent.appendChild(node);
    return node;
  }

  // Prostokąt z zaokrągloną górą - koniec kolumny; dół przy osi zostaje prosty.
  function topRounded(x, y, w, h) {
    const r = Math.min(RADIUS, h, w / 2);
    return `M${x},${y + h}V${y + r}Q${x},${y} ${x + r},${y}H${x + w - r}Q${x + w},${y} ${x + w},${y + r}V${y + h}Z`;
  }

  function render(box) {
    const data = JSON.parse(box.dataset.chart);
    const stacked = box.dataset.kind === 'stacked';
    const unit = box.dataset.unit || '';
    const series = stacked
      ? data.series
      : [{ label: unit, values: data.values, colors: data.colors, color: data.color }];
    const n = data.labels.length;
    const totals = data.labels.map((_, i) => series.reduce((sum, s) => sum + (s.values[i] || 0), 0));

    box.innerHTML = '';
    const width = box.clientWidth;
    const plotW = width - M.left - M.right;
    const plotH = HEIGHT - M.top - M.bottom;
    const yMax = niceMax(Math.max(...totals, 0));
    const y = (v) => M.top + plotH - (v / yMax) * plotH;
    const band = plotW / n;
    const barW = Math.max(2, Math.min(24, band * 0.7));

    const svg = el('svg', { width, height: HEIGHT, role: 'img', 'aria-label': box.dataset.title || '' }, box);

    for (let t = 0; t <= 4; t++) {
      const v = (yMax / 4) * t;
      el('line', { x1: M.left, x2: width - M.right, y1: y(v), y2: y(v), stroke: GRID, 'stroke-width': 1 }, svg);
      el('text', { x: M.left - 6, y: y(v) + 4, 'text-anchor': 'end', 'font-size': 11, fill: MUTED }, svg)
        .textContent = fmt(v);
    }

    const every = Math.max(1, Math.ceil(n / Math.max(1, plotW / 46)));
    const bars = [];
    data.labels.forEach((label, i) => {
      const cx = M.left + band * i + band / 2;
      const x = cx - barW / 2;
      const g = el('g', {}, svg);
      let base = 0;
      const topIndex = series.map((s) => s.values[i] || 0).findLastIndex((v) => v > 0);
      series.forEach((s, si) => {
        const v = s.values[i] || 0;
        if (v <= 0) return;
        const yTop = y(base + v);
        const h = y(base) - yTop - (si === topIndex ? 0 : GAP);
        const fill = (s.colors && s.colors[i]) || s.color;
        if (si === topIndex) el('path', { d: topRounded(x, yTop, barW, Math.max(0, h)), fill }, g);
        else el('rect', { x, y: yTop + GAP, width: barW, height: Math.max(0, h), fill }, g);
        base += v;
      });
      bars.push(g);
      if ((n - 1 - i) % every === 0) { // od końca - ostatni dzień zawsze podpisany
        el('text', { x: cx, y: HEIGHT - 6, 'text-anchor': 'middle', 'font-size': 11, fill: MUTED }, svg)
          .textContent = label;
      }
    });

    // Strefy najechania - cała szerokość kolumny i cała wysokość, większe niż sam słupek.
    const tip = document.createElement('div');
    tip.className = 'chart-tip';
    tip.hidden = true;
    box.appendChild(tip);

    data.labels.forEach((label, i) => {
      const hit = el('rect', {
        x: M.left + band * i, y: M.top, width: band, height: plotH,
        fill: 'transparent', tabindex: 0,
      }, svg);
      const show = () => {
        bars.forEach((b, j) => b.setAttribute('opacity', j === i ? 1 : 0.45));
        const title = (data.titles && data.titles[i]) || label;
        const missing = series.every((s) => s.values[i] == null);
        let rows = '';
        if (missing) {
          rows = '<div class="chart-tip-note">brak pomiaru tego dnia</div>';
        } else if (stacked) {
          [...series].reverse().forEach((s) => {
            rows += `<div class="chart-tip-row"><span class="chart-tip-swatch" style="background:${s.color}"></span>`
              + `<span>${s.label}</span><span class="chart-tip-value">${fmt(s.values[i] || 0)}</span></div>`;
          });
          rows += `<div class="chart-tip-row chart-tip-total"><span></span><span>Razem</span>`
            + `<span class="chart-tip-value">${fmt(totals[i])}</span></div>`;
        } else {
          rows = `<div class="chart-tip-main">${fmt(totals[i])} ${unit}</div>`;
        }
        const note = !missing && data.notes && data.notes[i];
        tip.innerHTML = `<div class="chart-tip-title">${title}</div>${rows}`
          + (note ? `<div class="chart-tip-note">${note}</div>` : '');
        tip.hidden = false;
        const cx = M.left + band * i + band / 2;
        const left = Math.min(Math.max(0, cx - tip.offsetWidth / 2), width - tip.offsetWidth);
        tip.style.left = `${left}px`;
        tip.style.top = `${Math.max(0, y(totals[i]) - tip.offsetHeight - 8)}px`;
      };
      const hide = () => {
        tip.hidden = true;
        bars.forEach((b) => b.setAttribute('opacity', 1));
      };
      hit.addEventListener('mouseenter', show);
      hit.addEventListener('focus', show);
      hit.addEventListener('mouseleave', hide);
      hit.addEventListener('blur', hide);
    });
  }

  const boxes = document.querySelectorAll('[data-chart]');
  const renderAll = () => boxes.forEach(render);
  renderAll();
  let timer;
  window.addEventListener('resize', () => {
    clearTimeout(timer);
    timer = setTimeout(renderAll, 150);
  });
})();
