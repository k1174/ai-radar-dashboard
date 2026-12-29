/* Optional concentric SVG Quadrant Map rendered inside Explore -> Curated -> Filters. */
const RADAR_QUAD_COLORS = ['var(--c1)', 'var(--c2)', 'var(--c3)', 'var(--c5)'];

function renderRadarSvgOnly(filteredItems) {
  const quads = Array.from(new Set(RADAR_ITEMS.map(r => r.quadrant || 'General'))).slice(0, 4);
  while (quads.length < 4) quads.push('Other');
  const rings = ['Adopt', 'Trial', 'Assess', 'Watch'];
  const radii = [46, 86, 122, 152];
  const cx = 170;
  const cy = 170;

  let svg = '<svg viewBox="0 0 340 340" role="img" aria-label="Tech Radar quadrant map">';
  radii.slice().reverse().forEach((rad, ri) => {
    svg += '<circle cx="' + cx + '" cy="' + cy + '" r="' + rad + '" fill="var(--accent)" fill-opacity="' + (0.02 + ri * 0.015) + '" stroke="var(--border-strong)" stroke-width="1"/>';
  });
  svg += '<line x1="18" y1="' + cy + '" x2="322" y2="' + cy + '" stroke="var(--border-strong)" stroke-dasharray="3 3"/>';
  svg += '<line x1="' + cx + '" y1="18" x2="' + cx + '" y2="322" stroke="var(--border-strong)" stroke-dasharray="3 3"/>';
  rings.forEach((rn, i) => {
    svg += '<text x="' + (cx + 4) + '" y="' + (cy - radii[i] + 13) + '" fill="var(--muted)" font-size="12">' + esc(rn) + '</text>';
  });

  const activeIds = {};
  (filteredItems || []).forEach(it => { activeIds[it.id] = true; });
  const quadCounters = [0, 0, 0, 0];

  RADAR_ITEMS.forEach((it, idx) => {
    const qi = Math.max(0, quads.indexOf(it.quadrant || 'General')) % 4;
    const ri = Math.max(0, rings.indexOf(it.ring || 'Watch'));
    const rMin = ri === 0 ? 16 : radii[ri - 1] + 12;
    const rMax = radii[ri] - 10;
    const posIdx = quadCounters[qi]++;
    const theta = qi * (Math.PI / 2) + 0.24 + (((posIdx * 37 + idx * 13) % 100) / 100) * (Math.PI / 2 - 0.48);
    const dist = rMin + (((posIdx * 53 + idx * 17) % 100) / 100) * Math.max(8, rMax - rMin);
    const x = cx + Math.cos(theta) * dist;
    const y = cy + Math.sin(theta) * dist;
    const isMatch = !!activeIds[it.id];
    const color = it.category === 'Security & Safety' ? 'var(--risk)' : RADAR_QUAD_COLORS[qi];
    svg += '<g class="radar-dot-g" data-id="' + esc(it.id) + '" style="cursor:pointer;opacity:' + (isMatch ? '1' : '0.18') + ';">' +
      '<title>' + esc(it.title + ' (' + it.ring + ')') + '</title>' +
      '<circle cx="' + x.toFixed(1) + '" cy="' + y.toFixed(1) + '" r="' + (isMatch ? 6 : 4) + '" fill="' + color + '" stroke="var(--surface)" stroke-width="1.5"/>' +
    '</g>';
  });
  svg += '</svg>';

  const host = document.getElementById('radar-svg-host');
  host.innerHTML = svg;
  const ctxIds = (filteredItems || []).map(it => it.id);
  host.querySelectorAll('.radar-dot-g').forEach(g => {
    g.addEventListener('click', () => openDetail(g.dataset.id, ctxIds.length ? ctxIds : [g.dataset.id]));
  });
  document.getElementById('radar-legend').innerHTML = quads.map((q, i) =>
    '<span class="legend-item"><span class="legend-dot" style="background:' + RADAR_QUAD_COLORS[i] + ';"></span>' + esc(q) + '</span>'
  ).join('');
}
