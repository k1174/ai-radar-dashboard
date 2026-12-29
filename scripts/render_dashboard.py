"""Generate a portable, zero-CDN interactive AI Radar HTML dashboard from live JSON & snapshots."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Set, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
DEFAULT_DATA = SKILL_DIR / "resources" / "dashboard_data.json"
DEFAULT_SNAPSHOTS = SKILL_DIR / "state" / "snapshots"
DEFAULT_OUT = SKILL_DIR / "dashboard" / "index.html"

sys.path.insert(0, str(SCRIPT_DIR))
import audit_agents  # noqa: E402


def load_snapshots(snapshots_dir: Path) -> List[Dict[str, Any]]:
    """Load dated snapshot JSON files sorted chronologically."""
    if not snapshots_dir.exists():
        return []
    snaps: List[Dict[str, Any]] = []
    for path in sorted(snapshots_dir.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("date"):
                snaps.append(data)
        except (json.JSONDecodeError, OSError):
            continue
    snaps.sort(key=lambda s: str(s.get("date", "")))
    return snaps


def _norm_url(url: str) -> str:
    return (url or "").strip().rstrip("/").lower()


def _extract_metric(title: str, fallback: str = "Live Feed") -> Tuple[str, int]:
    """Extract a short metric label and numeric sort value from feed item titles."""
    m = re.search(r"\(([\d,]+)\s*(stars|downloads|dl|pulls|likes|upvotes|pts|reactions)", title or "", re.I)
    if m:
        val = int(m.group(1).replace(",", ""))
        unit = m.group(2).lower()
        unit_label = "dl" if unit == "downloads" else unit
        return f"{val:,} {unit_label}", val
    return fallback, 100


def _map_snapshot_item(item: Dict[str, Any], snap_date: str) -> Tuple[str, str, str, List[str]]:
    """Map a fetch_radar.py item to (platform, channel, disc_category, flags)."""
    src_id = (item.get("source_id") or "").lower()
    src_name = (item.get("source_name") or "").strip()
    cat = (item.get("category") or "").lower()
    hay = f"{item.get('title', '')} {item.get('summary', '')}".lower()

    if src_id == "dynamic-clawhub" or cat == "clawhub_skills":
        platform, channel, flags = "Skill Registries", "ClawHub", ["Verify SKILL.md", "Live Feed"]
    elif src_id == "dynamic-docker-mcp" or cat == "docker_mcp":
        platform, channel, flags = "MCP & Containers", "Docker Hub MCP", ["Cosign Sandbox", "Live Feed"]
    elif src_id == "dynamic-github":
        if cat == "rising_skills":
            platform, channel, flags = "Skill Registries", "Rising Skills", ["Verify SKILL.md", "Live Feed"]
        elif cat == "breakout_14d":
            platform, channel, flags = "MCP & Containers", "GitHub 14d Breakout", ["Verify Source", "Live Feed"]
        else:
            platform, channel, flags = "MCP & Containers", "Rising MCP", ["Verify Source", "Live Feed"]
    elif src_id == "dynamic-npm" or cat == "npm_mcp":
        platform, channel, flags = "MCP & Containers", "npm MCP", ["Unvetted", "Live Feed"]
    elif src_id == "dynamic-openvsx" or cat == "openvsx_ext":
        platform, channel, flags = "IDE & CLIs", "Open VSX", ["Live Feed"]
    elif src_id == "dynamic-homebrew" or cat == "brew_cli":
        platform, channel, flags = "IDE & CLIs", "Homebrew", ["Live Feed"]
    elif src_id == "dynamic-gitlab":
        platform, channel, flags = "Packages & Code", "GitLab", ["Live Feed"]
    elif src_id == "dynamic-hf-spaces" or cat == "hf_spaces":
        platform, channel, flags = "Papers & Apps", "HF MCP Spaces", ["HF MCP Space", "Live Feed"]
    elif "hf-daily-papers" in src_id:
        platform, channel, flags = "Papers & Apps", "HF Daily Papers", ["HF Paper", "Live Feed"]
    elif "arxiv" in src_id or cat == "papers":
        platform, channel, flags = "Papers & Apps", "arXiv Papers", ["arXiv Paper", "Live Feed"]
    elif src_id == "dynamic-producthunt" or cat == "product_launches":
        platform, channel, flags = "Community & Launches", "Product Hunt AI", ["Live Feed"]
    elif src_id == "dynamic-devto":
        platform, channel, flags = "Community & Launches", "DEV.to", ["Live Feed"]
    elif "lobsters" in src_id:
        platform, channel, flags = "Community & Launches", "Lobste.rs", ["Live Feed"]
    elif src_id == "dynamic-hn":
        platform, channel, flags = "Community & Launches", "HN Signals", ["Live Feed"]
    elif "simonwillison" in src_id:
        platform, channel, flags = "Community & Launches", "Simon Willison", ["Live Feed"]
    else:
        platform = "Packages & Code" if cat in ("models_api", "sdks") else "IDE & CLIs"
        channel = src_name or "Live Feed"
        flags = ["Live Feed"]

    if any(k in hay for k in ("esp32", "esp-idf", "embedded", "firmware", "xtensa")):
        disc_cat = "Embedded (ESP32)"
    elif any(k in hay for k in ("vulnerability", "infostealer", "security fix", "malware", "attack")):
        disc_cat = "Security"
    elif platform == "Papers & Apps":
        disc_cat = "Learning & Research"
    elif any(k in hay for k in ("frontend", "ui ", "css", "tailwind", "playwright", "react", "design")):
        disc_cat = "Frontend & UI"
    elif any(k in hay for k in ("3d ", "blender", "video", "animation", "pixel art", "diagram", "canvas")):
        disc_cat = "3D & Media"
    elif any(k in hay for k in ("awesome-", "catalog", "4,009+", "collection")):
        disc_cat = "Catalogs"
    else:
        disc_cat = "Engineering & Perf"

    return platform, channel, disc_cat, flags


def merge_snapshot_discovery_items(
    data: Dict[str, Any],
    snapshots: List[Dict[str, Any]],
) -> int:
    """Auto-merge live items from the newest snapshot containing 'items' into discovery_items."""
    latest = None
    for snap in reversed(snapshots):
        if isinstance(snap.get("items"), list) and snap["items"]:
            latest = snap
            break
    if not latest:
        return 0

    disc = data.setdefault("discovery_items", [])
    seen_urls: Set[str] = {_norm_url(d.get("url", "")) for d in disc if d.get("url")}
    seen_titles: Set[str] = {(d.get("title") or "").strip().lower() for d in disc}
    snap_date = str(latest.get("date") or datetime.now(timezone.utc).strftime("%Y-%m-%d"))
    added = 0

    for idx, item in enumerate(latest["items"]):
        url = (item.get("url") or "").strip()
        title = (item.get("title") or "").strip()
        if not title or not url:
            continue
        nu = _norm_url(url)
        nt = title.lower()
        if nu in seen_urls or nt in seen_titles:
            continue
        seen_urls.add(nu)
        seen_titles.add(nt)

        platform, channel, disc_cat, flags = _map_snapshot_item(item, snap_date)
        src_clean = re.sub(r"\s+Releases$", "", (item.get("source_name") or "").strip())
        display_title = title
        if src_clean and re.match(r"^v?\d+\.\d+", title) and src_clean.lower() not in title.lower():
            display_title = f"{src_clean}: {title}"
        metric_lbl, metric_val = _extract_metric(title, fallback=snap_date)
        pub = (item.get("published") or "")[:10]
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", pub):
            pub = snap_date

        disc.append(
            {
                "id": f"snap-{snap_date}-{idx}-{item.get('source_id', 'src')}",
                "platform": platform,
                "category": disc_cat,
                "channel": channel,
                "title": display_title,
                "metricLabel": metric_lbl,
                "metricVal": metric_val,
                "date": pub,
                "url": url,
                "desc": (item.get("summary") or f"Auto-ingested from {channel} ({snap_date} snapshot).").strip(),
                "flags": flags,
            }
        )
        added += 1
    return added


def build_payload(
    data_path: Path,
    snapshots_dir: Path,
    tools_json: Path = None,  # type: ignore[assignment]
) -> Dict[str, Any]:
    """Assemble live workspace audit, snapshots, and radar/discovery datasets."""
    data = json.loads(data_path.read_text(encoding="utf-8"))
    snapshots = load_snapshots(snapshots_dir)
    audit = audit_agents.audit_agents_dir(audit_agents.DEFAULT_AGENTS_DIR) if (audit_agents.DEFAULT_AGENTS_DIR / 'skills').exists() else {'rule_files': [], 'skills': [], 'total_always_on_est_tokens': 0, 'findings': []}
    merge_snapshot_discovery_items(data, snapshots)

    # Optionally merge a fresh tool-finder --json export into discovery_items
    if tools_json and tools_json.exists():
        tf = json.loads(tools_json.read_text(encoding="utf-8"))
        existing_titles = {d["title"].lower() for d in data.get("discovery_items", [])}
        topic = (tf.get("topic") or "Custom").title()
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        def _append_tf(item_id: str, platform: str, channel: str, title: str, metric_lbl: str, metric_val: int, url: str, desc: str, flags: List[str], install_cmd: str = "") -> None:
            if not title or title.lower() in existing_titles:
                return
            existing_titles.add(title.lower())
            entry: Dict[str, Any] = {
                "id": item_id,
                "platform": platform,
                "category": topic,
                "channel": channel,
                "title": title,
                "metricLabel": metric_lbl,
                "metricVal": metric_val,
                "date": today,
                "url": url,
                "desc": desc,
                "flags": flags,
            }
            if install_cmd:
                entry["installCmd"] = install_cmd
            data.setdefault("discovery_items", []).append(entry)

        for sk in tf.get("skills_sh", []):
            _append_tf(f"tf-sh-{sk['id']}", "Skill Registries", "skills.sh", sk["id"], f"{int(sk.get('installs', 0)):,} installs", int(sk.get("installs", 0)), sk.get("url", ""), f"Live tool-finder import for `{tf.get('topic')}`.", sk.get("flags", []))
        for ch in tf.get("clawhub", []):
            _append_tf(f"tf-ch-{ch['id']}", "Skill Registries", "ClawHub", ch["id"], f"{int(ch.get('downloads', 0)):,} downloads", int(ch.get("downloads", 0)), ch.get("url", ""), f"ClawHub import for `{tf.get('topic')}`.", ch.get("flags", []))
        for dm in tf.get("docker_mcp", []):
            _append_tf(f"tf-dkr-{dm['id']}", "MCP & Containers", "Docker Hub MCP", dm["name"], f"{int(dm.get('pulls', 0)):,} pulls", int(dm.get("pulls", 0)), dm.get("url", ""), dm.get("description", ""), dm.get("flags", []))
        for ov in tf.get("openvsx", []):
            _append_tf(f"tf-ov-{ov['id']}", "IDE & CLIs", "Open VSX", ov["id"], f"{int(ov.get('downloads', 0)):,} downloads", int(ov.get("downloads", 0)), ov.get("url", ""), ov.get("description", ""), ov.get("flags", []))
        for cr in tf.get("crates", []):
            _append_tf(f"tf-cr-{cr['id']}", "Packages & Code", "crates.io", cr["name"], f"{int(cr.get('downloads', 0)):,} downloads", int(cr.get("downloads", 0)), cr.get("url", ""), cr.get("description", ""), cr.get("flags", []), f"cargo add {cr['name']}")
        for br in tf.get("homebrew", []):
            _append_tf(f"tf-br-{br['id']}", "IDE & CLIs", "Homebrew", br["name"], f"v{br.get('version', '')}", 1000, br.get("url", ""), br.get("description", ""), br.get("flags", []), br.get("install_hint", ""))

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "data": data,
        "snapshots": snapshots,
        "audit": audit,
    }


def _safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safely for inline <script> injection."""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover, interactive-widget=resizes-content" />
  <meta name="color-scheme" content="light dark" />
  <meta name="theme-color" media="(prefers-color-scheme: light)" content="#f6f7f9" />
  <meta name="theme-color" media="(prefers-color-scheme: dark)" content="#0c1017" />
  <title>AI Radar — Portable Intelligence Dashboard</title>
  <style>
    :root {
      --ease-out: cubic-bezier(0.23, 1, 0.32, 1);
      --ease-drawer: cubic-bezier(0.32, 0.72, 0, 1);
      --bg: #f6f7f9;
      --card: #ffffff;
      --card-2: #f0f2f6;
      --border: #dde2ea;
      --border-strong: #c7d0dd;
      --fg: #141923;
      --muted: #586478;
      --primary: #1a2436;
      --primary-fg: #ffffff;
      --accent: #2563eb;
      --link: #1d4ed8;
      --success: #0d8a55;
      --warning: #b4690e;
      --error: #c62828;
      --c1: #2563eb;
      --c2: #7c3aed;
      --c3: #0891b2;
      --c4: #d97706;
      --c5: #0d8a55;
      --c6: #db2777;
      --shadow: 0 1px 2px rgba(15, 23, 42, 0.05);
      --overlay: rgba(15, 23, 42, 0.45);
    }
    [data-theme="dark"] {
      --bg: #0c1017;
      --card: #131924;
      --card-2: #0f141e;
      --border: #232c3d;
      --border-strong: #313e56;
      --fg: #e8edf5;
      --muted: #93a1b8;
      --primary: #e8edf5;
      --primary-fg: #0c1017;
      --accent: #60a5fa;
      --link: #7cb4ff;
      --success: #34d399;
      --warning: #fbbf24;
      --error: #f87171;
      --c1: #60a5fa;
      --c2: #a78bfa;
      --c3: #22d3ee;
      --c4: #fbbf24;
      --c5: #34d399;
      --c6: #f472b6;
      --shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
      --overlay: rgba(0, 0, 0, 0.62);
    }
    * { box-sizing: border-box; }
    html { -webkit-tap-highlight-color: transparent; overscroll-behavior: none; }
    body {
      margin: 0;
      padding: 0;
      background: var(--bg);
      color: var(--fg);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, system-ui, sans-serif;
      font-size: 14px;
      line-height: 1.45;
      -webkit-font-smoothing: antialiased;
    }
    code, kbd, .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
    .tabular { font-variant-numeric: tabular-nums; }
    .wrap-anywhere { overflow-wrap: anywhere; }
    .hidden { display: none !important; }
    .shell { max-width: 1280px; margin: 0 auto; padding: 16px; display: flex; flex-direction: column; gap: 16px; min-width: 0; }
    @media (min-width: 640px) { .shell { padding: 24px; gap: 18px; } }

    .card { background: var(--card); border: 1px solid var(--border); border-radius: 14px; box-shadow: var(--shadow); min-width: 0; }
    .pressable {
      touch-action: manipulation;
      user-select: none;
      -webkit-user-select: none;
      cursor: pointer;
      transition: transform 110ms var(--ease-out), background-color 140ms ease-out, border-color 140ms ease-out, opacity 140ms ease-out;
    }
    .pressable:active { transform: scale(0.97); }
    button:focus-visible, a:focus-visible, input:focus-visible, select:focus-visible, textarea:focus-visible {
      outline: 2px solid var(--accent);
      outline-offset: 2px;
    }
    @media (hover: hover) and (pointer: fine) {
      .hover-card:hover { border-color: var(--accent); }
      .hover-row:hover { background: color-mix(in srgb, var(--accent) 8%, transparent); }
      .disc-link:hover { text-decoration: underline; }
      .radar-node:hover .node-halo { opacity: 0.34; transform: scale(1.32); }
      .graph-node:hover { opacity: 1 !important; }
      .bench-dot:hover { opacity: 1; }
    }
    @media (pointer: coarse) {
      input, textarea, select { font-size: 16px !important; }
      .chip, .btn, .mini-btn { min-height: 40px; }
    }
    @media (prefers-reduced-motion: reduce) {
      .pressable, .node-halo, .bench-dot { transition: opacity 100ms ease; }
      .pressable:active { transform: none; }
    }

    /* Header & controls */
    .hdr-top { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px; }
    .hdr-title { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
    .hdr-title h1 { margin: 0; font-size: 22px; font-weight: 650; letter-spacing: -0.02em; }
    .sub { margin: 4px 0 0; font-size: 13px; color: var(--muted); }
    .pill { display: inline-flex; align-items: center; gap: 5px; padding: 3px 9px; border-radius: 999px; font-size: 12px; font-weight: 550; white-space: nowrap; border: 1px solid var(--border); background: var(--card); color: var(--muted); }
    .pill-alert { color: var(--error); border-color: var(--error); background: color-mix(in srgb, var(--error) 10%, transparent); }
    .pill-ok { color: var(--success); border-color: var(--success); background: color-mix(in srgb, var(--success) 10%, transparent); }
    .pill-new { color: var(--accent); border-color: var(--accent); background: color-mix(in srgb, var(--accent) 12%, transparent); font-weight: 700; }
    .btn { display: inline-flex; align-items: center; gap: 6px; padding: 6px 11px; border-radius: 8px; border: 1px solid var(--border); background: var(--card); color: var(--fg); font-size: 12px; font-weight: 550; white-space: nowrap; }
    .btn-primary { background: var(--primary); color: var(--primary-fg); border-color: var(--primary); }
    .btn-accent { background: var(--accent); color: #fff; border-color: var(--accent); }
    .btn-ghost { background: transparent; color: var(--muted); }
    .hdr-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 8px; width: 100%; }
    @media (min-width: 768px) { .hdr-actions { width: auto; } }
    .search-wrap { position: relative; flex: 1; min-width: 180px; }
    @media (min-width: 768px) { .search-wrap { width: 240px; flex: 0 0 auto; } }
    .search-wrap input {
      width: 100%; padding: 7px 34px 7px 32px; border-radius: 9px; border: 1px solid var(--border-strong);
      background: var(--card); color: var(--fg); font-size: 14px; outline: none;
    }
    .search-wrap input:focus { border-color: var(--accent); }
    .search-ico { position: absolute; left: 9px; top: 50%; transform: translateY(-50%); color: var(--muted); pointer-events: none; }
    .search-kbd { position: absolute; right: 8px; top: 50%; transform: translateY(-50%); font-size: 12px; padding: 1px 5px; border: 1px solid var(--border); border-radius: 4px; color: var(--muted); display: none; }
    @media (min-width: 640px) { .search-kbd { display: inline-block; } }

    /* KPIs */
    .kpi-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; }
    @media (min-width: 960px) { .kpi-grid { grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 12px; } }
    .kpi { padding: 12px 14px; }
    .kpi-lbl { font-size: 12px; color: var(--muted); }
    .kpi-val { margin-top: 4px; display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
    .kpi-val strong { font-size: 20px; font-weight: 650; letter-spacing: -0.01em; }
    .kpi-val span { font-size: 12px; color: var(--muted); }

    /* Tabs */
    .tabs {
      position: sticky; top: 0; z-index: 20;
      display: flex; align-items: center; gap: 4px; overflow-x: auto; padding: 2px 24px 0 0;
      border-bottom: 1px solid var(--border); scrollbar-width: none;
      background: color-mix(in srgb, var(--bg) 88%, transparent);
      backdrop-filter: blur(12px); -webkit-backdrop-filter: blur(12px);
      touch-action: pan-x pan-y; overscroll-behavior-x: contain;
      mask-image: linear-gradient(to right, #000 94%, transparent 100%);
      -webkit-mask-image: linear-gradient(to right, #000 94%, transparent 100%);
    }
    .tabs::-webkit-scrollbar { display: none; }
    .tab-btn {
      display: inline-flex; align-items: center; gap: 6px; padding: 9px 12px; font-size: 13px; font-weight: 550;
      border: 0; border-bottom: 2px solid transparent; background: transparent; color: var(--muted);
      white-space: nowrap; flex-shrink: 0;
    }
    .tab-btn.active { color: var(--fg); border-bottom-color: var(--primary); }
    .tab-count { font-size: 12px; padding: 1px 7px; border-radius: 999px; background: var(--card-2); color: var(--muted); }

    /* Filter rows */
    .cat-strip {
      display: flex; align-items: center; gap: 6px; overflow-x: auto; padding: 0 24px 2px 0; scrollbar-width: none;
      touch-action: pan-x pan-y; overscroll-behavior-x: contain;
      mask-image: linear-gradient(to right, #000 94%, transparent 100%);
      -webkit-mask-image: linear-gradient(to right, #000 94%, transparent 100%);
    }
    .cat-strip::-webkit-scrollbar { display: none; }
    .chip {
      display: inline-flex; align-items: center; gap: 5px; padding: 5px 10px; border-radius: 999px;
      font-size: 12px; font-weight: 550; border: 1px solid var(--border); background: var(--card); color: var(--muted);
      white-space: nowrap; flex-shrink: 0;
    }
    .chip.active { background: var(--primary); color: var(--primary-fg); border-color: var(--primary); }
    .chip.active-accent { background: var(--accent); color: #fff; border-color: var(--accent); }
    .chip.active-err { background: var(--error); color: #fff; border-color: var(--error); }
    .filter-bar { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 10px; padding: 10px 12px; }
    .filter-grp { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; font-size: 12px; color: var(--muted); }
    select {
      padding: 5px 8px; border-radius: 7px; border: 1px solid var(--border-strong);
      background: var(--card-2); color: var(--fg); font-size: 12px; outline: none;
    }
    select:focus { border-color: var(--accent); }

    /* Time Machine Bar */
    .tm-bar { display: flex; flex-wrap: wrap; align-items: center; gap: 12px; padding: 10px 14px; }
    .tm-bar input[type="range"] { flex: 1; min-width: 140px; accent-color: var(--accent); }

    /* Layouts */
    .radar-layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; align-items: start; }
    @media (min-width: 1024px) { .radar-layout { grid-template-columns: minmax(0, 7fr) minmax(0, 5fr); } }
    .panel-pad { padding: 14px 16px; }
    .panel-hdr { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px; padding: 11px 14px; border-bottom: 1px solid var(--border); }
    .panel-hdr h2, .panel-pad h2 { margin: 0; font-size: 14px; font-weight: 650; }
    .legend { display: flex; flex-wrap: wrap; gap: 10px; font-size: 12px; color: var(--muted); }
    .legend span { display: inline-flex; align-items: center; gap: 5px; }
    .dot { width: 9px; height: 9px; border-radius: 999px; display: inline-block; flex-shrink: 0; }
    .feed-list { max-height: 500px; overflow-y: auto; }
    .feed-row { width: 100%; text-align: left; background: transparent; border: 0; border-bottom: 1px solid var(--border); padding: 11px 14px; display: flex; align-items: flex-start; gap: 10px; color: var(--fg); }
    .feed-row:last-child { border-bottom: 0; }
    .num-badge { width: 24px; height: 24px; border-radius: 999px; flex-shrink: 0; display: inline-flex; align-items: center; justify-content: center; font-size: 12px; font-weight: 700; color: #fff; margin-top: 2px; }
    .row-main { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 3px; }
    .row-top { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
    .row-title { font-size: 13.5px; font-weight: 600; color: var(--fg); }
    .row-meta { font-size: 12px; color: var(--muted); }
    .row-actions { display: flex; flex-direction: column; align-items: flex-end; gap: 5px; flex-shrink: 0; }
    .mini-btn { display: inline-flex; align-items: center; justify-content: center; min-width: 56px; padding: 2px 7px; font-size: 12px; border-radius: 6px; border: 1px solid var(--border); background: var(--card-2); color: var(--muted); }
    .mini-btn.pinned { border-color: var(--accent); color: var(--accent); font-weight: 600; }

    /* Discovery grid */
    .disc-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 12px; }
    @media (min-width: 720px) { .disc-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
    @media (min-width: 1100px) { .disc-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
    .disc-card { padding: 14px; display: flex; flex-direction: column; gap: 8px; }
    .disc-card.is-alert { border-color: var(--error); }
    .disc-link { font-size: 14px; font-weight: 650; color: var(--link); text-decoration: none; }
    .disc-desc {
      margin: 0; font-size: 12.5px; line-height: 1.5; color: var(--muted); flex: 1;
      display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden;
    }
    .disc-foot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; padding-top: 8px; border-top: 1px solid var(--border); }

    /* Banner */
    .banner-err { border: 1px solid var(--error); background: color-mix(in srgb, var(--error) 8%, transparent); border-radius: 12px; padding: 12px 14px; display: flex; gap: 10px; align-items: flex-start; font-size: 13px; }

    /* Tables */
    .tbl-wrap { overflow-x: auto; }
    table { width: 100%; border-collapse: collapse; font-size: 13px; min-width: 560px; }
    th { text-align: left; font-size: 12px; font-weight: 600; color: var(--muted); padding: 9px 12px; border-bottom: 1px solid var(--border); white-space: nowrap; }
    td { padding: 9px 12px; border-bottom: 1px solid var(--border); }
    tr:last-child td { border-bottom: 0; }
    .num { text-align: right; }

    /* Workspace 2-col */
    .ws-grid { display: grid; grid-template-columns: minmax(0, 1fr); gap: 14px; }
    @media (min-width: 1024px) { .ws-grid { grid-template-columns: minmax(0, 7fr) minmax(0, 5fr); } }
    .budget-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; margin-top: 10px; }
    @media (min-width: 640px) { .budget-grid { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
    .kv-box { padding: 9px 11px; border-radius: 10px; background: var(--card-2); border: 1px solid var(--border); font-size: 12px; }
    .cmd-box { padding: 10px 12px; border-radius: 10px; background: var(--card-2); border: 1px solid var(--border); display: flex; flex-direction: column; gap: 6px; }
    .cmd-box code { font-size: 12px; color: var(--fg); overflow-wrap: anywhere; }

    /* SVG helpers */
    .svg-box { width: 100%; overflow-x: auto; }
    .radar-node, .bench-dot, .graph-node { cursor: pointer; }
    .node-halo { transform-box: fill-box; transform-origin: center; transition: transform 160ms ease-out, opacity 160ms ease-out; }

    /* Bottom Comparison Tray */
    .compare-tray {
      position: fixed; bottom: calc(14px + env(safe-area-inset-bottom)); left: 50%; transform: translateX(-50%); z-index: 40;
      display: flex; align-items: center; gap: 10px; padding: 9px 14px; border-radius: 999px;
      background: var(--card); border: 1px solid var(--accent); box-shadow: 0 8px 24px rgba(0,0,0,0.28);
      max-width: calc(100vw - 24px); font-size: 12px;
      transition: transform 180ms var(--ease-out), opacity 160ms ease-out;
    }

    /* Overlay Modal / Drawer */
    .overlay {
      position: fixed; inset: 0; z-index: 50; background: var(--overlay);
      display: flex; align-items: flex-end; justify-content: center; padding: 0;
      transition: opacity 160ms ease-out;
    }
    @media (min-width: 640px) { .overlay { align-items: center; justify-content: flex-end; padding: 16px; } }
    .overlay-center { align-items: center; justify-content: center; padding: 14px; }
    .drawer {
      width: 100%; max-height: 86dvh; overflow-y: auto; background: var(--card); border: 1px solid var(--border);
      border-radius: 18px 18px 0 0; padding: 18px 18px calc(18px + env(safe-area-inset-bottom));
      display: flex; flex-direction: column; gap: 14px;
      transition: transform 220ms var(--ease-drawer), opacity 180ms ease-out;
    }
    @media (min-width: 640px) { .drawer { width: 450px; max-height: calc(100dvh - 32px); border-radius: 16px; padding-bottom: 18px; } }
    .modal-wide {
      width: 100%; max-width: 900px; max-height: 88dvh; overflow-y: auto; border-radius: 16px;
      background: var(--card); border: 1px solid var(--border); padding: 18px;
      display: flex; flex-direction: column; gap: 14px;
      transition: transform 190ms var(--ease-out), opacity 160ms ease-out;
    }
    .drawer h3, .modal-wide h3 { margin: 0; font-size: 17px; font-weight: 650; }
    textarea.export-box { width: 100%; min-height: 200px; border-radius: 10px; border: 1px solid var(--border-strong); background: var(--card-2); color: var(--fg); padding: 10px; font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 12px; }
    .tag { display: inline-flex; align-items: center; padding: 2px 7px; border-radius: 6px; font-size: 12px; font-weight: 550; white-space: nowrap; }
    .tag-muted { background: var(--card-2); color: var(--muted); }
    .tag-accent { background: color-mix(in srgb, var(--accent) 14%, transparent); color: var(--accent); }
    .tag-ok { background: color-mix(in srgb, var(--success) 14%, transparent); color: var(--success); }
    .tag-warn { background: color-mix(in srgb, var(--warning) 14%, transparent); color: var(--warning); }
    .tag-err { background: color-mix(in srgb, var(--error) 14%, transparent); color: var(--error); }
  </style>
</head>
<body>
  <div class="shell">
    <!-- Header -->
    <header style="display:flex;flex-direction:column;gap:12px;">
      <div class="hdr-top">
        <div style="min-width:0;">
          <div class="hdr-title">
            <h1 id="app-title">AI Radar</h1>
            <span id="date-pill" class="pill tabular"></span>
            <button id="alert-pill" type="button" class="pill pill-alert pressable">
              <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"/></svg>
              <span id="alert-pill-text">Alerts</span>
            </button>
            <span id="gen-pill" class="pill tabular"></span>
          </div>
          <p id="app-subtitle" class="sub"></p>
        </div>
        <div class="hdr-actions">
          <div class="search-wrap">
            <svg class="search-ico" width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
            <input id="global-search" type="search" placeholder="Search radar, tools, papers..." aria-label="Global search" />
            <kbd class="search-kbd">/</kbd>
          </div>
          <button id="export-btn" type="button" class="btn pressable">
            <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M9 5H7a2 2 0 0 0-2 2v12a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2"/><rect x="9" y="3" width="6" height="4" rx="1"/></svg>
            Copy Brief (<span id="saved-count-top" class="tabular">0</span>)
          </button>
          <button id="theme-btn" type="button" class="btn pressable" aria-label="Toggle light and dark theme">Theme</button>
        </div>
      </div>

      <!-- KPIs -->
      <div class="kpi-grid">
        <div class="card kpi"><div class="kpi-lbl">Primary Feed Deltas</div><div class="kpi-val"><strong id="kpi-deltas" class="tabular"></strong><span id="kpi-deltas-sub" class="tabular"></span></div></div>
        <div class="card kpi"><div class="kpi-lbl">Zero-Hardcode Discovery</div><div class="kpi-val"><strong id="kpi-dyn" class="tabular"></strong><span id="kpi-dyn-sub"></span></div></div>
        <div class="card kpi"><div class="kpi-lbl">Terminal-Bench 4.1 Top</div><div class="kpi-val"><strong id="kpi-bench-val" class="tabular">—</strong><span id="kpi-bench-sub"></span></div></div>
        <div class="card kpi"><div class="kpi-lbl">.agents/ Always-On Budget</div><div class="kpi-val"><strong id="kpi-tokens" class="tabular"></strong><span id="kpi-issues"></span></div></div>
      </div>

      <!-- Tabs -->
      <nav class="tabs" role="tablist" aria-label="Dashboard sections">
        <button id="tab-radar" data-tab="radar" type="button" role="tab" aria-selected="true" aria-controls="view-radar" class="tab-btn pressable">Tech Radar <span id="badge-radar" class="tab-count tabular">0</span></button>
        <button id="tab-graph" data-tab="graph" type="button" role="tab" aria-selected="false" aria-controls="view-graph" class="tab-btn pressable">Ecosystem Graph <span id="badge-graph" class="tab-count tabular">0</span></button>
        <button id="tab-benchmarks" data-tab="benchmarks" type="button" role="tab" aria-selected="false" aria-controls="view-benchmarks" class="tab-btn pressable">Benchmarks <span id="badge-bench" class="tab-count tabular">0</span></button>
        <button id="tab-discovery" data-tab="discovery" type="button" role="tab" aria-selected="false" aria-controls="view-discovery" class="tab-btn pressable">Discovery <span id="badge-discovery" class="tab-count tabular">0</span></button>
        <button id="tab-workspace" data-tab="workspace" type="button" role="tab" aria-selected="false" aria-controls="view-workspace" class="tab-btn pressable">Workspace <span id="badge-ws" class="tab-count tabular">Clean</span></button>
      </nav>
    </header>

    <main>
      <!-- TAB 1: RADAR -->
      <section id="view-radar" style="display:flex;flex-direction:column;gap:12px;">
        <!-- Time-Machine Snapshot Slider -->
        <div id="tm-wrap" class="card tm-bar">
          <span style="font-size:12px;font-weight:600;white-space:nowrap;">Time Machine</span>
          <input id="tm-slider" type="range" min="0" max="1" step="1" value="1" aria-label="Snapshot date slider" />
          <span id="tm-label" class="pill pill-accent tabular"></span>
          <span id="tm-meta" style="font-size:12px;color:var(--muted);" class="tabular"></span>
          <button id="new-only-btn" type="button" class="chip pressable">NEW only</button>
        </div>

        <!-- Category Strip -->
        <div id="radar-cat-bar" class="cat-strip" aria-label="Filter radar by category"></div>

        <!-- Secondary Filters -->
        <div class="card filter-bar">
          <div class="filter-grp">
            <span>Ring:</span>
            <button data-ring="all" type="button" class="ring-pill chip pressable">All</button>
            <button data-ring="Adopt" type="button" class="ring-pill chip pressable">Adopt</button>
            <button data-ring="Trial" type="button" class="ring-pill chip pressable">Trial</button>
            <button data-ring="Watch" type="button" class="ring-pill chip pressable">Watch</button>
            <button data-ring="Alert" type="button" class="ring-pill chip pressable">Alert</button>
          </div>
          <div class="filter-grp">
            <label style="display:inline-flex;align-items:center;gap:5px;">Confidence
              <select id="conf-filter">
                <option value="all">All Evidence</option>
                <option value="Primary Changelog">Primary Changelog</option>
                <option value="Benchmark">Benchmark</option>
                <option value="arXiv Paper">arXiv Paper</option>
                <option value="Security Report">Security Report</option>
                <option value="HN / Velocity Signal">HN / Velocity</option>
                <option value="Claimed / Unverified">Claimed / Unverified</option>
              </select>
            </label>
            <button id="saved-only-btn" type="button" class="chip pressable">Saved (<span id="saved-count" class="tabular">0</span>)</button>
            <button id="radar-reset-btn" type="button" class="btn btn-ghost pressable">Reset</button>
          </div>
        </div>

        <div class="radar-layout">
          <div class="card panel-pad">
            <div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;margin-bottom:8px;">
              <div>
                <h2>Concentric Signal Radar</h2>
                <div style="font-size:12px;color:var(--muted);">Click any blip to inspect provenance, cluster links, and triage status.</div>
              </div>
              <div class="legend">
                <span><i class="dot" style="background:var(--success)"></i>Adopt</span>
                <span><i class="dot" style="background:var(--c1)"></i>Trial</span>
                <span><i class="dot" style="background:var(--warning)"></i>Watch</span>
                <span><i class="dot" style="background:var(--error)"></i>Alert</span>
              </div>
            </div>
            <div class="svg-box"><svg id="radar-svg" viewBox="0 0 640 500" style="width:100%;height:auto;max-width:640px;display:block;margin:0 auto;"></svg></div>
          </div>

          <div class="card" style="overflow:hidden;">
            <div class="panel-hdr">
              <h2>Intelligence Feed</h2>
              <span id="radar-list-meta" class="tabular" style="font-size:12px;color:var(--muted);"></span>
            </div>
            <div id="radar-list" class="feed-list"></div>
          </div>
        </div>
      </section>

      <!-- TAB 2: ECOSYSTEM GRAPH -->
      <section id="view-graph" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div class="card panel-pad">
          <div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;margin-bottom:10px;">
            <div>
              <h2>Ecosystem Dependency Graph</h2>
              <div style="font-size:12px;color:var(--muted);">Click any node to highlight upstream &amp; downstream links from research papers down to your ESP32 &amp; Web stack.</div>
            </div>
            <button id="graph-clear-btn" type="button" class="btn pressable">Clear selection</button>
          </div>
          <div class="svg-box"><svg id="graph-svg" viewBox="0 0 920 420" style="width:100%;height:auto;min-width:640px;display:block;"></svg></div>
          <div id="graph-detail" class="kv-box hidden" style="margin-top:12px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:10px;"></div>
        </div>
      </section>

      <!-- TAB 3: BENCHMARKS -->
      <section id="view-benchmarks" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div class="card panel-pad" style="display:flex;flex-direction:column;gap:12px;">
          <div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;align-items:flex-start;">
            <div>
              <h2 id="bench-title">Terminal-Bench 4.1 — Resolution vs. Cost</h2>
              <div id="bench-subtitle" style="font-size:12px;color:var(--muted);">66 standardized terminal tasks (Snorkel, Dec 2026). Higher &amp; left = stronger efficiency.</div>
            </div>
            <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
              <div id="bench-suite-bar" class="filter-grp" style="gap:4px;"></div>
              <button data-bmode="scatter" type="button" class="bmode-btn chip pressable">Scatter</button>
              <button data-bmode="bar" type="button" class="bmode-btn chip pressable">Ranked Bars</button>
              <button id="scale-toggle" type="button" class="chip pressable">Scale: <span id="scale-label">Log</span></button>
            </div>
          </div>
          <div id="harness-filter-bar" class="filter-grp"></div>
          <div class="svg-box"><svg id="bench-svg" viewBox="0 0 760 360" style="width:100%;height:auto;min-width:340px;display:block;"></svg></div>
          <div id="bench-selected" class="kv-box hidden" style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;"></div>
        </div>
        <div class="card" style="overflow:hidden;">
          <div class="panel-hdr"><h2>Full Leaderboard Data</h2><span style="font-size:12px;color:var(--muted);">Click any row to highlight</span></div>
          <div class="tbl-wrap">
            <table>
              <thead id="bench-thead"><tr><th>Rank</th><th>Model</th><th>Harness</th><th class="num">Resolution</th><th class="num">Tokens</th><th class="num">Cost</th><th class="num">% / $1k</th><th class="num">Released</th></tr></thead>
              <tbody id="bench-tbody"></tbody>
            </table>
          </div>
        </div>
      </section>

      <!-- TAB 4: DISCOVERY -->
      <section id="view-discovery" class="hidden" style="display:flex;flex-direction:column;gap:12px;">
        <div id="disc-platform-bar" class="cat-strip" aria-label="Filter discovered items by platform group"></div>
        <div id="disc-cat-bar" class="cat-strip" aria-label="Filter discovered items by category"></div>
        <div class="card filter-bar">
          <div class="filter-grp">
            <label style="display:inline-flex;align-items:center;gap:5px;">Source
              <select id="disc-chan-select">
                <option value="all">All Sources</option>
                <option value="ClawHub">ClawHub</option>
                <option value="skills.sh">skills.sh</option>
                <option value="AllAgentSkills">AllAgentSkills</option>
                <option value="Rising Skills">Rising Skills</option>
                <option value="Docker Hub MCP">Docker Hub MCP</option>
                <option value="Rising MCP">Rising MCP</option>
                <option value="GitHub 14d Breakout">GitHub 14d Breakout</option>
                <option value="GitHub MCP">GitHub MCP</option>
                <option value="npm MCP">npm MCP</option>
                <option value="Open VSX">Open VSX</option>
                <option value="Homebrew">Homebrew</option>
                <option value="crates.io">crates.io</option>
                <option value="PyPI Top">PyPI Top</option>
                <option value="GitLab">GitLab</option>
                <option value="HF MCP Spaces">HF MCP Spaces</option>
                <option value="HF Daily Papers">HF Daily Papers</option>
                <option value="arXiv Papers">arXiv Papers</option>
                <option value="Product Hunt AI">Product Hunt AI</option>
                <option value="DEV.to">DEV.to</option>
                <option value="Lobste.rs">Lobste.rs</option>
                <option value="Simon Willison">Simon Willison</option>
                <option value="HN Signals">HN Signals</option>
              </select>
            </label>
          </div>
          <div class="filter-grp">
            <label style="display:inline-flex;align-items:center;gap:5px;">Sort
              <select id="disc-sort">
                <option value="signal">Signal (Stars / Installs / Pulls)</option>
                <option value="date">Newest Activity</option>
                <option value="name">Name (A–Z)</option>
              </select>
            </label>
            <button id="risk-only-btn" type="button" class="chip pressable">Flagged / Alerts</button>
          </div>
        </div>
        <div class="banner-err">
          <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="var(--error)" stroke-width="2" style="flex-shrink:0;margin-top:2px;"><path d="M12 9v4m0 4h.01M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"/></svg>
          <div>
            <div style="font-weight:650;color:var(--error);">Supply-Chain Safety Gate Active</div>
            <div>JFrog documented <strong>4k malicious agent skills on skills.sh</strong> delivering a Windows infostealer. Always inspect <code>SKILL.md</code> and run <code>discover_tools.py --scan &lt;path&gt;</code> before installing community skills.</div>
          </div>
        </div>
        <div id="disc-status" aria-live="polite" style="font-size:12px;color:var(--muted);"></div>
        <div id="disc-grid" class="disc-grid"></div>
        <div id="disc-more-wrap" class="hidden" style="display:flex;justify-content:center;padding:6px 0;">
          <button id="disc-more-btn" type="button" class="btn pressable">Show more</button>
        </div>
      </section>

      <!-- TAB 5: WORKSPACE -->
      <section id="view-workspace" class="hidden">
        <div class="ws-grid">
          <div class="card panel-pad" style="display:flex;flex-direction:column;gap:14px;">
            <div style="display:flex;flex-wrap:wrap;justify-content:space-between;gap:8px;">
              <div>
                <h2>Always-On Context Budget (<code>.agents/</code>)</h2>
                <div style="font-size:12px;color:var(--muted);">Computed live by <code>audit_agents.py</code> when this HTML is rendered.</div>
              </div>
              <span id="ws-total-pill" class="pill pill-ok tabular"></span>
            </div>
            <div class="svg-box"><svg id="budget-svg" viewBox="0 0 640 72" style="width:100%;height:auto;min-width:300px;display:block;"></svg></div>
            <div id="budget-legend" class="budget-grid"></div>
            <div style="border-top:1px solid var(--border);padding-top:12px;">
              <div style="font-size:12px;font-weight:650;color:var(--muted);margin-bottom:6px;">PROGRESSIVE-DISCLOSURE CLEANUP</div>
              <div class="tbl-wrap">
                <table style="min-width:420px;">
                  <thead><tr><th>Skill</th><th class="num">Before</th><th class="num">After</th><th>Status</th></tr></thead>
                  <tbody id="cleanup-tbody"></tbody>
                </table>
              </div>
            </div>
            <div style="border-top:1px solid var(--border);padding-top:12px;">
              <div style="font-size:12px;font-weight:650;color:var(--muted);margin-bottom:6px;">SNAPSHOT LEDGER</div>
              <div id="snapshot-ledger" style="display:flex;flex-direction:column;gap:6px;"></div>
            </div>
          </div>

          <div style="display:flex;flex-direction:column;gap:14px;min-width:0;">
            <div class="card panel-pad" style="display:flex;flex-direction:column;gap:8px;">
              <h2>CLI Commands</h2>
              <div id="cmd-list" style="display:flex;flex-direction:column;gap:8px;"></div>
            </div>
            <div class="card panel-pad" style="display:flex;flex-direction:column;gap:8px;">
              <h2>Free Static Hosting (Later)</h2>
              <p style="margin:0;font-size:12.5px;color:var(--muted);">
                This file has <strong>zero external CDNs</strong> and built-in light/dark theming, so it works identically offline and anywhere on the web:
              </p>
              <div class="kv-box">
                <strong>GitHub Pages / Cloudflare Pages:</strong> push the <code>dashboard/index.html</code> folder to a repo (or drag-and-drop into Cloudflare Pages) — free HTTPS, zero build step, mobile-ready.
              </div>
            </div>
          </div>
        </div>
      </section>
    </main>
  </div>

  <!-- Floating Comparison Tray -->
  <div id="compare-tray" class="compare-tray hidden">
    <span class="tabular"><strong id="compare-count">0</strong> pinned (max 3)</span>
    <button id="compare-open-btn" type="button" class="btn btn-accent pressable">Compare Side-by-Side</button>
    <button id="compare-clear-btn" type="button" class="btn btn-ghost pressable">Clear</button>
  </div>

  <!-- Detail Drawer -->
  <div id="detail-overlay" class="overlay hidden" role="dialog" aria-modal="true" aria-labelledby="detail-title">
    <div class="drawer">
      <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;">
        <div style="min-width:0;display:flex;flex-direction:column;gap:6px;">
          <div id="detail-badges" style="display:flex;flex-wrap:wrap;gap:5px;"></div>
          <h3 id="detail-title" class="wrap-anywhere"></h3>
        </div>
        <button id="detail-close" type="button" class="btn pressable" aria-label="Close">Close</button>
      </div>
      <p id="detail-summary" style="margin:0;font-size:13.5px;"></p>
      <div id="detail-meta" style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px;"></div>
      <div id="detail-cluster-wrap" class="kv-box hidden">
        <div style="font-size:12px;font-weight:650;color:var(--muted);margin-bottom:5px;">Clustered Evidence Links</div>
        <div id="detail-cluster" style="display:flex;flex-wrap:wrap;gap:6px;"></div>
      </div>
      <div class="kv-box">
        <div style="font-size:12px;font-weight:650;color:var(--muted);margin-bottom:4px;">Why It Matters / Action</div>
        <div id="detail-rationale" style="font-size:13px;"></div>
      </div>
      <div>
        <div style="font-size:12px;color:var(--muted);margin-bottom:6px;">Triage Status (stored in browser)</div>
        <div style="display:flex;flex-wrap:wrap;gap:6px;">
          <button data-status="Unread" type="button" class="status-btn chip pressable">Unread</button>
          <button data-status="Saved" type="button" class="status-btn chip pressable">Saved</button>
          <button data-status="Adopted" type="button" class="status-btn chip pressable">Adopted</button>
          <button data-status="Dismissed" type="button" class="status-btn chip pressable">Dismissed</button>
        </div>
      </div>
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;padding-top:6px;border-top:1px solid var(--border);">
        <a id="detail-link" href="#" target="_blank" rel="noopener noreferrer" class="btn btn-primary pressable" style="text-decoration:none;">Open Source</a>
        <button id="detail-compare-btn" type="button" class="btn pressable">+ Compare</button>
        <span id="detail-date" class="tabular" style="font-size:12px;color:var(--muted);"></span>
      </div>
    </div>
  </div>

  <!-- Compare Modal -->
  <div id="compare-overlay" class="overlay overlay-center hidden" role="dialog" aria-modal="true" aria-labelledby="compare-heading">
    <div class="modal-wide">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
        <h3 id="compare-heading">Side-by-Side Comparison</h3>
        <button id="compare-close" type="button" class="btn pressable">Close</button>
      </div>
      <div class="tbl-wrap"><table id="compare-table"></table></div>
    </div>
  </div>

  <!-- Export Brief Modal (fallback when clipboard API unavailable) -->
  <div id="export-overlay" class="overlay overlay-center hidden" role="dialog" aria-modal="true" aria-labelledby="export-heading">
    <div class="modal-wide" style="max-width:640px;">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
        <h3 id="export-heading">Action Brief</h3>
        <button id="export-close" type="button" class="btn pressable">Close</button>
      </div>
      <textarea id="export-text" class="export-box" readonly></textarea>
      <div style="display:flex;justify-content:flex-end;gap:8px;">
        <button id="export-copy-btn" type="button" class="btn btn-primary pressable">Copy Markdown</button>
      </div>
    </div>
  </div>

  <script>
    const PAYLOAD = __PAYLOAD_JSON__;
  </script>
  <script>
    (function () {
      'use strict';

      const DATA = PAYLOAD.data;
      const SNAPSHOTS = PAYLOAD.snapshots || [];
      const AUDIT = PAYLOAD.audit || { rule_files: [], skills: [], total_always_on_est_tokens: 0, findings: [] };
      const RADAR_ITEMS = DATA.radar_items || [];
      const BENCH_SUITES = DATA.benchmark_suites || {
        terminal_bench_41: {
          label: 'Terminal-Bench 4.1',
          title: 'Terminal-Bench 4.1 — Resolution vs. Cost',
          subtitle: '66 standardized terminal tasks (Snorkel, Dec 2026).',
          unit: '%',
          hasCost: true,
          minScore: 50,
          maxScore: 75,
          items: DATA.benchmarks || []
        }
      };
      const DISCOVERY_ITEMS = DATA.discovery_items || [];
      const GRAPH = DATA.graph || { layers: [], nodes: [], edges: [] };

      // ---------- Theme ----------
      const THEME_KEY = 'ai_radar_theme_v2';
      function applyTheme(t) {
        document.documentElement.setAttribute('data-theme', t);
        const btn = document.getElementById('theme-btn');
        if (btn) btn.textContent = t === 'dark' ? 'Light' : 'Dark';
      }
      const savedTheme = (function () { try { return localStorage.getItem(THEME_KEY); } catch (_) { return null; } })();
      applyTheme(savedTheme || 'light');

      // ---------- Triage & Compare State ----------
      const TRIAGE_KEY = 'ai_radar_triage_v2';
      let triage = {};
      try { triage = JSON.parse(localStorage.getItem(TRIAGE_KEY) || '{}') || {}; } catch (_) { triage = {}; }
      function getStatus(id) { return triage[id] || 'Unread'; }
      function setStatus(id, st) {
        triage[id] = st;
        try { localStorage.setItem(TRIAGE_KEY, JSON.stringify(triage)); } catch (_) {}
        updateSavedCounts();
      }

      let activeTab = 'radar';
      let snapIndex = Math.max(0, SNAPSHOTS.length - 1);
      let newOnly = false;
      let radarCatFilter = 'all';
      let ringFilter = 'all';
      let confFilter = 'all';
      let savedOnly = false;
      let searchQuery = '';
      let selectedGraphNode = null;
      let activeBenchSuite = Object.keys(BENCH_SUITES)[0] || 'terminal_bench_41';
      let benchMode = 'scatter';
      let benchLogScale = true;
      let harnessFilter = 'all';
      let selectedBenchModel = null;
      let discCatFilter = 'all';
      let discPlatformFilter = 'all';
      let discPageLimit = 30;
      let chanFilter = 'all';
      let discSort = 'signal';
      let riskOnly = false;
      let compareIds = [];
      let activeDetailItem = null;
      let lastFocusEl = null;

      // ---------- Helpers ----------
      function esc(s) {
        return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
      }
      function svgEl(tag, attrs) {
        const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
        for (const [k, v] of Object.entries(attrs || {})) el.setAttribute(k, String(v));
        return el;
      }
      function ringColor(r) {
        if (r === 'Adopt') return 'var(--success)';
        if (r === 'Trial') return 'var(--c1)';
        if (r === 'Watch') return 'var(--warning)';
        if (r === 'Alert') return 'var(--error)';
        return 'var(--accent)';
      }
      function harnessColor(h) {
        if (h === 'GitHub Copilot') return 'var(--c4)';
        if (h === 'Claude Code') return 'var(--c1)';
        if (h === 'Codex') return 'var(--c2)';
        if (h === 'Antigravity CLI') return 'var(--success)';
        return 'var(--accent)';
      }
      function confTagClass(c) {
        if (c === 'Primary Changelog') return 'tag-ok';
        if (c === 'Benchmark') return 'tag-accent';
        if (c === 'Security Report') return 'tag-err';
        if (c === 'Claimed / Unverified') return 'tag-warn';
        return 'tag-muted';
      }
      function matchesSearch(obj) {
        if (!searchQuery) return true;
        const hay = [obj.title, obj.summary, obj.desc, obj.rationale, obj.quadrant, obj.category, obj.platform, obj.installCmd, obj.ring, obj.confidence, obj.source, obj.channel, obj.model, obj.harness]
          .filter(Boolean).join(' ').toLowerCase();
        return hay.includes(searchQuery);
      }
      function updateSavedCounts() {
        const n = Object.values(triage).filter(s => s === 'Saved' || s === 'Adopted').length;
        document.getElementById('saved-count').textContent = String(n);
        document.getElementById('saved-count-top').textContent = String(n);
      }
      function toggleCompare(id) {
        if (compareIds.includes(id)) compareIds = compareIds.filter(x => x !== id);
        else if (compareIds.length < 3) compareIds.push(id);
        renderCompareTray();
        if (activeTab === 'radar') renderRadar();
        if (activeTab === 'discovery') renderDiscovery();
        if (activeDetailItem) paintDetailCompareBtn();
      }
      function renderCompareTray() {
        const tray = document.getElementById('compare-tray');
        document.getElementById('compare-count').textContent = String(compareIds.length);
        tray.classList.toggle('hidden', compareIds.length === 0);
      }
      function findComparable(id) {
        const r = RADAR_ITEMS.find(x => x.id === id);
        if (r) return { id: r.id, title: r.title, kind: 'Radar', category: r.category, status: r.ring, confidence: r.confidence, metric: r.metric, date: r.date, flags: r.ring === 'Alert' ? 'Alert' : '—', url: r.url };
        const d = DISCOVERY_ITEMS.find(x => x.id === id);
        if (d) return { id: d.id, title: d.title, kind: d.channel, category: d.category, status: 'Discovered', confidence: d.channel, metric: d.metricLabel, date: d.date, flags: (d.flags || []).join(', ') || 'Clean', url: d.url };
        return null;
      }

      // ---------- Snapshot Helpers ----------
      function getSnapshotView() {
        if (!SNAPSHOTS.length) return { items: RADAR_ITEMS, newSet: new Set(), prevOverrides: {}, date: 'Latest', meta: '' };
        const cur = SNAPSHOTS[snapIndex];
        const prev = snapIndex > 0 ? SNAPSHOTS[snapIndex - 1] : null;
        const curIds = new Set(cur.radar_ids || RADAR_ITEMS.map(x => x.id));
        const prevIds = prev ? new Set(prev.radar_ids || []) : new Set();
        const overrides = cur.ring_overrides || {};
        const prevOverrides = prev ? (prev.ring_overrides || {}) : {};
        const items = RADAR_ITEMS
          .filter(it => curIds.has(it.id))
          .map(it => {
            const curRing = overrides[it.id] || it.ring;
            const prevRing = prevIds.has(it.id) ? (prevOverrides[it.id] || it.ring) : null;
            return Object.assign({}, it, {
              ring: curRing,
              isNew: Boolean(prev && !prevIds.has(it.id)),
              movedFrom: prevRing && prevRing !== curRing ? prevRing : null
            });
          });
        const newCount = items.filter(x => x.isNew).length;
        const movedCount = items.filter(x => x.movedFrom).length;
        const meta = prev ? `${items.length} tracked · ${newCount} new · ${movedCount} moved vs ${prev.date}` : `${items.length} tracked (baseline)`;
        return { items, date: cur.date, meta };
      }

      // ---------- Render Category Strip ----------
      function renderCategoryStrip(id, cats, items, active, onPick) {
        const el = document.getElementById(id);
        const counts = { all: items.length };
        items.forEach(it => { counts[it.category] = (counts[it.category] || 0) + 1; });
        el.innerHTML = cats.map(c => {
          const isAct = c === active;
          const lbl = c === 'all' ? 'All Categories' : c;
          return `<button type="button" data-cat="${esc(c)}" class="chip pressable ${isAct ? 'active' : ''}">${esc(lbl)} <span class="tabular" style="opacity:0.8">${counts[c] || 0}</span></button>`;
        }).join('');
        el.querySelectorAll('[data-cat]').forEach(btn => btn.addEventListener('click', () => onPick(btn.dataset.cat)));
      }

      // ---------- Tabs ----------
      function switchTab(tab) {
        activeTab = tab;
        ['radar', 'graph', 'benchmarks', 'discovery', 'workspace'].forEach(t => {
          document.getElementById('view-' + t).classList.toggle('hidden', t !== tab);
        });
        document.querySelectorAll('.tab-btn').forEach(btn => {
          const isAct = btn.dataset.tab === tab;
          btn.classList.toggle('active', isAct);
          btn.setAttribute('aria-selected', isAct ? 'true' : 'false');
        });
        if (tab === 'radar') renderRadar();
        if (tab === 'graph') renderGraph();
        if (tab === 'benchmarks') renderBenchmarks();
        if (tab === 'discovery') renderDiscovery();
        if (tab === 'workspace') renderWorkspace();
      }

      // ---------- TAB 1: RADAR ----------
      function renderRadar() {
        const snapView = getSnapshotView();
        document.getElementById('tm-label').textContent = snapView.date;
        document.getElementById('tm-meta').textContent = snapView.meta;
        document.getElementById('new-only-btn').classList.toggle('active-accent', newOnly);

        renderCategoryStrip('radar-cat-bar', DATA.radar_categories, snapView.items, radarCatFilter, c => {
          radarCatFilter = c; renderRadar();
        });

        const visible = snapView.items.filter(it => {
          if (newOnly && !it.isNew) return false;
          if (radarCatFilter !== 'all' && it.category !== radarCatFilter) return false;
          if (ringFilter !== 'all' && it.ring !== ringFilter) return false;
          if (confFilter !== 'all' && it.confidence !== confFilter) return false;
          if (savedOnly && !['Saved', 'Adopted'].includes(getStatus(it.id))) return false;
          return matchesSearch(it);
        });

        document.getElementById('badge-radar').textContent = String(visible.length);
        document.getElementById('radar-list-meta').textContent = `${visible.length} of ${snapView.items.length}`;

        // SVG Radar
        const svg = document.getElementById('radar-svg');
        svg.innerHTML = '';
        const cx = 320, cy = 250;
        [218, 184, 136, 86].forEach((r, idx) => {
          svg.appendChild(svgEl('circle', { cx, cy, r, fill: 'none', stroke: 'var(--border)', 'stroke-width': 1, 'stroke-dasharray': idx === 0 ? '4 4' : 'none' }));
        });
        svg.appendChild(svgEl('line', { x1: cx - 224, y1: cy, x2: cx + 224, y2: cy, stroke: 'var(--border)', 'stroke-width': 1 }));
        svg.appendChild(svgEl('line', { x1: cx, y1: cy - 224, x2: cx, y2: cy + 224, stroke: 'var(--border)', 'stroke-width': 1 }));
        [{ t: 'ADOPT', y: cy - 86 }, { t: 'TRIAL', y: cy - 136 }, { t: 'WATCH', y: cy - 184 }, { t: 'ALERT', y: cy - 218 }].forEach(l => {
          svg.appendChild(svgEl('rect', { x: cx - 28, y: l.y - 9, width: 56, height: 17, rx: 4, fill: 'var(--card)' }));
          const tx = svgEl('text', { x: cx, y: l.y + 4, 'text-anchor': 'middle', fill: 'var(--muted)', 'font-size': 12, 'font-weight': 600 });
          tx.textContent = l.t; svg.appendChild(tx);
        });
        [
          { t: 'Models & Evals', x: 14, y: 22, a: 'start' },
          { t: 'Harnesses & Stack', x: 626, y: 22, a: 'end' },
          { t: 'Skills & Security', x: 14, y: 486, a: 'start' },
          { t: 'MCP & SDKs', x: 626, y: 486, a: 'end' }
        ].forEach(q => {
          const tx = svgEl('text', { x: q.x, y: q.y, 'text-anchor': q.a, fill: 'var(--fg)', 'font-size': 13, 'font-weight': 650 });
          tx.textContent = q.t; svg.appendChild(tx);
        });

        const quadAngles = {
          'Models & Evals': [190, 258],
          'Harnesses': [282, 350],
          'MCP & SDKs': [10, 80],
          'Skills & Discovery': [100, 170]
        };
        const ringRadii = { Adopt: 62, Trial: 112, Watch: 160, Alert: 202 };
        const groups = {};
        visible.forEach(it => { const k = it.quadrant + '|' + it.ring; (groups[k] = groups[k] || []).push(it); });
        const plotted = [];
        Object.values(groups).forEach(list => {
          const [a0, a1] = quadAngles[list[0].quadrant] || [10, 80];
          const rad = ringRadii[list[0].ring] || 150;
          list.forEach((item, idx) => {
            const frac = (idx + 0.5) / list.length;
            const theta = ((a0 + frac * (a1 - a0)) * Math.PI) / 180;
            const jitter = list.length > 3 ? (idx % 2 === 0 ? -12 : 12) : 0;
            const rr = rad + jitter;
            plotted.push({ item, x: cx + Math.cos(theta) * rr, y: cy + Math.sin(theta) * rr });
          });
        });

        plotted.forEach(({ item, x, y }, i) => {
          const color = ringColor(item.ring);
          const g = svgEl('g', { class: 'radar-node', tabindex: 0, role: 'button', 'aria-label': item.title });
          g.appendChild(svgEl('circle', { class: 'node-halo', cx: x, cy: y, r: 16, fill: color, opacity: item.isNew ? 0.30 : 0.14 }));
          if (item.isNew) g.appendChild(svgEl('circle', { cx: x, cy: y, r: 14, fill: 'none', stroke: 'var(--accent)', 'stroke-width': 1.5, 'stroke-dasharray': '3 2' }));
          g.appendChild(svgEl('circle', { cx: x, cy: y, r: 10, fill: color, stroke: 'var(--card)', 'stroke-width': 2 }));
          const num = svgEl('text', { x, y: y + 4, 'text-anchor': 'middle', fill: '#fff', 'font-size': 12, 'font-weight': 700 });
          num.textContent = String(i + 1); g.appendChild(num);
          g.addEventListener('click', () => openDetail(item));
          g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openDetail(item); } });
          svg.appendChild(g);
        });

        const listEl = document.getElementById('radar-list');
        if (!plotted.length) {
          listEl.innerHTML = '<div style="padding:28px;text-align:center;color:var(--muted);font-size:13px;">No radar signals match current filters.</div>';
        } else {
          listEl.innerHTML = plotted.map(({ item }, i) => {
            const color = ringColor(item.ring);
            const st = getStatus(item.id);
            const pinned = compareIds.includes(item.id);
            const newTag = item.isNew ? '<span class="pill pill-new" style="padding:1px 6px;">NEW</span>' : '';
            const movedTag = item.movedFrom ? `<span class="tag tag-ok">${esc(item.movedFrom)}→${esc(item.ring)}</span>` : '';
            const stTag = st !== 'Unread' ? `<span class="tag tag-muted">${esc(st)}</span>` : '';
            return `
              <div class="feed-row hover-row">
                <button type="button" data-open-id="${esc(item.id)}" class="pressable" style="display:flex;gap:10px;align-items:flex-start;flex:1;min-width:0;text-align:left;background:transparent;border:0;color:inherit;padding:0;">
                  <span class="num-badge tabular" style="background:${color}">${i + 1}</span>
                  <span class="row-main">
                    <span class="row-top"><span class="row-title wrap-anywhere">${esc(item.title)}</span>${newTag}${movedTag}${stTag}</span>
                    <span class="row-meta">${esc(item.category)} · ${esc(item.metric)} · <span class="tag ${confTagClass(item.confidence)}" style="padding:0 5px;">${esc(item.confidence)}</span></span>
                  </span>
                </button>
                <div class="row-actions">
                  <span class="tag" style="color:${color};background:color-mix(in srgb, ${color} 13%, transparent);">${esc(item.ring)}</span>
                  <button type="button" data-cmp-id="${esc(item.id)}" class="mini-btn pressable ${pinned ? 'pinned' : ''}">${pinned ? 'Pinned' : '+ Cmp'}</button>
                </div>
              </div>`;
          }).join('');
          listEl.querySelectorAll('[data-open-id]').forEach(btn => btn.addEventListener('click', () => {
            const it = snapView.items.find(x => x.id === btn.dataset.openId);
            if (it) openDetail(it);
          }));
          listEl.querySelectorAll('[data-cmp-id]').forEach(btn => btn.addEventListener('click', e => {
            e.stopPropagation(); toggleCompare(btn.dataset.cmpId);
          }));
        }

        document.querySelectorAll('.ring-pill').forEach(p => p.classList.toggle('active', p.dataset.ring === ringFilter));
        document.getElementById('saved-only-btn').classList.toggle('active-accent', savedOnly);
      }

      // ---------- TAB 2: ECOSYSTEM GRAPH ----------
      function renderGraph() {
        const svg = document.getElementById('graph-svg');
        svg.innerHTML = '';
        const W = 920, H = 420;
        const layers = GRAPH.layers || [];
        const nodes = GRAPH.nodes || [];
        const edges = GRAPH.edges || [];
        const colW = (W - 60) / Math.max(1, layers.length);

        const coords = {};
        layers.forEach((lbl, li) => {
          const x = 30 + li * colW + colW / 2;
          const t = svgEl('text', { x, y: 26, 'text-anchor': 'middle', fill: 'var(--muted)', 'font-size': 12, 'font-weight': 650 });
          t.textContent = lbl; svg.appendChild(t);

          const group = nodes.filter(n => n.layer === li);
          group.forEach((n, gi) => {
            const y = 76 + ((gi + 0.5) / Math.max(1, group.length)) * (H - 110);
            coords[n.id] = { x, y, node: n };
          });
        });

        const related = new Set();
        if (selectedGraphNode) {
          related.add(selectedGraphNode);
          edges.forEach(([a, b]) => {
            if (a === selectedGraphNode) related.add(b);
            if (b === selectedGraphNode) related.add(a);
          });
        }

        // Edges
        edges.forEach(([a, b]) => {
          const ca = coords[a], cb = coords[b];
          if (!ca || !cb) return;
          const active = selectedGraphNode && (a === selectedGraphNode || b === selectedGraphNode);
          const mx = (ca.x + cb.x) / 2;
          const path = svgEl('path', {
            d: `M ${ca.x} ${ca.y} C ${mx} ${ca.y}, ${mx} ${cb.y}, ${cb.x} ${cb.y}`,
            fill: 'none',
            stroke: active ? 'var(--accent)' : 'var(--border-strong)',
            'stroke-width': active ? 2.4 : 1.2,
            opacity: selectedGraphNode ? (active ? 0.95 : 0.16) : 0.6
          });
          svg.appendChild(path);
        });

        // Nodes
        nodes.forEach(n => {
          const c = coords[n.id];
          const rItem = RADAR_ITEMS.find(x => x.id === n.radar_id);
          const col = rItem ? ringColor(rItem.ring) : 'var(--accent)';
          const isSel = selectedGraphNode === n.id;
          const dim = selectedGraphNode && !related.has(n.id);
          const g = svgEl('g', { class: 'graph-node', opacity: dim ? 0.25 : 1 });
          g.appendChild(svgEl('rect', {
            x: c.x - 62, y: c.y - 20, width: 124, height: 40, rx: 10,
            fill: 'var(--card)', stroke: isSel ? 'var(--accent)' : col, 'stroke-width': isSel ? 2.5 : 1.5
          }));
          const tx = svgEl('text', { x: c.x, y: c.y + 4, 'text-anchor': 'middle', fill: 'var(--fg)', 'font-size': 12, 'font-weight': 600 });
          tx.textContent = n.label.length > 17 ? n.label.slice(0, 16) + '…' : n.label;
          g.appendChild(tx);
          g.addEventListener('click', () => {
            selectedGraphNode = selectedGraphNode === n.id ? null : n.id;
            renderGraph();
          });
          svg.appendChild(g);
        });

        const det = document.getElementById('graph-detail');
        if (!selectedGraphNode) { det.classList.add('hidden'); return; }
        const nObj = nodes.find(x => x.id === selectedGraphNode);
        const rItem = RADAR_ITEMS.find(x => x.id === (nObj && nObj.radar_id));
        const up = edges.filter(([, b]) => b === selectedGraphNode).map(([a]) => (nodes.find(x => x.id === a) || {}).label);
        const down = edges.filter(([a]) => a === selectedGraphNode).map(([, b]) => (nodes.find(x => x.id === b) || {}).label);
        det.classList.remove('hidden');
        det.innerHTML = `
          <div style="min-width:0;flex:1;">
            <div style="font-weight:650;font-size:13.5px;">${esc(nObj.label)}</div>
            <div style="font-size:12px;color:var(--muted);">Upstream: ${esc(up.join(', ') || 'None')} · Downstream: ${esc(down.join(', ') || 'None')}</div>
          </div>
          ${rItem ? `<button type="button" id="graph-open-ev" class="btn btn-primary pressable">Open Evidence</button>` : ''}`;
        const evBtn = document.getElementById('graph-open-ev');
        if (evBtn && rItem) evBtn.addEventListener('click', () => openDetail(rItem));
      }

      // ---------- TAB 3: BENCHMARKS ----------
      function renderBenchmarks() {
        const suite = BENCH_SUITES[activeBenchSuite] || Object.values(BENCH_SUITES)[0];
        const items = (suite && suite.items) || [];
        const hasCost = Boolean(suite && suite.hasCost);
        const effMode = hasCost ? benchMode : 'bar';
        const unit = (suite && suite.unit) || '%';
        const minS = suite && typeof suite.minScore === 'number' ? suite.minScore : 50;
        const maxS = suite && typeof suite.maxScore === 'number' ? suite.maxScore : 100;

        document.getElementById('bench-title').textContent = (suite && suite.title) || 'Benchmarks';
        document.getElementById('bench-subtitle').textContent = (suite && suite.subtitle) || '';

        const suiteBar = document.getElementById('bench-suite-bar');
        suiteBar.innerHTML = Object.entries(BENCH_SUITES).map(([k, s]) =>
          `<button data-bsuite="${esc(k)}" type="button" class="bsuite-btn chip pressable ${k === activeBenchSuite ? 'active' : ''}">${esc(s.label)}</button>`
        ).join('');
        suiteBar.querySelectorAll('.bsuite-btn').forEach(btn => btn.addEventListener('click', () => {
          activeBenchSuite = btn.dataset.bsuite;
          harnessFilter = 'all';
          selectedBenchModel = null;
          renderBenchmarks();
        }));

        const harnesses = Array.from(new Set(items.map(i => i.harness).filter(Boolean)));
        const hBar = document.getElementById('harness-filter-bar');
        if (harnesses.length > 1) {
          hBar.classList.remove('hidden');
          const filterLabel = hasCost ? 'Harness:' : 'Filter:';
          hBar.innerHTML = `<span>${filterLabel}</span>` +
            [`<button data-harness="all" type="button" class="harness-pill chip pressable ${harnessFilter === 'all' ? 'active-accent' : ''}">All (${items.length})</button>`]
            .concat(harnesses.map(h => `<button data-harness="${esc(h)}" type="button" class="harness-pill chip pressable ${harnessFilter === h ? 'active-accent' : ''}">${esc(h)}</button>`))
            .join('');
          hBar.querySelectorAll('.harness-pill').forEach(btn => btn.addEventListener('click', () => {
            harnessFilter = btn.dataset.harness;
            renderBenchmarks();
          }));
        } else {
          hBar.classList.add('hidden');
          hBar.innerHTML = '';
        }

        const rows = items.filter(b => (harnessFilter === 'all' || b.harness === harnessFilter) && matchesSearch(b));
        document.querySelectorAll('.bmode-btn').forEach(b => {
          b.classList.toggle('hidden', !hasCost && b.dataset.bmode === 'scatter');
          b.classList.toggle('active', b.dataset.bmode === effMode);
        });
        document.getElementById('scale-label').textContent = benchLogScale ? 'Log' : 'Linear';
        document.getElementById('scale-toggle').classList.toggle('hidden', effMode !== 'scatter');

        const svg = document.getElementById('bench-svg');
        svg.innerHTML = '';
        if (effMode === 'scatter') {
          svg.setAttribute('viewBox', '0 0 760 360');
          const padL = 62, padR = 28, padT = 24, padB = 48, W = 760, H = 360;
          const pw = W - padL - padR, ph = H - padT - padB;
          const xPos = c => benchLogScale
            ? padL + Math.max(0, Math.min(1, (Math.log10(c) - Math.log10(0.25)) / (Math.log10(20) - Math.log10(0.25)))) * pw
            : padL + (c / 18) * pw;
          const yPos = s => padT + (1 - (s - 59) / 14.5) * ph;

          [60, 62, 64, 66, 68, 70, 72].forEach(v => {
            const y = yPos(v);
            svg.appendChild(svgEl('line', { x1: padL, y1: y, x2: W - padR, y2: y, stroke: 'var(--border)', 'stroke-width': 1 }));
            const t = svgEl('text', { x: padL - 10, y: y + 4, 'text-anchor': 'end', fill: 'var(--muted)', 'font-size': 12 });
            t.textContent = v + '%'; svg.appendChild(t);
          });
          (benchLogScale ? [0.3, 1, 2, 5, 10, 16.5] : [0, 4, 8, 12, 16]).forEach(v => {
            const x = xPos(v);
            svg.appendChild(svgEl('line', { x1: x, y1: padT, x2: x, y2: H - padB, stroke: 'var(--border)', 'stroke-dasharray': '3 3' }));
            const t = svgEl('text', { x, y: H - padB + 18, 'text-anchor': 'middle', fill: 'var(--muted)', 'font-size': 12 });
            t.textContent = v === 0 ? '$0' : '$' + v + 'k'; svg.appendChild(t);
          });
          rows.forEach(b => {
            const x = xPos(b.costK), y = yPos(b.score), col = harnessColor(b.harness), sel = selectedBenchModel === b.model;
            const g = svgEl('g', { class: 'bench-dot', opacity: selectedBenchModel && !sel ? 0.35 : 0.96 });
            g.appendChild(svgEl('line', { x1: x, y1: yPos(b.score - b.err), x2: x, y2: yPos(b.score + b.err), stroke: col, 'stroke-width': 1.5, opacity: 0.45 }));
            g.appendChild(svgEl('circle', { cx: x, cy: y, r: sel ? 9 : 7, fill: col, stroke: sel ? 'var(--fg)' : 'var(--card)', 'stroke-width': sel ? 2.5 : 1.5 }));
            const lbl = svgEl('text', { x: x + (x > W - 165 ? -10 : 10), y: y + (b.model.includes('Opus 5.5') ? 14 : -8), 'text-anchor': x > W - 165 ? 'end' : 'start', fill: 'var(--fg)', 'font-size': 12, 'font-weight': sel ? 700 : 500 });
            lbl.textContent = b.model.replace(' (max)', '').replace(' (high)', ''); g.appendChild(lbl);
            g.addEventListener('click', () => { selectedBenchModel = sel ? null : b.model; renderBenchmarks(); });
            svg.appendChild(g);
          });
        } else {
          const padL = 210, padR = 82, padT = 16, rowH = 31, W = 760, H = Math.max(120, padT + rows.length * rowH + 20);
          svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
          const span = Math.max(1, maxS - minS);
          rows.forEach((b, idx) => {
            const y = padT + idx * rowH, col = harnessColor(b.harness), sel = selectedBenchModel === b.model;
            const g = svgEl('g', { class: 'bench-dot', opacity: selectedBenchModel && !sel ? 0.4 : 1 });
            const lbl = svgEl('text', { x: padL - 10, y: y + 17, 'text-anchor': 'end', fill: 'var(--fg)', 'font-size': 12, 'font-weight': sel ? 700 : 500 });
            lbl.textContent = `${b.rank}. ${b.model.replace(' (max)', '').replace(' (high)', '')}`; g.appendChild(lbl);
            const barW = W - padL - padR, fillW = Math.max(0.03, Math.min(1, (b.score - minS) / span)) * barW;
            g.appendChild(svgEl('rect', { x: padL, y: y + 4, width: barW, height: 18, rx: 4, fill: 'var(--card-2)' }));
            g.appendChild(svgEl('rect', { x: padL, y: y + 4, width: Math.max(6, fillW), height: 18, rx: 4, fill: col }));
            const val = svgEl('text', { x: padL + fillW + 8, y: y + 17, fill: 'var(--fg)', 'font-size': 12, 'font-weight': 600 });
            val.textContent = unit === '%' ? `${b.score}%` : `${b.score}${unit}`; g.appendChild(val);
            g.addEventListener('click', () => { selectedBenchModel = sel ? null : b.model; renderBenchmarks(); });
            svg.appendChild(g);
          });
        }
        const selBox = document.getElementById('bench-selected');
        const si = items.find(b => b.model === selectedBenchModel);
        if (si) {
          selBox.classList.remove('hidden');
          const detailMeta = hasCost
            ? `${si.score}% (±${si.err}) · ${si.tokensB}B tokens · $${si.costK}k · ${(si.score / si.costK).toFixed(1)}% / $1k · ${si.date}`
            : `${si.score}${unit} (±${si.err}) · ${si.note || ''} · ${si.date}`;
          selBox.innerHTML = `<strong>${esc(si.model)} · ${esc(si.harness)}</strong><span class="tabular" style="color:var(--muted)">${esc(detailMeta)}</span>`;
        } else selBox.classList.add('hidden');

        document.getElementById('bench-thead').innerHTML = hasCost
          ? '<tr><th>Rank</th><th>Model</th><th>Harness</th><th class="num">Resolution</th><th class="num">Tokens</th><th class="num">Cost</th><th class="num">% / $1k</th><th class="num">Released</th></tr>'
          : `<tr><th>Rank</th><th>Model</th><th>${esc(suite && suite.label === 'SWE-bench Verified / Pro' ? 'Split' : 'Provider')}</th><th class="num">Score</th><th>Notes</th><th class="num">Released</th></tr>`;

        document.getElementById('bench-tbody').innerHTML = rows.map(b => hasCost ? `
          <tr data-bm="${esc(b.model)}" class="hover-row" style="cursor:pointer;${selectedBenchModel === b.model ? 'background:color-mix(in srgb, var(--accent) 10%, transparent);font-weight:600;' : ''}">
            <td class="tabular" style="color:var(--muted)">#${b.rank}</td>
            <td style="white-space:nowrap">${esc(b.model)}</td>
            <td style="white-space:nowrap"><span style="display:inline-flex;align-items:center;gap:6px;font-size:12px;"><i class="dot" style="background:${harnessColor(b.harness)}"></i>${esc(b.harness)}</span></td>
            <td class="num tabular">${b.score.toFixed(1)}% <span style="font-size:12px;color:var(--muted)">±${b.err}</span></td>
            <td class="num tabular" style="color:var(--muted)">${b.tokensB}B</td>
            <td class="num tabular">$${b.costK}k</td>
            <td class="num tabular" style="color:var(--success)">${(b.score / b.costK).toFixed(1)}</td>
            <td class="num tabular" style="color:var(--muted)">${b.date}</td>
          </tr>` : `
          <tr data-bm="${esc(b.model)}" class="hover-row" style="cursor:pointer;${selectedBenchModel === b.model ? 'background:color-mix(in srgb, var(--accent) 10%, transparent);font-weight:600;' : ''}">
            <td class="tabular" style="color:var(--muted)">#${b.rank}</td>
            <td style="white-space:nowrap">${esc(b.model)}</td>
            <td style="white-space:nowrap"><span style="display:inline-flex;align-items:center;gap:6px;font-size:12px;"><i class="dot" style="background:${harnessColor(b.harness)}"></i>${esc(b.harness)}</span></td>
            <td class="num tabular">${unit === '%' ? b.score.toFixed(1) + '%' : b.score + unit} <span style="font-size:12px;color:var(--muted)">±${b.err}</span></td>
            <td style="color:var(--muted);font-size:12.5px;">${esc(b.note || '—')}</td>
            <td class="num tabular" style="color:var(--muted)">${b.date}</td>
          </tr>`).join('');
        document.querySelectorAll('#bench-tbody tr').forEach(tr => tr.addEventListener('click', () => {
          selectedBenchModel = selectedBenchModel === tr.dataset.bm ? null : tr.dataset.bm; renderBenchmarks();
        }));
      }

      // ---------- TAB 4: DISCOVERY ----------
      const DISC_PLATFORMS = ['all', 'Skill Registries', 'MCP & Containers', 'IDE & CLIs', 'Packages & Code', 'Papers & Apps', 'Community & Launches'];
      function inferPlatform(d) {
        if (d.platform) return d.platform;
        const ch = d.channel || '';
        if (/ClawHub|skills\.sh|AllAgentSkills|Rising Skills/i.test(ch)) return 'Skill Registries';
        if (/Docker Hub MCP|Rising MCP|GitHub MCP|GitHub 14d|npm MCP/i.test(ch)) return 'MCP & Containers';
        if (/Open VSX|VS Code|Homebrew/i.test(ch)) return 'IDE & CLIs';
        if (/crates|PyPI|GitLab/i.test(ch)) return 'Packages & Code';
        if (/Papers|HF MCP Spaces/i.test(ch)) return 'Papers & Apps';
        return 'Community & Launches';
      }
      function renderDiscovery() {
        const pEl = document.getElementById('disc-platform-bar');
        const pCounts = { all: DISCOVERY_ITEMS.length };
        DISCOVERY_ITEMS.forEach(d => { const p = inferPlatform(d); pCounts[p] = (pCounts[p] || 0) + 1; });
        pEl.innerHTML = DISC_PLATFORMS.map(p => {
          const lbl = p === 'all' ? 'All Platforms' : p;
          return `<button type="button" data-plat="${esc(p)}" class="chip pressable ${p === discPlatformFilter ? 'active-accent' : ''}">${esc(lbl)} <span class="tabular" style="opacity:0.8">${pCounts[p] || 0}</span></button>`;
        }).join('');
        pEl.querySelectorAll('[data-plat]').forEach(btn => btn.addEventListener('click', () => {
          discPlatformFilter = btn.dataset.plat; discPageLimit = 30; renderDiscovery();
        }));

        renderCategoryStrip('disc-cat-bar', DATA.disc_categories, DISCOVERY_ITEMS, discCatFilter, c => {
          discCatFilter = c; discPageLimit = 30; renderDiscovery();
        });
        document.getElementById('risk-only-btn').classList.toggle('active-err', riskOnly);

        let items = DISCOVERY_ITEMS.filter(d => {
          if (discPlatformFilter !== 'all' && inferPlatform(d) !== discPlatformFilter) return false;
          if (discCatFilter !== 'all' && d.category !== discCatFilter) return false;
          if (chanFilter !== 'all' && d.channel !== chanFilter) return false;
          if (riskOnly && !(d.alert || (d.flags || []).some(f => /Alert|Unvetted|Heavy/i.test(f)))) return false;
          return matchesSearch(d);
        });
        if (discSort === 'signal') items.sort((a, b) => b.metricVal - a.metricVal);
        if (discSort === 'date') items.sort((a, b) => b.date.localeCompare(a.date));
        if (discSort === 'name') items.sort((a, b) => a.title.localeCompare(b.title));

        document.getElementById('badge-discovery').textContent = String(items.length);
        const grid = document.getElementById('disc-grid');
        const moreWrap = document.getElementById('disc-more-wrap');
        const statusEl = document.getElementById('disc-status');
        if (!items.length) {
          statusEl.textContent = '0 matching items';
          moreWrap.classList.add('hidden');
          grid.innerHTML = `<div class="card" style="grid-column:1/-1;padding:28px;text-align:center;color:var(--muted);display:flex;flex-direction:column;align-items:center;gap:10px;">
            <div>No discovered items match your filters.</div>
            <button type="button" id="disc-empty-reset" class="btn pressable">Reset Discovery Filters</button>
          </div>`;
          document.getElementById('disc-empty-reset').addEventListener('click', () => {
            discPlatformFilter = 'all'; discCatFilter = 'all'; chanFilter = 'all'; riskOnly = false; discPageLimit = 30; searchQuery = '';
            document.getElementById('global-search').value = '';
            document.getElementById('disc-chan-select').value = 'all';
            renderDiscovery();
          });
          return;
        }
        const shown = items.slice(0, discPageLimit);
        const remaining = items.length - shown.length;
        statusEl.textContent = remaining > 0
          ? `Showing ${shown.length} of ${items.length} items`
          : `Showing all ${items.length} items`;
        if (remaining > 0) {
          moreWrap.classList.remove('hidden');
          document.getElementById('disc-more-btn').textContent = `Show more (${remaining} remaining)`;
        } else {
          moreWrap.classList.add('hidden');
        }
        grid.innerHTML = shown.map(d => {
          const pinned = compareIds.includes(d.id);
          const flagsHtml = (d.flags || []).map(f => {
            const cls = /Alert|Unvetted/i.test(f) ? 'tag-err' : (/Cosign/i.test(f) ? 'tag-ok' : (/Paper|Space/i.test(f) ? 'tag-accent' : 'tag-warn'));
            return `<span class="tag ${cls}">${esc(f)}</span>`;
          }).join('');
          const installHtml = d.installCmd ? `
            <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;padding:5px 8px;border-radius:7px;background:var(--card-2);border:1px solid var(--border);font-size:12px;">
              <code class="mono" title="${esc(d.installCmd)}" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">${esc(d.installCmd)}</code>
              <button type="button" data-cp-d="${esc(d.id)}" class="mini-btn pressable">Copy</button>
            </div>` : '';
          return `
            <article class="card hover-card disc-card ${d.alert ? 'is-alert' : ''}">
              <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:6px;">
                <div style="display:flex;flex-wrap:wrap;gap:4px;min-width:0;">
                  <span class="tag tag-accent">${esc(d.category)}</span>
                  <span class="tag tag-muted">${esc(d.channel)}</span>
                </div>
                <span class="tabular" style="font-size:12px;font-weight:650;white-space:nowrap;flex-shrink:0;">${esc(d.metricLabel)}</span>
              </div>
              <a class="disc-link wrap-anywhere" href="${esc(d.url)}" target="_blank" rel="noopener noreferrer">${esc(d.title)}</a>
              <p class="disc-desc">${esc(d.desc)}</p>
              ${installHtml}
              <div class="disc-foot">
                <div style="display:flex;flex-wrap:wrap;gap:4px;">${flagsHtml || '<span class="tag tag-ok">Clean signal</span>'}</div>
                <div style="display:flex;align-items:center;gap:6px;">
                  <span class="tabular" style="font-size:12px;color:var(--muted);">${esc(d.date)}</span>
                  <button type="button" data-det-d="${esc(d.id)}" class="mini-btn pressable">Details</button>
                  <button type="button" data-cmp-d="${esc(d.id)}" class="mini-btn pressable ${pinned ? 'pinned' : ''}">${pinned ? 'Pinned' : '+ Cmp'}</button>
                </div>
              </div>
            </article>`;
        }).join('');
        grid.querySelectorAll('[data-cmp-d]').forEach(btn => btn.addEventListener('click', () => toggleCompare(btn.dataset.cmpD)));
        grid.querySelectorAll('[data-det-d]').forEach(btn => btn.addEventListener('click', () => {
          const d = DISCOVERY_ITEMS.find(x => x.id === btn.dataset.detD);
          if (!d) return;
          openDetail({
            id: d.id,
            title: d.title,
            ring: d.alert ? 'Alert' : 'Watch',
            category: d.category,
            confidence: d.channel,
            summary: d.desc,
            metric: d.metricLabel,
            source: `${inferPlatform(d)} · ${d.channel}`,
            rationale: d.installCmd ? `Install / enable: ${d.installCmd}` : 'Verify source repository & run tool-finder --scan before installing.',
            cluster_links: [],
            url: d.url,
            date: d.date
          });
        }));
        grid.querySelectorAll('[data-cp-d]').forEach(btn => btn.addEventListener('click', () => {
          const item = DISCOVERY_ITEMS.find(x => x.id === btn.dataset.cpD);
          if (item && item.installCmd) copyText(item.installCmd, btn, 'Copy');
        }));
      }

      // ---------- TAB 5: WORKSPACE ----------
      function renderWorkspace() {
        const colors = ['var(--c1)', 'var(--c2)', 'var(--c3)', 'var(--c4)', 'var(--c5)', 'var(--c6)'];
        const entries = [];
        (AUDIT.rule_files || []).forEach(r => entries.push({ name: r.file, tokens: r.est_tokens, color: colors[0] }));
        (AUDIT.skills || []).forEach((s, i) => entries.push({ name: s.name || s.dir, tokens: s.meta_est_tokens, color: colors[(i + 1) % colors.length] }));
        const total = AUDIT.total_always_on_est_tokens || entries.reduce((a, b) => a + b.tokens, 0) || 1;
        document.getElementById('ws-total-pill').textContent = `${total.toLocaleString()} est. tokens`;

        const svg = document.getElementById('budget-svg');
        svg.innerHTML = '';
        let x = 0;
        entries.forEach(e => {
          const w = (e.tokens / total) * 640;
          svg.appendChild(svgEl('rect', { x, y: 10, width: Math.max(2, w - 2), height: 32, rx: 4, fill: e.color }));
          if (w > 86) {
            const tx = svgEl('text', { x: x + w / 2, y: 31, 'text-anchor': 'middle', fill: '#fff', 'font-size': 12, 'font-weight': 600 });
            tx.textContent = e.name; svg.appendChild(tx);
          }
          x += w;
        });
        const rulesTok = (AUDIT.rule_files || []).reduce((a, b) => a + b.est_tokens, 0);
        const foot = svgEl('text', { x: 0, y: 62, fill: 'var(--muted)', 'font-size': 12 });
        foot.textContent = `Rules: ${rulesTok.toLocaleString()} tok (${Math.round((rulesTok / total) * 100)}%) · ${(AUDIT.skills || []).length} Skill Headers: ${(total - rulesTok).toLocaleString()} tok (${Math.round(((total - rulesTok) / total) * 100)}%)`;
        svg.appendChild(foot);

        document.getElementById('budget-legend').innerHTML = entries.map(e => `
          <div class="kv-box" style="display:flex;align-items:center;gap:7px;">
            <i class="dot" style="background:${e.color};border-radius:3px;"></i>
            <span style="flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-weight:550;">${esc(e.name)}</span>
            <span class="tabular" style="color:var(--muted)">${e.tokens}t</span>
          </div>`).join('');

        document.getElementById('cleanup-tbody').innerHTML = (DATA.cleanup_rows || []).map(r => `
          <tr>
            <td style="font-weight:600;white-space:nowrap">${esc(r.skill)}</td>
            <td class="num tabular" style="color:var(--muted);white-space:nowrap">${esc(r.before)}</td>
            <td class="num tabular" style="color:var(--success);font-weight:600;white-space:nowrap">${esc(r.after)}</td>
            <td style="font-size:12px;color:var(--muted)">${esc(r.status)}</td>
          </tr>`).join('');

        document.getElementById('snapshot-ledger').innerHTML = SNAPSHOTS.map(s => `
          <div class="kv-box" style="display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;">
            <span class="tabular"><strong>${esc(s.date)}</strong> · ${esc(s.profile)}</span>
            <span class="tabular" style="color:var(--muted)">${(s.radar_ids || []).length} radar · ${s.workspace_tokens || '—'}t · ${s.workspace_findings ?? 0} issues</span>
          </div>`).join('');

        const cmds = DATA.commands || [];
        document.getElementById('cmd-list').innerHTML = cmds.map((c, idx) => `
          <div class="cmd-box">
            <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;">
              <span style="font-size:12px;font-weight:600;">${esc(c.label)}</span>
              <button type="button" data-cp="${idx}" class="mini-btn pressable">Copy</button>
            </div>
            <code>${esc(c.cmd)}</code>
          </div>`).join('');
        document.querySelectorAll('[data-cp]').forEach(btn => btn.addEventListener('click', () => {
          copyText(cmds[Number(btn.dataset.cp)].cmd, btn, 'Copy');
        }));
      }

      // ---------- Copy Helper ----------
      function copyText(text, btn, restoreLabel) {
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(() => {
            if (btn) { btn.textContent = 'Copied'; setTimeout(() => { btn.textContent = restoreLabel; }, 1400); }
          }).catch(() => openExportModal(text));
        } else {
          openExportModal(text);
        }
      }
      function openExportModal(text, heading) {
        document.getElementById('export-heading').textContent = heading || 'Copy Action Brief';
        const box = document.getElementById('export-text');
        box.value = text;
        document.getElementById('export-overlay').classList.remove('hidden');
        box.select();
      }

      function openOverlay(overlayId, focusId) {
        lastFocusEl = document.activeElement;
        document.getElementById(overlayId).classList.remove('hidden');
        const fEl = document.getElementById(focusId);
        if (fEl) setTimeout(() => fEl.focus(), 0);
      }
      function closeOverlay(overlayId) {
        document.getElementById(overlayId).classList.add('hidden');
        if (lastFocusEl && typeof lastFocusEl.focus === 'function') {
          lastFocusEl.focus();
          lastFocusEl = null;
        }
      }

      // ---------- Detail Drawer ----------
      function paintDetailCompareBtn() {
        const btn = document.getElementById('detail-compare-btn');
        if (!activeDetailItem) return;
        const pinned = compareIds.includes(activeDetailItem.id);
        btn.textContent = pinned ? 'Pinned in Compare' : '+ Compare';
        btn.classList.toggle('btn-accent', pinned);
      }
      function openDetail(item) {
        activeDetailItem = item;
        const col = ringColor(item.ring);
        document.getElementById('detail-badges').innerHTML = `
          <span class="tag" style="color:${col};background:color-mix(in srgb, ${col} 14%, transparent);font-weight:650;">${esc(item.ring)}</span>
          <span class="tag tag-accent">${esc(item.category)}</span>
          <span class="tag ${confTagClass(item.confidence)}">${esc(item.confidence)}</span>`;
        document.getElementById('detail-title').textContent = item.title;
        document.getElementById('detail-summary').textContent = item.summary;
        document.getElementById('detail-meta').innerHTML = `
          <div class="kv-box"><div style="color:var(--muted)">Signal / Metric</div><div style="font-weight:650;margin-top:2px;" class="tabular">${esc(item.metric)}</div></div>
          <div class="kv-box"><div style="color:var(--muted)">Primary Source</div><div style="font-weight:650;margin-top:2px;" class="wrap-anywhere">${esc(item.source)}</div></div>`;
        const cw = document.getElementById('detail-cluster-wrap');
        const cl = item.cluster_links || [];
        if (cl.length) {
          cw.classList.remove('hidden');
          document.getElementById('detail-cluster').innerHTML = cl.map(l => `<a href="${esc(l.url)}" target="_blank" rel="noopener noreferrer" class="btn pressable" style="text-decoration:none;color:var(--link);">${esc(l.label)}</a>`).join('');
        } else cw.classList.add('hidden');
        document.getElementById('detail-rationale').textContent = item.rationale;
        document.getElementById('detail-link').href = item.url;
        document.getElementById('detail-date').textContent = item.date;
        paintStatusButtons();
        paintDetailCompareBtn();
        openOverlay('detail-overlay', 'detail-close');
      }
      function paintStatusButtons() {
        const cur = activeDetailItem ? getStatus(activeDetailItem.id) : 'Unread';
        document.querySelectorAll('.status-btn').forEach(b => b.classList.toggle('active', b.dataset.status === cur));
      }

      // ---------- Compare Modal ----------
      function openCompareModal() {
        const items = compareIds.map(findComparable).filter(Boolean);
        if (!items.length) return;
        const rows = [
          ['Category', x => x.category],
          ['Channel / Kind', x => x.kind],
          ['Ring / Status', x => x.status],
          ['Evidence / Confidence', x => x.confidence],
          ['Metric', x => x.metric],
          ['Date', x => x.date],
          ['Flags', x => x.flags],
          ['Source', x => `<a href="${esc(x.url)}" target="_blank" rel="noopener noreferrer" style="color:var(--link);">Open</a>`]
        ];
        const head = `<thead><tr><th>Attribute</th>${items.map(i => `<th class="wrap-anywhere">${esc(i.title)}</th>`).join('')}</tr></thead>`;
        const body = `<tbody>${rows.map(([lbl, fn]) => `<tr><td style="font-weight:600;color:var(--muted);">${esc(lbl)}</td>${items.map(i => {
          const val = fn(i);
          return `<td class="tabular">${lbl === 'Source' ? val : esc(val)}</td>`;
        }).join('')}</tr>`).join('')}</tbody>`;
        document.getElementById('compare-table').innerHTML = head + body;
        openOverlay('compare-overlay', 'compare-close');
      }

      // ---------- Export Brief ----------
      function buildActionBrief() {
        const saved = RADAR_ITEMS.filter(x => ['Saved', 'Adopted'].includes(getStatus(x.id)));
        if (!saved.length) {
          return '# AI Radar Action Brief\n\nNo items marked Saved or Adopted yet. Open any radar node and click **Saved** or **Adopted** to build a checklist.';
        }
        const lines = ['# AI Radar Upgrade Brief', ''];
        saved.forEach(it => {
          lines.push(`- [ ] **[${getStatus(it.id)}] ${it.title}** (${it.category}, ${it.ring}, ${it.confidence})`);
          lines.push(`  - Action: ${it.rationale}`);
          lines.push(`  - Source: ${it.url}`);
        });
        return lines.join('\n');
      }

      // ---------- Init Header ----------
      document.getElementById('app-title').textContent = DATA.title || 'AI Radar';
      document.getElementById('app-subtitle').textContent = DATA.subtitle || '';
      document.getElementById('date-pill').textContent = DATA.date_label || '';
      document.getElementById('gen-pill').textContent = 'Built ' + PAYLOAD.generated_at;
      document.getElementById('kpi-deltas').textContent = (DATA.kpis || {}).deltas || '—';
      document.getElementById('kpi-deltas-sub').textContent = (DATA.kpis || {}).deltas_sub || '';
      document.getElementById('kpi-dyn').textContent = (DATA.kpis || {}).dynamic || '—';
      document.getElementById('kpi-dyn-sub').textContent = (DATA.kpis || {}).dynamic_sub || '';
      document.getElementById('kpi-tokens').textContent = (AUDIT.total_always_on_est_tokens || 0).toLocaleString();
      const fc = (AUDIT.findings || []).length;
      const kpiIssues = document.getElementById('kpi-issues');
      kpiIssues.textContent = fc === 0 ? '0 issues' : `${fc} findings`;
      kpiIssues.style.color = fc === 0 ? 'var(--success)' : 'var(--warning)';
      document.getElementById('badge-ws').textContent = fc === 0 ? 'Clean' : String(fc);
      document.getElementById('badge-discovery').textContent = String(DISCOVERY_ITEMS.length);
      document.getElementById('badge-graph').textContent = String((GRAPH.nodes || []).length);
      const totalBenchRows = Object.values(BENCH_SUITES).reduce((acc, s) => acc + ((s && s.items) ? s.items.length : 0), 0);
      document.getElementById('badge-bench').textContent = String(totalBenchRows);
      const tbItems = ((BENCH_SUITES.terminal_bench_41 || {}).items || []).slice().sort((a, b) => b.score - a.score);
      if (tbItems.length) {
        document.getElementById('kpi-bench-val').textContent = tbItems[0].score.toFixed(1) + '%';
        document.getElementById('kpi-bench-sub').textContent = tbItems[1] ? `${tbItems[1].model.replace(' (max)', '')}: ${tbItems[1].score.toFixed(1)}%` : tbItems[0].model;
      }
      const alertItems = RADAR_ITEMS.filter(x => x.ring === 'Alert');
      const alertPill = document.getElementById('alert-pill');
      if (!alertItems.length) {
        alertPill.classList.add('hidden');
      } else {
        document.getElementById('alert-pill-text').textContent = `${alertItems.length} Security ${alertItems.length === 1 ? 'Alert' : 'Alerts'}`;
      }

      const tmSlider = document.getElementById('tm-slider');
      if (SNAPSHOTS.length > 1) {
        tmSlider.max = String(SNAPSHOTS.length - 1);
        tmSlider.value = String(snapIndex);
      } else {
        document.getElementById('tm-wrap').classList.add('hidden');
      }

      // ---------- Wire Events ----------
      document.getElementById('theme-btn').addEventListener('click', () => {
        const next = document.documentElement.getAttribute('data-theme') === 'dark' ? 'light' : 'dark';
        applyTheme(next);
        try { localStorage.setItem(THEME_KEY, next); } catch (_) {}
      });
      document.querySelectorAll('.tab-btn').forEach(b => b.addEventListener('click', () => switchTab(b.dataset.tab)));
      document.getElementById('alert-pill').addEventListener('click', () => {
        const al = RADAR_ITEMS.find(x => x.ring === 'Alert');
        if (al) openDetail(al);
      });
      document.getElementById('global-search').addEventListener('input', e => {
        searchQuery = e.target.value.trim().toLowerCase();
        if (activeTab === 'radar') renderRadar();
        if (activeTab === 'benchmarks') renderBenchmarks();
        if (activeTab === 'discovery') renderDiscovery();
      });
      tmSlider.addEventListener('input', e => { snapIndex = Number(e.target.value); renderRadar(); });
      document.getElementById('new-only-btn').addEventListener('click', () => { newOnly = !newOnly; renderRadar(); });
      document.querySelectorAll('.ring-pill').forEach(b => b.addEventListener('click', () => { ringFilter = b.dataset.ring; renderRadar(); }));
      document.getElementById('conf-filter').addEventListener('change', e => { confFilter = e.target.value; renderRadar(); });
      document.getElementById('saved-only-btn').addEventListener('click', () => { savedOnly = !savedOnly; renderRadar(); });
      document.getElementById('radar-reset-btn').addEventListener('click', () => {
        radarCatFilter = 'all'; ringFilter = 'all'; confFilter = 'all'; savedOnly = false; newOnly = false; searchQuery = '';
        document.getElementById('global-search').value = '';
        document.getElementById('conf-filter').value = 'all';
        renderRadar();
      });
      document.getElementById('graph-clear-btn').addEventListener('click', () => { selectedGraphNode = null; renderGraph(); });
      document.querySelectorAll('.bmode-btn').forEach(b => b.addEventListener('click', () => { benchMode = b.dataset.bmode; renderBenchmarks(); }));
      document.getElementById('scale-toggle').addEventListener('click', () => { benchLogScale = !benchLogScale; renderBenchmarks(); });
      document.getElementById('disc-chan-select').addEventListener('change', e => { chanFilter = e.target.value; discPageLimit = 30; renderDiscovery(); });
      document.getElementById('disc-sort').addEventListener('change', e => { discSort = e.target.value; discPageLimit = 30; renderDiscovery(); });
      document.getElementById('risk-only-btn').addEventListener('click', () => { riskOnly = !riskOnly; discPageLimit = 30; renderDiscovery(); });
      document.getElementById('disc-more-btn').addEventListener('click', () => { discPageLimit += 30; renderDiscovery(); });

      document.querySelectorAll('.status-btn').forEach(b => b.addEventListener('click', () => {
        if (!activeDetailItem) return;
        setStatus(activeDetailItem.id, b.dataset.status);
        paintStatusButtons();
        renderRadar();
      }));
      document.getElementById('detail-compare-btn').addEventListener('click', () => { if (activeDetailItem) toggleCompare(activeDetailItem.id); });
      document.getElementById('detail-close').addEventListener('click', () => closeOverlay('detail-overlay'));
      document.getElementById('detail-overlay').addEventListener('click', e => { if (e.target.id === 'detail-overlay') closeOverlay('detail-overlay'); });

      document.getElementById('compare-open-btn').addEventListener('click', openCompareModal);
      document.getElementById('compare-clear-btn').addEventListener('click', () => { compareIds = []; renderCompareTray(); if (activeTab === 'radar') renderRadar(); if (activeTab === 'discovery') renderDiscovery(); });
      document.getElementById('compare-close').addEventListener('click', () => closeOverlay('compare-overlay'));
      document.getElementById('compare-overlay').addEventListener('click', e => { if (e.target.id === 'compare-overlay') closeOverlay('compare-overlay'); });

      document.getElementById('export-btn').addEventListener('click', () => {
        const md = buildActionBrief();
        openExportModal(md, 'AI Radar Upgrade Brief');
      });
      document.getElementById('export-copy-btn').addEventListener('click', function () {
        copyText(document.getElementById('export-text').value, this, 'Copy Markdown');
      });
      document.getElementById('export-close').addEventListener('click', () => closeOverlay('export-overlay'));
      document.getElementById('export-overlay').addEventListener('click', e => { if (e.target.id === 'export-overlay') closeOverlay('export-overlay'); });

      document.addEventListener('keydown', e => {
        const typing = document.activeElement && ['INPUT', 'TEXTAREA', 'SELECT'].includes(document.activeElement.tagName);
        if (e.key === 'Escape') {
          ['detail-overlay', 'compare-overlay', 'export-overlay'].forEach(id => {
            if (!document.getElementById(id).classList.contains('hidden')) closeOverlay(id);
          });
        }
        if (e.key === '/' && !typing) { e.preventDefault(); document.getElementById('global-search').focus(); }
        if (!typing && ['1', '2', '3', '4', '5'].includes(e.key)) {
          switchTab(['radar', 'graph', 'benchmarks', 'discovery', 'workspace'][Number(e.key) - 1]);
        }
        if (!typing && (e.key === 'ArrowRight' || e.key === 'ArrowLeft') && document.activeElement && document.activeElement.getAttribute('role') === 'tab') {
          const tabs = ['radar', 'graph', 'benchmarks', 'discovery', 'workspace'];
          const idx = tabs.indexOf(activeTab);
          const next = tabs[(idx + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
          switchTab(next);
          document.getElementById('tab-' + next).focus();
        }
      });

      updateSavedCounts();
      switchTab('radar');
    })();
  </script>
</body>
</html>
"""


def render_html(payload: Dict[str, Any]) -> str:
    """Inject payload JSON safely into the portable static HTML template."""
    return HTML_TEMPLATE.replace("__PAYLOAD_JSON__", _safe_json_for_script(payload))


def main() -> int:
    parser = argparse.ArgumentParser(description="Render portable zero-CDN AI Radar HTML dashboard.")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="Path to dashboard_data.json")
    parser.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS, help="Snapshots directory")
    parser.add_argument("--tools-json", type=Path, default=None, help="Optional tool-finder --json export to merge")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output HTML file path")
    args = parser.parse_args()

    payload = build_payload(args.data, args.snapshots, tools_json=args.tools_json)
    html_out = render_html(payload)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html_out, encoding="utf-8")
    print(f"Rendered {args.out} ({len(html_out):,} bytes, {len(payload['snapshots'])} snapshots)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
