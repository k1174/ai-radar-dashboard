"""Compile modular dashboard_src/ HTML/CSS/JS into a portable, zero-CDN AI Radar index.html."""

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Set, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
SRC_DIR = SKILL_DIR / "dashboard_src"
DEFAULT_DATA = SKILL_DIR / "resources" / "dashboard_data.json"
DEFAULT_SNAPSHOTS = SKILL_DIR / "state" / "snapshots"
DEFAULT_OUT = SKILL_DIR / "dashboard" / "index.html"

CSS_ORDER = [
    "css/tokens.css",
    "css/layout.css",
    "css/components.css",
]

JS_ORDER = [
    "js/icons.js",
    "js/store.js",
    "js/views/briefing.js",
    "js/views/radar.js",
    "js/views/discovery.js",
    "js/views/benchmarks.js",
    "js/views/graph.js",
    "js/views/workspace.js",
    "js/overlays.js",
    "js/app.js",
]

# Ranges covering common Unicode emojis/pictographs (excluding arrows, box/math symbols, dashes).
EMOJI_RE = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000026FF"
    "\U00002700-\U000027BF"
    "\uFE0E\uFE0F\u200D"
    "]+"
)
NOISE_REPO_RE = re.compile(
    r"(free-programming-books|freecodecamp|build-your-own-x|developer-roadmap|public-apis|coding-interview-university|\bmitnc\b|mit\s*\+\s*no\s+capture\s+license)",
    re.I,
)
OFF_TOPIC_RE = re.compile(
    r"(\bdinghy\s+chat\b|\bwee\s+woo\b|anomalyco/bloodshot|weavon/weavon|lobste\.rs\s+ai\s*/\s*systems\s+feed)",
    re.I,
)

CANONICAL_TYPES = (
    "Models & Inference",
    "Agents & Harnesses",
    "Skills & Packs",
    "MCP Servers",
    "Protocols & SDKs",
    "Papers & Evals",
    "Security",
    "Apps & Dev Tools",
)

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
    m = re.search(
        r"\(([\d,]+)\s*(stars|downloads|dl|pulls|likes|upvotes|pts|reactions|installs)",
        title or "",
        re.I,
    )
    if m:
        val = int(m.group(1).replace(",", ""))
        unit = m.group(2).lower()
        unit_label = "dl" if unit == "downloads" else unit
        return f"{val:,} {unit_label}", val
    return fallback, 100


def _format_compact(val: int) -> str:
    if val >= 1_000_000:
        s = f"{val / 1_000_000:.0f}" if val >= 10_000_000 else f"{val / 1_000_000:.1f}"
        return (s.rstrip("0").rstrip(".") if "." in s else s) + "M"
    if val >= 1_000:
        s = f"{val / 1_000:.0f}" if val >= 10_000 else f"{val / 1_000:.1f}"
        return (s.rstrip("0").rstrip(".") if "." in s else s) + "k"
    return str(val)


def _parse_unit_and_value(item: Dict[str, Any]) -> Tuple[int, str, float]:
    """Parse numeric value, normalized unit bucket, and optional stars/day velocity."""
    label = str(item.get("metricLabel") or "")
    title = str(item.get("title") or "")
    val = int(item.get("metricVal") or item.get("metricValue") or 0)
    unit = "date"

    for text in (label, title):
        m = re.search(
            r"([\d,]+(?:\.\d+)?)\s*(k|m)?\s*(stars|downloads|dl|pulls|likes|upvotes|pts|reactions|installs)\b",
            text,
            re.I,
        )
        if m:
            num = float(m.group(1).replace(",", ""))
            mult_ch = (m.group(2) or "").lower()
            if mult_ch == "k":
                num *= 1_000
            elif mult_ch == "m":
                num *= 1_000_000
            raw_unit = m.group(3).lower()
            unit_map = {
                "downloads": "dl",
                "likes": "upvotes",
                "reactions": "pts",
            }
            unit = unit_map.get(raw_unit, raw_unit)
            if int(num) > 0:
                val = int(num)
            break

    velocity = 0.0
    vm = re.search(r"([\d,]+(?:\.\d+)?)\s*/\s*day", f"{label} {title}", re.I)
    if vm:
        try:
            velocity = float(vm.group(1).replace(",", ""))
        except ValueError:
            velocity = 0.0

    return val, unit, velocity


ADVISORY_PHRASES = (
    "security fix",
    "fixes one vulnerability",
    "vulnerability fix",
    "vulnerability in",
    "infostealer",
    "supply-chain campaign",
    "cve-202",
)


def _classify_risk(item: Dict[str, Any]) -> str:
    flags = [str(f).lower() for f in (item.get("flags") or [])]
    title = str(item.get("title") or "").lower()
    desc = str(item.get("desc") or "").lower()
    if item.get("alert") or any("alert" in f for f in flags):
        return "alert"
    if any(p in title or p in desc for p in ADVISORY_PHRASES):
        return "alert"
    if any("cosign sandbox" in f for f in flags):
        return "sandbox"
    if any(("unvetted" in f or "verify skill" in f) for f in flags):
        return "verify"
    return "clean"


def _infer_platform(item: Dict[str, Any]) -> str:
    """Infer platform bucket when legacy curated items omit an explicit platform field."""
    existing = str(item.get("platform") or "").strip()
    if existing and existing.lower() != "other":
        return existing
    chan = str(item.get("channel") or "").lower()
    cat = str(item.get("category") or "").lower()
    if any(k in chan for k in ("skill", "clawhub", "allagentskills")):
        return "Skill Registries"
    if any(k in chan for k in ("mcp", "docker", "npm", "smithery", "registry", "breakout")):
        return "MCP & Containers"
    if any(k in chan for k in ("vsx", "homebrew", "brew", "cli", "ide", "antigravity", "opencode", "claude", "codex", "cursor", "release")):
        return "IDE & CLIs"
    if any(k in chan for k in ("crates", "pypi", "gitlab", "github", "openrouter", "huggingface hub")):
        return "Packages & Code"
    if any(k in chan for k in ("arxiv", "hf daily", "hf mcp", "paper", "space")):
        return "Papers & Apps"
    if any(k in chan for k in ("hn ", "hacker", "product hunt", "dev.to", "lobste", "simon", "reddit", "blog")):
        return "Community & Launches"
    if cat in ("learning & research",):
        return "Papers & Apps"
    if cat in ("security",):
        return "Community & Launches"
    return "Packages & Code"


def _clean_display_title(title: str) -> str:
    """Strip redundant trailing '(12,345 stars, 433.2/day)' metric noise from display titles."""
    cleaned = re.sub(
        r"\s*\(\s*[\d,]+(?:\.\d+)?\s*(?:k|m)?\s*(?:stars|downloads|dl|pulls|likes|upvotes|pts|reactions|installs)(?:\s*,\s*[\d,]+(?:\.\d+)?\s*/\s*day)?\s*\)\s*$",
        "",
        str(title or "").strip(),
        flags=re.I,
    ).strip()
    return cleaned or str(title or "").strip()


def _clean_summary(desc: str) -> str:
    """Remove noisy boilerplate prefixes, invite URLs, :shortcodes:, and raw emojis from summaries."""
    s = str(desc or "").strip()
    if not s:
        return ""
    if re.match(r"^Auto-ingested from ", s, re.I):
        return ""
    if re.match(r"^release:\s*v?\d+\.\d+", s, re.I):
        return ""
    s = re.sub(r"^Packages\s+Package\s+Version\s+Registry\s+In\s+this\s+release\s*", "", s, flags=re.I).strip()
    # Strip trailing Discord / Twitter / X / Telegram invite blocks, Product Hunt boilerplate & bare URLs
    s = re.sub(r"\s*Discussion\s*\|\s*Link\s*$", "", s, flags=re.I)
    s = re.sub(r"\s*(?:Discord|Twitter|X|Telegram|Join(?:\s+here)?|Follow(?:\s+here)?)\s*:\s*https?://\S+", "", s, flags=re.I)
    s = re.sub(r"https?://\S+", "", s)
    # Strip GitHub :shortcode: tokens and raw emoji pictographs
    s = re.sub(r":[a-z0-9_+-]{2,24}:", "", s, flags=re.I)
    s = EMOJI_RE.sub("", s)
    s = re.sub(r"\s+", " ", s).strip(" ·—-|:,")
    return s


def _match_kind_text(text: str) -> Optional[str]:
    """Match scannable kind label strictly against primary text (title + description)."""
    if re.search(r"\b(papers?|arxiv|hf daily|benchmarks?|bench|evals?)\b", text):
        return "Papers"
    if re.search(r"\b(esp32|esp-idf|firmware|embedded|xtensa)\b", text):
        return "ESP32"
    if re.search(r"\b(skills?|skills\.sh|clawhub|allagentskills)\b", text):
        return "Skills"
    if re.search(r"\b(agent harness(?:es)?|multi-agent|swarms?|subagents?|claude code|codex|antigravity|opencode|cursor|gemini-cli)\b", text):
        return "Harnesses"
    if re.search(r"\b(mcp|docker hub mcp|a2a|ag-ui|webmcp|protocols?)\b", text):
        return "MCP"
    if re.search(r"\b(web scrap\w*|frontend|ui |css|tailwind|design|react|browser|playwright|stagehand)\b", text):
        return "UI"
    if re.search(r"\b(openrouter|models?|glm-|kimi|gemini|opus|sonnet|gpt-|llama|ollama|qwen|mistral)\b", text):
        return "Models"
    if re.search(r"\b(sdk|crate|rust|python|npm|pypi|homebrew|cli|extension|vsx)\b", text):
        return "CLI & SDK"
    if re.search(r"\b(workflow automation)\b", text):
        return "Tools"
    return None


def _infer_kind(item: Dict[str, Any]) -> str:
    """Assign a crisp, scannable kind label from title+desc FIRST, respecting skill registries."""
    if item.get("riskLevel") == "alert" or item.get("alert"):
        return "Security"
    primary = f"{item.get('title', '')} {item.get('desc', '')}".lower()
    fallback = f"{item.get('channel', '')} {item.get('category', '')}".lower()
    matched = _match_kind_text(primary)
    if matched == "UI" and re.search(r"\b(skills\.sh|clawhub|allagentskills|rising skills)\b", fallback):
        return "Skills"
    if matched:
        return matched
    return _match_kind_text(fallback) or "Tools"


def _split_owner_repo(title: str) -> Tuple[str, str]:
    """Split 'owner/repo' titles into (shortTitle, owner) for faster visual scanning."""
    m = re.match(r"^([A-Za-z0-9_.-]{2,36})/([A-Za-z0-9_.-]{2,64})$", str(title or "").strip())
    if m:
        return m.group(2), m.group(1)
    return str(title or "").strip(), ""


def _infer_domain_tags(item: Dict[str, Any], primary_type: str) -> List[str]:
    """Assign up to 2 cross-cutting #domain tags answering 'WHAT IS IT FOR?'."""
    hay = " ".join(
        str(item.get(k) or "")
        for k in ("title", "desc", "summary", "channel", "source", "category")
    ).lower()
    tags: List[str] = []

    if re.search(r"\b(esp32|esp-idf|embedded|firmware|xtensa|jtag|probe-rs|slint)\b", hay):
        tags.append("#esp32")
    if re.search(r"\b(frontend|ui |css|tailwind|design|react|browser|playwright|stagehand|devtools|modern-web|21st\.dev|web scrap\w*|websitebench|webmcp)\b", hay):
        tags.append("#frontend-ui")
    if primary_type != "Security" and re.search(r"\b(security|infostealer|malware|vetter|vetting|sonarqube|zero-knowledge|prompt injection|sandbox|red-team|sarif|advisory|oversight|security audit|firmware audit)\b", hay):
        tags.append("#security")
    if re.search(r"\b(agent memory|shared memory|cross-session.*memory|long-term.*memory|memory[- ]writer|memory module|mem0|ontology|knowledge-graph|context engineering|self-improving|compaction)\b", hay):
        tags.append("#memory-context")
    if re.search(r"\b(diagram|excalidraw|research-visuals|demo visuals|explainer-video|3d |b-rep|sculta|clipy|codeworld|evo4d|video generation|screen recorder|canvas)\b", hay):
        tags.append("#diagrams-media")
    if re.search(r"\b(reverse engineer|binary|rea\b|vulnerability research|gpt-6\.2 cyber)\b", hay):
        tags.append("#reverse-eng")
    return tags[:2]


def classify_type_and_tags(item: Dict[str, Any]) -> Tuple[str, List[str]]:
    """Source-first 2-axis classifier: 1 mutually-exclusive Type + up to 2 #domain tags."""
    title = str(item.get("title") or "")
    desc = str(item.get("desc") or item.get("summary") or "")
    src = str(item.get("channel") or item.get("source") or "")
    cat = str(item.get("category") or "")
    title_l = title.lower()
    desc_l = desc.lower()
    src_l = src.lower()
    cat_l = cat.lower()
    text_l = f"{title_l} {desc_l}"

    # Precedence 1: Security advisories & safety alerts
    if item.get("riskLevel") == "alert" or item.get("alert") or cat_l == "security & safety":
        t = "Security"
    # Precedence 2: Source-locked Papers & Evals (never leaked to Models or Harnesses)
    elif (
        re.search(r"\b(arxiv|hf daily papers|huggingface daily papers)\b", src_l)
        or cat_l in ("papers", "evals")
        or re.search(r"\b(technical report|benchmark|terminal-bench|inspect ai|websitebench|codeworld-bench|codar-dna-bench|editrl)\b", title_l)
    ):
        t = "Papers & Evals"
    # Precedence 3: Explicit high-confidence overrides for registries, SDKs, CLIs, articles & tools
    elif re.search(r"\bmcp registry\b", title_l):
        t = "Protocols & SDKs"
    elif re.search(r"\b(multi-index zero-hardcode radar|playwright-cli|browser use|stagehand|datasette edit|zero-knowledge mcp bridge|fast-anything|agent-manager|cc-switch-cli|ccusage|clipy|modern-web-guidance|21st\.dev|scrapling|n8n|morluto/rea)\b", f"{title_l} {src_l}"):
        t = "Apps & Dev Tools"
    elif re.search(r"\b(cline|claude-dev|anthropic\.claude-code|openclaw|nvidia open computer agent|noca|\broque\b|gemini-cli|ruflo|yetone/alma|antigravity|claude code|opencode|harness tax)\b", title_l):
        t = "Agents & Harnesses"
    elif re.search(r"\b(rmcp|fastmcp|pydantic-ai|pydanticai|mcp python sdk|openai agents sdk|ag-ui|a2a protocol|mcp apps|ext-apps|e2b sdk|mastra|mem0|esp-idf|slint)\b", title_l):
        t = "Protocols & SDKs"
    elif re.search(r"\b(tinyasr|opus|sonnet|gemini helium|kimi|tencent hy|gpt-6\.2|ollama|glm-5\.4)\b", title_l):
        t = "Models & Inference"
    # Precedence 4: Dedicated Skill Registries (keeps ESP32/UI/video skills inside Skills & Packs)
    elif re.search(r"\b(skills\.sh|clawhub|rising skills|allagentskills)\b", src_l) and not re.search(r"\b(awesome-.*skills|diagram|research-visuals)\b", title_l):
        t = "Skills & Packs"
    elif re.search(r"\b(skills\.sh|clawhub|rising skills|allagentskills)\b", src_l) or re.search(r"(-skill\b|/skills\b|agent-skills|gstack|superpowers|explainer-video|research-visuals|diagram-design|excalidraw|unslop|impeccable|taste-skill|skill-vetter|self-improving-agent|ontology)", title_l):
        t = "Skills & Packs"
    # Precedence 5: MCP Servers & Sandboxed Containers
    elif re.search(r"\b(docker hub mcp|npm mcp|github mcp|context7 mcp|hf mcp spaces)\b", src_l) or re.search(r"(-mcp\b|mcp/|mcp server|context7 mcp|devtools mcp|agy-fast|freefall|sculta|worldmonitor|gitlab-mcp|graphify|context7\.mcpb|chrome-devtools-mcp)", title_l):
        t = "MCP Servers"
    # Precedence 6: Remaining description-based fallbacks
    elif re.search(r"\b(agent harness|multi-agent swarm|coding agent|autonomous.*agent|computer automation)\b", text_l):
        t = "Agents & Harnesses"
    elif re.search(r"\b(mcp server|model context protocol server)\b", text_l):
        t = "MCP Servers"
    elif re.search(r"\b(foundation model|language model|speech to text|openrouter)\b", text_l):
        t = "Models & Inference"
    elif re.search(r"\b(sdk|protocol|specification|rust library|python framework)\b", text_l):
        t = "Protocols & SDKs"
    elif re.search(r"\b(playwright|browser engine|web scraping|component registry|workflow automation)\b", text_l):
        t = "Apps & Dev Tools"
    elif "mcp" in src_l:
        t = "MCP Servers"
    else:
        t = "Apps & Dev Tools"

    return t, _infer_domain_tags(item, t)


def collapse_patch_releases(items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Collapse consecutive MCP Registry v1.8.x patch releases in discovery_items to newest."""
    reg_items = [d for d in items if re.match(r"^MCP Registry:\s*v?\d+\.\d+\.\d+", str(d.get("title") or ""), re.I)]
    if len(reg_items) <= 1:
        return items

    def _ver_key(d: Dict[str, Any]) -> Tuple[int, ...]:
        m = re.search(r"v?(\d+)\.(\d+)\.(\d+)", str(d.get("title") or ""))
        return tuple(int(x) for x in m.groups()) if m else (0, 0, 0)

    keep_id = max(reg_items, key=_ver_key).get("id")
    drop_ids = {d.get("id") for d in reg_items if d.get("id") != keep_id}
    return [d for d in items if d.get("id") not in drop_ids]


def enrich_radar_items(items: List[Dict[str, Any]]) -> None:
    """Annotate curated Radar items with canonical 2-axis type + #domain tags."""
    for item in items:
        item["summary"] = _clean_summary(str(item.get("summary") or ""))
        p_type, tags = classify_type_and_tags(item)
        item["type"] = p_type
        item["tags"] = tags


def enrich_discovery_items(items: List[Dict[str, Any]], ref_date: Optional[str] = None) -> None:
    """Annotate discovery items with normalized units, velocity, riskLevel, origin, clean titles, and Smart Rank (0-100)."""
    if not items:
        return
    if not ref_date:
        dates = [str(d.get("date") or "")[:10] for d in items if re.match(r"^\d{4}-\d{2}-\d{2}", str(d.get("date") or ""))]
        ref_date = max(dates) if dates else datetime.now(timezone.utc).strftime("%Y-%m-%d")

    try:
        ref_dt = datetime.strptime(ref_date[:10], "%Y-%m-%d")
    except ValueError:
        ref_dt = datetime.now(timezone.utc).replace(tzinfo=None)

    parsed: List[Tuple[int, str, float]] = []
    max_log_by_unit: Dict[str, float] = {}
    for item in items:
        val, unit, vel = _parse_unit_and_value(item)
        parsed.append((val, unit, vel))
        if unit != "date" and val > 0:
            lv = math.log10(val + 1)
            if lv > max_log_by_unit.get(unit, 0.0):
                max_log_by_unit[unit] = lv

    for item, (val, unit, vel) in zip(items, parsed):
        if "origin" not in item:
            iid = str(item.get("id") or "")
            if iid.startswith("snap-"):
                item["origin"] = "snapshot"
            elif iid.startswith("tf-"):
                item["origin"] = "tool-finder"
            else:
                item["origin"] = "catalog"

        item["platform"] = _infer_platform(item)
        item["title"] = _clean_display_title(str(item.get("title") or ""))
        short_t, owner = _split_owner_repo(item["title"])
        item["shortTitle"] = short_t
        item["owner"] = owner
        item["desc"] = _clean_summary(str(item.get("desc") or ""))
        item["metricValue"] = val
        item["metricUnit"] = unit
        item["velocityPerDay"] = round(vel, 1)
        item["riskLevel"] = _classify_risk(item)
        item["kind"] = _infer_kind(item)
        p_type, p_tags = classify_type_and_tags(item)
        item["type"] = p_type
        item["tags"] = p_tags
        # Keep raw category consistent with the crisp scannable taxonomy when legacy bucket is generic
        if str(item.get("category") or "").strip().lower() in ("", "engineering & perf", "docs & utilities"):
            item["category"] = p_type

        if unit != "date" and val > 0:
            item["metricFormatted"] = f"{_format_compact(val)} {unit}"
            max_lv = max_log_by_unit.get(unit, 1.0) or 1.0
            pop_score = (math.log10(val + 1) / max_lv) * 65.0
        else:
            lbl = str(item.get("metricLabel") or "").strip()
            item["metricFormatted"] = lbl if lbl and not re.match(r"^\d{4}-\d{2}-\d{2}$", lbl) else "Release"
            pop_score = 40.0 if item["origin"] in ("catalog", "curated") else 34.0

        vel_score = min(15.0, math.log10(vel + 1) * 5.6) if vel > 0 else 0.0

        rec_score = 4.0
        raw_date = str(item.get("date") or "")[:10]
        if re.match(r"^\d{4}-\d{2}-\d{2}$", raw_date):
            try:
                item_dt = datetime.strptime(raw_date, "%Y-%m-%d")
                age_days = max(0, (ref_dt - item_dt).days)
                rec_score = max(0.0, 20.0 * (1.0 - min(age_days, 30) / 30.0))
            except ValueError:
                pass

        # Only pin explicit alerts/advisories near the top without drowning organic rankings
        total = int(round(min(100.0, max(12.0, pop_score + vel_score + rec_score))))
        if item["riskLevel"] == "alert":
            total = max(total, 92 if item.get("alert") or any("alert" in str(f).lower() for f in (item.get("flags") or [])) else 89)
        item["signalScore"] = total


def _map_snapshot_item(item: Dict[str, Any], snap_date: str) -> Tuple[str, str, str, List[str]]:
    """Map a fetch_radar.py item to (platform, channel, disc_category, flags)."""
    src_id = (item.get("source_id") or "").lower()
    src_name = (item.get("source_name") or "").strip()
    cat = (item.get("category") or "").lower()
    hay = f"{item.get('title', '')} {item.get('summary', '')}".lower()

    if src_id == "dynamic-gh-trending" or cat == "gh_trending":
        platform, channel, flags = "Packages & Code", "GitHub Trending", ["Live Feed"]
    elif src_id == "dynamic-meta-index" or cat == "meta_index":
        platform, channel, flags = "Skill Registries", "Meta-Index Graph", ["Verify SKILL.md", "Live Feed"]
    elif src_id == "dynamic-skills-sitemap" or cat == "skills_sitemap":
        platform, channel, flags = "Skill Registries", "skills.sh Sitemap", ["Verify SKILL.md", "Live Feed"]
    elif src_id == "dynamic-hn-firehose" or cat == "hn_firehose":
        platform, channel, flags = "Community & Launches", "HN Show / Front", ["Live Feed"]
    elif src_id == "dynamic-skillssh" or cat == "skills_sh":
        platform, channel, flags = "Skill Registries", "skills.sh", ["Verify SKILL.md", "Live Feed"]
    elif src_id == "dynamic-mcp-registry" or cat == "mcp_registry":
        platform, channel, flags = "MCP & Containers", "MCP Registry", ["Live Feed"]
    elif src_id == "dynamic-clawhub" or cat == "clawhub_skills":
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
        if NOISE_REPO_RE.search(f"{title} {url} {item.get('summary', '')}"):
            continue
        if OFF_TOPIC_RE.search(f"{title} {url} {item.get('summary', '')}"):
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
                "origin": "snapshot",
            }
        )
        added += 1
    return added


def compute_snapshot_deltas(
    snapshots: List[Dict[str, Any]],
    disc_items: List[Dict[str, Any]],
    radar_items: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    """Build compact grouped deltas per snapshot date for the Briefing timeline."""
    url_to_id = {_norm_url(d.get("url", "")): d.get("id", "") for d in disc_items if d.get("url") and d.get("id")}
    radar_map = {str(r.get("id") or ""): r for r in (radar_items or []) if r.get("id")}
    label_map = {
        "harnesses": "Harnesses",
        "models_api": "Models & Pricing",
        "labs": "Labs & Models",
        "protocols": "Protocols",
        "standards_tools": "MCP & Standards",
        "rising_skills": "Rising Skills",
        "clawhub_skills": "Rising Skills",
        "docker_mcp": "MCP & Containers",
        "npm_mcp": "MCP & Containers",
        "breakout_14d": "Breakout Repos",
        "papers": "Papers",
        "hf_spaces": "Papers & Apps",
        "product_launches": "Community & Launches",
    }
    prev_radar_ids: Set[str] = set()
    deltas: List[Dict[str, Any]] = []
    for snap in snapshots:
        raw_items = snap.get("items") or snap.get("new_items") or []
        grouped: Dict[str, List[Dict[str, str]]] = {}
        for it in raw_items:
            if not isinstance(it, dict):
                continue
            title = str(it.get("title") or "").strip()
            if not title:
                continue
            url = str(it.get("url") or "").strip()
            src_name = re.sub(r"\s+Releases$", "", str(it.get("source_name") or "").strip())
            if src_name and re.match(r"^v?\d+\.\d+", title) and src_name.lower() not in title.lower():
                title = f"{src_name}: {title}"
            cat = str(it.get("category") or "").lower()
            hay = f"{title} {it.get('summary', '')}".lower()
            if any(p in hay for p in ADVISORY_PHRASES):
                g_label = "Security"
            else:
                g_label = label_map.get(cat, "Ecosystem Updates")
            grouped.setdefault(g_label, []).append(
                {
                    "title": title,
                    "url": url,
                    "source_name": src_name,
                    "published": str(it.get("published") or "")[:10],
                    "matched_id": url_to_id.get(_norm_url(url), ""),
                }
            )

        # Fallback for historical metadata-only snapshots storing radar_ids + notes
        cur_radar_ids = {str(rid) for rid in (snap.get("radar_ids") or [])}
        if not grouped and cur_radar_ids:
            new_rids = sorted(cur_radar_ids - prev_radar_ids) if prev_radar_ids else sorted(cur_radar_ids)
            for rid in new_rids:
                r = radar_map.get(rid)
                if not r:
                    continue
                g_label = str(r.get("category") or "Radar Updates")
                grouped.setdefault(g_label, []).append(
                    {
                        "title": str(r.get("title") or rid),
                        "url": str(r.get("url") or ""),
                        "source_name": str(r.get("source") or r.get("quadrant") or "Radar"),
                        "published": str(r.get("date") or "")[:10],
                        "matched_id": rid,
                    }
                )
        if cur_radar_ids:
            prev_radar_ids |= cur_radar_ids

        priority = ["Security", "Harnesses", "Models & Pricing", "Labs & Models", "Protocols", "MCP & Standards", "Rising Skills", "Papers"]
        ordered_keys = [k for k in priority if k in grouped] + sorted(k for k in grouped if k not in priority)
        groups = [{"label": k, "count": len(grouped[k]), "items": grouped[k][:5]} for k in ordered_keys]
        deltas.append(
            {
                "date": str(snap.get("date") or ""),
                "total_sources": int(snap.get("total_sources") or 0),
                "new_count": int(snap.get("new_count") or len(raw_items)),
                "error_count": int(snap.get("error_count") or 0),
                "notes": str(snap.get("notes") or "").strip(),
                "groups": groups,
            }
        )
    return deltas


def safe_audit_agents(agents_dir: Path) -> Dict[str, Any]:
    """Run workspace hygiene audit when .agents/skills exists; degrade cleanly on hosted CI."""
    if not (agents_dir / "skills").exists():
        return {
            "available": False,
            "agents_dir": str(agents_dir),
            "rule_files": [],
            "skills": [],
            "findings": [],
            "total_tokens_est": 0,
            "total_always_on_est_tokens": 0,
        }
    report = audit_agents.audit_agents_dir(agents_dir)
    report["available"] = True
    report["total_tokens_est"] = int(report.get("total_always_on_est_tokens") or 0)
    return report


def build_payload(
    data_path: Path,
    snapshots_dir: Path,
    tools_json: Optional[Path] = None,
) -> Dict[str, Any]:
    """Assemble live workspace audit, normalized discovery items, snapshot deltas, and radar datasets."""
    data = json.loads(data_path.read_text(encoding="utf-8"))
    snapshots = load_snapshots(snapshots_dir)
    audit = safe_audit_agents(audit_agents.DEFAULT_AGENTS_DIR)
    merge_snapshot_discovery_items(data, snapshots)

    if tools_json and tools_json.exists():
        tf = json.loads(tools_json.read_text(encoding="utf-8"))
        existing_titles = {d["title"].lower() for d in data.get("discovery_items", [])}
        topic = (tf.get("topic") or "Custom").title()
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")

        def _append_tf(
            item_id: str,
            platform: str,
            channel: str,
            title: str,
            metric_lbl: str,
            metric_val: int,
            url: str,
            desc: str,
            flags: List[str],
            install_cmd: str = "",
        ) -> None:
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
                "origin": "tool-finder",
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

    # Drop evergreen/license/off-topic noise & collapse duplicate MCP Registry patch releases
    filtered_disc = [
        d for d in data.get("discovery_items", [])
        if not NOISE_REPO_RE.search(f"{d.get('title', '')} {d.get('url', '')} {d.get('desc', '')}")
        and not OFF_TOPIC_RE.search(f"{d.get('title', '')} {d.get('url', '')} {d.get('desc', '')}")
    ]
    data["discovery_items"] = collapse_patch_releases(filtered_disc)
    enrich_discovery_items(data.get("discovery_items", []))
    enrich_radar_items(data.get("radar_items", []))
    deltas = compute_snapshot_deltas(snapshots, data.get("discovery_items", []), data.get("radar_items", []))

    return {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "data": data,
        "snapshots": snapshots,
        "snapshot_deltas": deltas,
        "audit": audit,
    }


def _safe_json_for_script(obj: Any) -> str:
    """Serialize JSON safely for inline <script> injection."""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


def load_bundle_assets(src_dir: Path = SRC_DIR) -> Tuple[str, str, str]:
    """Read template, ordered CSS, and ordered JS modules from dashboard_src/."""
    template = (src_dir / "index.template.html").read_text(encoding="utf-8")
    css_parts = [(src_dir / rel).read_text(encoding="utf-8").strip() for rel in CSS_ORDER]
    js_parts = [(src_dir / rel).read_text(encoding="utf-8").strip() for rel in JS_ORDER]
    bundled_css = "\n\n".join(css_parts)
    bundled_js = "(function () {\n'use strict';\n\n" + "\n\n".join(js_parts) + "\n})();"
    return template, bundled_css, bundled_js


def validate_bundle(template: str, bundled_css: str, bundled_js: str) -> List[str]:
    """Enforce zero-CDN, zero-emoji, unique DOM ID, and static getElementById guards."""
    errors: List[str] = []

    for label, text in (("template", template), ("css", bundled_css), ("js", bundled_js)):
        if EMOJI_RE.search(text):
            errors.append(f"Raw Unicode emoji detected in {label}")

    if re.search(r'<link[^>]+href=["\']https?://', template, re.I):
        errors.append("External CDN <link> detected in template")
    if re.search(r'<script[^>]+src=["\']https?://', template, re.I):
        errors.append("External CDN <script src> detected in template")

    ids = re.findall(r'\bid="([^"]+)"', template)
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        errors.append(f"Duplicate DOM IDs in template: {dupes}")

    js_ids = set(re.findall(r'id=["\']([^"\'${}]+)["\']', bundled_js))
    known_ids = set(ids) | js_ids
    referenced = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", bundled_js))
    missing = sorted(r for r in referenced if r not in known_ids)
    if missing:
        errors.append(f"Missing DOM IDs referenced by getElementById: {missing}")

    return errors


def render_html(payload: Dict[str, Any], src_dir: Path = SRC_DIR) -> str:
    """Compile modular CSS/JS assets and inject payload JSON safely into index.html."""
    template, bundled_css, bundled_js = load_bundle_assets(src_dir)
    errors = validate_bundle(template, bundled_css, bundled_js)
    if errors:
        raise ValueError("Dashboard bundle guard failed: " + "; ".join(errors))

    html_out = (
        template
        .replace("/*__INLINE_CSS__*/", bundled_css)
        .replace("__PAYLOAD_JSON__", _safe_json_for_script(payload))
        .replace("/*__INLINE_JS__*/", bundled_js)
    )
    for marker in ("/*__INLINE_CSS__*/", "__PAYLOAD_JSON__", "/*__INLINE_JS__*/"):
        if marker in html_out:
            raise ValueError(f"Unreplaced template marker: {marker}")
    return html_out


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile portable zero-CDN AI Radar HTML dashboard.")
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA, help="Path to dashboard_data.json")
    parser.add_argument("--snapshots", type=Path, default=DEFAULT_SNAPSHOTS, help="Snapshots directory")
    parser.add_argument("--tools-json", type=Path, default=None, help="Optional tool-finder --json export to merge")
    parser.add_argument("--src", type=Path, default=SRC_DIR, help="Path to dashboard_src directory")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output HTML file path")
    parser.add_argument("--check-only", action="store_true", help="Run bundle guards without writing output")
    args = parser.parse_args()

    payload = build_payload(args.data, args.snapshots, tools_json=args.tools_json)
    html_out = render_html(payload, src_dir=args.src)
    if args.check_only:
        print(f"Bundle guards passed ({len(html_out):,} bytes, {len(payload['data'].get('discovery_items', []))} discovery items)")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html_out, encoding="utf-8")
    disc_count = len(payload["data"].get("discovery_items", []))
    print(f"Rendered {args.out} ({len(html_out):,} bytes, {disc_count} discovery items, {len(payload['snapshots'])} snapshots)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
