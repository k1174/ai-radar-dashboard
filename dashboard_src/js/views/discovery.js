/* View 2: Fast-Find Explore — Always-visible Topic Chips, Grouped/Flat toggle, and instant Scannable Rows. */
const KIND_ORDER = ['Harnesses', 'Skills', 'MCP', 'Models', 'Papers', 'Security', 'UI', 'ESP32', 'CLI & SDK', 'Tools'];

function getExploreBasePool() {
  return APP_STATE.explore.scope === 'curated'
    ? RADAR_ITEMS.map(r => UNIFIED_MAP[r.id]).filter(Boolean)
    : DISC_ITEMS.map(d => UNIFIED_MAP[d.id]).filter(Boolean);
}

function initExploreControls() {
  document.getElementById('explore-search').addEventListener('input', e => {
    APP_STATE.explore.query = e.target.value;
    APP_STATE.explore.limit = 40;
    renderExplore();
  });
  document.querySelectorAll('[data-scope]').forEach(btn => {
    btn.addEventListener('click', () => {
      APP_STATE.explore.scope = btn.dataset.scope;
      APP_STATE.explore.kind = 'All';
      APP_STATE.explore.riskOnly = false;
      APP_STATE.explore.limit = 40;
      saveState();
      syncExploreControls();
      renderExplore();
    });
  });
  document.getElementById('exp-group-btn').addEventListener('click', () => {
    APP_STATE.explore.grouped = !APP_STATE.explore.grouped;
    renderExplore();
  });
  document.getElementById('exp-sort-select').addEventListener('change', e => {
    APP_STATE.explore.sort = e.target.value;
    saveState();
    renderExplore();
  });
  document.getElementById('exp-saved-btn').addEventListener('click', () => {
    APP_STATE.explore.savedOnly = !APP_STATE.explore.savedOnly;
    APP_STATE.explore.limit = 40;
    renderExplore();
  });
  document.getElementById('exp-radar-map-btn').addEventListener('click', () => {
    APP_STATE.explore.showRadarMap = !APP_STATE.explore.showRadarMap;
    renderExplore();
  });
  document.getElementById('explore-clear-quick').addEventListener('click', resetExploreFilters);
  document.getElementById('explore-more-btn').addEventListener('click', () => {
    APP_STATE.explore.limit += 40;
    renderExplore();
  });

  syncExploreControls();
}

function syncExploreControls() {
  const ex = APP_STATE.explore;
  const isCurated = ex.scope === 'curated';
  document.getElementById('explore-search').value = ex.query;
  document.querySelectorAll('[data-scope]').forEach(b => b.classList.toggle('active', b.dataset.scope === ex.scope));

  const gBtn = document.getElementById('exp-group-btn');
  gBtn.classList.toggle('active', ex.grouped);
  gBtn.setAttribute('aria-pressed', ex.grouped ? 'true' : 'false');
  gBtn.textContent = ex.grouped ? 'Grouped' : 'Flat';

  const sBtn = document.getElementById('exp-saved-btn');
  sBtn.classList.toggle('active', ex.savedOnly);
  sBtn.setAttribute('aria-pressed', ex.savedOnly ? 'true' : 'false');

  const mBtn = document.getElementById('exp-radar-map-btn');
  mBtn.classList.toggle('hidden', !isCurated);
  mBtn.classList.toggle('active', ex.showRadarMap);
  mBtn.setAttribute('aria-pressed', ex.showRadarMap ? 'true' : 'false');

  document.getElementById('exp-sort-select').value = ex.sort;
}

function resetExploreFilters() {
  APP_STATE.explore.query = '';
  APP_STATE.explore.kind = 'All';
  APP_STATE.explore.savedOnly = false;
  APP_STATE.explore.riskOnly = false;
  APP_STATE.explore.limit = 40;
  syncExploreControls();
  renderExplore();
}

function renderKindChips(pool) {
  const counts = {};
  pool.forEach(it => {
    const k = it.topicKind || inferClientKind(it);
    counts[k] = (counts[k] || 0) + 1;
  });
  const ordered = KIND_ORDER.filter(k => counts[k]);
  if (APP_STATE.explore.kind !== 'All' && !counts[APP_STATE.explore.kind]) {
    APP_STATE.explore.kind = 'All';
  }
  const host = document.getElementById('explore-kind-chips');
  host.innerHTML = ['All'].concat(ordered).map(k => {
    const active = APP_STATE.explore.kind === k;
    const cnt = k === 'All' ? pool.length : counts[k];
    return '<button type="button" class="chip pressable kind-chip' + (active ? ' active' : '') + '" data-kind="' + esc(k) + '">' +
      esc(k) + '<span class="chip-count tabular">' + cnt + '</span></button>';
  }).join('');
  host.querySelectorAll('.kind-chip').forEach(btn => btn.addEventListener('click', () => {
    APP_STATE.explore.kind = btn.dataset.kind;
    APP_STATE.explore.riskOnly = btn.dataset.kind === 'Security';
    APP_STATE.explore.limit = 40;
    renderExplore();
  }));
}

function filterExploreItems(pool) {
  const ex = APP_STATE.explore;
  const q = ex.query.trim().toLowerCase();

  const list = pool.filter(it => {
    const k = it.topicKind || inferClientKind(it);
    if (ex.kind !== 'All' && k !== ex.kind) return false;
    if (ex.riskOnly && it.riskLevel !== 'alert' && k !== 'Security') return false;
    if (ex.savedOnly) {
      const st = getItemStatus(it.id);
      if (!st || st === 'skip') return false;
    }
    if (q) {
      const hay = (it.title + ' ' + it.owner + ' ' + it.desc + ' ' + it.source + ' ' + k + ' ' + it.category + ' ' + (it.installCmd || '')).toLowerCase();
      if (hay.indexOf(q) < 0) return false;
    }
    return true;
  });

  list.sort((a, b) => {
    if (ex.sort === 'date') return String(b.date || '').localeCompare(String(a.date || '')) || (b.signalScore || 0) - (a.signalScore || 0);
    if (ex.sort === 'fast') return (b.velocityPerDay || 0) - (a.velocityPerDay || 0) || (b.signalScore || 0) - (a.signalScore || 0);
    if (ex.sort === 'name') return String(a.shortTitle || a.title || '').localeCompare(String(b.shortTitle || b.title || ''));
    return (b.signalScore || 0) - (a.signalScore || 0) || String(b.date || '').localeCompare(String(a.date || ''));
  });
  return list;
}

function renderExplore() {
  syncExploreControls();
  const ex = APP_STATE.explore;
  const pool = getExploreBasePool();
  renderKindChips(pool);

  const hasFilter = ex.kind !== 'All' || ex.savedOnly || ex.riskOnly || !!ex.query.trim();
  document.getElementById('explore-clear-quick').classList.toggle('hidden', !hasFilter);

  const all = filterExploreItems(pool);
  const visible = all.slice(0, ex.limit);
  const ctxIds = all.map(i => i.id);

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
    host.innerHTML = '<div class="empty-state"><div>No items match your current filter.</div>' +
      '<button type="button" class="btn pressable" id="exp-empty-reset">Reset filters</button></div>';
    document.getElementById('exp-empty-reset').addEventListener('click', resetExploreFilters);
    moreWrap.classList.add('hidden');
    return;
  }

  if (ex.grouped && ex.kind === 'All' && !ex.query.trim() && ex.sort === 'smart') {
    const groups = {};
    visible.forEach(it => {
      const k = it.topicKind || inferClientKind(it);
      (groups[k] = groups[k] || []).push(it);
    });
    const gKeys = KIND_ORDER.filter(k => groups[k]);
    host.innerHTML = gKeys.map(k =>
      '<div class="group-block">' +
        '<div class="group-head"><span>' + esc(k) + '</span><span class="tabular">' + groups[k].length + '</span></div>' +
        '<div class="feed-list">' +
          groups[k].map(it => renderCleanRow(it, { cls: 'exp-open', saveCls: 'exp-save' })).join('') +
        '</div>' +
      '</div>'
    ).join('');
  } else {
    host.innerHTML = '<div class="feed-list">' +
      visible.map(it => renderCleanRow(it, { cls: 'exp-open', saveCls: 'exp-save' })).join('') +
    '</div>';
  }

  const remaining = all.length - visible.length;
  moreWrap.classList.toggle('hidden', remaining <= 0);
  if (remaining > 0) {
    document.getElementById('explore-more-btn').textContent = 'Show ' + Math.min(40, remaining) + ' more (' + remaining + ' left)';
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
