/* Accessible Overlays: Detail Drawer, Compare Modal, Saved Brief, Command Palette (Ctrl+K). */
let lastFocusedEl = null;
let paletteEntries = [];
let paletteActiveIdx = 0;

function openOverlay(id) {
  const el = document.getElementById(id);
  if (!el) return;
  if (el.classList.contains('hidden')) {
    lastFocusedEl = document.activeElement;
    el.classList.remove('hidden');
  }
}

function closeOverlay(id) {
  const el = document.getElementById(id);
  if (!el || el.classList.contains('hidden')) return;
  el.classList.add('hidden');
  if (lastFocusedEl && typeof lastFocusedEl.focus === 'function') {
    try { lastFocusedEl.focus(); } catch (_e) { /* ignore */ }
  }
  lastFocusedEl = null;
}

function closeAnyOverlay() {
  let closed = false;
  ['palette-overlay', 'detail-overlay', 'compare-overlay', 'export-overlay'].forEach(id => {
    const el = document.getElementById(id);
    if (el && !el.classList.contains('hidden')) { closeOverlay(id); closed = true; }
  });
  return closed;
}

function openDetail(id, contextIds) {
  const item = getUnifiedById(id);
  if (!item) return;
  APP_STATE.activeDetailId = id;
  if (Array.isArray(contextIds) && contextIds.length) {
    APP_STATE.drawerContextIds = contextIds.slice();
  } else if (APP_STATE.drawerContextIds.indexOf(id) < 0) {
    APP_STATE.drawerContextIds = [id];
  }

  document.getElementById('detail-kicker').textContent =
    item.source + (item.date ? ' · ' + formatShortDate(item.date) : '');
  document.getElementById('detail-title').textContent = item.title;

  let bodyHtml = '';
  if (item.riskLevel === 'alert') {
    bodyHtml += '<div class="safety-note" style="border-color:var(--risk-border);background:var(--risk-soft);color:var(--risk);">' +
      '<span class="ico-slot" style="color:var(--risk);">' + icon('alert') + '</span>' +
      '<div><strong>Security Advisory:</strong> Review upstream release notes before installing or upgrading.</div></div>';
  }
  if (item.desc) {
    bodyHtml += '<p class="m-0" style="color:var(--fg-2);font-size:14px;line-height:1.58;">' + esc(item.desc) + '</p>';
  }
  if (item.rationale) {
    bodyHtml += '<div><div class="kv-lbl" style="margin-bottom:3px;">Why it matters</div><p class="m-0" style="color:var(--fg-2);line-height:1.55;">' + esc(item.rationale) + '</p></div>';
  }

  const kvRows = [
    { lbl: 'Category', val: item.category },
    { lbl: item.kind === 'radar' ? 'Ring' : 'Metric', val: item.kind === 'radar' ? item.badge : (item.metric || '—') },
    { lbl: 'Platform', val: item.platform || '—' },
    { lbl: 'Origin', val: item.confidence || '—' }
  ];
  if (item.velocityPerDay > 0) {
    kvRows.push({ lbl: 'Velocity', val: '+' + item.velocityPerDay.toFixed(1) + ' stars/day' });
  }
  bodyHtml += '<div class="detail-kv">' + kvRows.map(kv =>
    '<div class="kv-box"><div class="kv-lbl">' + esc(kv.lbl) + '</div><div class="kv-val">' + esc(kv.val) + '</div></div>'
  ).join('') + '</div>';

  if (item.installCmd) {
    bodyHtml += '<div><div class="kv-lbl" style="margin-bottom:4px;">Install snippet</div>' +
      '<div class="cmd-block"><code>' + esc(item.installCmd) + '</code>' +
      '<button type="button" class="btn btn-sm pressable" id="drawer-copy-cmd">' + icon('copy') + '<span>Copy</span></button></div></div>';
  }

  // Contextual SKILL.md safety check ONLY inside drawer for community skills
  if (item.platform === 'Skill Registries' || item.riskLevel === 'verify') {
    bodyHtml += '<div class="safety-note"><span class="ico-slot">' + icon('shield') + '</span>' +
      '<div><strong>Before installing:</strong> Inspect <code>SKILL.md</code> and run <code>discover_tools.py --scan &lt;path&gt;</code>.</div></div>';
  }

  if (item.clusterLinks && item.clusterLinks.length) {
    bodyHtml += '<div><div class="kv-lbl" style="margin-bottom:6px;">Related links</div><div style="display:flex;flex-direction:column;gap:6px;">' +
      item.clusterLinks.map(l => '<a href="' + esc(safeUrl(l.url)) + '" target="_blank" rel="noopener noreferrer" class="btn btn-sm" style="justify-content:space-between;"><span>' + esc(l.label) + '</span>' + icon('ext') + '</a>').join('') +
      '</div></div>';
  }

  document.getElementById('detail-body').innerHTML = bodyHtml;
  const copyBtn = document.getElementById('drawer-copy-cmd');
  if (copyBtn) copyBtn.addEventListener('click', function () { copyText(item.installCmd, this, 'Command copied'); });

  const openLink = document.getElementById('detail-open-link');
  openLink.href = item.url;
  openLink.classList.toggle('hidden', item.url === '#');

  paintDetailControls();
  openOverlay('detail-overlay');
  document.getElementById('detail-close').focus();
}

function paintDetailControls() {
  const id = APP_STATE.activeDetailId;
  const curStatus = getItemStatus(id);
  document.querySelectorAll('.status-btn').forEach(b => b.classList.toggle('active', b.dataset.status === curStatus));
  const cmpBtn = document.getElementById('detail-compare-btn');
  const inCmp = APP_STATE.compareIds.indexOf(id) >= 0;
  cmpBtn.textContent = inCmp ? 'In Compare' : 'Compare';
  cmpBtn.classList.toggle('btn-active', inCmp);

  const ctx = APP_STATE.drawerContextIds;
  const idx = ctx.indexOf(id);
  document.getElementById('detail-prev').disabled = idx <= 0;
  document.getElementById('detail-next').disabled = idx < 0 || idx >= ctx.length - 1;
}

function stepDetail(delta) {
  const ctx = APP_STATE.drawerContextIds;
  const idx = ctx.indexOf(APP_STATE.activeDetailId);
  if (idx < 0) return;
  const next = idx + delta;
  if (next >= 0 && next < ctx.length) openDetail(ctx[next], ctx);
}

function renderCompareTray() {
  const tray = document.getElementById('compare-tray');
  const ids = APP_STATE.compareIds.filter(id => !!getUnifiedById(id));
  if (!ids.length) { tray.classList.add('hidden'); return; }
  tray.classList.remove('hidden');
  document.getElementById('compare-tray-label').textContent = ids.length + ' selected';
}

function openCompareModal() {
  const items = APP_STATE.compareIds.map(getUnifiedById).filter(Boolean);
  if (!items.length) return;
  const rows = [
    { label: 'Source', fn: it => esc(it.source) },
    { label: 'Category', fn: it => esc(it.category) },
    { label: 'Metric / Ring', fn: it => esc(it.metric || it.badge || '—') },
    { label: 'Date', fn: it => esc(it.date || '—') },
    { label: 'Summary', fn: it => esc(it.desc || '—') },
    { label: 'Install Cmd', fn: it => it.installCmd ? '<code style="font-size:12px;overflow-wrap:anywhere;">' + esc(it.installCmd) + '</code>' : '—' }
  ];
  let html = '<table class="compare-table"><thead><tr><th>Field</th>';
  items.forEach(it => {
    html += '<th><div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start;"><span>' + esc(it.title) + '</span>' +
      '<button type="button" class="btn-icon-quiet cmp-rm-btn" data-id="' + esc(it.id) + '" aria-label="Remove ' + esc(it.title) + '">' + icon('close') + '</button></div></th>';
  });
  html += '</tr></thead><tbody>' + rows.map(r => '<tr><td>' + esc(r.label) + '</td>' + items.map(it => '<td>' + r.fn(it) + '</td>').join('') + '</tr>').join('') + '</tbody></table>';
  document.getElementById('compare-body').innerHTML = html;
  document.querySelectorAll('.cmp-rm-btn').forEach(b => b.addEventListener('click', () => {
    toggleCompare(b.dataset.id);
    if (APP_STATE.compareIds.length) openCompareModal();
    else closeOverlay('compare-overlay');
  }));
  openOverlay('compare-overlay');
}

function buildMarkdownBrief() {
  const lines = ['# AI Radar Upgrade Brief', '', 'Generated: ' + (PAYLOAD.generated_at || ''), ''];
  const groups = { adopt: 'Adopt Now', trial: 'Trial Next', saved: 'Saved for Review' };
  let total = 0;
  Object.keys(groups).forEach(st => {
    const items = Object.keys(APP_STATE.statusById).filter(id => APP_STATE.statusById[id] === st).map(getUnifiedById).filter(Boolean);
    if (!items.length) return;
    total += items.length;
    lines.push('## ' + groups[st] + ' (' + items.length + ')', '');
    items.forEach(it => {
      lines.push('- **' + it.title + '** (' + it.source + ') — ' + it.url);
      if (it.desc) lines.push('  - ' + it.desc);
      if (it.installCmd) lines.push('  - Install: `' + it.installCmd + '`');
    });
    lines.push('');
  });
  if (!total) lines.push('> Save, Trial, or Adopt any item to build your brief.', '');
  return lines.join('\n');
}

function openExportBrief() {
  document.getElementById('export-text').value = buildMarkdownBrief();
  openOverlay('export-overlay');
  document.getElementById('export-copy-btn').focus();
}

/* Instant zero-animation Ctrl+K Command Palette */
function buildPaletteEntries(query) {
  const q = String(query || '').trim().toLowerCase();
  const rawQ = String(query || '').trim();
  const base = [
    { group: 'View', title: 'Today', sub: 'Daily summary, advisories & top highlights', run: () => switchTab('today') },
    { group: 'View', title: 'Explore — All Unified', sub: ALL_UNIFIED.length + ' unique items (Verified + Live)', run: () => goExplore('all', 'All', '') },
    { group: 'View', title: 'Explore — Verified Only', sub: VERIFIED_POOL.length + ' curated Radar entries', run: () => goExplore('curated', 'All', '') },
    { group: 'View', title: 'Explore — Installable Tools', sub: ALL_UNIFIED.filter(i => !!i.installCmd).length + ' items with copyable commands', run: () => goExplore('all', 'All', '', 'cmd') },
    { group: 'View', title: 'Benchmarks', sub: 'Efficiency frontier & takeaways', run: () => switchTab('benchmarks') },
    { group: 'View', title: 'Ecosystem Map', sub: 'Interactive architecture lineage', run: () => { APP_STATE.moreTab = 'graph'; switchTab('more'); } },
    { group: 'View', title: 'Workspace & CLI', sub: 'Token budget & copyable commands', run: () => { APP_STATE.moreTab = 'workspace'; switchTab('more'); } },
    { group: 'Action', title: 'Toggle Theme', sub: 'Current: ' + APP_STATE.theme, run: () => applyTheme(APP_STATE.theme === 'dark' ? 'light' : 'dark') },
    { group: 'Action', title: 'Review Security Advisories', sub: getAllAlerts().length + ' unique active', run: () => jumpToAlerts() },
    { group: 'Action', title: 'Export Saved Brief', sub: 'Copy or download Markdown', run: () => openExportBrief() }
  ];
  const matches = [];
  if (q.length >= 2) {
    ALL_UNIFIED.forEach(u => {
      if (itemSearchHay(u).indexOf(q) >= 0) {
        matches.push({
          group: u.originGroup === 'verified' ? 'Verified' : u.topicKind,
          title: u.shortTitle || u.title,
          sub: u.source + (u.metric && u.metric !== 'Release' ? ' · ' + u.metric : (u.badge ? ' · ' + u.badge : '')),
          run: () => openDetail(u.id, [u.id])
        });
      }
    });
  }
  const filteredBase = q ? base.filter(b => (b.group + ' ' + b.title + ' ' + b.sub).toLowerCase().indexOf(q) >= 0) : base;
  const out = filteredBase.concat(matches.slice(0, 12));
  if (q.length >= 2 && matches.length > 0) {
    out.push({
      group: 'Explore',
      title: 'Show all ' + matches.length + ' match' + (matches.length === 1 ? '' : 'es') + ' for "' + rawQ + '" in Explore',
      sub: 'Filter full list with highlights & preview pane',
      run: () => goExplore('all', 'All', rawQ)
    });
  }
  return out;
}

function renderPaletteList(query) {
  paletteEntries = buildPaletteEntries(query);
  paletteActiveIdx = 0;
  paintPaletteList();
}

function paintPaletteList() {
  const list = document.getElementById('palette-list');
  document.getElementById('palette-count').textContent = paletteEntries.length + ' result' + (paletteEntries.length === 1 ? '' : 's');
  if (!paletteEntries.length) {
    list.innerHTML = '<div style="padding:18px;text-align:center;color:var(--muted);font-size:13px;">No matches.</div>';
    return;
  }
  list.innerHTML = paletteEntries.map((en, i) =>
    '<button type="button" role="option" aria-selected="' + (i === paletteActiveIdx ? 'true' : 'false') + '" class="palette-opt' + (i === paletteActiveIdx ? ' active' : '') + '" data-pidx="' + i + '">' +
    '<span class="palette-opt-main"><span class="palette-opt-title">' + esc(en.title) + '</span><span class="palette-opt-sub">' + esc(en.sub) + '</span></span>' +
    '<span class="tag">' + esc(en.group) + '</span></button>'
  ).join('');
  list.querySelectorAll('.palette-opt').forEach(btn => btn.addEventListener('click', () => {
    const entry = paletteEntries[Number(btn.dataset.pidx)];
    closeOverlay('palette-overlay');
    if (entry && entry.run) entry.run();
  }));
}

function openPalette() {
  const inp = document.getElementById('palette-input');
  inp.value = '';
  renderPaletteList('');
  openOverlay('palette-overlay');
  inp.focus();
}
