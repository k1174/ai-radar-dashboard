"""Deterministic primary-source feed tracker for the ai-radar skill."""

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
import gzip
import html
import json
import os
from pathlib import Path
import re
import ssl
import sys
import time
from typing import Any, Dict, List, Optional, Set, Tuple
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_SOURCES = SKILL_DIR / "resources" / "sources.json"
DEFAULT_LOCAL_SOURCES = SKILL_DIR / "resources" / "sources.local.json"
DEFAULT_STATE = SKILL_DIR / "state" / "seen.json"
DEFAULT_SNAPSHOTS_DIR = SKILL_DIR / "state" / "snapshots"
USER_AGENT = "antigravity-ai-radar/2.4"
MAX_ITEMS_PER_SOURCE = 50
MAX_SEEN_PER_SOURCE = 500
MAX_SUMMARY_CHARS = 700


def _build_ssl_context() -> ssl.SSLContext:
    try:
        import certifi  # type: ignore

        return ssl.create_default_context(cafile=certifi.where())
    except ImportError:
        return ssl.create_default_context()


SSL_CONTEXT = _build_ssl_context()


def clean_html(raw: Optional[str], limit: int = MAX_SUMMARY_CHARS) -> str:
    """Strip HTML tags, unescape entities, and collapse whitespace."""
    if not raw:
        return ""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", raw, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"\s+([.,;:!?])", r"\1", text)
    if len(text) > limit:
        return text[: limit - 3].rstrip() + "..."
    return text


def fetch_url(url: str, timeout: int = 18) -> bytes:
    """Fetch raw bytes from a primary feed URL, transparently handling gzip and 429/503 retry."""
    for attempt in range(2):
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept-Encoding": "gzip"},
        )
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
                data = resp.read()
                if resp.headers.get("Content-Encoding", "").lower() == "gzip" or data[:2] == b"\x1f\x8b":
                    return gzip.decompress(data)
                return data
        except urllib.error.HTTPError as exc:
            if attempt == 0 and exc.code in (429, 503):
                retry_hdr = exc.headers.get("Retry-After") if exc.headers else None
                wait_s = min(6.0, float(retry_hdr)) if (retry_hdr and retry_hdr.isdigit()) else 3.5
                time.sleep(wait_s)
                continue
            raise
    raise RuntimeError(f"Exhausted retries fetching {url}")


def _local_name(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _child_text(elem: ET.Element, names: Tuple[str, ...]) -> str:
    for child in elem:
        if _local_name(child.tag) in names and child.text:
            return child.text.strip()
    return ""


def _atom_link(elem: ET.Element) -> str:
    fallback = ""
    for child in elem:
        if _local_name(child.tag) == "link":
            href = child.attrib.get("href", "").strip()
            rel = child.attrib.get("rel", "alternate")
            if href and rel == "alternate":
                return href
            if href and not fallback:
                fallback = href
    return fallback


def _make_item(
    source: Dict[str, Any],
    item_id: str,
    title: str,
    url: str,
    published: str,
    summary: str,
) -> Dict[str, str]:
    return {
        "source_id": source["id"],
        "source_name": source["name"],
        "profile": source.get("profile", "core"),
        "category": source["category"],
        "focus": source.get("focus", ""),
        "item_id": item_id,
        "title": title or "(untitled)",
        "url": url or source["url"],
        "published": published,
        "summary": summary,
    }


def parse_atom(data: bytes, source: Dict[str, Any]) -> List[Dict[str, str]]:
    """Parse an Atom XML feed into normalized release items."""
    root = ET.fromstring(data)
    items: List[Dict[str, str]] = []
    for entry in root:
        if _local_name(entry.tag) != "entry":
            continue
        item_id = _child_text(entry, ("id",))
        title = clean_html(_child_text(entry, ("title",)), limit=180)
        link = _atom_link(entry) or source["url"]
        published = _child_text(entry, ("published", "updated"))
        summary = clean_html(_child_text(entry, ("summary", "content")))
        if not item_id:
            item_id = f"{title}|{link}"
        items.append(_make_item(source, item_id, title, link, published, summary))
    return items


def parse_rss(data: bytes, source: Dict[str, Any]) -> List[Dict[str, str]]:
    """Parse an RSS 2.0 XML feed into normalized release items."""
    root = ET.fromstring(data)
    items: List[Dict[str, str]] = []
    for node in root.iter():
        if _local_name(node.tag) != "item":
            continue
        title = clean_html(_child_text(node, ("title",)), limit=180)
        link = _child_text(node, ("link",)) or source["url"]
        item_id = _child_text(node, ("guid",)) or link or title
        published = _child_text(node, ("pubDate", "date"))
        summary = clean_html(_child_text(node, ("description", "encoded")))
        items.append(_make_item(source, item_id, title, link, published, summary))
    return items


def parse_html_headings(data: bytes, source: Dict[str, Any]) -> List[Dict[str, str]]:
    """Extract versioned changelog entries from generic static HTML pages."""
    text = data.decode("utf-8", errors="replace")
    matches = re.findall(r"<h[2-4][^>]*>(.*?)</h[2-4]>", text, flags=re.IGNORECASE | re.DOTALL)
    boilerplate = {
        "on this page",
        "overview",
        "documentation",
        "changelog",
        "table of contents",
        "antigravity app",
    }
    headings = [clean_html(m, limit=200) for m in matches]
    headings = [h for h in headings if h and len(h) >= 4 and h.lower() not in boilerplate]

    items: List[Dict[str, str]] = []
    idx = 0
    version_re = re.compile(r"^v?\d+\.\d+(?:\.\d+)?(?:\s|$)")
    while idx < len(headings) and len(items) < 12:
        heading = headings[idx]
        summary = ""
        title = heading
        if version_re.match(heading) and idx + 1 < len(headings) and not version_re.match(headings[idx + 1]):
            summary = headings[idx + 1]
            title = f"{heading} - {summary}"
            idx += 2
        else:
            idx += 1
        items.append(
            _make_item(
                source,
                f"{source['id']}::{heading}",
                title[:180],
                source["url"],
                "",
                summary or "Changelog entry detected.",
            )
        )
    return items


def parse_antigravity_changelog(data: bytes, source: Dict[str, Any]) -> List[Dict[str, str]]:
    """Extract version, date, headline, and summary from Antigravity changelog articles."""
    text = data.decode("utf-8", errors="replace")
    article_re = re.compile(
        r'<article[^>]*class="[^"]*release-entry[^"]*"[^>]*>(.*?)</article>',
        flags=re.IGNORECASE | re.DOTALL,
    )
    articles = article_re.findall(text)
    if not articles:
        return parse_html_headings(data, source)

    items: List[Dict[str, str]] = []
    for block in articles[:15]:
        ver_m = re.search(r'class="[^"]*rn-version-tag[^"]*"[^>]*>(.*?)</a>', block, flags=re.I | re.S)
        date_m = re.search(r"<time[^>]*>(.*?)</time>", block, flags=re.I | re.S)
        head_m = re.search(r'class="[^"]*rn-headline[^"]*"[^>]*>(.*?)</h[1-6]>', block, flags=re.I | re.S)
        sum_m = re.search(r'class="[^"]*rn-summary[^"]*"[^>]*>(.*?)</div>', block, flags=re.I | re.S)

        version = clean_html(ver_m.group(1), limit=40) if ver_m else ""
        published = clean_html(date_m.group(1), limit=60) if date_m else ""
        headline = clean_html(head_m.group(1), limit=140) if head_m else ""
        summary = clean_html(sum_m.group(1), limit=MAX_SUMMARY_CHARS) if sum_m else ""
        if not version and not headline:
            continue
        title = f"{version} - {headline}" if (version and headline) else (version or headline)
        item_key = version or headline
        items.append(
            _make_item(
                source,
                f"{source['id']}::{item_key}",
                title,
                source["url"],
                published,
                summary or headline,
            )
        )
    return items


def parse_html_links(data: bytes, source: Dict[str, Any]) -> List[Dict[str, str]]:
    """Extract normalized article links matching source['link_regex'] from HTML."""
    text = data.decode("utf-8", errors="replace")
    link_pattern = re.compile(source.get("link_regex", r"^https?://"))
    matches = re.findall(r'<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', text, flags=re.IGNORECASE | re.DOTALL)

    items: List[Dict[str, str]] = []
    seen_urls = set()
    for raw_href, raw_body in matches:
        href = raw_href.strip()
        if not link_pattern.search(href):
            continue
        abs_url = urllib.parse.urljoin(source["url"], href)
        if abs_url in seen_urls:
            continue
        body_text = clean_html(raw_body, limit=MAX_SUMMARY_CHARS)
        if len(body_text) < 8:
            continue
        seen_urls.add(abs_url)
        items.append(
            _make_item(
                source,
                abs_url,
                body_text[:180],
                abs_url,
                "",
                body_text,
            )
        )
        if len(items) >= 20:
            break
    return items


def parse_openrouter_json(data: bytes, source: Dict[str, Any]) -> List[Dict[str, str]]:
    """Parse OpenRouter public models JSON sorted newest-created first."""
    payload = json.loads(data.decode("utf-8", errors="replace"))
    models = sorted(
        payload.get("data", []),
        key=lambda m: int(m.get("created") or 0),
        reverse=True,
    )
    items: List[Dict[str, str]] = []
    for m in models[:25]:
        mid = (m.get("id") or "").strip()
        if not mid:
            continue
        name = (m.get("name") or mid).strip()
        ctx_len = int(m.get("context_length") or 0)
        pricing = m.get("pricing") or {}
        try:
            pin = round(float(pricing.get("prompt") or 0) * 1_000_000, 2)
            pout = round(float(pricing.get("completion") or 0) * 1_000_000, 2)
            price_str = "Free" if (pin == 0 and pout == 0) else f"${pin}/${pout} per Mtok"
        except (ValueError, TypeError):
            price_str = "Pricing n/a"
        params = set(m.get("supported_parameters") or [])
        caps = [c for c in ("tools", "reasoning") if c in params]
        cap_str = ", ".join(caps) if caps else "standard"
        created_ts = int(m.get("created") or 0)
        pub = datetime.fromtimestamp(created_ts, tz=timezone.utc).strftime("%Y-%m-%d") if created_ts else ""
        desc = clean_html(m.get("description") or "", limit=420)
        summary = f"Context: {ctx_len:,} · {price_str} · Params: {cap_str}. {desc}".strip()
        items.append(
            _make_item(
                source,
                f"openrouter::{mid}",
                f"{name} ({mid})",
                f"https://openrouter.ai/{mid}",
                pub,
                summary[:MAX_SUMMARY_CHARS],
            )
        )
    return items


def parse_hf_papers_json(data: bytes, source: Dict[str, Any]) -> List[Dict[str, str]]:
    """Parse Hugging Face Daily Papers JSON sorted by upvotes descending."""
    rows = json.loads(data.decode("utf-8", errors="replace"))
    if not isinstance(rows, list):
        return []
    rows_sorted = sorted(rows, key=lambda r: int((r.get("paper") or {}).get("upvotes") or 0), reverse=True)
    items: List[Dict[str, str]] = []
    for entry in rows_sorted[:25]:
        paper = entry.get("paper") or {}
        pid = (paper.get("id") or "").strip()
        title = clean_html(paper.get("title") or entry.get("title") or "", limit=180)
        if not pid or not title:
            continue
        upvotes = int(paper.get("upvotes") or 0)
        pub = (paper.get("publishedAt") or "")[:10]
        raw_sum = paper.get("ai_summary") or paper.get("summary") or ""
        summary = clean_html(raw_sum, limit=MAX_SUMMARY_CHARS)
        items.append(
            _make_item(
                source,
                f"hfpaper::{pid}",
                f"{title} ({upvotes} upvotes)",
                f"https://huggingface.co/papers/{pid}",
                pub,
                summary,
            )
        )
    return items


PARSERS = {
    "atom": parse_atom,
    "rss": parse_rss,
    "html_headings": parse_html_headings,
    "antigravity_changelog": parse_antigravity_changelog,
    "html_links": parse_html_links,
    "openrouter_json": parse_openrouter_json,
    "hf_papers_json": parse_hf_papers_json,
}


def item_matches_filters(
    item: Dict[str, str],
    source: Dict[str, Any],
    include_prereleases: bool = False,
) -> bool:
    """Apply per-source exclusion/inclusion filters to remove pre-release & PR noise."""
    title = item.get("title", "")
    url = item.get("url", "")
    haystack = f"{title} {item.get('summary', '')}".lower()

    if not include_prereleases:
        # Check both title and the final URL path segment (release tag) so
        # releases like "v0.40.26" pointing to ".../tag/v0.40.26-rc1" are filtered.
        url_tail = urllib.parse.urlparse(url).path.rstrip("/").rsplit("/", 1)[-1]
        for pat in source.get("exclude_title_patterns", []):
            if re.search(pat, title) or (url_tail and re.search(pat, url_tail)):
                return False

    for pat in source.get("exclude_url_patterns", []):
        if re.search(pat, url):
            return False

    keywords = source.get("include_keywords") or []
    if keywords:
        if not any(re.search(rf"\b{re.escape(kw.lower())}\b", haystack) for kw in keywords):
            return False

    return True


def merge_sources(
    base_sources: List[Dict[str, Any]],
    local_sources: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Merge base sources with optional local overlay sources (local overrides by id)."""
    merged: Dict[str, Dict[str, Any]] = {}
    order: List[str] = []
    for src in base_sources + local_sources:
        src_id = src["id"]
        if src_id not in merged:
            order.append(src_id)
        merged[src_id] = src
    return [merged[src_id] for src_id in order]


def select_sources_by_profile(
    sources: List[Dict[str, Any]],
    profile_arg: str,
) -> List[Dict[str, Any]]:
    """Filter sources by comma-separated profile names, or 'all'."""
    requested: Set[str] = {p.strip().lower() for p in profile_arg.split(",") if p.strip()}
    if not requested or "all" in requested:
        return sources
    return [src for src in sources if src.get("profile", "core").lower() in requested]


def fetch_source(
    source: Dict[str, Any],
    include_prereleases: bool = False,
) -> Tuple[str, List[Dict[str, str]], Optional[str]]:
    """Fetch, parse, and filter one source, returning (source_id, items, error)."""
    parser = PARSERS.get(source.get("type", ""))
    if parser is None:
        return source["id"], [], f"Unsupported feed type: {source.get('type')}"
    try:
        raw = fetch_url(source["url"])
        parsed = parser(raw, source)[:MAX_ITEMS_PER_SOURCE]
        filtered = [item for item in parsed if item_matches_filters(item, source, include_prereleases)]
        return source["id"], filtered, None
    except (urllib.error.URLError, ET.ParseError, TimeoutError, OSError) as exc:
        return source["id"], [], str(exc)


def load_json(path: Path, default: Dict[str, Any]) -> Dict[str, Any]:
    """Load JSON file or return a copy of default if missing."""
    if not path.exists():
        return json.loads(json.dumps(default))
    return json.loads(path.read_text(encoding="utf-8"))


def save_json(path: Path, data: Dict[str, Any]) -> None:
    """Write pretty JSON to disk."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def collect_diff(
    sources: List[Dict[str, Any]],
    state: Dict[str, Any],
    limit_per_source: int,
    baseline_limit: int,
    include_prereleases: bool = False,
    profile_label: str = "core",
) -> Tuple[Dict[str, Any], bool]:
    """Fetch selected sources concurrently and compute unseen items against state."""
    is_bootstrap = not bool(state.get("sources"))
    seen_map: Dict[str, List[str]] = state.get("sources", {})
    new_items: List[Dict[str, str]] = []
    errors: List[Dict[str, str]] = []
    fetched_ids_by_source: Dict[str, List[str]] = {}

    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(fetch_source, src, include_prereleases): src for src in sources}
        parsed_by_id: Dict[str, Tuple[List[Dict[str, str]], Optional[str]]] = {}
        for fut in as_completed(futures):
            src_id, items, err = fut.result()
            parsed_by_id[src_id] = (items, err)

    for src in sources:
        src_id = src["id"]
        items, err = parsed_by_id.get(src_id, ([], "Missing result"))
        if err:
            errors.append({"source_id": src_id, "url": src["url"], "error": err})
            continue

        all_ids = [item["item_id"] for item in items]
        fetched_ids_by_source[src_id] = all_ids
        prior_seen = set(seen_map.get(src_id, []))

        if not prior_seen:
            unseen = items[:baseline_limit]
        else:
            unseen = [item for item in items if item["item_id"] not in prior_seen]
            unseen = unseen[:limit_per_source]

        new_items.extend(unseen)

    result = {
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "profile": profile_label,
        "is_bootstrap": is_bootstrap,
        "total_sources": len(sources),
        "new_count": len(new_items),
        "error_count": len(errors),
        "new_items": new_items,
        "errors": errors,
        "fetched_ids_by_source": fetched_ids_by_source,
    }
    return result, is_bootstrap


def update_state(state: Dict[str, Any], fetched_ids_by_source: Dict[str, List[str]]) -> Dict[str, Any]:
    """Merge fetched item IDs into seen state without dropping older IDs prematurely."""
    sources_state: Dict[str, List[str]] = state.setdefault("sources", {})
    for src_id, ids in fetched_ids_by_source.items():
        existing = sources_state.get(src_id, [])
        existing_set = set(existing)
        merged = [item_id for item_id in ids if item_id not in existing_set] + existing
        sources_state[src_id] = merged[:MAX_SEEN_PER_SOURCE]
    state["last_checked_utc"] = datetime.now(timezone.utc).isoformat()
    return state


def render_markdown(report: Dict[str, Any]) -> str:
    """Render diff output in compact Markdown for agent consumption."""
    lines: List[str] = [
        f"# AI Radar Feed Diff ({report['checked_at']})",
        f"- Profile: `{report['profile']}` | Bootstrap run: {report['is_bootstrap']}",
        f"- Sources checked: {report['total_sources']} | New items: {report['new_count']} | Errors: {report['error_count']}",
        "",
    ]
    if report["new_count"] == 0:
        lines.append("NO_NEW_ITEMS")
    else:
        by_cat: Dict[str, List[Dict[str, str]]] = {}
        for item in report["new_items"]:
            by_cat.setdefault(item["category"], []).append(item)
        for cat, items in by_cat.items():
            lines.append(f"## Category: {cat}")
            for item in items:
                pub = f" ({item['published']})" if item["published"] else ""
                lines.append(f"- **[{item['source_name']}] {item['title']}**{pub}")
                lines.append(f"  - URL: {item['url']}")
                if item["summary"]:
                    lines.append(f"  - Summary: {item['summary']}")
            lines.append("")

    if report["errors"]:
        lines.append("## Feed Errors")
        for err in report["errors"]:
            lines.append(f"- `{err['source_id']}` ({err['url']}): {err['error']}")
    return "\n".join(lines).strip() + "\n"


def compute_stars_per_day(stars: int, created_iso: str, now: Optional[datetime] = None) -> float:
    """Estimate repository breakout velocity (stars/day since creation)."""
    if not created_iso or stars <= 0:
        return 0.0
    try:
        dt = datetime.fromisoformat(created_iso.strip().replace("Z", "+00:00"))
        if not dt.tzinfo:
            dt = dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return 0.0
    age_days = max(1.0, ((now or datetime.now(timezone.utc)) - dt).total_seconds() / 86400.0)
    return round(stars / age_days, 1)


def parse_clawhub_top(payload: Dict[str, Any], limit: int = 6) -> List[Dict[str, str]]:
    """Parse ClawHub top downloaded agent skills into normalized discovery items."""
    out: List[Dict[str, str]] = []
    for it in payload.get("items", []):
        owner = (it.get("ownerHandle") or "").strip()
        slug = (it.get("slug") or "").strip()
        if not slug:
            continue
        st = it.get("stats") or {}
        dl = int(st.get("downloads") or 0)
        inst = int(st.get("installs") or 0)
        title_name = f"{owner}/{slug}" if owner else slug
        summary = clean_html(it.get("summary") or "")
        out.append(
            {
                "source_id": "dynamic-clawhub",
                "source_name": "ClawHub Registry",
                "profile": "discover",
                "category": "clawhub_skills",
                "focus": "OpenClaw / ClawHub top downloaded SKILL.md packages",
                "item_id": f"claw::{title_name.lower()}",
                "title": f"{title_name} ({dl:,} dl, {inst:,} installs)",
                "url": f"https://clawhub.ai/{title_name}",
                "published": "",
                "summary": summary,
            }
        )
        if len(out) >= limit:
            break
    return out


def parse_docker_mcp_top(payload: Dict[str, Any], limit: int = 6) -> List[Dict[str, str]]:
    """Parse Docker Hub official mcp/ Cosign-signed containers into discovery items."""
    out: List[Dict[str, str]] = []
    for repo in payload.get("results", []):
        name = (repo.get("name") or "").strip()
        if not name or name in ("signatures", "docker-mcp-catalog"):
            continue
        pulls = int(repo.get("pull_count") or 0)
        out.append(
            {
                "source_id": "dynamic-docker-mcp",
                "source_name": "Docker Hub MCP Catalog",
                "profile": "discover",
                "category": "docker_mcp",
                "focus": "Cosign-signed sandboxed MCP container images",
                "item_id": f"dockermcp::{name.lower()}",
                "title": f"mcp/{name} ({pulls:,} pulls)",
                "url": f"https://hub.docker.com/r/mcp/{name}",
                "published": (repo.get("last_updated") or "")[:10],
                "summary": clean_html(repo.get("description") or ""),
            }
        )
        if len(out) >= limit:
            break
    return out


def parse_hf_spaces_top(spaces: List[Dict[str, Any]], limit: int = 6) -> List[Dict[str, str]]:
    """Parse top Hugging Face MCP Spaces into normalized discovery items."""
    out: List[Dict[str, str]] = []
    for sp in spaces:
        sp_id = (sp.get("id") or "").strip()
        if not sp_id:
            continue
        likes = int(sp.get("likes") or 0)
        sdk = (sp.get("sdk") or "gradio").strip()
        out.append(
            {
                "source_id": "dynamic-hf-spaces",
                "source_name": "Hugging Face MCP Spaces",
                "profile": "discover",
                "category": "hf_spaces",
                "focus": "Live hosted Gradio & MCP demo Spaces",
                "item_id": f"hfspace::{sp_id.lower()}",
                "title": f"{sp_id} ({likes} likes, {sdk})",
                "url": f"https://huggingface.co/spaces/{sp_id}",
                "published": (sp.get("createdAt") or "")[:10],
                "summary": f"Tags: {', '.join((sp.get('tags') or [])[:6])}",
            }
        )
        if len(out) >= limit:
            break
    return out


def parse_homebrew_ai(formulae: List[Dict[str, Any]], limit: int = 6) -> List[Dict[str, str]]:
    """Extract AI coding agent / MCP companion CLIs from Homebrew formula JSON."""
    out: List[Dict[str, str]] = []
    keywords = ("mcp", "claude", "codex", "opencode", "agent-manager", "ccusage", "cc-switch", "esp-idf")
    for f in formulae:
        if f.get("deprecated") or f.get("disabled"):
            continue
        name = (f.get("name") or "").strip()
        desc = (f.get("desc") or "").strip()
        hay = f"{name} {desc}".lower()
        if not name or not any(k in hay for k in keywords):
            continue
        ver = ((f.get("versions") or {}).get("stable") or "").strip()
        out.append(
            {
                "source_id": "dynamic-homebrew",
                "source_name": "Homebrew AI CLIs",
                "profile": "discover",
                "category": "brew_cli",
                "focus": "Terminal AI coding agent helpers and MCP CLIs packaged on Homebrew",
                "item_id": f"brew::{name.lower()}",
                "title": f"{name} v{ver} (brew)",
                "url": (f.get("homepage") or f"https://formulae.brew.sh/formula/{name}").strip(),
                "published": "",
                "summary": clean_html(desc),
            }
        )
        if len(out) >= limit:
            break
    return out


def parse_openvsx_top(payload: Dict[str, Any], limit: int = 6) -> List[Dict[str, str]]:
    """Parse top Open VSX agent/MCP extensions."""
    out: List[Dict[str, str]] = []
    for ext in payload.get("extensions", []):
        ns = (ext.get("namespace") or "").strip()
        name = (ext.get("name") or "").strip()
        if not ns or not name or ext.get("deprecated"):
            continue
        dl = int(ext.get("downloadCount") or 0)
        ext_id = f"{ns}.{name}"
        out.append(
            {
                "source_id": "dynamic-openvsx",
                "source_name": "Open VSX Extensions",
                "profile": "discover",
                "category": "openvsx_ext",
                "focus": "VS Code & Antigravity-compatible AI coding extensions",
                "item_id": f"ovsx::{ext_id.lower()}",
                "title": f"{ext_id} ({dl:,} downloads)",
                "url": f"https://open-vsx.org/extension/{ns}/{name}",
                "published": "",
                "summary": clean_html(ext.get("description") or ""),
            }
        )
        if len(out) >= limit:
            break
    return out


def parse_devto_top(articles: List[Dict[str, Any]], limit: int = 5) -> List[Dict[str, str]]:
    """Parse DEV.to top MCP/AI builder articles."""
    out: List[Dict[str, str]] = []
    for art in articles:
        title = (art.get("title") or "").strip()
        url = (art.get("url") or "").strip()
        if not title or not url:
            continue
        reacts = int(art.get("public_reactions_count") or 0)
        out.append(
            {
                "source_id": "dynamic-devto",
                "source_name": "DEV.to MCP/Agents",
                "profile": "discover",
                "category": "community_signals",
                "focus": "Practical developer architectures and agent field reports",
                "item_id": f"devto::{art.get('id')}",
                "title": f"{title} ({reacts} reactions)",
                "url": url,
                "published": (art.get("published_timestamp") or "")[:10],
                "summary": clean_html(art.get("description") or ""),
            }
        )
        if len(out) >= limit:
            break
    return out


def parse_gitlab_top(projects: List[Dict[str, Any]], limit: int = 5) -> List[Dict[str, str]]:
    """Parse top GitLab MCP repositories."""
    out: List[Dict[str, str]] = []
    for p in projects:
        ns = (p.get("path_with_namespace") or "").strip()
        url = (p.get("web_url") or "").strip()
        if not ns or not url:
            continue
        stars = int(p.get("star_count") or 0)
        out.append(
            {
                "source_id": "dynamic-gitlab",
                "source_name": "GitLab Open Source",
                "profile": "discover",
                "category": "rising_mcp",
                "focus": "Open-source MCP servers hosted outside GitHub",
                "item_id": f"gitlab::{ns.lower()}",
                "title": f"{ns} ({stars} stars)",
                "url": url,
                "published": (p.get("last_activity_at") or "")[:10],
                "summary": clean_html(p.get("description") or ""),
            }
        )
        if len(out) >= limit:
            break
    return out


_AI_DEV_RE = re.compile(
    r"\b("
    r"ai|agent|agentic|agents|llm|llms|mcp|skill|skills|plugin|plugins|"
    r"harness|harnesses|prompt|prompts|eval|evals|benchmark|benchmarks|"
    r"rag|embedding|embeddings|inference|fine-tun|lora|gguf|ollama|vllm|"
    r"copilot|subagent|multimodal|reasoning|a2a|ag-ui|webmcp|"
    r"playwright|puppeteer|browser-use|stagehand|devtool|lsp|ast|"
    r"workflow|automation|sandbox|codex|claude|gemini|openai|anthropic"
    r")\b",
    re.I,
)
_EVERGREEN_EXCLUDE_RE = re.compile(
    r"(free-programming-books|freecodecamp|build-your-own-x|developer-roadmap|public-apis|coding-interview-university|\bmitnc\b)",
    re.I,
)
_LICENSE_EXCLUDE_RE = re.compile(
    r"\b(mit\s*\+\s*no\s+capture|permissive\s+license|software\s+license\s+excluding)\b",
    re.I,
)


def _is_ai_dev_repo(full_name: str, desc: str, topics: Optional[List[str]] = None) -> bool:
    """Filter tool-agnostic velocity hits to AI/agent/dev-tool relevance using word boundaries."""
    if _EVERGREEN_EXCLUDE_RE.search(full_name or ""):
        return False
    if _LICENSE_EXCLUDE_RE.search(desc or ""):
        return False
    hay = f"{full_name} {desc} {' '.join(topics or [])}"
    return bool(_AI_DEV_RE.search(hay))


def parse_github_code_search(payload: Dict[str, Any]) -> List[Dict[str, str]]:
    """Extract unique repository entries from GitHub /search/code JSON."""
    out: List[Dict[str, str]] = []
    seen: Set[str] = set()
    for match in payload.get("items") or []:
        repo = match.get("repository") or {}
        full_name = str(repo.get("full_name") or "").strip()
        if not full_name:
            continue
        key = full_name.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "item_id": f"gh::{key}",
                "full_name": full_name,
                "url": str(repo.get("html_url") or f"https://github.com/{full_name}"),
                "description": str(repo.get("description") or "").strip(),
                "path": str(match.get("path") or ""),
            }
        )
    return out


def parse_skills_sh_search(payload: Dict[str, Any], limit: int = 8) -> List[Dict[str, str]]:
    """Parse skills.sh /api/search JSON into normalized discovery items (deduped by repo)."""
    out: List[Dict[str, str]] = []
    seen_sources: Set[str] = set()
    rows = sorted(
        payload.get("skills") or [],
        key=lambda s: int(s.get("installs") or 0),
        reverse=True,
    )
    for sk in rows:
        sid = str(sk.get("id") or "").strip()
        repo = str(sk.get("source") or "").strip()
        if not sid or not repo:
            continue
        rkey = repo.lower()
        if rkey in seen_sources:
            continue
        seen_sources.add(rkey)
        installs = int(sk.get("installs") or 0)
        out.append(
            {
                "source_id": "dynamic-skillssh",
                "source_name": "skills.sh Registry",
                "profile": "discover",
                "category": "skills_sh",
                "focus": "Top-installed SKILL.md packages from skills.sh public search API",
                "item_id": f"skillssh::{rkey}",
                "title": f"{sid} ({installs:,} installs)",
                "url": f"https://skills.sh/{sid}",
                "published": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "summary": f"Agent skill from {repo} ranked by installs on skills.sh.",
            }
        )
        if len(out) >= limit:
            break
    return out


def parse_official_mcp_registry(payload: Dict[str, Any], limit: int = 10) -> List[Dict[str, str]]:
    """Parse Official MCP Registry /v0/servers JSON, deduped by server name."""
    out: List[Dict[str, str]] = []
    seen_names: Set[str] = set()
    for entry in payload.get("servers") or []:
        srv = entry.get("server") if isinstance(entry.get("server"), dict) else entry
        if not isinstance(srv, dict):
            continue
        name = str(srv.get("name") or "").strip()
        if not name or name.lower() in seen_names:
            continue
        seen_names.add(name.lower())
        ver = str(srv.get("version") or "").strip()
        desc = clean_html(str(srv.get("description") or ""), limit=MAX_SUMMARY_CHARS)
        repo_url = ""
        repo_obj = srv.get("repository")
        if isinstance(repo_obj, dict):
            repo_url = str(repo_obj.get("url") or "").strip()
        url = repo_url or f"https://registry.modelcontextprotocol.io/v0/servers?search={urllib.parse.quote(name)}"
        out.append(
            {
                "source_id": "dynamic-mcp-registry",
                "source_name": "Official MCP Registry",
                "profile": "discover",
                "category": "mcp_registry",
                "focus": "Canonical Official MCP Registry listings (deduped by server name)",
                "item_id": f"mcpreg::{name.lower()}",
                "title": f"{name}" + (f" v{ver}" if ver else ""),
                "url": url,
                "published": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
                "summary": desc or f"Registered MCP server {name}.",
            }
        )
        if len(out) >= limit:
            break
    return out


def _fetch_github_json(url: str, headers: Dict[str, str], timeout: int = 14) -> Dict[str, Any]:
    """Fetch GitHub Search JSON with Retry-After / secondary-rate-limit backoff."""
    for attempt in range(2):
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=SSL_CONTEXT) as resp:
                raw = resp.read()
            return json.loads(raw.decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            if attempt == 0 and exc.code in (403, 429, 503):
                retry_hdr = exc.headers.get("Retry-After") if exc.headers else None
                wait_s = min(8.0, float(retry_hdr)) if (retry_hdr and retry_hdr.isdigit()) else 4.0
                time.sleep(wait_s)
                continue
            raise
    raise RuntimeError(f"Exhausted GitHub retries for {url}")


META_INDEX_FEEDS = (
    ("VoltAgent/awesome-agent-skills", "https://raw.githubusercontent.com/VoltAgent/awesome-agent-skills/main/README.md"),
    ("sickn33/agentic-awesome-skills", "https://raw.githubusercontent.com/sickn33/agentic-awesome-skills/main/README.md"),
    ("heilcheng/awesome-agent-skills", "https://raw.githubusercontent.com/heilcheng/awesome-agent-skills/main/README.md"),
    ("hesreallyhim/awesome-claude-code", "https://raw.githubusercontent.com/hesreallyhim/awesome-claude-code/main/README.md"),
)

_SKIP_GH_OWNERS = frozenset({"topics", "features", "settings", "orgs", "sponsors", "explore", "trending", "marketplace", "apps", "about", "pricing", "login", "signup", "site", "collections", "security"})


def parse_github_trending(html_text: str, since_label: str = "daily", limit: int = 20) -> List[Dict[str, str]]:
    """Parse github.com/trending HTML (query-free global velocity firehose) into normalized items."""
    out: List[Dict[str, str]] = []
    seen: Set[str] = set()
    articles = re.findall(r"<article[^>]*class=\"[^\"]*Box-row[^\"]*\"[^>]*>(.*?)</article>", html_text or "", flags=re.S | re.I)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for block in articles:
        m = re.search(r"<h2[^>]*>.*?<a[^>]+href=\"/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)\"", block, flags=re.S | re.I)
        if not m:
            continue
        full_name = m.group(1).strip()
        key = full_name.lower()
        if key in seen:
            continue
        dm = re.search(r"<p[^>]*class=\"[^\"]*col-9[^\"]*\"[^>]*>(.*?)</p>", block, flags=re.S | re.I)
        desc = clean_html(dm.group(1), limit=MAX_SUMMARY_CHARS) if dm else ""
        if not _is_ai_dev_repo(full_name, desc, []):
            continue
        seen.add(key)
        sm = re.search(r"stargazers\"[^>]*>.*?([\d,]+)\s*</a>", block, flags=re.S | re.I)
        stars = int(sm.group(1).replace(",", "")) if sm else 0
        pm = re.search(r"([\d,]+)\s+stars\s+(today|this week|this month)", block, flags=re.I)
        period_stars = int(pm.group(1).replace(",", "")) if pm else 0
        vel_str = f", {period_stars}/day" if (pm and "today" in pm.group(2).lower()) else (f", {round(period_stars/7, 1)}/day" if period_stars else "")
        title = f"{full_name} ({stars:,} stars{vel_str})" if stars else full_name
        out.append(
            {
                "source_id": "dynamic-gh-trending",
                "source_name": f"GitHub Trending ({since_label})",
                "profile": "discover",
                "category": "gh_trending",
                "focus": f"Query-free GitHub Trending ({since_label}) AI/dev breakouts",
                "item_id": f"ghtrend::{key}",
                "title": title,
                "url": f"https://github.com/{full_name}",
                "published": today,
                "summary": desc or f"Trending {since_label} on GitHub.",
            }
        )
        if len(out) >= limit:
            break
    return out


def parse_meta_index_links(markdown_text: str, index_name: str) -> List[Dict[str, str]]:
    """Extract unique outbound github.com/owner/repo links from a living awesome/index README."""
    out: List[Dict[str, str]] = []
    seen: Set[str] = set()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    self_key = index_name.lower().strip()
    for m in re.finditer(r"https?://github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)(?:/tree/[^)\s\"'>]+)?", markdown_text or ""):
        owner, repo = m.group(1), m.group(2).rstrip(".,;:)")
        if owner.lower() in _SKIP_GH_OWNERS or repo.lower() in ("blob", "issues", "pull", "releases", "wiki"):
            continue
        repo = re.sub(r"\.git$", "", repo, flags=re.I)
        full_name = f"{owner}/{repo}"
        key = full_name.lower()
        if key == self_key or key in seen or _EVERGREEN_EXCLUDE_RE.search(full_name):
            continue
        seen.add(key)
        out.append(
            {
                "source_id": "dynamic-meta-index",
                "source_name": f"Meta-Index: {index_name}",
                "profile": "discover",
                "category": "meta_index",
                "focus": "Living community meta-index link diff (catches zero-topic repos)",
                "item_id": f"meta::{key}",
                "title": full_name,
                "url": f"https://github.com/{full_name}",
                "published": today,
                "summary": f"Linked in {index_name} curated agent skill index.",
            }
        )
    return out


def parse_skills_sh_sitemap(xml_text: str) -> List[Dict[str, str]]:
    """Extract unique skills.sh owner/repo entries from public sitemap-skills-*.xml (robots-allowed)."""
    out: List[Dict[str, str]] = []
    seen_repos: Set[str] = set()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    for m in re.finditer(r"<loc>\s*(https://(?:www\.)?skills\.sh/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+))\s*</loc>", xml_text or ""):
        url, owner, repo, skill = m.group(1), m.group(2), m.group(3), m.group(4)
        rkey = f"{owner}/{repo}".lower()
        if rkey in seen_repos:
            continue
        seen_repos.add(rkey)
        out.append(
            {
                "source_id": "dynamic-skills-sitemap",
                "source_name": "skills.sh Sitemap",
                "profile": "discover",
                "category": "skills_sitemap",
                "focus": "Query-free robots-allowed skills.sh sitemap diff",
                "item_id": f"ssmap::{rkey}",
                "title": f"{owner}/{repo}/{skill}",
                "url": url,
                "published": today,
                "summary": f"Indexed on skills.sh ({owner}/{repo}).",
            }
        )
    return out


def discover_rising_ecosystems(
    days: int = 180,
    min_hn_points: int = 50,
    limit_per_query: int = 15,
    seen_sources: Optional[Dict[str, List[str]]] = None,
    baseline_per_index: int = 10,
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]]]:
    """Query-free firehose + graph-diff discovery (GitHub Trending, HN Show/Front, Meta-Indexes, Sitemap, Registries)."""
    now_dt = datetime.now(timezone.utc)
    since_dt = now_dt - timedelta(days=days)
    since_date = since_dt.strftime("%Y-%m-%d")
    mcp_90d = (now_dt - timedelta(days=min(90, days))).strftime("%Y-%m-%d")
    breakout_date = (now_dt - timedelta(days=min(14, days))).strftime("%Y-%m-%d")
    pushed_7d = (now_dt - timedelta(days=7)).strftime("%Y-%m-%d")
    since_epoch = int(since_dt.timestamp())

    items: List[Dict[str, str]] = []
    errors: List[Dict[str, str]] = []
    seen_ids: Set[str] = set()

    gh_token = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    gh_headers = {"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"}
    if gh_token:
        gh_headers["Authorization"] = f"Bearer {gh_token}"

    # Reduced, non-redundant GitHub structural/velocity checks (<=5 unauth calls avoids 10/min 403s)
    gh_queries = [
        ("rising_skills", "topic:agent-skill", False),
        ("rising_skills", "topic:agent-skills", False),
        ("rising_skills", "skill in:description stars:>5000", True),
        ("rising_mcp", "topic:mcp-server", False),
        ("breakout_14d", f"created:>{breakout_date} stars:>150", True),
    ]
    gh_sleep = 0.8 if gh_token else 2.2
    for q_idx, (category, query, filter_ai) in enumerate(gh_queries):
        if q_idx > 0:
            time.sleep(gh_sleep)
        url = (
            f"https://api.github.com/search/repositories?q={urllib.parse.quote(query)}"
            f"&sort=stars&order=desc&per_page={limit_per_query}"
        )
        try:
            payload = _fetch_github_json(url, gh_headers)
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError) as exc:
            errors.append({"source_id": f"discover:{category}", "url": url, "error": str(exc)})
            continue

        for repo in payload.get("items", []):
            full_name = repo.get("full_name", "")
            item_id = f"gh::{full_name.lower()}"
            if not full_name or item_id in seen_ids:
                continue
            desc = (repo.get("description") or "").strip()
            if filter_ai and not _is_ai_dev_repo(full_name, desc, repo.get("topics") or []):
                continue
            seen_ids.add(item_id)
            stars = int(repo.get("stargazers_count") or 0)
            created = repo.get("created_at") or ""
            pushed = (repo.get("pushed_at") or "")[:10]
            vel = compute_stars_per_day(stars, created, now=now_dt)
            items.append(
                {
                    "source_id": "dynamic-github",
                    "source_name": "GitHub Rising Repos",
                    "profile": "discover",
                    "category": category,
                    "focus": "Zero-hardcode discovery of rising & 14-day breakout skill/MCP repos",
                    "item_id": item_id,
                    "title": f"{full_name} ({stars:,} stars, {vel}/day)",
                    "url": repo.get("html_url", ""),
                    "published": pushed,
                    "summary": desc[:MAX_SUMMARY_CHARS],
                }
            )

    # Convention-level GitHub Code Search when GITHUB_TOKEN/GH_TOKEN is available
    if gh_token:
        for code_q in ("filename:SKILL.md", "filename:plugin.json", "filename:marketplace.json"):
            c_url = f"https://api.github.com/search/code?q={urllib.parse.quote(code_q)}&per_page={limit_per_query}"
            try:
                req = urllib.request.Request(c_url, headers=gh_headers)
                with urllib.request.urlopen(req, timeout=12, context=SSL_CONTEXT) as resp:
                    c_payload = json.loads(resp.read().decode("utf-8", errors="replace"))
                for hit in parse_github_code_search(c_payload):
                    if hit["item_id"] in seen_ids:
                        continue
                    seen_ids.add(hit["item_id"])
                    items.append(
                        {
                            "source_id": "dynamic-github",
                            "source_name": "GitHub Code Convention",
                            "profile": "discover",
                            "category": "rising_skills",
                            "focus": f"Convention query: {code_q}",
                            "item_id": hit["item_id"],
                            "title": hit["full_name"],
                            "url": hit["url"],
                            "published": now_dt.strftime("%Y-%m-%d"),
                            "summary": hit["description"][:MAX_SUMMARY_CHARS] or f"Matched convention file {hit['path']}",
                        }
                    )
            except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError) as exc:
                errors.append({"source_id": "discover:code", "url": c_url, "error": str(exc)})

    # npm Registry MCP search (live popularity/quality/maintenance score)
    npm_url = "https://registry.npmjs.org/-/v1/search?text=mcp-server&size=" + str(limit_per_query * 2)
    try:
        npm_payload = json.loads(fetch_url(npm_url).decode("utf-8", errors="replace"))
        npm_added = 0
        for obj in npm_payload.get("objects", []):
            pkg = obj.get("package") or {}
            pkg_name = (pkg.get("name") or "").strip()
            pkg_desc = (pkg.get("description") or "").strip()
            if not pkg_name or "mcp" not in f"{pkg_name} {pkg_desc}".lower():
                continue
            item_id = f"npm::{pkg_name.lower()}"
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            ver = pkg.get("version") or ""
            score = round(float((obj.get("score") or {}).get("final") or 0.0), 1)
            links = pkg.get("links") or {}
            pkg_url = (links.get("repository") or links.get("npm") or "").strip()
            items.append(
                {
                    "source_id": "dynamic-npm",
                    "source_name": "npm MCP Packages",
                    "profile": "discover",
                    "category": "npm_mcp",
                    "focus": "Maintained MCP server packages ranked by npm quality/popularity score",
                    "item_id": item_id,
                    "title": f"{pkg_name}@{ver} (npm score {score})",
                    "url": pkg_url,
                    "published": (pkg.get("date") or "")[:10],
                    "summary": pkg_desc[:MAX_SUMMARY_CHARS],
                }
            )
            npm_added += 1
            if npm_added >= limit_per_query:
                break
    except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError) as exc:
        errors.append({"source_id": "discover:npm_mcp", "url": npm_url, "error": str(exc)})

    # Layer 1: Query-free Global Firehoses (GitHub Trending daily+weekly, HN Show HN + Front Page)
    for since_lbl in ("daily", "weekly"):
        tr_url = f"https://github.com/trending?since={since_lbl}"
        try:
            tr_html = fetch_url(tr_url).decode("utf-8", errors="replace")
            for entry in parse_github_trending(tr_html, since_label=since_lbl, limit=20):
                if entry["item_id"] not in seen_ids:
                    seen_ids.add(entry["item_id"])
                    items.append(entry)
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            errors.append({"source_id": f"discover:gh_trending_{since_lbl}", "url": tr_url, "error": str(exc)})

    hn_queries = [
        ("hn_signals", "agent skills", None),
        ("hn_signals", "mcp server", None),
        ("hn_firehose", "", "show_hn"),
        ("hn_firehose", "", "front_page"),
    ]
    for category, query, tag_only in hn_queries:
        if tag_only:
            pts_filter = f",points>=100" if tag_only == "show_hn" else ""
            url = f"https://hn.algolia.com/api/v1/search?tags={tag_only}&numericFilters=created_at_i>{since_epoch}{pts_filter}&hitsPerPage=25"
        else:
            url = (
                f"https://hn.algolia.com/api/v1/search?query={urllib.parse.quote(query)}"
                f"&tags=story&numericFilters=created_at_i>{since_epoch},points>={min_hn_points}"
                f"&hitsPerPage={limit_per_query}"
            )
        try:
            payload = json.loads(fetch_url(url).decode("utf-8", errors="replace"))
        except (urllib.error.URLError, json.JSONDecodeError, TimeoutError, OSError) as exc:
            errors.append({"source_id": f"discover:{category}", "url": url, "error": str(exc)})
            continue

        for hit in payload.get("hits", []):
            obj_id = str(hit.get("objectID") or "")
            item_id = f"hn::{obj_id}"
            if not obj_id or item_id in seen_ids:
                continue
            pts = int(hit.get("points") or 0)
            title = (hit.get("title") or "").strip()
            story_url = (hit.get("url") or f"https://news.ycombinator.com/item?id={obj_id}").strip()
            if tag_only and not _is_ai_dev_repo(title, story_url, []):
                continue
            seen_ids.add(item_id)
            created = (hit.get("created_at") or "")[:10]
            items.append(
                {
                    "source_id": "dynamic-hn-firehose" if tag_only else "dynamic-hn",
                    "source_name": "HN Show / Front Page" if tag_only else "Hacker News Signals",
                    "profile": "discover",
                    "category": category,
                    "focus": "Query-free viral Show HN & front-page AI/dev launches" if tag_only else "Viral launches, new skill repos, and security advisories",
                    "item_id": item_id,
                    "title": f"{title} ({pts} pts)",
                    "url": story_url,
                    "published": created,
                    "summary": f"HN discussion: https://news.ycombinator.com/item?id={obj_id}",
                }
            )

    # Lobste.rs AI RSS (low-noise technical systems/AI feed)
    lob_url = "https://lobste.rs/t/ai.rss"
    try:
        lob_raw = fetch_url(lob_url)
        lob_src = {
            "id": "dynamic-lobsters",
            "name": "Lobste.rs AI",
            "profile": "discover",
            "category": "community_signals",
            "url": lob_url,
            "focus": "Low-noise technical systems & AI discussions",
        }
        for litem in parse_rss(lob_raw, lob_src)[:limit_per_query]:
            item_id = f"lob::{litem['item_id']}"
            if item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            litem["item_id"] = item_id
            items.append(litem)
    except (urllib.error.URLError, ET.ParseError, TimeoutError, OSError) as exc:
        errors.append({"source_id": "discover:lobsters", "url": lob_url, "error": str(exc)})

    # Multi-platform A-Z JSON & Atom pulls in parallel
    extra_feeds = [
        ("clawhub", "https://clawhub.ai/api/v1/skills?limit=20&sort=downloads",
         lambda raw: parse_clawhub_top(json.loads(raw.decode("utf-8", errors="replace")), limit=20)),
        ("mcp_registry", "https://registry.modelcontextprotocol.io/v0/servers?limit=40",
         lambda raw: parse_official_mcp_registry(json.loads(raw.decode("utf-8", errors="replace")), limit=10)),
        ("docker_mcp", "https://hub.docker.com/v2/repositories/mcp/?page_size=12&ordering=pull_count",
         lambda raw: parse_docker_mcp_top(json.loads(raw.decode("utf-8", errors="replace")), limit=limit_per_query)),
        ("hf_spaces", "https://huggingface.co/api/spaces?search=mcp&sort=likes&direction=-1&limit=8",
         lambda raw: parse_hf_spaces_top(json.loads(raw.decode("utf-8", errors="replace")), limit=limit_per_query)),
        ("openvsx", "https://open-vsx.org/api/-/search?query=mcp&size=8&sortBy=downloadCount&sortOrder=desc",
         lambda raw: parse_openvsx_top(json.loads(raw.decode("utf-8", errors="replace")), limit=limit_per_query)),
        ("homebrew", "https://formulae.brew.sh/api/formula.json",
         lambda raw: parse_homebrew_ai(json.loads(raw.decode("utf-8", errors="replace")), limit=limit_per_query)),
        ("devto", "https://dev.to/api/articles?tag=mcp&per_page=6&top=7",
         lambda raw: parse_devto_top(json.loads(raw.decode("utf-8", errors="replace")), limit=limit_per_query)),
        ("gitlab", "https://gitlab.com/api/v4/projects?search=mcp-server&order_by=star_count&per_page=6",
         lambda raw: parse_gitlab_top(json.loads(raw.decode("utf-8", errors="replace")), limit=limit_per_query)),
        ("producthunt", "https://www.producthunt.com/feed?category=artificial+intelligence",
         lambda raw: parse_atom(raw, {
             "id": "dynamic-producthunt",
             "name": "Product Hunt AI",
             "profile": "discover",
             "category": "product_launches",
             "url": "https://www.producthunt.com/feed?category=artificial+intelligence",
             "focus": "Top indie & productized AI/UI launches",
         })[:limit_per_query]),
    ]
    # Layer 2: Living Meta-Index Graph Diffs + robots-allowed skills.sh Sitemap (zero keywords!)
    seen_meta = set((seen_sources or {}).get("dynamic-meta-index", []))
    meta_emitted = 0
    for idx_name, raw_url in META_INDEX_FEEDS:
        try:
            md_txt = fetch_url(raw_url).decode("utf-8", errors="replace")
            links = parse_meta_index_links(md_txt, idx_name)
            fresh_here = [ln for ln in links if ln["item_id"] not in seen_meta and ln["item_id"] not in seen_ids]
            # On first uninitialized baseline, keep only top sample per index so feed stays scannable
            cap = baseline_per_index if not seen_meta else 25
            for ln in fresh_here[:cap]:
                seen_ids.add(ln["item_id"])
                items.append(ln)
                meta_emitted += 1
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            errors.append({"source_id": f"discover:meta:{idx_name}", "url": raw_url, "error": str(exc)})

    seen_smap = set((seen_sources or {}).get("dynamic-skills-sitemap", []))
    sm_url = "https://www.skills.sh/sitemap-skills-1.xml"
    try:
        sm_xml = fetch_url(sm_url).decode("utf-8", errors="replace")
        sm_links = parse_skills_sh_sitemap(sm_xml)
        fresh_sm = [ln for ln in sm_links if ln["item_id"] not in seen_smap and ln["item_id"] not in seen_ids]
        sm_cap = baseline_per_index if not seen_smap else 25
        for ln in fresh_sm[:sm_cap]:
            seen_ids.add(ln["item_id"])
            items.append(ln)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        errors.append({"source_id": "discover:skills_sitemap", "url": sm_url, "error": str(exc)})

    with ThreadPoolExecutor(max_workers=6) as ex:
        fut_map = {ex.submit(fetch_url, url): (key, url, parser_fn) for key, url, parser_fn in extra_feeds}
        for fut in as_completed(fut_map):
            key, url, parser_fn = fut_map[fut]
            try:
                raw = fut.result()
                for entry in parser_fn(raw):
                    iid = entry["item_id"]
                    if iid not in seen_ids:
                        seen_ids.add(iid)
                        items.append(entry)
            except (urllib.error.URLError, json.JSONDecodeError, ET.ParseError, TimeoutError, OSError) as exc:
                errors.append({"source_id": f"discover:{key}", "url": url, "error": str(exc)})

    return items, errors


def save_snapshot(report: Dict[str, Any], snapshots_dir: Path = DEFAULT_SNAPSHOTS_DIR) -> Path:
    """Persist a compact dated JSON snapshot for time-machine history and dashboard builds."""
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    snapshots_dir.mkdir(parents=True, exist_ok=True)
    snap_path = snapshots_dir / f"{day}.json"
    payload = {
        "date": day,
        "checked_at": report["checked_at"],
        "profile": report["profile"],
        "total_sources": report["total_sources"],
        "new_count": report["new_count"],
        "error_count": report["error_count"],
        "errors": (report.get("errors") or [])[:30],
        "items": report["new_items"],
    }
    save_json(snap_path, payload)
    return snap_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch primary AI agent/tool feeds and diff against seen state.")
    parser.add_argument("--sources", type=Path, default=DEFAULT_SOURCES, help="Path to base sources.json")
    parser.add_argument(
        "--local-sources",
        type=Path,
        default=DEFAULT_LOCAL_SOURCES,
        help="Optional workspace overlay sources.local.json",
    )
    parser.add_argument(
        "--profile",
        type=str,
        default="core",
        help="Comma-separated profiles (core, local-models, sdks, evals, papers, protocols, infra, models-api, community, stack, all)",
    )
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE, help="Path to seen.json")
    parser.add_argument("--limit", type=int, default=12, help="Max new items per source")
    parser.add_argument("--baseline-limit", type=int, default=2, help="Max items per uninitialized source")
    parser.add_argument("--include-prereleases", action="store_true", help="Include alpha/nightly pre-releases")
    parser.add_argument(
        "--discover-new",
        action="store_true",
        help="Also run org-agnostic GitHub rising-repo and HN signal discovery (zero hardcoded orgs)",
    )
    parser.add_argument("--discover-days", type=int, default=180, help="Lookback window for --discover-new")
    parser.add_argument(
        "--snapshot",
        action="store_true",
        help="Write a dated JSON snapshot under state/snapshots/YYYY-MM-DD.json",
    )
    parser.add_argument("--mark-seen", action="store_true", help="Persist fetched IDs into seen.json")
    parser.add_argument("--json", action="store_true", help="Print JSON instead of Markdown")
    args = parser.parse_args()

    base_cfg = load_json(args.sources, {"sources": []})
    local_cfg = load_json(args.local_sources, {"sources": []}) if args.local_sources else {"sources": []}
    all_sources = merge_sources(base_cfg.get("sources", []), local_cfg.get("sources", []))
    selected_sources = select_sources_by_profile(all_sources, args.profile)
    state = load_json(args.state, {"last_checked_utc": None, "sources": {}})

    report, _ = collect_diff(
        selected_sources,
        state,
        args.limit,
        args.baseline_limit,
        args.include_prereleases,
        profile_label=args.profile,
    )

    if args.discover_new:
        seen_map: Dict[str, List[str]] = state.get("sources", {})
        dyn_items, dyn_errors = discover_rising_ecosystems(
            days=max(7, args.discover_days),
            seen_sources=seen_map,
        )
        for item in dyn_items:
            src_id = item["source_id"]
            report["fetched_ids_by_source"].setdefault(src_id, []).append(item["item_id"])
            if item["item_id"] not in set(seen_map.get(src_id, [])):
                report["new_items"].append(item)
        report["errors"].extend(dyn_errors)
        report["new_count"] = len(report["new_items"])
        report["error_count"] = len(report["errors"])
        report["profile"] = f"{report['profile']}+discover"

    if args.snapshot:
        save_snapshot(report)

    if args.mark_seen:
        updated = update_state(state, report["fetched_ids_by_source"])
        save_json(args.state, updated)

    if args.json:
        printable = {k: v for k, v in report.items() if k != "fetched_ids_by_source"}
        print(json.dumps(printable, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
