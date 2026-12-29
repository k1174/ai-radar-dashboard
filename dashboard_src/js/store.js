/* Shared state, safe escaping, formatting, and v1->v2 localStorage migration. */
const PAYLOAD = JSON.parse(document.getElementById('radar-payload').textContent || '{}');
const DATA = PAYLOAD.data || {};
const SNAPSHOTS = Array.isArray(PAYLOAD.snapshots) ? PAYLOAD.snapshots : [];
const SNAPSHOT_DELTAS = Array.isArray(PAYLOAD.snapshot_deltas) ? PAYLOAD.snapshot_deltas : [];
const AUDIT = PAYLOAD.audit || { available: false, rule_files: [], skills: [], findings: [], total_tokens_est: 0 };

const RADAR_ITEMS = Array.isArray(DATA.radar_items) ? DATA.radar_items : [];
const DISC_ITEMS = Array.isArray(DATA.discovery_items) ? DATA.discovery_items : [];
const BENCH_SUITES = DATA.benchmark_suites || {};
const GRAPH_DATA = DATA.graph || { layers: [], nodes: [], edges: [] };

const STORE_KEY = 'ai_radar_v2_state';
const VALID_TABS = ['today', 'explore', 'benchmarks', 'more'];

function esc(val) {
  return String(val == null ? '' : val)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeUrl(url) {
  const s = String(url || '').trim();
  if (!s) return '#';
  if (/^https?:\/\//i.test(s) || s.startsWith('#')) return s;
  return '#';
}

function loadState() {
  const defaults = {
    theme: 'light',
    statusById: {},
    compareIds: [],
    exploreScope: 'curated',
    exploreSort: 'smart'
  };
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      return Object.assign(defaults, parsed && typeof parsed === 'object' ? parsed : {});
    }
    const v1Theme = localStorage.getItem('ai_radar_theme');
    if (v1Theme === 'dark' || v1Theme === 'light') defaults.theme = v1Theme;
    const v1Status = localStorage.getItem('ai_radar_status');
    if (v1Status) {
      const obj = JSON.parse(v1Status);
      if (obj && typeof obj === 'object') defaults.statusById = obj;
    }
    const v1Saved = localStorage.getItem('ai_radar_saved');
    if (v1Saved) {
      const arr = JSON.parse(v1Saved);
      if (Array.isArray(arr)) {
        arr.forEach(id => { if (!defaults.statusById[id]) defaults.statusById[id] = 'saved'; });
      }
    }
  } catch (_err) { /* ignore */ }
  return defaults;
}

const persisted = loadState();

const APP_STATE = {
  tab: 'today',
  moreTab: 'graph',
  theme: persisted.theme === 'dark' ? 'dark' : 'light',
  statusById: persisted.statusById || {},
  compareIds: Array.isArray(persisted.compareIds) ? persisted.compareIds.slice(0, 4) : [],
  activeSnapDate: SNAPSHOT_DELTAS.length ? SNAPSHOT_DELTAS[SNAPSHOT_DELTAS.length - 1].date : '',
  explore: {
    scope: persisted.exploreScope === 'curated' ? 'curated' : 'all',
    query: '',
    kind: 'All',
    grouped: true,
    sort: ['smart', 'date', 'fast', 'name'].includes(persisted.exploreSort) ? persisted.exploreSort : 'smart',
    savedOnly: false,
    riskOnly: false,
    showRadarMap: false,
    selectedId: null,
    limit: 40
  },
  bench: {
    suite: Object.keys(BENCH_SUITES)[0] || '',
    mode: 'log',
    sortKey: 'score',
    sortDir: 'desc'
  },
  graph: { selectedId: null },
  drawerContextIds: [],
  activeDetailId: null
};

function saveState() {
  try {
    localStorage.setItem(STORE_KEY, JSON.stringify({
      theme: APP_STATE.theme,
      statusById: APP_STATE.statusById,
      compareIds: APP_STATE.compareIds,
      exploreScope: APP_STATE.explore.scope,
      exploreSort: APP_STATE.explore.sort
    }));
  } catch (_err) { /* ignore */ }
}

function getItemStatus(id) {
  const s = APP_STATE.statusById[id];
  return s && s !== 'none' ? s : '';
}

function setItemStatus(id, status) {
  if (!id) return;
  const cur = getItemStatus(id);
  if (!status || status === 'none' || status === cur) {
    delete APP_STATE.statusById[id];
  } else {
    APP_STATE.statusById[id] = status;
  }
  saveState();
  updateGlobalCounters();
}

function toggleCompare(id) {
  if (!id) return;
  const idx = APP_STATE.compareIds.indexOf(id);
  if (idx >= 0) {
    APP_STATE.compareIds.splice(idx, 1);
  } else if (APP_STATE.compareIds.length < 4) {
    APP_STATE.compareIds.push(id);
  } else {
    showToast('Compare supports up to 4 items');
    return;
  }
  saveState();
  renderCompareTray();
}

function highlightText(val, query) {
  const safe = esc(val);
  const q = String(query || '').trim();
  if (!q || q.length < 2) return safe;
  const escaped = q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  return safe.replace(new RegExp('(' + escaped + ')', 'gi'), '<mark class="hl">$1</mark>');
}

/* Unified 9-category taxonomy so switching All <-> Verified NEVER jumps or renames buttons */
function mapUnifiedCategory(raw) {
  const s = String(raw || '').toLowerCase();
  if (s.indexOf('security') >= 0 || s.indexOf('safety') >= 0) return 'Security';
  if (s.indexOf('model') >= 0) return 'Models';
  if (s.indexOf('harness') >= 0) return 'Harnesses';
  if (s.indexOf('skill') >= 0) return 'Skills';
  if (s.indexOf('mcp') >= 0) return 'MCP';
  if (s.indexOf('protocol') >= 0 || s.indexOf('sdk') >= 0 || s.indexOf('cli') >= 0 || s.indexOf('infra') >= 0) return 'Protocols & SDKs';
  if (s.indexOf('paper') >= 0 || s.indexOf('eval') >= 0 || s.indexOf('bench') >= 0) return 'Papers & Evals';
  if (s.indexOf('ui') >= 0 || s.indexOf('web') >= 0 || s.indexOf('frontend') >= 0 || s.indexOf('browser') >= 0) return 'UI & Browser';
  if (s.indexOf('esp32') >= 0 || s.indexOf('embedded') >= 0 || s.indexOf('hardware') >= 0) return 'Hardware';
  return 'Tools';
}

function categoryMeta(cat) {
  const c = String(cat || '').toLowerCase();
  if (c.indexOf('security') >= 0) return { ico: 'alert', tone: 'tone-security' };
  if (c.indexOf('skill') >= 0) return { ico: 'catSkill', tone: 'tone-skills' };
  if (c.indexOf('protocol') >= 0 || c.indexOf('sdk') >= 0) return { ico: 'catProto', tone: 'tone-cli' };
  if (c.indexOf('mcp') >= 0) return { ico: 'catMcp', tone: 'tone-mcp' };
  if (c.indexOf('harness') >= 0) return { ico: 'catHarness', tone: 'tone-harnesses' };
  if (c.indexOf('model') >= 0) return { ico: 'catModel', tone: 'tone-models' };
  if (c.indexOf('paper') >= 0 || c.indexOf('eval') >= 0) return { ico: 'catPaper', tone: 'tone-papers' };
  if (c.indexOf('ui') >= 0 || c.indexOf('browser') >= 0) return { ico: 'catUi', tone: 'tone-ui' };
  if (c.indexOf('hardware') >= 0 || c.indexOf('esp32') >= 0) return { ico: 'catChip', tone: 'tone-cli' };
  return { ico: 'catSdk', tone: 'tone-cli' };
}

function normalizeUnified(kind, item) {
  if (kind === 'radar') {
    const rawCat = String(item.category || 'Tools').trim();
    const unified = mapUnifiedCategory(rawCat);
    return {
      kind: 'radar',
      topicKind: unified,
      rawCategory: rawCat,
      id: item.id,
      title: item.title || 'Untitled',
      shortTitle: item.title || 'Untitled',
      owner: '',
      url: safeUrl(item.url),
      date: String(item.date || ''),
      source: item.source || item.quadrant || 'Radar',
      platform: item.quadrant || 'Curated',
      category: rawCat,
      badge: item.ring || 'Watch',
      metric: item.metric || '',
      signalScore: item.ring === 'Adopt' ? 92 : item.ring === 'Trial' ? 84 : 74,
      velocityPerDay: 0,
      desc: item.summary || '',
      rationale: item.rationale || '',
      confidence: item.confidence || 'Verified',
      installCmd: '',
      flags: item.confidence ? [item.confidence] : [],
      clusterLinks: Array.isArray(item.cluster_links) ? item.cluster_links : [],
      riskLevel: unified === 'Security' ? 'alert' : 'clean',
      raw: item
    };
  }
  const rawDiscCat = String(item.kind || item.category || 'Tools').trim();
  const unifiedDisc = item.riskLevel === 'alert' ? 'Security' : mapUnifiedCategory(rawDiscCat);
  return {
    kind: 'discovery',
    topicKind: unifiedDisc,
    rawCategory: rawDiscCat,
    id: item.id,
    title: item.title || 'Untitled',
    shortTitle: item.shortTitle || item.title || 'Untitled',
    owner: item.owner || '',
    url: safeUrl(item.url),
    date: String(item.date || ''),
    source: item.channel || item.platform || 'Discovery',
    platform: item.platform || 'Packages & Code',
    category: rawDiscCat,
    badge: item.metricFormatted || '',
    metric: item.metricFormatted || '',
    signalScore: typeof item.signalScore === 'number' ? item.signalScore : 0,
    velocityPerDay: typeof item.velocityPerDay === 'number' ? item.velocityPerDay : 0,
    desc: item.desc || '',
    rationale: '',
    confidence: item.origin === 'curated' ? 'Verified' : (item.origin === 'tool-finder' ? 'tool-finder' : 'Live Feed'),
    installCmd: item.installCmd || '',
    flags: Array.isArray(item.flags) ? item.flags : [],
    clusterLinks: [],
    riskLevel: item.riskLevel || (item.alert ? 'alert' : 'clean'),
    raw: item
  };
}

const UNIFIED_MAP = {};
RADAR_ITEMS.forEach(r => { UNIFIED_MAP[r.id] = normalizeUnified('radar', r); });
DISC_ITEMS.forEach(d => { UNIFIED_MAP[d.id] = normalizeUnified('discovery', d); });

function getUnifiedById(id) {
  return UNIFIED_MAP[id] || null;
}

function getAllAlerts() {
  const list = [];
  RADAR_ITEMS.forEach(r => {
    if (r.category === 'Security & Safety') list.push(UNIFIED_MAP[r.id]);
  });
  DISC_ITEMS.forEach(d => {
    if (d.riskLevel === 'alert' || d.alert) list.push(UNIFIED_MAP[d.id]);
  });
  return list;
}

function formatShortDate(iso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return iso || '';
  const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const parts = iso.slice(0, 10).split('-');
  return (months[parseInt(parts[1], 10) - 1] || parts[1]) + ' ' + parseInt(parts[2], 10);
}

function daysSince(iso, refIso) {
  if (!iso || !/^\d{4}-\d{2}-\d{2}/.test(iso)) return 9999;
  const ref = refIso && /^\d{4}-\d{2}-\d{2}/.test(refIso) ? Date.parse(refIso.slice(0, 10)) : Date.now();
  const ts = Date.parse(iso.slice(0, 10));
  if (isNaN(ts) || isNaN(ref)) return 9999;
  return Math.max(0, Math.round((ref - ts) / 86400000));
}

let toastTimer = null;
function showToast(msg) {
  const el = document.getElementById('toast');
  if (!el) return;
  el.textContent = msg;
  el.classList.remove('hidden');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => el.classList.add('hidden'), 1800);
}

function copyText(text, btn, okLabel) {
  if (!text) return;
  const done = () => {
    showToast(okLabel || 'Copied');
    if (btn) {
      const orig = btn.innerHTML;
      btn.innerHTML = icon('check') + '<span>Copied</span>';
      setTimeout(() => { btn.innerHTML = orig; }, 1300);
    }
  };
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(text).then(done).catch(() => fallbackCopy(text, done));
  } else {
    fallbackCopy(text, done);
  }
}

function fallbackCopy(text, cb) {
  const ta = document.createElement('textarea');
  ta.value = text;
  ta.style.position = 'fixed';
  ta.style.opacity = '0';
  document.body.appendChild(ta);
  ta.select();
  try { document.execCommand('copy'); } catch (_e) { /* ignore */ }
  document.body.removeChild(ta);
  if (cb) cb();
}

function applyTheme(theme) {
  APP_STATE.theme = theme === 'dark' ? 'dark' : 'light';
  document.documentElement.setAttribute('data-theme', APP_STATE.theme);
  const ico = document.getElementById('theme-ico');
  if (ico) ico.innerHTML = icon(APP_STATE.theme === 'dark' ? 'sun' : 'moon');
  const hex = APP_STATE.theme === 'dark' ? '#0f1115' : '#fcfcfa';
  const ml = document.getElementById('meta-theme-light');
  const md = document.getElementById('meta-theme-dark');
  if (ml) ml.setAttribute('content', hex);
  if (md) md.setAttribute('content', hex);
  saveState();
}

function updateGlobalCounters() {
  const count = Object.keys(APP_STATE.statusById).filter(k => APP_STATE.statusById[k] && APP_STATE.statusById[k] !== 'skip').length;
  const topEl = document.getElementById('saved-count-top');
  if (topEl) topEl.textContent = String(count);
}

function formatCompactVel(v) {
  if (!v || v <= 0) return '';
  if (v >= 1000) return '+' + (v / 1000).toFixed(1).replace(/\.0$/, '') + 'k/d';
  return '+' + Math.round(v) + '/d';
}

/* Scannable 3-lane Type-Anchor Row (SVG Icon | Title + non-redundant Category + 1-line summary | Metric/Status) */
function renderCleanRow(item, opts) {
  const st = getItemStatus(item.id);
  const saved = st && st !== 'skip';
  const tk = item.topicKind || item.category || 'Tools';
  const km = categoryMeta(tk);
  const hidePill = !!(opts && opts.inGroup);

  let statMain = '';
  let statSub = '';
  let statMainCls = '';
  let statSubCls = '';
  if (item.riskLevel === 'alert') {
    statMain = 'Alert';
    statSub = 'Review';
    statMainCls = 'stat-risk';
  } else if (item.kind === 'radar') {
    statMain = item.badge || 'Watch';
    statSub = item.date ? formatShortDate(item.date) : '';
    statMainCls = item.badge === 'Adopt' ? 'stat-ok' : (item.badge === 'Trial' ? 'stat-accent' : '');
  } else if (item.metric && item.metric !== 'Release') {
    statMain = item.metric.replace(/\s+(stars|downloads|dl|pulls|installs|pts)$/i, function (_m, u) {
      return u.toLowerCase() === 'upvotes' ? ' ↑' : '';
    });
    statSub = item.velocityPerDay >= 20 ? formatCompactVel(item.velocityPerDay) : (item.riskLevel === 'sandbox' ? 'Sandboxed' : (item.date ? formatShortDate(item.date) : ''));
    // Match approved plan: top metric stays bold dark ink, velocity/sandbox highlight is green below it
    statSubCls = item.velocityPerDay >= 20 || item.riskLevel === 'sandbox' ? 'stat-ok' : '';
  } else {
    statMain = 'Release';
    statSub = item.date ? formatShortDate(item.date) : '';
  }

  const cls = (opts && opts.cls) || 'row-open';
  const saveCls = (opts && opts.saveCls) || 'row-save';
  const shortT = item.shortTitle || item.title;
  const showOwner = item.owner && item.owner.toLowerCase() !== shortT.toLowerCase();
  const pillLabel = tk === 'Skills' ? 'Skill' : tk;
  const q = (opts && opts.query) || '';
  const isSel = !!(opts && opts.selected);

  // Avoid repeating category in source line when pill already says it
  const srcText = String(item.source || item.platform || '');
  const showSrc = srcText && (hidePill ? true : srcText.toLowerCase() !== tk.toLowerCase());
  const cleanSrc = showSrc ? srcText.replace(/^Rising\s+Skills$/i, 'GitHub').replace(/^Rising\s+MCP$/i, 'GitHub') : '';
  const showSave = !(opts && opts.hideSave);

  return '<article class="feed-row pressable ' + cls + (isSel ? ' selected' : '') + '" data-id="' + esc(item.id) + '">' +
    '<span class="row-avatar ' + km.tone + '" aria-hidden="true">' + icon(km.ico) + '</span>' +
    '<div class="feed-row-main">' +
      '<div class="feed-row-head">' +
        '<h3 class="feed-row-title"><button type="button" class="feed-row-title-btn ' + cls + '" data-id="' + esc(item.id) + '">' + highlightText(shortT, q) + '</button></h3>' +
        (showOwner ? '<span class="row-owner">' + highlightText(item.owner, q) + '</span>' : '') +
        (!hidePill ? '<span class="kind-pill ' + km.tone + '">' + esc(pillLabel) + '</span>' : '') +
      '</div>' +
      (item.desc ? '<p class="feed-row-desc">' + highlightText(item.desc, q) + '</p>' : '') +
      '<div class="feed-row-meta">' +
        (cleanSrc ? '<span>' + esc(cleanSrc) + '</span>' : '') +
        (item.date && statSub !== formatShortDate(item.date) ? '<span>' + (cleanSrc ? '· ' : '') + esc(formatShortDate(item.date)) + '</span>' : '') +
      '</div>' +
    '</div>' +
    '<div class="feed-row-right">' +
      '<div class="row-stat tabular">' +
        '<div class="row-stat-main ' + statMainCls + '">' + esc(statMain) + '</div>' +
        (statSub ? '<div class="row-stat-sub ' + statSubCls + '">' + esc(statSub) + '</div>' : '') +
      '</div>' +
      (showSave
        ? '<button type="button" class="btn-icon-quiet feed-row-save pressable ' + saveCls + (saved ? ' saved' : '') + '" data-id="' + esc(item.id) + '" aria-label="' + (saved ? 'Remove bookmark for ' : 'Save ') + esc(item.title) + '" title="' + (saved ? 'Saved' : 'Save') + '">' + icon(saved ? 'bookmarkFill' : 'bookmark') + '</button>'
        : '') +
    '</div>' +
  '</article>';
}
