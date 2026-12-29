/* View 5: Interactive Ecosystem Graph — Layered SVG with Lineage Highlighting & Side Inspector. */
function renderGraph() {
  const root = document.getElementById('graph-root');
  if (!root) return;
  const layers = Array.isArray(GRAPH_DATA.layers) ? GRAPH_DATA.layers : [];
  const nodes = Array.isArray(GRAPH_DATA.nodes) ? GRAPH_DATA.nodes : [];
  const edges = Array.isArray(GRAPH_DATA.edges) ? GRAPH_DATA.edges : [];
  if (!nodes.length) {
    root.innerHTML = '<div class="empty-state">No ecosystem graph nodes configured.</div>';
    return;
  }

  const selId = APP_STATE.graph.selectedId && nodes.some(n => n.id === APP_STATE.graph.selectedId)
    ? APP_STATE.graph.selectedId
    : nodes[0].id;
  APP_STATE.graph.selectedId = selId;

  const connected = {};
  connected[selId] = true;
  const incoming = [];
  const outgoing = [];
  edges.forEach(e => {
    const a = e[0];
    const b = e[1];
    if (a === selId) { connected[b] = true; outgoing.push(b); }
    if (b === selId) { connected[a] = true; incoming.push(a); }
  });

  const layerCount = Math.max(1, layers.length);
  const w = 860;
  const rowH = 92;
  const h = layerCount * rowH + 40;
  const labelW = 152;
  const padR = 24;
  const pos = {};
  const byLayer = {};
  nodes.forEach(n => {
    const l = Number(n.layer) || 0;
    if (!byLayer[l]) byLayer[l] = [];
    byLayer[l].push(n);
  });

  Object.keys(byLayer).forEach(lk => {
    const l = Number(lk);
    const list = byLayer[lk];
    const slotW = (w - labelW - padR) / list.length;
    list.forEach((n, idx) => {
      pos[n.id] = {
        x: labelW + slotW * idx + slotW / 2,
        y: 46 + l * rowH,
        maxW: Math.max(92, slotW - 14)
      };
    });
  });

  let svg = '<svg viewBox="0 0 ' + w + ' ' + h + '" role="img" aria-label="AI Ecosystem architecture graph">';
  layers.forEach((lbl, l) => {
    const y = 46 + l * rowH;
    svg += '<line x1="12" y1="' + (y + 42) + '" x2="' + (w - 12) + '" y2="' + (y + 42) + '" stroke="var(--border)" stroke-dasharray="3 3"/>';
    svg += '<text x="12" y="' + (y + 4) + '" fill="var(--muted)" font-size="12" font-weight="600">' + esc(String(lbl).slice(0, 18)) + '</text>';
  });

  edges.forEach(e => {
    const p1 = pos[e[0]];
    const p2 = pos[e[1]];
    if (!p1 || !p2) return;
    const active = e[0] === selId || e[1] === selId;
    svg += '<line x1="' + p1.x.toFixed(1) + '" y1="' + p1.y.toFixed(1) + '" x2="' + p2.x.toFixed(1) + '" y2="' + p2.y.toFixed(1) + '" ' +
      'stroke="' + (active ? 'var(--accent)' : 'var(--border-strong)') + '" stroke-width="' + (active ? '2' : '1') + '" stroke-opacity="' + (active ? '0.95' : '0.45') + '"/>';
  });

  nodes.forEach(n => {
    const p = pos[n.id];
    if (!p) return;
    const isSel = n.id === selId;
    const isConn = !!connected[n.id];
    const rawLbl = String(n.label || n.id);
    const maxChars = Math.max(8, Math.floor((p.maxW - 16) / 6.9));
    const lbl = rawLbl.length > maxChars ? rawLbl.slice(0, maxChars - 1) + '…' : rawLbl;
    const boxW = Math.min(p.maxW, Math.max(86, lbl.length * 6.9 + 20));
    svg += '<g class="g-node" data-nid="' + esc(n.id) + '" style="cursor:pointer;opacity:' + (isConn ? '1' : '0.32') + ';">' +
      '<title>' + esc(rawLbl) + '</title>' +
      '<rect x="' + (p.x - boxW / 2).toFixed(1) + '" y="' + (p.y - 16).toFixed(1) + '" width="' + boxW.toFixed(1) + '" height="32" rx="8" ' +
      'fill="' + (isSel ? 'var(--accent)' : 'var(--surface)') + '" stroke="' + (isSel ? 'var(--accent)' : 'var(--border-strong)') + '" stroke-width="1.3"/>' +
      '<text x="' + p.x.toFixed(1) + '" y="' + (p.y + 4).toFixed(1) + '" text-anchor="middle" font-size="12" font-weight="600" fill="' + (isSel ? 'var(--bg)' : 'var(--fg)') + '">' + esc(lbl) + '</text>' +
    '</g>';
  });
  svg += '</svg>';

  const selNode = nodes.find(n => n.id === selId);
  const linkedRadar = selNode && selNode.radar_id ? getUnifiedById(selNode.radar_id) : null;
  const nodeLabel = id => { const found = nodes.find(n => n.id === id); return found ? found.label : id; };

  let insp = '<div class="card panel-pad view-stack" style="gap:12px;">' +
    '<div><div class="detail-kicker">' + esc(layers[selNode.layer] || 'Layer') + '</div>' +
    '<h2 class="panel-title" style="font-size:16px;">' + esc(selNode.label) + '</h2></div>';
  if (linkedRadar) {
    insp += '<div class="kv-box"><div class="kv-lbl">Linked Radar Entry</div>' +
      '<div class="kv-val" style="margin:2px 0 6px;">' + esc(linkedRadar.title) + '</div>' +
      '<button type="button" class="btn btn-sm btn-primary pressable" id="g-open-radar">Open details</button></div>';
  }
  insp += '<div><div class="kv-lbl" style="margin-bottom:6px;">Upstream (' + incoming.length + ')</div>' +
    (incoming.length ? '<div style="display:flex;flex-wrap:wrap;gap:6px;">' + incoming.map(id => '<button type="button" class="chip pressable g-jump" data-nid="' + esc(id) + '">' + esc(nodeLabel(id)) + '</button>').join('') + '</div>' : '<span class="muted-text text-xs">Entry layer</span>') +
  '</div>' +
  '<div><div class="kv-lbl" style="margin-bottom:6px;">Downstream (' + outgoing.length + ')</div>' +
    (outgoing.length ? '<div style="display:flex;flex-wrap:wrap;gap:6px;">' + outgoing.map(id => '<button type="button" class="chip pressable g-jump" data-nid="' + esc(id) + '">' + esc(nodeLabel(id)) + '</button>').join('') + '</div>' : '<span class="muted-text text-xs">Leaf node</span>') +
  '</div></div>';

  root.innerHTML = '<div class="card panel-pad"><div class="panel-head"><h2 class="panel-title">Ecosystem Lineage Map</h2><span class="muted-text text-xs">Click any node to highlight connections</span></div><div class="graph-svg-host">' + svg + '</div></div>' + insp;

  root.querySelectorAll('.g-node, .g-jump').forEach(el => {
    el.addEventListener('click', () => {
      APP_STATE.graph.selectedId = el.dataset.nid;
      renderGraph();
    });
  });
  const op = document.getElementById('g-open-radar');
  if (op && linkedRadar) op.addEventListener('click', () => openDetail(linkedRadar.id, [linkedRadar.id]));
}
