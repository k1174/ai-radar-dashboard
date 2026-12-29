/* View 2: Unified Explore — merges Curated Picks (Radar) + All Discovered behind 1 clean toolbar. */
function getExploreRefDate() {
  let maxD = '';
  RADAR_ITEMS.forEach(r => { const dt = String(r.date || '').slice(0, 10); if (dt > maxD) maxD = dt; });
  DISC_ITEMS.forEach(d => { const dt = String(d.date || '').slice(0, 10); if (dt > maxD) maxD = dt; });
  return maxD;
}

function getExploreBasePool() {
  return APP_STATE.explore.scope === 'curated'
    ? RADAR_ITEMS.map(r => UNIFIED_MAP[r.id]).filter(Boolean)
    : DISC_ITEMS.map(d => UNIFIED_MAP[d.id]).filter(Boolean);
}

function populateExploreSelects() {
  const pool = getExploreBasePool();
  const catSel = document.getElementById('exp-cat-select');
  const cats = ['all'].concat(Array.from(new Set(pool.map(i => i.category).filter(Boolean))).sort());
  if (cats.indexOf(APP_STATE.explore.category) < 0) APP_STATE.explore.category = 'all';
  catSel.innerHTML = cats.map(c => '<option value="' + esc(c) + '">' + (c === 'all' ? 'All categories' : esc(c)) + '</option>').join('');
  catSel.value = APP_STATE.explore.category;

  const platSel = document.getElementById('exp-plat-select');
  const plats = ['all'].concat(Array.from(new Set(pool.map(i => i.platform).filter(Boolean))).sort());
  if (plats.indexOf(APP_STATE.explore.platform) < 0) APP_STATE.explore.platform = 'all';
  platSel.innerHTML = plats.map(p => '<option value="' + esc(p) + '">' + (p === 'all' ? 'All platforms' : esc(p)) + '</option>').join('');
  platSel.value = APP_STATE.explore.platform;

  const chanSel = document.getElementById('exp-chan-select');
  const chans = ['all'].concat(Array.from(new Set(pool.map(i => i.source).filter(Boolean))).sort());
  if (chans.indexOf(APP_STATE.explore.channel) < 0) APP_STATE.explore.channel = 'all';
  chanSel.innerHTML = chans.map(c => '<option value="' + esc(c) + '">' + (c === 'all' ? 'All sources' : esc(c)) + '</option>').join('');
  chanSel.value = APP_STATE.explore.channel;
}

function initExploreControls() {
  document.getElementById('explore-search').addEventListener('input', e => {
    APP_STATE.explore.query = e.target.value;
    APP_STATE.explore.limit = 30;
    renderExplore();
  });
  document.querySelectorAll('[data-scope]').forEach(btn => {
    btn.addEventListener('click', () => {
      APP_STATE.explore.scope = btn.dataset.scope;
      APP_STATE.explore.category = 'all';
      APP_STATE.explore.platform = 'all';
      APP_STATE.explore.channel = 'all';
      APP_STATE.explore.ring = 'all';
      APP_STATE.explore.limit = 30;
      saveState();
      syncExploreControls();
      renderExplore();
    });
  });
  document.getElementById('explore-filters-btn').addEventListener('click', () => {
    APP_STATE.explore.filtersOpen = !APP_STATE.explore.filtersOpen;
    syncExploreControls();
  });

  document.getElementById('exp-cat-select').addEventListener('change', e => { APP_STATE.explore.category = e.target.value; APP_STATE.explore.limit = 30; renderExplore(); });
  document.getElementById('exp-plat-select').addEventListener('change', e => { APP_STATE.explore.platform = e.target.value; APP_STATE.explore.limit = 30; renderExplore(); });
  document.getElementById('exp-chan-select').addEventListener('change', e => { APP_STATE.explore.channel = e.target.value; APP_STATE.explore.limit = 30; renderExplore(); });
  document.getElementById('exp-ring-select').addEventListener('change', e => { APP_STATE.explore.ring = e.target.value; APP_STATE.explore.limit = 30; renderExplore(); });
  document.getElementById('exp-fresh-select').addEventListener('change', e => { APP_STATE.explore.freshness = e.target.value; APP_STATE.explore.limit = 30; renderExplore(); });
  document.getElementById('exp-sort-select').addEventListener('change', e => { APP_STATE.explore.sort = e.target.value; saveState(); renderExplore(); });

  document.getElementById('exp-risk-btn').addEventListener('click', () => { APP_STATE.explore.riskOnly = !APP_STATE.explore.riskOnly; APP_STATE.explore.limit = 30; renderExplore(); });
  document.getElementById('exp-saved-btn').addEventListener('click', () => { APP_STATE.explore.savedOnly = !APP_STATE.explore.savedOnly; APP_STATE.explore.limit = 30; renderExplore(); });
  document.getElementById('exp-radar-map-btn').addEventListener('click', () => { APP_STATE.explore.showRadarMap = !APP_STATE.explore.showRadarMap; renderExplore(); });

  document.getElementById('exp-reset-btn').addEventListener('click', resetExploreFilters);
  document.getElementById('explore-clear-quick').addEventListener('click', resetExploreFilters);
  document.getElementById('explore-more-btn').addEventListener('click', () => { APP_STATE.explore.limit += 30; renderExplore(); });

  syncExploreControls();
}

function countActiveExploreFilters() {
  const ex = APP_STATE.explore;
  let n = 0;
  if (ex.category !== 'all') n++;
  if (ex.platform !== 'all') n++;
  if (ex.channel !== 'all') n++;
  if (ex.ring !== 'all') n++;
  if (ex.freshness !== 'all') n++;
  if (ex.riskOnly) n++;
  if (ex.savedOnly) n++;
  return n;
}

function syncExploreControls() {
  const ex = APP_STATE.explore;
  const isCurated = ex.scope === 'curated';
  document.getElementById('explore-search').value = ex.query;
  document.querySelectorAll('[data-scope]').forEach(b => b.classList.toggle('active', b.dataset.scope === ex.scope));

  const fBtn = document.getElementById('explore-filters-btn');
  const fPanel = document.getElementById('explore-filters-panel');
  fBtn.setAttribute('aria-expanded', ex.filtersOpen ? 'true' : 'false');
  fBtn.classList.toggle('btn-active', ex.filtersOpen);
  fPanel.classList.toggle('hidden', !ex.filtersOpen);

  document.getElementById('exp-plat-wrap').classList.toggle('hidden', isCurated);
  document.getElementById('exp-chan-wrap').classList.toggle('hidden', isCurated);
  document.getElementById('exp-ring-wrap').classList.toggle('hidden', !isCurated);
  document.getElementById('exp-radar-map-btn').classList.toggle('hidden', !isCurated);
  document.getElementById('exp-radar-map-btn').classList.toggle('active', ex.showRadarMap);

  document.getElementById('exp-ring-select').value = ex.ring;
  document.getElementById('exp-fresh-select').value = ex.freshness;
  document.getElementById('exp-sort-select').value = ex.sort;
  document.getElementById('exp-risk-btn').classList.toggle('active', ex.riskOnly);
  document.getElementById('exp-saved-btn').classList.toggle('active', ex.savedOnly);
  populateExploreSelects();
}

function resetExploreFilters() {
  APP_STATE.explore.query = '';
  APP_STATE.explore.category = 'all';
  APP_STATE.explore.platform = 'all';
  APP_STATE.explore.channel = 'all';
  APP_STATE.explore.ring = 'all';
  APP_STATE.explore.freshness = 'all';
  APP_STATE.explore.riskOnly = false;
  APP_STATE.explore.savedOnly = false;
  APP_STATE.explore.limit = 30;
  syncExploreControls();
  renderExplore();
}

function filterExploreItems() {
  const ex = APP_STATE.explore;
  const q = ex.query.trim().toLowerCase();
  const refDate = getExploreRefDate();
  const maxDays = ex.freshness !== 'all' ? Number(ex.freshness) : 0;

  const list = getExploreBasePool().filter(it => {
    if (ex.category !== 'all' && it.category !== ex.category) return false;
    if (ex.scope === 'all' && ex.platform !== 'all' && it.platform !== ex.platform) return false;
    if (ex.scope === 'all' && ex.channel !== 'all' && it.source !== ex.channel) return false;
    if (ex.scope === 'curated' && ex.ring !== 'all' && it.badge !== ex.ring) return false;
    if (maxDays > 0 && daysSince(it.date, refDate) > maxDays) return false;
    if (ex.riskOnly && it.riskLevel !== 'alert') return false;
    if (ex.savedOnly) {
      const st = getItemStatus(it.id);
      if (!st || st === 'skip') return false;
    }
    if (q) {
      const hay = (it.title + ' ' + it.desc + ' ' + it.source + ' ' + it.category + ' ' + it.platform + ' ' + (it.installCmd || '')).toLowerCase();
      if (hay.indexOf(q) < 0) return false;
    }
    return true;
  });

  list.sort((a, b) => {
    if (ex.sort === 'date') return String(b.date || '').localeCompare(String(a.date || '')) || (b.signalScore || 0) - (a.signalScore || 0);
    if (ex.sort === 'name') return String(a.title || '').localeCompare(String(b.title || ''));
    return (b.signalScore || 0) - (a.signalScore || 0) || String(b.date || '').localeCompare(String(a.date || ''));
  });
  return list;
}

function renderExplore() {
  syncExploreControls();
  const ex = APP_STATE.explore;
  const activeCount = countActiveExploreFilters();
  document.getElementById('filters-active-dot').classList.toggle('hidden', activeCount === 0);
  document.getElementById('explore-clear-quick').classList.toggle('hidden', activeCount === 0 && !ex.query.trim());

  const all = filterExploreItems();
  const visible = all.slice(0, ex.limit);
  const ctxIds = all.map(i => i.id);

  // Optional concentric Radar quadrant map inside Curated mode
  const mapWrap = document.getElementById('radar-map-wrap');
  const showMap = ex.scope === 'curated' && ex.showRadarMap;
  mapWrap.classList.toggle('hidden', !showMap);
  if (showMap) {
    renderRadarSvgOnly(all.map(u => u.raw));
  }

  document.getElementById('explore-status').textContent =
    (ex.scope === 'curated' ? 'Curated' : 'All discovered') + ' · ' + visible.length + ' of ' + all.length;

  const host = document.getElementById('explore-list-host');
  const moreWrap = document.getElementById('explore-more-wrap');

  if (!all.length) {
    host.innerHTML = '<div class="empty-state"><div>No items match your search or filters.</div>' +
      '<button type="button" class="btn pressable" id="exp-empty-reset">Reset filters</button></div>';
    document.getElementById('exp-empty-reset').addEventListener('click', resetExploreFilters);
    moreWrap.classList.add('hidden');
    return;
  }

  host.innerHTML = visible.map(it => renderCleanRow(it, { cls: 'exp-open', saveCls: 'exp-save' })).join('');

  const remaining = all.length - visible.length;
  moreWrap.classList.toggle('hidden', remaining <= 0);
  if (remaining > 0) {
    document.getElementById('explore-more-btn').textContent = 'Show ' + Math.min(30, remaining) + ' more (' + remaining + ' left)';
  }

  host.querySelectorAll('.exp-save').forEach(b => b.addEventListener('click', e => {
    e.stopPropagation();
    setItemStatus(b.dataset.id, 'saved');
    renderExplore();
  }));
  host.querySelectorAll('.exp-open').forEach(el => el.addEventListener('click', e => {
    if (e.target.closest('.exp-save')) return;
    e.stopPropagation();
    openDetail(el.dataset.id, ctxIds);
  }));
}
