"""Unified verification, data-quality audit, repo-miss probe, E2E check, and safe-stage gate for AI Radar.

Replaces one-off scratch scripts so every AI Radar run has deterministic, verifiable pass/fail evidence.
Safe by default: --stage never runs `git commit` or `git push` unless --push is explicitly passed.
"""

import argparse
import collections
import json
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
DEFAULT_HTML = SKILL_DIR / "dashboard" / "index.html"
DEFAULT_SNAPSHOT = SKILL_DIR / "state" / "snapshots" / "2026-12-29.json"
DEFAULT_STAGE = Path(
    r"C:\Users\Legion\.gemini\antigravity\brain\84a33f2e-09e9-4d31-bb5e-4e7c63e831b4\scratch\ai-radar-dashboard"
)
CHROME_EXE = Path(r"C:\Program Files\Google\Chrome\Application\chrome.exe")

sys.path.insert(0, str(SCRIPT_DIR))
import fetch_radar as fr  # noqa: E402
import render_dashboard as rd  # noqa: E402

PUBLIC_FILES = [
    "scripts/fetch_radar.py",
    "scripts/render_dashboard.py",
    "scripts/test_fetch_radar.py",
    "scripts/radar_gate.py",
    "dashboard_src",
]

E2E_NODE_SCRIPT = r"""
const { spawn } = require('child_process');
const fs = require('fs');
const path = require('path');
const os = require('os');
const CHROME = process.argv[2];
const TARGET_URL = process.argv[3];
const PROF = fs.mkdtempSync(path.join(os.tmpdir(), 'radar-e2e-'));
const PORT = 9345;

(async () => {
  const proc = spawn(CHROME, [
    '--headless=new', '--disable-gpu', '--no-sandbox',
    '--user-data-dir=' + PROF, '--remote-debugging-port=' + PORT, 'about:blank'
  ], { stdio: 'ignore' });
  try {
    let targets = null;
    for (let i = 0; i < 40; i++) {
      try { const r = await fetch('http://127.0.0.1:' + PORT + '/json'); if (r.ok) { targets = await r.json(); break; } } catch (_) {}
      await new Promise(r => setTimeout(r, 200));
    }
    if (!targets) throw new Error('Chrome CDP target did not start');
    const ws = new WebSocket(targets.find(t => t.type === 'page').webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    let id = 1; const pending = new Map();
    const consoleErrors = []; const pageErrors = [];
    ws.onmessage = e => {
      const m = JSON.parse(e.data);
      if (m.id && pending.has(m.id)) { pending.get(m.id)(m.result); pending.delete(m.id); }
      else if (m.method === 'Runtime.exceptionThrown') pageErrors.push(m.params.exceptionDetails.text);
      else if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') consoleErrors.push(m.params.args.map(a => a.value || a.description).join(' '));
    };
    const send = (m, params = {}) => new Promise(res => { const k = id++; pending.set(k, res); ws.send(JSON.stringify({ id: k, method: m, params })); });
    const ev = async expr => (await send('Runtime.evaluate', { expression: expr, returnByValue: true })).result.value;

    await send('Runtime.enable'); await send('Page.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false });
    await send('Page.navigate', { url: TARGET_URL });
    await new Promise(r => setTimeout(r, 500));

    const secCardText = await ev(`(document.querySelector('[data-intent="alerts"] .intent-sub') || {}).textContent || ''`);
    const secCardNum = parseInt(secCardText, 10) || 0;
    const reviewBtn = await ev(`!!document.getElementById('today-review-alerts')`);
    if (reviewBtn) await ev(`document.getElementById('today-review-alerts').click();`);
    else await ev(`document.querySelector('[data-intent="alerts"]').click();`);
    await new Promise(r => setTimeout(r, 150));
    const alertRows = await ev(`document.querySelectorAll('#explore-list-host .feed-row').length`);

    await ev(`document.getElementById('explore-clear-quick').click();`);
    await new Promise(r => setTimeout(r, 120));
    const mainText = await ev(`(document.querySelector('main') || {}).textContent || ''`);
    const hasMitnc = mainText.toLowerCase().includes('mitnc');
    const hasPhJunk = mainText.includes('Discussion | Link');
    const scopeAll = await ev(`(document.getElementById('scope-all') || {}).textContent || ''`);

    await ev(`document.querySelector('[data-sq="design"]').click();`);
    await new Promise(r => setTimeout(r, 120));
    const designHash = await ev(`location.hash`);
    const hlCount = await ev(`document.querySelectorAll('mark.hl').length`);

    await ev(`document.getElementById('tab-benchmarks').click();`);
    await new Promise(r => setTimeout(r, 120));
    const takeaways = await ev(`document.querySelectorAll('.takeaway-card').length`);

    await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
    await ev(`document.getElementById('tab-today').click();`);
    await new Promise(r => setTimeout(r, 120));
    const mobTodayOverflow = await ev(`document.documentElement.scrollWidth > window.innerWidth`);
    await ev(`document.getElementById('tab-explore').click(); document.getElementById('explore-clear-quick').click();`);
    await new Promise(r => setTimeout(r, 120));
    const mobExploreOverflow = await ev(`document.documentElement.scrollWidth > window.innerWidth`);

    console.log(JSON.stringify({
      secCardNum, alertRows, alertParity: secCardNum === alertRows,
      hasMitnc, hasPhJunk, scopeAll, designHash, hlCount, takeaways,
      mobTodayOverflow, mobExploreOverflow, consoleErrors, pageErrors
    }));
    ws.close();
  } finally {
    proc.kill();
    try { fs.rmSync(PROF, { recursive: true, force: true }); } catch (_) {}
  }
})();
"""


def _extract_payload(html_path: Path) -> Tuple[str, Dict[str, Any]]:
    html = html_path.read_text(encoding="utf-8")
    m = re.search(r'<script id="radar-payload" type="application/json">(.*?)</script>', html, re.S)
    if not m:
        raise ValueError(f"Missing #radar-payload JSON in {html_path}")
    return html, json.loads(m.group(1))


def _norm_url(u: str) -> str:
    return (u or "").strip().rstrip("/").lower()


def run_unit_tests(scripts_dir: Path = SCRIPT_DIR) -> Tuple[bool, str]:
    proc = subprocess.run(
        [sys.executable, str(scripts_dir / "test_fetch_radar.py")],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    out = (proc.stderr or proc.stdout or "").strip().splitlines()
    summary = out[-1] if out else f"exit={proc.returncode}"
    return proc.returncode == 0, summary


def run_data_audit(html_path: Path = DEFAULT_HTML, public_mode: bool = False) -> Tuple[bool, List[str], Dict[str, Any]]:
    html, payload = _extract_payload(html_path)
    data = payload.get("data") or {}
    radar = data.get("radar_items") or []
    disc = data.get("discovery_items") or []
    errors: List[str] = []

    valid_types = set(rd.CANONICAL_TYPES)
    for r in radar:
        if r.get("type") not in valid_types:
            errors.append(f"Radar item missing/invalid type: {r.get('title')} -> {r.get('type')}")
        if len(r.get("tags") or []) > 2:
            errors.append(f"Radar item >2 tags: {r.get('title')}")

    reg_patches = 0
    for d in disc:
        title = str(d.get("title") or "")
        desc = str(d.get("desc") or "")
        url = str(d.get("url") or "")
        if d.get("type") not in valid_types:
            errors.append(f"Discovery item invalid type: {title} -> {d.get('type')}")
        if len(d.get("tags") or []) > 2:
            errors.append(f"Discovery item >2 tags: {title}")
        if d.get("origin") == "curated":
            errors.append(f"Discovery item falsely marked origin='curated': {title}")
        if rd.NOISE_REPO_RE.search(f"{title} {url} {desc}"):
            errors.append(f"Noise repo leaked: {title}")
        if rd.OFF_TOPIC_RE.search(f"{title} {url} {desc}"):
            errors.append(f"Off-topic repo leaked: {title}")
        if "Discussion | Link" in desc:
            errors.append(f"Product Hunt boilerplate leaked: {title}")
        if "\ufe0f" in desc or "\u200d" in desc:
            errors.append(f"Stray Unicode variation selector/ZWJ in desc: {title}")
        if re.match(r"^MCP Registry:\s*v?\d+\.\d+\.\d+", title, re.I):
            reg_patches += 1

    if reg_patches > 1:
        errors.append(f"Uncollapsed MCP Registry patches: {reg_patches} rows")

    # Regression check on _format_compact trailing zeros
    for val, expected in ((360_401, "360k"), (539_743, "540k"), (10_000_000, "10M")):
        got = rd._format_compact(val)
        if got != expected:
            errors.append(f"_format_compact({val}) = {got}, expected {expected}")

    # Zero-CDN / zero-emoji static bundle guard
    if re.search(r'<script[^>]+src=["\']https?://', html, re.I):
        errors.append("External CDN <script src> detected in bundle")
    if re.search(r'<link[^>]+href=["\']https?://', html, re.I):
        errors.append("External CDN <link> detected in bundle")

    if public_mode:
        if payload.get("audit", {}).get("available") is not False:
            errors.append("PUBLIC LEAK: audit.available must be False")
        if "antigravity-esp32" in html:
            errors.append("PUBLIC LEAK: workspace path 'antigravity-esp32' found in HTML")
        if "sources.local.json" in html:
            errors.append("PUBLIC LEAK: 'sources.local.json' found in HTML")

    du = {_norm_url(d.get("url", "")) for d in disc if d.get("url")}
    overlaps = sum(1 for r in radar if _norm_url(r.get("url", "")) in du)
    by_type = collections.Counter()
    seen_disc = set()
    disc_by_url = {_norm_url(d.get("url", "")): d["id"] for d in disc if d.get("url")}
    for r in radar:
        by_type[r.get("type")] += 1
        uk = _norm_url(r.get("url", ""))
        if uk in disc_by_url:
            seen_disc.add(disc_by_url[uk])
    for d in disc:
        if d["id"] not in seen_disc:
            by_type[d.get("type")] += 1

    stats = {
        "bytes": len(html.encode("utf-8")),
        "radar": len(radar),
        "discovery": len(disc),
        "overlaps": overlaps,
        "unique": len(radar) + len(disc) - len(seen_disc),
        "types": dict(by_type.most_common()),
        "public_mode": public_mode,
    }
    return len(errors) == 0, errors, stats


def run_e2e_cdp(html_path: Path = DEFAULT_HTML) -> Tuple[bool, List[str], Dict[str, Any]]:
    if not CHROME_EXE.exists():
        return False, [f"Chrome not found at {CHROME_EXE}"], {}
    url = html_path.resolve().as_uri()
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
        tf.write(E2E_NODE_SCRIPT)
        js_path = Path(tf.name)
    try:
        proc = subprocess.run(
            ["node", str(js_path), str(CHROME_EXE), url],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=45,
        )
    finally:
        js_path.unlink(missing_ok=True)

    if proc.returncode != 0:
        return False, [f"CDP script failed (exit {proc.returncode}): {proc.stderr.strip()[:300]}"], {}
    res = json.loads((proc.stdout or "{}").strip().splitlines()[-1])
    errs: List[str] = []
    if not res.get("alertParity"):
        errs.append(f"Alert parity mismatch: Today={res.get('secCardNum')} vs Explore={res.get('alertRows')}")
    if res.get("hasMitnc"):
        errs.append("Noise 'mitnc' visible in rendered <main>")
    if res.get("hasPhJunk"):
        errs.append("Boilerplate 'Discussion | Link' visible in rendered <main>")
    if res.get("mobTodayOverflow"):
        errs.append("Horizontal overflow on Today at 390px")
    if res.get("mobExploreOverflow"):
        errs.append("Horizontal overflow on Explore at 390px")
    if res.get("takeaways", 0) < 3:
        errs.append(f"Benchmarks takeaway cards < 3: {res.get('takeaways')}")
    if res.get("hlCount", 0) < 1:
        errs.append("Search highlight <mark class='hl'> count is 0 for 'design'")
    if res.get("consoleErrors"):
        errs.append(f"Console errors: {res['consoleErrors']}")
    if res.get("pageErrors"):
        errs.append(f"Page errors: {res['pageErrors']}")
    return len(errs) == 0, errs, res


def probe_repo(target: str, html_path: Path = DEFAULT_HTML) -> Dict[str, Any]:
    """Diagnose why any GitHub repo/URL is present or missing in AI Radar."""
    m = re.search(r"(?:github\.com/)?([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", target.strip())
    if not m:
        raise ValueError(f"Could not parse owner/repo from: {target}")
    full_name = m.group(1).rstrip("/").removesuffix(".git") if hasattr(str, "removesuffix") else re.sub(r"\.git$", "", m.group(1).rstrip("/"))

    html, _ = _extract_payload(html_path)
    present = full_name.lower() in html.lower() or f"/{full_name.split('/')[-1].lower()}" in html.lower()

    ctx = fr.SSL_CONTEXT
    def _get(url: str) -> Any:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": fr.USER_AGENT, "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=14, context=ctx) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    repo: Dict[str, Any] = {}
    root_files: List[str] = []
    hn_hits: List[Tuple[str, int, str]] = []
    api_err = ""
    try:
        repo = _get(f"https://api.github.com/repos/{full_name}")
        contents = _get(f"https://api.github.com/repos/{full_name}/contents")
        if isinstance(contents, list):
            root_files = [str(c.get("name")) for c in contents]
    except Exception as exc:
        api_err = str(exc)

    try:
        hn = _get(f"https://hn.algolia.com/api/v1/search?query={urllib.parse.quote(full_name.split('/')[-1])}&tags=story&hitsPerPage=3")
        hn_hits = [(str(x.get("title")), int(x.get("points") or 0), str(x.get("created_at") or "")[:10]) for x in hn.get("hits", [])]
    except Exception:
        pass

    desc = str(repo.get("description") or "")
    topics = list(repo.get("topics") or [])
    stars = int(repo.get("stargazers_count") or 0)
    created = str(repo.get("created_at") or "")[:10]
    pushed = str(repo.get("pushed_at") or "")[:10]
    conventions = [f for f in root_files if f in (".agents", ".claude-plugin", ".cursor-plugin", "SKILL.md", "AGENTS.md", "CLAUDE.md", "skills", "plugins")]
    ai_ok = fr._is_ai_dev_repo(full_name, desc, topics) if repo else None
    vel = fr.compute_stars_per_day(stars, repo.get("created_at") or "") if repo else 0.0

    reasons: List[str] = []
    if not present and repo:
        if not topics:
            reasons.append("Zero GitHub topics (topics: [])")
        if ai_ok is False:
            reasons.append("Blocked by _is_ai_dev_repo() filter")
        if not any(k in desc.lower() for k in ("skill", "mcp", "harness")):
            reasons.append("Description lacks skill/mcp/harness keywords")
        if max([p for _, p, _ in hn_hits] or [0]) < 100:
            reasons.append("Below HN Show HN >=100pt threshold")
        if conventions and "SKILL.md" not in conventions:
            reasons.append(f"Uses convention markers {conventions} (no root SKILL.md)")
        if vel < 300:
            reasons.append(f"Steady velocity (+{vel}/d) rarely spikes GitHub Trending")

    return {
        "repo": full_name,
        "in_dashboard": present,
        "stars": stars,
        "stars_per_day": vel,
        "created": created,
        "pushed": pushed,
        "topics": topics,
        "description": desc,
        "conventions": conventions,
        "matches_ai_filter": ai_ok,
        "hn_top": hn_hits,
        "likely_reasons": reasons,
        "api_error": api_err,
    }


def stage_public_repo(stage_dir: Path, do_push: bool = False, commit_msg: str = "") -> Tuple[bool, List[str]]:
    """Copy allowlisted public files into staging repo, test, render, leak-check, and optionally push."""
    if not stage_dir.exists():
        return False, [f"Staging repo not found: {stage_dir}"]

    notes: List[str] = []
    for rel in PUBLIC_FILES:
        src = SKILL_DIR / rel
        dst = stage_dir / rel
        if not src.exists():
            continue
        if src.is_dir():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)
        else:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)

    snap_src = SKILL_DIR / "state" / "snapshots"
    snap_dst = stage_dir / "state" / "snapshots"
    if snap_src.exists():
        snap_dst.mkdir(parents=True, exist_ok=True)
        for p in snap_src.glob("*.json"):
            shutil.copy2(p, snap_dst / p.name)

    ok_tests, test_msg = run_unit_tests(stage_dir / "scripts")
    notes.append(f"Tests: {'PASS' if ok_tests else 'FAIL'} ({test_msg})")
    if not ok_tests:
        return False, notes

    out_html = stage_dir / "index.html"
    ren = subprocess.run(
        [sys.executable, str(stage_dir / "scripts" / "render_dashboard.py"), "--out", str(out_html)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if ren.returncode != 0:
        notes.append(f"Render FAILED: {ren.stderr.strip()[:250]}")
        return False, notes
    notes.append(f"Render: PASS ({(ren.stdout or '').strip()})")

    ok_aud, aud_errs, stats = run_data_audit(out_html, public_mode=True)
    notes.append(f"Public Audit & Leak Guard: {'PASS' if ok_aud else 'FAIL'} (unique={stats['unique']}, bytes={stats['bytes']:,})")
    if not ok_aud:
        notes.extend(f"  - {e}" for e in aud_errs)
        return False, notes

    st = subprocess.run(["git", "-C", str(stage_dir), "status", "-s"], capture_output=True, text=True)
    changed = (st.stdout or "").strip()
    notes.append(f"Pending changes:\n{changed or '(clean — nothing to push)'}")

    if not do_push:
        notes.append("DRY-RUN: Stopped before commit/push (pass --push after user approval).")
        return True, notes

    if not changed:
        notes.append("Nothing to commit or push.")
        return True, notes

    msg = commit_msg or "chore(radar): verified refresh and gate check"
    for cmd in (
        ["git", "-C", str(stage_dir), "add", "index.html", "scripts", "dashboard_src", "state/snapshots"],
        ["git", "-C", str(stage_dir), "commit", "-m", msg],
        ["git", "-C", str(stage_dir), "push", "origin", "main"],
    ):
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode != 0:
            notes.append(f"Git FAILED ({' '.join(cmd[3:])}): {(r.stderr or r.stdout).strip()[:250]}")
            return False, notes
    notes.append("PUSHED cleanly to origin/main.")
    return True, notes


def main() -> int:
    parser = argparse.ArgumentParser(description="AI Radar verification, probe, audit, E2E, and safe-stage gate.")
    parser.add_argument("--all", action="store_true", help="Run tests, rebuild local HTML, audit, and CDP E2E")
    parser.add_argument("--audit", action="store_true", help="Run data/taxonomy/noise/leak audit")
    parser.add_argument("--e2e", action="store_true", help="Run headless Chrome CDP runtime checks")
    parser.add_argument("--probe", type=str, default="", help="Diagnose why owner/repo or GitHub URL is missing")
    parser.add_argument("--stage", action="store_true", help="Stage allowlisted public files + leak guard (dry-run)")
    parser.add_argument("--push", action="store_true", help="Commit & push staged repo (requires explicit approval)")
    parser.add_argument("-m", "--message", type=str, default="", help="Commit message when using --push")
    parser.add_argument("--html", type=Path, default=DEFAULT_HTML, help="Dashboard HTML path")
    parser.add_argument("--stage-dir", type=Path, default=DEFAULT_STAGE, help="Staging clone path")
    args = parser.parse_args()

    if not any((args.all, args.audit, args.e2e, args.probe, args.stage, args.push)):
        args.all = True

    overall_ok = True
    rows: List[Tuple[str, str, str]] = []

    if args.all:
        ok_t, t_msg = run_unit_tests()
        rows.append(("Unit Tests", "PASS" if ok_t else "FAIL", t_msg))
        overall_ok &= ok_t

        ren = subprocess.run(
            [sys.executable, str(SCRIPT_DIR / "render_dashboard.py"), "--out", str(args.html)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        ok_r = ren.returncode == 0
        rows.append(("Local Render", "PASS" if ok_r else "FAIL", (ren.stdout or ren.stderr).strip()))
        overall_ok &= ok_r

    if args.all or args.audit:
        ok_a, errs_a, stats_a = run_data_audit(args.html, public_mode=False)
        rows.append(("Data & Bundle Audit", "PASS" if ok_a else "FAIL", f"unique={stats_a['unique']} (radar={stats_a['radar']}, disc={stats_a['discovery']}, overlaps={stats_a['overlaps']})"))
        for e in errs_a:
            print(f"  [AUDIT FAIL] {e}")
        overall_ok &= ok_a

    if args.all or args.e2e:
        ok_e, errs_e, res_e = run_e2e_cdp(args.html)
        detail = f"alerts={res_e.get('secCardNum')}/{res_e.get('alertRows')}, hl={res_e.get('hlCount')}, mobOverflow={res_e.get('mobTodayOverflow') or res_e.get('mobExploreOverflow')}, errs={len(res_e.get('consoleErrors', []))+len(res_e.get('pageErrors', []))}"
        rows.append(("Headless Chrome E2E", "PASS" if ok_e else "FAIL", detail if ok_e else "; ".join(errs_e)))
        overall_ok &= ok_e

    if rows:
        print("\n=== AI RADAR VERIFICATION GATE ===")
        for check, status, detail in rows:
            print(f"  [{status}] {check:22} | {detail}")

    if args.probe:
        report = probe_repo(args.probe, html_path=args.html)
        print("\n=== REPO PROBE ===")
        print(json.dumps(report, indent=2, ensure_ascii=False))

    if args.stage or args.push:
        ok_s, notes = stage_public_repo(args.stage_dir, do_push=args.push, commit_msg=args.message)
        print("\n=== SAFE STAGE GATE ===")
        for line in notes:
            print(" ", line)
        overall_ok &= ok_s

    return 0 if overall_ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
