/* View 1: Today — Guided Intent Shortcuts + Top Picks + Recent Changes. */
function renderToday() {
  const root = document.getElementById('today-root');
  if (!root) return;

  const alerts = getAllAlerts();
  const latestDelta = SNAPSHOT_DELTAS.length ? SNAPSHOT_DELTAS[SNAPSHOT_DELTAS.length - 1] : null;
  const activeDelta = SNAPSHOT_DELTAS.find(d => d.date === APP_STATE.activeSnapDate) || latestDelta;

  const savedIds = Object.keys(APP_STATE.statusById).filter(id => APP_STATE.statusById[id] && APP_STATE.statusById[id] !== 'skip');
  const savedItems = savedIds.map(getUnifiedById).filter(Boolean);

  // Live counts for Intent Shortcut cards across Discovery
  const allUnified = DISC_ITEMS.map(d => UNIFIED_MAP[d.id]).filter(Boolean);
  const cntOf = cat => allUnified.filter(i => i.topicKind === cat).length;

  const worthItems = DISC_ITEMS
    .filter(d => d.riskLevel !== 'alert' && !d.alert)
    .slice()
    .sort((a, b) => (b.signalScore || 0) - (a.signalScore || 0))
    .slice(0, 4)
    .map(d => UNIFIED_MAP[d.id]);
  const worthIds = worthItems.map(i => i.id);

  let html = '';

  // 1. Intent Shortcut Grid ("What are you looking for today?")
  const intents = [
    { key: 'ui', title: 'Frontend & UI', sub: cntOf('UI & Browser') + ' tools', ico: 'catUi', tone: 'tone-ui', run: () => goExplore('all', 'UI & Browser', '') },
    { key: 'mcp', title: 'MCP Servers', sub: cntOf('MCP') + ' ready tools', ico: 'catMcp', tone: 'tone-mcp', run: () => goExplore('all', 'MCP', '') },
    { key: 'model', title: 'Pick a Model', sub: 'Cost vs score', ico: 'catModel', tone: 'tone-models', run: () => switchTab('benchmarks') },
    { key: 'skills', title: 'Agent Skills', sub: cntOf('Skills') + ' skill packs', ico: 'catSkill', tone: 'tone-skills', run: () => goExplore('all', 'Skills', '') },
    { key: 'papers', title: 'New Papers', sub: cntOf('Papers & Evals') + ' papers & evals', ico: 'catPaper', tone: 'tone-papers', run: () => goExplore('all', 'Papers & Evals', '') },
    { key: 'alerts', title: 'Security Check', sub: alerts.length + ' advisor' + (alerts.length === 1 ? 'y' : 'ies'), ico: 'alert', tone: 'tone-security', risk: alerts.length > 0, run: jumpToAlerts }
  ];

  html += '<section class="editorial-section">' +
    '<div class="section-eyebrow-row"><h2 class="section-eyebrow">What are you looking for?</h2></div>' +
    '<div class="intent-grid">' +
      intents.map(it =>
        '<button type="button" class="intent-card pressable' + (it.risk ? ' intent-card-risk' : '') + '" data-intent="' + it.key + '">' +
          '<span class="intent-ico ' + it.tone + '" aria-hidden="true">' + icon(it.ico) + '</span>' +
          '<span class="intent-text"><div class="intent-title">' + esc(it.title) + '</div><div class="intent-sub tabular">' + esc(it.sub) + '</div></span>' +
        '</button>'
      ).join('') +
    '</div>' +
  '</section>';

  // 2. Worth Knowing (Top 4 clean rows)
  html += '<section class="editorial-section">' +
    '<div class="section-eyebrow-row">' +
      '<h2 class="section-eyebrow">Worth Knowing</h2>' +
      '<button type="button" class="link-btn pressable" id="today-see-all">Browse all</button>' +
    '</div>' +
    '<div class="feed-list">' +
      worthItems.map(it => renderCleanRow(it, { cls: 'today-open', saveCls: 'today-save', hideSave: true })).join('') +
    '</div>' +
  '</section>';

  // 3. Compact Snapshot Summary
  if (activeDelta) {
    const flatHighlights = [];
    (activeDelta.groups || []).forEach(g => {
      (g.items || []).forEach(it => {
        if (flatHighlights.length < 4) {
          flatHighlights.push(Object.assign({ group: g.label }, it));
        }
      });
    });

    html += '<section class="editorial-section">' +
      '<div class="section-eyebrow-row">' +
        '<h2 class="section-eyebrow">Recent Changes</h2>' +
        '<div class="snap-pills" role="group" aria-label="Snapshot date">' +
          SNAPSHOT_DELTAS.slice().reverse().map(sd =>
            '<button type="button" class="snap-tab pressable snap-switch' + (sd.date === activeDelta.date ? ' active' : '') + '" data-snap="' + esc(sd.date) + '">' + esc(formatShortDate(sd.date)) + '</button>'
          ).join('') +
        '</div>' +
      '</div>' +
      (activeDelta.notes ? '<p class="muted-text text-xs m-0" style="padding-bottom:6px;">' + esc(activeDelta.notes) + '</p>' : '') +
      '<div class="feed-list">' +
        flatHighlights.map(it => {
          const matched = it.matched_id ? getUnifiedById(it.matched_id) : null;
          if (matched) {
            return renderCleanRow(matched, { cls: 'today-open', saveCls: 'today-save', hideSave: true });
          }
          return '<a href="' + esc(safeUrl(it.url)) + '" target="_blank" rel="noopener noreferrer" class="feed-row pressable" style="text-decoration:none;color:inherit;">' +
            '<div class="feed-row-main">' +
              '<div class="feed-row-title">' + esc(it.title) + '</div>' +
              '<div class="feed-row-meta">' + esc(it.source_name || it.group) + (it.published ? ' · ' + esc(formatShortDate(it.published)) : '') + '</div>' +
            '</div>' +
            '<span class="ico-slot muted-ico" style="margin-top:4px;">' + icon('ext') + '</span>' +
          '</a>';
        }).join('') +
      '</div>' +
      '<div style="padding-top:4px;font-size:13px;">' +
        '<button type="button" class="link-btn pressable" id="today-open-feed">See all ' + activeDelta.new_count + ' updates in Explore</button>' +
      '</div>' +
    '</section>';
  }

  // 4. Saved Reading List (only shown when non-empty)
  if (savedItems.length) {
    html += '<section class="editorial-section">' +
      '<div class="section-eyebrow-row">' +
        '<h2 class="section-eyebrow">Saved (' + savedItems.length + ')</h2>' +
        '<button type="button" class="link-btn pressable" id="today-export-btn">Export brief</button>' +
      '</div>' +
      '<div class="feed-list">' +
        savedItems.slice(0, 5).map(it => renderCleanRow(it, { cls: 'today-saved-open', saveCls: 'today-save' })).join('') +
      '</div>' +
    '</section>';
  }

  root.innerHTML = html;

  const intentMap = {};
  intents.forEach(i => { intentMap[i.key] = i.run; });
  root.querySelectorAll('.intent-card').forEach(btn => btn.addEventListener('click', () => {
    const fn = intentMap[btn.dataset.intent];
    if (fn) fn();
  }));

  const sa = document.getElementById('today-see-all');
  if (sa) sa.addEventListener('click', () => goExplore('all', 'All', ''));
  const of = document.getElementById('today-open-feed');
  if (of) of.addEventListener('click', () => { APP_STATE.explore.sort = 'date'; goExplore('all', 'All', ''); });
  const eb = document.getElementById('today-export-btn');
  if (eb) eb.addEventListener('click', openExportBrief);

  root.querySelectorAll('.snap-switch').forEach(b => b.addEventListener('click', () => {
    APP_STATE.activeSnapDate = b.dataset.snap;
    renderToday();
  }));
  root.querySelectorAll('.today-save').forEach(b => b.addEventListener('click', e => {
    e.stopPropagation();
    setItemStatus(b.dataset.id, 'saved');
    renderToday();
  }));
  root.querySelectorAll('.today-open').forEach(el => el.addEventListener('click', e => {
    if (e.target.closest('.today-save')) return;
    e.stopPropagation();
    openDetail(el.dataset.id, worthIds.indexOf(el.dataset.id) >= 0 ? worthIds : [el.dataset.id]);
  }));
  root.querySelectorAll('.today-saved-open').forEach(el => el.addEventListener('click', e => {
    if (e.target.closest('.today-save')) return;
    e.stopPropagation();
    openDetail(el.dataset.id, savedIds);
  }));
}
