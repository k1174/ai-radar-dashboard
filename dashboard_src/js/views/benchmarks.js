/* View 4: Benchmarks — Suite Switcher, Efficiency Frontier SVG, Sortable Table. */
function renderBenchmarks() {
  const root = document.getElementById('bench-root');
  if (!root) return;
  const keys = Object.keys(BENCH_SUITES);
  if (!keys.length) {
    root.innerHTML = '<div class="empty-state">No benchmark suites available.</div>';
    return;
  }
  const suiteKey = BENCH_SUITES[APP_STATE.bench.suite] ? APP_STATE.bench.suite : keys[0];
  APP_STATE.bench.suite = suiteKey;
  const suite = BENCH_SUITES[suiteKey];
  const rawItems = Array.isArray(suite.items) ? suite.items : [];
  const hasCost = !!suite.hasCost;

  const sorted = rawItems.slice().sort((a, b) => {
    const k = APP_STATE.bench.sortKey;
    const dir = APP_STATE.bench.sortDir === 'asc' ? 1 : -1;
    if (k === 'model' || k === 'harness') {
      return String(a[k] || '').localeCompare(String(b[k] || '')) * dir;
    }
    const va = k === 'value' ? ((a.costK || 0) > 0 ? (a.score || 0) / a.costK : 0) : (Number(a[k]) || 0);
    const vb = k === 'value' ? ((b.costK || 0) > 0 ? (b.score || 0) / b.costK : 0) : (Number(b[k]) || 0);
    return (va - vb) * dir;
  });

  const topScore = rawItems.slice().sort((a, b) => (b.score || 0) - (a.score || 0))[0];
  const withCost = rawItems.filter(i => Number(i.costK) > 0);
  const bestValue = withCost.slice().sort((a, b) => ((b.score || 0) / b.costK) - ((a.score || 0) / a.costK))[0];
  const lowestCost = withCost.slice().sort((a, b) => Number(a.costK) - Number(b.costK))[0];

  if (!rawItems.some(i => i.model === APP_STATE.bench.selectedModel)) {
    APP_STATE.bench.selectedModel = topScore ? topScore.model : '';
  }
  const selModel = APP_STATE.bench.selectedModel;

  let html = '<div style="display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;">' +
    '<div class="segmented" role="group" aria-label="Benchmark suite switcher">' +
      keys.map(k => '<button type="button" class="seg-btn pressable b-suite' + (k === suiteKey ? ' active' : '') + '" data-suite="' + esc(k) + '">' + esc(BENCH_SUITES[k].label || k) + '</button>').join('') +
    '</div>' +
    (hasCost ? '<div class="segmented" role="group" aria-label="Cost axis scale">' +
      '<button type="button" class="seg-btn pressable b-mode' + (APP_STATE.bench.mode === 'linear' ? ' active' : '') + '" data-mode="linear">Linear $</button>' +
      '<button type="button" class="seg-btn pressable b-mode' + (APP_STATE.bench.mode === 'log' ? ' active' : '') + '" data-mode="log">Log $</button>' +
    '</div>' : '') +
  '</div>';

  // 3-stat Decision Takeaway Strip
  html += '<div class="bench-takeaways">' +
    (topScore ? '<div class="card takeaway-card"><div class="kv-lbl">Top Score</div><div class="takeaway-val">' + esc(String(topScore.model).split(' (')[0]) + '</div><div class="takeaway-sub tabular">' + esc(topScore.score + (suite.unit || '')) + '</div></div>' : '') +
    (hasCost && bestValue ? '<div class="card takeaway-card"><div class="kv-lbl">Best Value</div><div class="takeaway-val stat-ok">' + esc(String(bestValue.model).split(' (')[0]) + '</div><div class="takeaway-sub tabular">' + ((bestValue.score || 0) / bestValue.costK).toFixed(1) + ' pts/$1k</div></div>' : '') +
    (hasCost && lowestCost ? '<div class="card takeaway-card"><div class="kv-lbl">Lowest Cost</div><div class="takeaway-val">' + esc(String(lowestCost.model).split(' (')[0]) + '</div><div class="takeaway-sub tabular">$' + Number(lowestCost.costK).toFixed(1) + 'k · ' + esc(lowestCost.score + (suite.unit || '')) + '</div></div>' : '') +
  '</div>';

  html += '<div class="bench-grid">';

  // Left: SVG chart
  html += '<div class="card panel-pad"><div class="panel-head"><div>' +
    '<h2 class="panel-title">' + esc(suite.title || suite.label) + '</h2>' +
    '<div class="muted-text text-xs">' + esc(suite.subtitle || '') + ' · Click any dot or row to sync</div>' +
  '</div></div><div class="bench-svg-host">' + buildBenchSvg(rawItems, suite, selModel) + '</div></div>';

  // Right: Sortable comparison table
  html += '<div class="card panel-pad"><div class="panel-head"><h2 class="panel-title">Leaderboard (' + sorted.length + ')</h2>' +
    '<span class="muted-text text-xs">Click header to sort</span></div>' +
    '<div class="table-wrap"><table class="data-table"><thead><tr>' +
      '<th class="sortable b-sort" data-sk="model">Model</th>' +
      '<th class="sortable b-sort" data-sk="harness">Harness</th>' +
      '<th class="sortable b-sort" data-sk="score">Score</th>' +
      (hasCost ? '<th class="sortable b-sort" data-sk="costK">Cost</th><th class="sortable b-sort" data-sk="value">Pts/$1k</th>' : '') +
    '</tr></thead><tbody>' +
    sorted.map(it => {
      const valRatio = hasCost && it.costK > 0 ? (it.score / it.costK).toFixed(1) : '—';
      const isAct = it.model === selModel;
      return '<tr class="b-row' + (isAct ? ' bench-row-active' : '') + '" data-model="' + esc(it.model) + '" style="cursor:pointer;">' +
        '<td><strong>' + esc(it.model) + '</strong>' + (it.date ? '<div class="muted-text text-xs">' + esc(formatShortDate(it.date)) + '</div>' : '') + '</td>' +
        '<td class="muted-text">' + esc(it.harness || '—') + '</td>' +
        '<td class="tabular"><strong>' + esc(it.score + (suite.unit || '')) + '</strong>' + (it.err ? '<div class="muted-text text-xs">+/-' + esc(it.err) + '</div>' : '') + '</td>' +
        (hasCost ? '<td class="tabular">' + (it.costK != null ? '$' + Number(it.costK).toFixed(1) + 'k' : '—') + '</td><td class="tabular">' + esc(valRatio) + '</td>' : '') +
      '</tr>';
    }).join('') +
    '</tbody></table></div></div>';

  html += '</div>';
  root.innerHTML = html;

  root.querySelectorAll('.b-suite').forEach(b => b.addEventListener('click', () => { APP_STATE.bench.suite = b.dataset.suite; renderBenchmarks(); }));
  root.querySelectorAll('.b-mode').forEach(b => b.addEventListener('click', () => { APP_STATE.bench.mode = b.dataset.mode; renderBenchmarks(); }));
  root.querySelectorAll('.b-row, .b-dot').forEach(el => el.addEventListener('click', () => {
    APP_STATE.bench.selectedModel = el.dataset.model || '';
    renderBenchmarks();
  }));
  root.querySelectorAll('.b-sort').forEach(th => th.addEventListener('click', () => {
    const sk = th.dataset.sk;
    if (APP_STATE.bench.sortKey === sk) {
      APP_STATE.bench.sortDir = APP_STATE.bench.sortDir === 'desc' ? 'asc' : 'desc';
    } else {
      APP_STATE.bench.sortKey = sk;
      APP_STATE.bench.sortDir = sk === 'model' || sk === 'harness' ? 'asc' : 'desc';
    }
    renderBenchmarks();
  }));
}

function buildBenchSvg(items, suite, selModel) {
  if (!items.length) return '';
  const w = 540;
  const h = 320;
  const padL = 48;
  const padR = 24;
  const padT = 22;
  const padB = 42;
  const minS = suite.minScore != null ? Number(suite.minScore) : Math.floor(Math.min.apply(null, items.map(i => i.score)) - 5);
  const maxS = suite.maxScore != null ? Number(suite.maxScore) : Math.ceil(Math.max.apply(null, items.map(i => i.score)) + 5);
  const unit = suite.unit || '';

  if (!suite.hasCost) {
    const rowH = Math.max(24, Math.min(34, (h - padT - padB) / items.length));
    const vh = padT + padB + rowH * items.length;
    let svg = '<svg viewBox="0 0 ' + w + ' ' + vh + '" role="img" aria-label="' + esc(suite.label) + ' bar chart">';
    items.slice().sort((a, b) => b.score - a.score).forEach((it, idx) => {
      const y = padT + idx * rowH;
      const bw = Math.max(6, ((it.score - minS) / Math.max(1, maxS - minS)) * (w - 220));
      const isSel = it.model === selModel;
      svg += '<g class="b-dot" data-model="' + esc(it.model) + '" style="cursor:pointer;">' +
        '<text x="10" y="' + (y + 16) + '" fill="var(--fg)" font-size="12" font-weight="' + (isSel ? '700' : '500') + '">' + esc(String(it.model).slice(0, 22)) + '</text>' +
        '<rect x="165" y="' + (y + 5) + '" width="' + bw.toFixed(1) + '" height="14" rx="4" fill="' + (isSel ? 'var(--ok)' : 'var(--accent)') + '"/>' +
        '<text x="' + (171 + bw).toFixed(1) + '" y="' + (y + 16) + '" fill="var(--muted)" font-size="12">' + esc(it.score + unit) + '</text></g>';
    });
    return svg + '</svg>';
  }

  const costs = items.map(i => Math.max(0.1, Number(i.costK) || 0.1));
  const useLog = APP_STATE.bench.mode === 'log';
  const mapXRaw = v => useLog ? Math.log10(Math.max(0.1, v)) : v;
  const xMin = Math.min.apply(null, costs.map(mapXRaw));
  const xMax = Math.max.apply(null, costs.map(mapXRaw));
  const toX = v => padL + ((mapXRaw(v) - xMin) / Math.max(0.01, xMax - xMin)) * (w - padL - padR);
  const toY = s => h - padB - ((s - minS) / Math.max(1, maxS - minS)) * (h - padT - padB);

  let svg = '<svg viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="Efficiency scatter plot">';
  for (let i = 0; i <= 4; i++) {
    const sVal = minS + (i / 4) * (maxS - minS);
    const y = toY(sVal);
    svg += '<line x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (w - padR) + '" y2="' + y.toFixed(1) + '" stroke="var(--border)" stroke-width="1"/>';
    svg += '<text x="' + (padL - 8) + '" y="' + (y + 4).toFixed(1) + '" text-anchor="end" fill="var(--muted)" font-size="12">' + Math.round(sVal) + esc(unit) + '</text>';
  }
  svg += '<text x="' + ((padL + w - padR) / 2) + '" y="' + (h - 10) + '" text-anchor="middle" fill="var(--muted)" font-size="12">Cost ($k, ' + (useLog ? 'log scale' : 'linear') + ' — left is cheaper)</text>';

  const placed = [];
  items.slice().sort((a, b) => b.score - a.score).forEach((it, idx) => {
    const x = toX(it.costK != null ? it.costK : 1);
    const y = toY(it.score);
    const color = ['var(--c1)', 'var(--c2)', 'var(--c3)', 'var(--c5)', 'var(--c4)'][idx % 5];
    const lblX = x > w - 135 ? x - 9 : x + 9;
    const anchor = x > w - 135 ? 'end' : 'start';
    let ly = y + 4;
    for (let t = 0; t < 4; t++) {
      const clash = placed.some(p => Math.abs(p.x - lblX) < 88 && Math.abs(p.y - ly) < 13);
      if (!clash) break;
      ly += 13;
    }
    placed.push({ x: lblX, y: ly });
    const isSel = it.model === selModel;
    svg += '<g class="b-dot" data-model="' + esc(it.model) + '" style="cursor:pointer;"><title>' + esc(it.model + ': ' + it.score + unit + ' · $' + it.costK + 'k') + '</title>' +
      (isSel ? '<circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="11" fill="var(--accent)" fill-opacity="0.22"/>' : '') +
      '<circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="' + (isSel ? '7.5' : '6') + '" fill="' + color + '" stroke="' + (isSel ? 'var(--fg)' : 'var(--surface)') + '" stroke-width="' + (isSel ? '2' : '1.5') + '"/>' +
      '<text x="' + lblX.toFixed(1) + '" y="' + ly.toFixed(1) + '" text-anchor="' + anchor + '" fill="' + (isSel ? 'var(--fg)' : 'var(--fg-2)') + '" font-weight="' + (isSel ? '700' : '400') + '" font-size="12">' + esc(String(it.model).split(' (')[0]) + '</text></g>';
  });
  return svg + '</svg>';
}
