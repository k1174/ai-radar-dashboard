/* View 2: Explore — Unified Categories, Guided Search + Highlights, and Desktop Split Preview Pane. */
const KIND_ORDER = [
  'Models', 'Harnesses', 'Skills', 'MCP', 'Protocols & SDKs',
  'Papers & Evals', 'UI & Browser', 'Security', 'Hardware', 'Tools'
];

function getExploreBasePool() {
  return APP_STATE.explore.scope === 'curated'
    ? RADAR_ITEMS.map(r => UNIFIED_MAP[r.id]).filter(Boolean)
    : DISC_ITEMS.map(d => UNIFIED_MAP[d.id]).filter(Boolean);
}

function goExplore(scope, kind, query) {
  APP_STATE.explore.scope = scope === 'curated' ? 'curated' : 'all';
  APP_STATE.explore.kind = kind || 'All';
  APP_STATE.explore.query = query || '';
  APP_STATE.explore.riskOnly = kind === 'Security';
  APP_STATE.explore.savedOnly = false;
  APP_STATE.explore.limit = 40;
  saveState();
  syncExploreControls();
  switchTab('explore');
}

function initExploreControls() {
  document.getElementById('explore-search').addEventListener('input', e => {
    APP_STATE.explore.query = e.target.value;
    APP_STATE.explore.limit = 40;
    renderExplore();
  });
  document.querySelectorAll('[data-sq]').forEach(btn => {
    btn.addEventListener('click', () => {
      const val = btn.dataset.sq || '';
      APP_STATE.explore.query = APP_STATE.explore.query.toLowerCase() === val.toLowerCase() ? '' : val;
      APP_STATE.explore.limit = 40;
      syncExploreControls();
      renderExplore();
    });
  });
  document.querySelectorAll('[data-scope]').forEach(btn => {
    btn.addEventListener('click', () => {
      APP_STATE.explore.scope = btn.dataset.scope;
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
  document.querySelectorAll('[data-sq]').forEach(b => {
    b.classList.toggle('active', !!ex.query.trim() && ex.query.trim().toLowerCase() === (b.dataset.sq || '').toLowerCase());
  });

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

function sortCategories(cats) {
  return cats.slice().sort((a, b) => {
    const ia = KIND_ORDER.indexOf(a);
    const ib = KIND_ORDER.indexOf(b);
    if (ia >= 0 && ib >= 0) return ia - ib;
    if (ia >= 0) return -1;
    if (ib >= 0) return 1;
    return a.localeCompare(b);
  });
}

function renderKindChips(pool) {
  const counts = {};
  pool.forEach(it => {
    const k = it.topicKind || 'Tools';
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
    APP_STATE.explore.riskOnly = false;
    APP_STATE.explore.limit = 40;
    renderExplore();
  }));
}

function filterExploreItems(pool) {
  const ex = APP_STATE.explore;
  const q = ex.query.trim().toLowerCase();

  const list = pool.filter(it => {
    const k = it.topicKind || 'Tools';
    if (ex.kind !== 'All' && k !== ex.kind) return false;
    if (ex.riskOnly && it.riskLevel !== 'alert' && k !== 'Security') return false;
    if (ex.savedOnly) {
      const st = getItemStatus(it.id);
      if (!st || st === 'skip') return false;
    }
    if (q) {
      const hay = (it.title + ' ' + it.owner + ' ' + it.desc + ' ' + it.source + ' ' + k + ' ' + (it.rawCategory || '') + ' ' + (it.installCmd || '')).toLowerCase();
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

function renderPreviewPane(item) {
  const pane = document.getElementById('explore-preview-pane');
  if (!pane) return;
  if (!item) {
    pane.innerHTML = '<div class="muted-text text-xs" style="padding:18px 4px;">Select any item from the list to inspect details, install commands, and actions here.</div>';
    return;
  }
  const km = categoryMeta(item.topicKind || item.category);
  const curStatus = getItemStatus(item.id);
  const inCmp = APP_STATE.compareIds.indexOf(item.id) >= 0;
  const statLabel = item.riskLevel === 'alert' ? 'Advisory' : (item.kind === 'radar' ? item.badge : (item.metric || 'Release'));

  let html = '<div class="preview-head">' +
    '<div style="display:flex;align-items:flex-start;gap:10px;min-width:0;">' +
      '<span class="row-avatar ' + km.tone + '" aria-hidden="true">' + icon(km.ico) + '</span>' +
      '<div class="min-w-0">' +
        '<div class="detail-kicker">' + esc(item.topicKind) + (item.owner ? ' · ' + esc(item.owner) : '') + (item.date ? ' · ' + esc(formatShortDate(item.date)) : '') + '</div>' +
        '<h3 class="preview-title">' + esc(item.shortTitle || item.title) + '</h3>' +
      '</div>' +
    '</div>' +
    '<span class="tag ' + (item.riskLevel === 'alert' ? 'tag-risk' : item.badge === 'Adopt' ? 'tag-ok' : '') + ' tabular">' + esc(statLabel) + '</span>' +
  '</div>';

  if (item.riskLevel === 'alert') {
    html += '<div class="safety-note" style="border-color:var(--risk-border);background:var(--risk-soft);color:var(--risk);">' +
      '<span class="ico-slot" style="color:var(--risk);">' + icon('alert') + '</span>' +
      '<div><strong>Security Advisory:</strong> Review upstream notes before installing or upgrading.</div></div>';
  }
  if (item.desc) html += '<p class="preview-desc">' + esc(item.desc) + '</p>';
  if (item.rationale) html += '<div class="kv-box"><div class="kv-lbl">Why it matters</div><div style="font-size:13px;color:var(--fg-2);line-height:1.48;margin-top:2px;">' + esc(item.rationale) + '</div></div>';

  const kvs = [
    { lbl: 'Source', val: item.source || '—' },
    { lbl: 'Origin', val: item.confidence || '—' }
  ];
  if (item.velocityPerDay > 0) kvs.push({ lbl: 'Velocity', val: formatCompactVel(item.velocityPerDay) });
  if (item.rawCategory && item.rawCategory !== item.topicKind) kvs.push({ lbl: 'Sub-topic', val: item.rawCategory });
  html += '<div class="detail-kv">' + kvs.map(kv => '<div class="kv-box"><div class="kv-lbl">' + esc(kv.lbl) + '</div><div class="kv-val">' + esc(kv.val) + '</div></div>').join('') + '</div>';

  if (item.installCmd) {
    html += '<div class="cmd-block"><code>' + esc(item.installCmd) + '</code>' +
      '<button type="button" class="btn btn-sm pressable" id="pv-copy-cmd">' + icon('copy') + '<span>Copy</span></button></div>';
  }
  if (item.platform === 'Skill Registries' || item.riskLevel === 'verify') {
    html += '<div class="safety-note"><span class="ico-slot">' + icon('shield') + '</span>' +
      '<div>Inspect <code>SKILL.md</code> and run <code>discover_tools.py --scan &lt;path&gt;</code> before installing.</div></div>';
  }

  html += '<div class="preview-actions">' +
    '<div class="status-group" role="group" aria-label="Triage status">' +
      ['saved', 'trial', 'adopt'].map(s => '<button type="button" class="status-btn pressable pv-status' + (curStatus === s ? ' active' : '') + '" data-st="' + s + '">' + s.charAt(0).toUpperCase() + s.slice(1) + '</button>').join('') +
    '</div>' +
    '<div style="display:flex;gap:6px;align-items:center;">' +
      '<button type="button" class="btn btn-sm pressable' + (inCmp ? ' btn-active' : '') + '" id="pv-cmp-btn">' + (inCmp ? 'Comparing' : 'Compare') + '</button>' +
      (item.url !== '#' ? '<a href="' + esc(item.url) + '" target="_blank" rel="noopener noreferrer" class="btn btn-sm btn-primary pressable">Open ' + icon('ext') + '</a>' : '') +
    '</div>' +
  '</div>';

  pane.innerHTML = html;

  const cp = document.getElementById('pv-copy-cmd');
  if (cp) cp.addEventListener('click', function () { copyText(item.installCmd, this, 'Copied'); });
  pane.querySelectorAll('.pv-status').forEach(b => b.addEventListener('click', () => {
    setItemStatus(item.id, b.dataset.st);
    renderExplore();
  }));
  const cm = document.getElementById('pv-cmp-btn');
  if (cm) cm.addEventListener('click', () => {
    toggleCompare(item.id);
    renderPreviewPane(item);
  });
}

function stepExploreSelection(delta) {
  const all = filterExploreItems(getExploreBasePool());
  if (!all.length) return;
  const idx = all.findIndex(i => i.id === APP_STATE.explore.selectedId);
  const nextIdx = idx < 0 ? 0 : Math.max(0, Math.min(all.length - 1, idx + delta));
  APP_STATE.explore.selectedId = all[nextIdx].id;
  renderExplore();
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
  APP_STATE.drawerContextIds = ctxIds;

  if (!all.some(i => i.id === ex.selectedId)) {
    ex.selectedId = all.length ? all[0].id : null;
  }
  const selectedItem = all.find(i => i.id === ex.selectedId) || null;

  const mapWrap = document.getElementById('radar-map-wrap');
  const showMap = ex.scope === 'curated' && ex.showRadarMap;
  mapWrap.classList.toggle('hidden', !showMap);
  if (showMap) renderRadarSvgOnly(all.map(u => u.raw));

  document.getElementById('explore-status').textContent =
    (ex.query.trim() ? all.length + ' match' + (all.length === 1 ? '' : 'es') : (ex.scope === 'curated' ? 'Verified' : 'All') + ' · ' + visible.length + ' of ' + all.length);

  const host = document.getElementById('explore-list-host');
  const moreWrap = document.getElementById('explore-more-wrap');
  const qStr = ex.query.trim();

  if (!all.length) {
    host.innerHTML = '<div class="empty-state"><div>No items match "' + esc(qStr || ex.kind) + '".</div>' +
      '<button type="button" class="btn pressable" id="exp-empty-reset">Reset filters</button></div>';
    document.getElementById('exp-empty-reset').addEventListener('click', resetExploreFilters);
    moreWrap.classList.add('hidden');
    renderPreviewPane(null);
    return;
  }

  const useGroups = ex.grouped && ex.kind === 'All' && !qStr;
  if (useGroups) {
    const groups = {};
    visible.forEach(it => {
      const k = it.topicKind || 'Tools';
      (groups[k] = groups[k] || []).push(it);
    });
    const gKeys = sortCategories(Object.keys(groups));
    host.innerHTML = gKeys.map(k =>
      '<div class="group-block">' +
        '<div class="group-head"><span>' + esc(k) + '</span><span class="tabular">' + groups[k].length + '</span></div>' +
        '<div class="feed-list">' +
          groups[k].map(it => renderCleanRow(it, { cls: 'exp-open', saveCls: 'exp-save', inGroup: true, query: qStr, selected: it.id === ex.selectedId })).join('') +
        '</div>' +
      '</div>'
    ).join('');
  } else {
    host.innerHTML = '<div class="feed-list">' +
      visible.map(it => renderCleanRow(it, { cls: 'exp-open', saveCls: 'exp-save', inGroup: ex.kind !== 'All', query: qStr, selected: it.id === ex.selectedId })).join('') +
    '</div>';
  }

  renderPreviewPane(selectedItem);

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
    const id = el.dataset.id;
    ex.selectedId = id;
    if (window.innerWidth >= 1024) {
      // Desktop: instant docked preview update (zero popup modal)
      host.querySelectorAll('.feed-row').forEach(r => r.classList.toggle('selected', r.dataset.id === id));
      renderPreviewPane(getUnifiedById(id));
    } else {
      // Mobile / tablet: smooth bottom-sheet Detail Drawer
      openDetail(id, ctxIds);
    }
  }));
}
