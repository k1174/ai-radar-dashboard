/* View 6: Workspace Health & CLI Recipes (handles hosted GitHub Pages cleanly when .agents/ is absent). */
function renderWorkspace() {
  const root = document.getElementById('ws-root');
  if (!root) return;
  const commands = Array.isArray(DATA.commands) ? DATA.commands : [];
  const cleanup = Array.isArray(DATA.cleanup_rows) ? DATA.cleanup_rows : [];

  let leftHtml = '';
  if (AUDIT.available) {
    const tokens = Number(AUDIT.total_tokens_est) || 0;
    const budget = 3000;
    const pct = Math.min(100, Math.round((tokens / budget) * 100));
    const findings = Array.isArray(AUDIT.findings) ? AUDIT.findings : [];
    const skills = Array.isArray(AUDIT.skills) ? AUDIT.skills : [];
    leftHtml = '<div class="card panel-pad view-stack" style="gap:14px;">' +
      '<div class="panel-head" style="margin:0;"><div><h2 class="panel-title">.agents/ Always-On Token Budget</h2>' +
      '<div class="muted-text text-xs">' + (AUDIT.rule_files || []).length + ' rule file(s) · ' + skills.length + ' skill(s)</div></div>' +
      '<span class="tag ' + (findings.length ? 'tag-warn' : 'tag-ok') + '">' + (findings.length ? findings.length + ' finding' + (findings.length === 1 ? '' : 's') : 'Clean') + '</span></div>' +
      '<div><div style="display:flex;justify-content:space-between;font-size:12px;margin-bottom:5px;"><span><strong class="tabular">' + tokens.toLocaleString() + '</strong> est. tokens</span><span class="muted-text tabular">' + pct + '% of ' + budget.toLocaleString() + ' target</span></div>' +
      '<div class="meter-track"><div class="meter-fill" style="width:' + pct + '%;background:' + (pct > 85 ? 'var(--warn)' : 'var(--ok)') + ';"></div></div></div>' +
      (findings.length
        ? '<div class="table-wrap"><table class="data-table"><thead><tr><th>Severity</th><th>File</th><th>Finding</th></tr></thead><tbody>' +
          findings.map(f => '<tr><td><span class="tag tag-warn">' + esc(f.severity || 'warn') + '</span></td><td class="mono text-xs">' + esc(f.target || f.path || '') + '</td><td>' + esc(f.message || '') + '</td></tr>').join('') +
          '</tbody></table></div>'
        : '<div class="kv-box" style="color:var(--ok);border-color:var(--ok-border);background:var(--ok-soft);">All rule files and skills pass frontmatter, link, and overlap checks.</div>') +
      (cleanup.length
        ? '<div><div class="kv-lbl" style="margin-bottom:6px;">Recent Skill Cleanup</div><div class="table-wrap"><table class="data-table"><thead><tr><th>Skill</th><th>Before</th><th>After</th><th>Status</th></tr></thead><tbody>' +
          cleanup.map(c => '<tr><td><strong>' + esc(c.skill) + '</strong></td><td class="tabular">' + esc(c.before) + '</td><td class="tabular">' + esc(c.after) + '</td><td class="muted-text">' + esc(c.status) + '</td></tr>').join('') +
          '</tbody></table></div></div>'
        : '') +
    '</div>';
  } else {
    leftHtml = '<div class="card panel-pad view-stack" style="gap:12px;">' +
      '<div class="panel-head" style="margin:0;"><h2 class="panel-title">Hosted Static View</h2><span class="tag">GitHub Pages</span></div>' +
      '<p class="m-0" style="color:var(--fg-2);line-height:1.55;">Local <code>.agents/</code> workspace files are intentionally excluded from the public hosted dashboard. Run the audit and rebuild locally to inspect your token budget and skill hygiene.</p>' +
      '<div class="cmd-block"><code>python .agents/skills/ai-radar/scripts/audit_agents.py</code>' +
      '<button type="button" class="btn btn-sm pressable ws-copy" data-cmd="python .agents/skills/ai-radar/scripts/audit_agents.py">' + icon('copy') + '<span>Copy</span></button></div>' +
    '</div>';
  }

  const rightHtml = '<div class="card panel-pad view-stack" style="gap:10px;">' +
    '<h2 class="panel-title">CLI Recipes</h2>' +
    commands.map(c =>
      '<div style="display:flex;flex-direction:column;gap:4px;">' +
        '<div class="muted-text text-xs" style="font-weight:600;">' + esc(c.label) + '</div>' +
        '<div class="cmd-block"><code>' + esc(c.cmd) + '</code>' +
        '<button type="button" class="btn btn-sm pressable ws-copy" data-cmd="' + esc(c.cmd) + '">' + icon('copy') + '<span>Copy</span></button></div>' +
      '</div>'
    ).join('') +
  '</div>';

  root.innerHTML = '<div class="ws-grid">' + leftHtml + rightHtml + '</div>';
  root.querySelectorAll('.ws-copy').forEach(b => b.addEventListener('click', function () {
    copyText(b.dataset.cmd, this, 'Command copied');
  }));
}
