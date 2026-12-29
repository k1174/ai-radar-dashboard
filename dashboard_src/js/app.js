/* Application Router, Minimal Masthead & Keyboard Shortcuts. */
function switchTab(tab) {
  const map = { briefing: 'today', radar: 'explore', discovery: 'explore', graph: 'more', workspace: 'more' };
  const resolved = map[tab] || tab;
  const next = VALID_TABS.indexOf(resolved) >= 0 ? resolved : 'today';
  APP_STATE.tab = next;
  if (tab === 'radar') APP_STATE.explore.scope = 'curated';
  if (tab === 'discovery') APP_STATE.explore.scope = 'all';
  if (tab === 'graph') APP_STATE.moreTab = 'graph';
  if (tab === 'workspace') APP_STATE.moreTab = 'workspace';

  VALID_TABS.forEach(t => {
    const btn = document.getElementById('tab-' + t);
    const sec = document.getElementById('view-' + t);
    if (btn) btn.setAttribute('aria-selected', t === next ? 'true' : 'false');
    if (sec) sec.classList.toggle('hidden', t !== next);
  });
  if (history.replaceState) {
    try { history.replaceState(null, '', '#' + next); } catch (_e) { /* sandboxed iframe / file:// */ }
  }
  refreshActiveView();
}

function renderMoreView() {
  const isGraph = APP_STATE.moreTab === 'graph';
  document.getElementById('more-graph-btn').classList.toggle('active', isGraph);
  document.getElementById('more-ws-btn').classList.toggle('active', !isGraph);
  document.getElementById('graph-root').classList.toggle('hidden', !isGraph);
  document.getElementById('ws-root').classList.toggle('hidden', isGraph);
  if (isGraph) renderGraph();
  else renderWorkspace();
}

function refreshActiveView() {
  switch (APP_STATE.tab) {
    case 'today': renderToday(); break;
    case 'explore': renderExplore(); break;
    case 'benchmarks': renderBenchmarks(); break;
    case 'more': renderMoreView(); break;
  }
}

function jumpToAlerts() {
  APP_STATE.explore.scope = 'all';
  APP_STATE.explore.kind = 'All';
  APP_STATE.explore.tag = 'all';
  APP_STATE.explore.facet = 'all';
  APP_STATE.explore.savedOnly = false;
  APP_STATE.explore.riskOnly = true;
  APP_STATE.explore.query = '';
  APP_STATE.explore.limit = 40;
  syncExploreControls();
  switchTab('explore');
  writeExploreHash();
}

function hydrateMasthead() {
  document.getElementById('app-title').textContent = DATA.title || 'AI Radar';
  const latest = SNAPSHOT_DELTAS.length ? SNAPSHOT_DELTAS[SNAPSHOT_DELTAS.length - 1] : null;
  document.getElementById('date-label').textContent = latest ? formatShortDate(latest.date) : (DATA.date_label || '');
  document.getElementById('palette-ico').innerHTML = icon('search');
  document.getElementById('palette-search-ico').innerHTML = icon('search');
  document.getElementById('explore-search-ico').innerHTML = icon('search');
  document.getElementById('detail-prev').innerHTML = icon('chevLeft');
  document.getElementById('detail-next').innerHTML = icon('chevRight');
  document.getElementById('detail-close').innerHTML = icon('close');
  document.getElementById('compare-close').innerHTML = icon('close');
  document.getElementById('export-close').innerHTML = icon('close');
  document.getElementById('footer-meta').textContent = 'Updated ' + (PAYLOAD.generated_at || '') + ' · Zero-CDN';
}

function bindGlobalEvents() {
  VALID_TABS.forEach(t => document.getElementById('tab-' + t).addEventListener('click', () => switchTab(t)));
  document.getElementById('more-graph-btn').addEventListener('click', () => { APP_STATE.moreTab = 'graph'; renderMoreView(); });
  document.getElementById('more-ws-btn').addEventListener('click', () => { APP_STATE.moreTab = 'workspace'; renderMoreView(); });

  document.getElementById('theme-btn').addEventListener('click', () => {
    applyTheme(APP_STATE.theme === 'dark' ? 'light' : 'dark');
    if (APP_STATE.tab === 'benchmarks') renderBenchmarks();
    if (APP_STATE.tab === 'more' && APP_STATE.moreTab === 'graph') renderGraph();
    if (APP_STATE.tab === 'explore' && APP_STATE.explore.showRadarMap) renderExplore();
  });
  document.getElementById('palette-trigger').addEventListener('click', openPalette);
  document.getElementById('export-btn').addEventListener('click', openExportBrief);

  document.getElementById('detail-close').addEventListener('click', () => closeOverlay('detail-overlay'));
  document.getElementById('detail-prev').addEventListener('click', () => stepDetail(-1));
  document.getElementById('detail-next').addEventListener('click', () => stepDetail(1));
  document.getElementById('detail-overlay').addEventListener('click', e => { if (e.target.id === 'detail-overlay') closeOverlay('detail-overlay'); });
  document.querySelectorAll('.status-btn').forEach(b => b.addEventListener('click', () => {
    if (!APP_STATE.activeDetailId) return;
    setItemStatus(APP_STATE.activeDetailId, b.dataset.status);
    paintDetailControls();
    refreshActiveView();
  }));
  document.getElementById('detail-compare-btn').addEventListener('click', () => {
    if (!APP_STATE.activeDetailId) return;
    toggleCompare(APP_STATE.activeDetailId);
    paintDetailControls();
  });

  document.getElementById('compare-open-btn').addEventListener('click', openCompareModal);
  document.getElementById('compare-clear-btn').addEventListener('click', () => { APP_STATE.compareIds = []; saveState(); renderCompareTray(); });
  document.getElementById('compare-close').addEventListener('click', () => closeOverlay('compare-overlay'));
  document.getElementById('compare-overlay').addEventListener('click', e => { if (e.target.id === 'compare-overlay') closeOverlay('compare-overlay'); });

  document.getElementById('export-close').addEventListener('click', () => closeOverlay('export-overlay'));
  document.getElementById('export-overlay').addEventListener('click', e => { if (e.target.id === 'export-overlay') closeOverlay('export-overlay'); });
  document.getElementById('export-copy-btn').addEventListener('click', function () { copyText(document.getElementById('export-text').value, this, 'Brief copied'); });
  document.getElementById('export-dl-btn').addEventListener('click', () => {
    const blob = new Blob([document.getElementById('export-text').value], { type: 'text/markdown;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'ai-radar-brief.md';
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 500);
  });

  const palInp = document.getElementById('palette-input');
  palInp.addEventListener('input', e => renderPaletteList(e.target.value));
  document.getElementById('palette-overlay').addEventListener('click', e => { if (e.target.id === 'palette-overlay') closeOverlay('palette-overlay'); });
  palInp.addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); if (paletteEntries.length) { paletteActiveIdx = (paletteActiveIdx + 1) % paletteEntries.length; paintPaletteList(); } }
    else if (e.key === 'ArrowUp') { e.preventDefault(); if (paletteEntries.length) { paletteActiveIdx = (paletteActiveIdx - 1 + paletteEntries.length) % paletteEntries.length; paintPaletteList(); } }
    else if (e.key === 'Enter') { e.preventDefault(); const en = paletteEntries[paletteActiveIdx]; closeOverlay('palette-overlay'); if (en && en.run) en.run(); }
  });

  document.addEventListener('keydown', e => {
    const tag = document.activeElement ? document.activeElement.tagName : '';
    const typing = tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT';
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      const ov = document.getElementById('palette-overlay');
      if (ov.classList.contains('hidden')) openPalette(); else closeOverlay('palette-overlay');
      return;
    }
    if (e.key === 'Escape') { closeAnyOverlay(); return; }
    if (!document.getElementById('detail-overlay').classList.contains('hidden') && !typing) {
      if (e.key === 'j' || e.key === 'ArrowDown') { e.preventDefault(); stepDetail(1); }
      if (e.key === 'k' || e.key === 'ArrowUp') { e.preventDefault(); stepDetail(-1); }
      return;
    }
    if (typing) return;
    if (APP_STATE.tab === 'explore' && window.innerWidth >= 1024) {
      if (e.key === 'j') { e.preventDefault(); stepExploreSelection(1); return; }
      if (e.key === 'k') { e.preventDefault(); stepExploreSelection(-1); return; }
    }
    if (e.key === '/') {
      e.preventDefault();
      if (APP_STATE.tab === 'explore') document.getElementById('explore-search').focus();
      else openPalette();
    } else if (['1', '2', '3', '4'].includes(e.key)) {
      switchTab(VALID_TABS[Number(e.key) - 1]);
    } else if ((e.key === 'ArrowRight' || e.key === 'ArrowLeft') && document.activeElement && document.activeElement.getAttribute('role') === 'tab') {
      const idx = VALID_TABS.indexOf(APP_STATE.tab);
      const next = VALID_TABS[(idx + (e.key === 'ArrowRight' ? 1 : VALID_TABS.length - 1)) % VALID_TABS.length];
      switchTab(next);
      document.getElementById('tab-' + next).focus();
    }
  });
}

(function boot() {
  applyTheme(APP_STATE.theme);
  hydrateMasthead();
  initExploreControls();
  bindGlobalEvents();
  updateGlobalCounters();
  renderCompareTray();
  const rawHash = (location.hash || '').replace(/^#/, '');
  const qIdx = rawHash.indexOf('?');
  const hashTab = (qIdx >= 0 ? rawHash.slice(0, qIdx) : rawHash).toLowerCase();
  if (qIdx >= 0) {
    try {
      const params = new URLSearchParams(rawHash.slice(qIdx + 1));
      const sc = params.get('scope');
      if (sc === 'all' || sc === 'curated' || sc === 'live') APP_STATE.explore.scope = sc;
      const kd = params.get('kind');
      if (kd) APP_STATE.explore.kind = kd;
      const tg = params.get('tag');
      if (tg) APP_STATE.explore.tag = tg;
      const fc = params.get('facet');
      if (fc === 'all' || fc === 'cmd' || fc === '7d' || fc === 'safe') APP_STATE.explore.facet = fc;
      const qq = params.get('q');
      if (qq) APP_STATE.explore.query = qq;
      if (params.get('saved') === '1') APP_STATE.explore.savedOnly = true;
      if (params.get('alerts') === '1') APP_STATE.explore.riskOnly = true;
      syncExploreControls();
    } catch (_e) { /* ignore malformed hash */ }
  }
  switchTab(hashTab || 'today');
})();
