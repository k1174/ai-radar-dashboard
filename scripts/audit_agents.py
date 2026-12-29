"""Lightweight hygiene and context-budget audit for .agents/ rules and skills."""

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

DEFAULT_AGENTS_DIR = Path(__file__).resolve().parent.parent.parent.parent
MAX_RULE_LINES = 120
MAX_RULE_EST_TOKENS = 1800
MAX_SKILL_LINES = 250
MAX_METADATA_EST_TOKENS = 150

STOPWORDS = {
    "a", "an", "and", "any", "are", "as", "asks", "at", "be", "behind", "by", "can", "data",
    "do", "does", "e", "else", "every", "feel", "for", "from", "g", "how", "if", "in", "into",
    "is", "it", "its", "like", "make", "more", "not", "of", "on", "or", "other", "our", "out",
    "run", "skill", "skills", "such", "that", "the", "their", "them", "then", "this", "to",
    "tool", "tools", "use", "user", "using", "what", "when", "where", "which", "with", "work",
    "you", "your",
}
KNOWN_WORKSPACE_PREFIXES = (".agents/", "router_portal/", "tools/")


def est_tokens(text: str) -> int:
    """Rough ~4 chars/token estimate for context-budget auditing."""
    return max(1, (len(text) + 3) // 4) if text else 0


def parse_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """Extract simple YAML frontmatter key/values (supports >- multiline blocks)."""
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n(.*)$", text, flags=re.DOTALL)
    if not m:
        return {}, text
    raw_meta, body = m.group(1), m.group(2)
    meta: Dict[str, str] = {}
    current_key: Optional[str] = None
    buf: List[str] = []

    def flush() -> None:
        if current_key is not None:
            meta[current_key] = " ".join(buf).strip()

    for line in raw_meta.splitlines():
        key_match = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if key_match:
            flush()
            current_key = key_match.group(1)
            val = key_match.group(2).strip()
            buf = [] if val in {">-", ">", "|", "|-"} else [val.strip("'\"")]
        elif current_key is not None and (line.startswith("  ") or line.startswith("\t")):
            buf.append(line.strip())
    flush()
    return meta, body


def find_broken_relative_links(md_path: Path, text: str) -> List[str]:
    """Return relative markdown link targets that do not exist on disk."""
    broken: List[str] = []
    # Strip fenced code blocks before scanning links
    stripped = re.sub(r"```.*?```", "", text, flags=re.DOTALL)
    for target in re.findall(r"\[[^\]]+\]\(([^)]+)\)", stripped):
        clean = target.split("#", 1)[0].strip()
        if not clean or re.match(r"^[a-zA-Z]+://", clean) or clean.startswith("mailto:"):
            continue
        resolved = (md_path.parent / clean).resolve()
        if not resolved.exists():
            broken.append(clean)
    return broken


def find_missing_workspace_paths(repo_root: Path, md_path: Path, text: str) -> List[str]:
    """Flag backticked workspace script/config paths that do not exist on disk."""
    missing: List[str] = []
    seen: set = set()
    for span in re.findall(r"`([^`\r\n]+)`", text):
        for token in span.split():
            candidate = token.strip().strip(".,;:()\"'")
            if any(ch in candidate for ch in ("*", "<", ">", "{", "}")) or "YYYY-MM-DD" in candidate:
                continue
            if not candidate.startswith(KNOWN_WORKSPACE_PREFIXES):
                continue
            if not re.search(r"\.(?:py|js|ts|mjs|cjs|md|json|h|cpp|css|html)$", candidate):
                continue
            if candidate in seen:
                continue
            seen.add(candidate)
            if not ((repo_root / candidate).exists() or (md_path.parent / candidate).exists()):
                missing.append(candidate)
    return missing


def extract_trigger_keywords(name: str, desc: str) -> set:
    """Extract normalized domain keywords from a skill's name and description."""
    tokens = re.findall(r"[a-z0-9]{3,}", f"{name} {desc}".lower())
    return {t for t in tokens if t not in STOPWORDS}


def find_skill_overlaps(skill_records: List[Dict[str, Any]]) -> List[Tuple[str, str, float, List[str]]]:
    """Return pairs of skills whose trigger keywords overlap heavily."""
    overlaps: List[Tuple[str, str, float, List[str]]] = []
    for i, a in enumerate(skill_records):
        ka = a["keywords"]
        if not ka:
            continue
        for b in skill_records[i + 1 :]:
            kb = b["keywords"]
            if not kb:
                continue
            shared = sorted(ka & kb)
            union_len = len(ka | kb)
            jaccard = len(shared) / union_len if union_len else 0.0
            if len(shared) >= 4 and jaccard >= 0.25:
                overlaps.append((a["dir"], b["dir"], round(jaccard, 2), shared[:6]))
    return overlaps


def audit_agents_dir(agents_dir: Path) -> Dict[str, Any]:
    """Audit rule files and skills under an .agents/ directory."""
    findings: List[Dict[str, str]] = []
    rule_files: List[Dict[str, Any]] = []
    skills: List[Dict[str, Any]] = []

    for name in ("AGENTS.md", "GEMINI.md", "CLAUDE.md"):
        p = agents_dir / name
        if p.exists():
            content = p.read_text(encoding="utf-8", errors="replace")
            lines = len(content.splitlines())
            tokens = est_tokens(content)
            rule_files.append({"file": name, "lines": lines, "est_tokens": tokens})
            if lines > MAX_RULE_LINES or tokens > MAX_RULE_EST_TOKENS:
                findings.append(
                    {
                        "severity": "warn",
                        "target": name,
                        "message": f"Always-on rule file is heavy ({lines} lines, ~{tokens} tokens); consider moving detailed procedures into on-demand skills.",
                    }
                )
            for broken in find_broken_relative_links(p, content):
                findings.append({"severity": "error", "target": name, "message": f"Broken relative link: {broken}"})
            for missing in find_missing_workspace_paths(agents_dir.parent, p, content):
                findings.append(
                    {"severity": "warn", "target": name, "message": f"Referenced workspace path not found from repo root: {missing}"}
                )

    skills_root = agents_dir / "skills"
    seen_names: Dict[str, str] = {}
    skill_keywords: List[Dict[str, Any]] = []
    if skills_root.exists():
        for skill_dir in sorted(d for d in skills_root.iterdir() if d.is_dir()):
            skill_md = skill_dir / "SKILL.md"
            if not skill_md.exists():
                findings.append(
                    {"severity": "error", "target": skill_dir.name, "message": "Skill directory is missing SKILL.md."}
                )
                continue
            content = skill_md.read_text(encoding="utf-8", errors="replace")
            meta, _ = parse_frontmatter(content)
            skill_name = meta.get("name", "")
            desc = meta.get("description", "")
            lines = len(content.splitlines())
            meta_tokens = est_tokens(f"{skill_name} {desc}")
            skills.append(
                {
                    "dir": skill_dir.name,
                    "name": skill_name,
                    "lines": lines,
                    "meta_est_tokens": meta_tokens,
                }
            )
            skill_keywords.append({"dir": skill_dir.name, "keywords": extract_trigger_keywords(skill_name, desc)})
            if not skill_name:
                findings.append({"severity": "error", "target": skill_dir.name, "message": "Missing frontmatter `name`."})
            elif skill_name in seen_names:
                findings.append(
                    {
                        "severity": "error",
                        "target": skill_dir.name,
                        "message": f"Duplicate skill name `{skill_name}` (already in `{seen_names[skill_name]}`).",
                    }
                )
            else:
                seen_names[skill_name] = skill_dir.name
                if skill_name != skill_dir.name:
                    findings.append(
                        {
                            "severity": "info",
                            "target": skill_dir.name,
                            "message": f"Skill `name` (`{skill_name}`) differs from folder name (`{skill_dir.name}`).",
                        }
                    )
            if not desc:
                findings.append(
                    {"severity": "error", "target": skill_dir.name, "message": "Missing frontmatter `description`."}
                )
            elif meta_tokens > MAX_METADATA_EST_TOKENS:
                findings.append(
                    {
                        "severity": "warn",
                        "target": skill_dir.name,
                        "message": f"Frontmatter metadata is verbose (~{meta_tokens} tokens); trim description to reduce always-loaded context.",
                    }
                )
            if lines > MAX_SKILL_LINES and not (skill_dir / "references").exists():
                findings.append(
                    {
                        "severity": "warn",
                        "target": skill_dir.name,
                        "message": f"SKILL.md is {lines} lines without a references/ folder; split deep docs for progressive disclosure.",
                    }
                )
            for broken in find_broken_relative_links(skill_md, content):
                findings.append(
                    {"severity": "error", "target": skill_dir.name, "message": f"Broken relative link: {broken}"}
                )
            for missing in find_missing_workspace_paths(agents_dir.parent, skill_md, content):
                findings.append(
                    {"severity": "warn", "target": skill_dir.name, "message": f"Referenced workspace path not found from repo root: {missing}"}
                )

    for dir_a, dir_b, ratio, shared in find_skill_overlaps(skill_keywords):
        findings.append(
            {
                "severity": "info",
                "target": f"{dir_a} <-> {dir_b}",
                "message": f"Skill trigger descriptions share keywords ({ratio:.0%}: {', '.join(shared)}); verify scopes stay distinct.",
            }
        )

    return {
        "agents_dir": str(agents_dir),
        "rule_files": rule_files,
        "skills": skills,
        "total_always_on_est_tokens": sum(r["est_tokens"] for r in rule_files)
        + sum(s["meta_est_tokens"] for s in skills),
        "findings": findings,
    }


def render_markdown(report: Dict[str, Any]) -> str:
    lines = [
        f"# Workspace Agent Hygiene Audit (`{Path(report['agents_dir']).name}`)",
        f"- Always-on context estimate (rules + skill metadata): ~{report['total_always_on_est_tokens']} tokens",
        f"- Rule files: {len(report['rule_files'])} | Skills: {len(report['skills'])} | Findings: {len(report['findings'])}",
        "",
    ]
    if report["rule_files"]:
        lines.append("## Rule Files")
        for r in report["rule_files"]:
            lines.append(f"- `{r['file']}`: {r['lines']} lines (~{r['est_tokens']} tokens)")
        lines.append("")
    if report["skills"]:
        lines.append("## Skills")
        for s in report["skills"]:
            lines.append(
                f"- `{s['dir']}` (name: `{s['name'] or 'MISSING'}`): {s['lines']} lines, metadata ~{s['meta_est_tokens']} tokens"
            )
        lines.append("")
    if report["findings"]:
        lines.append("## Findings")
        for f in report["findings"]:
            lines.append(f"- [{f['severity'].upper()}] `{f['target']}`: {f['message']}")
    else:
        lines.append("NO_HYGIENE_ISSUES")
    return "\n".join(lines).strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit .agents/ rules and skills for bloat and broken links.")
    parser.add_argument("--agents-dir", type=Path, default=DEFAULT_AGENTS_DIR, help="Path to .agents directory")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of Markdown")
    args = parser.parse_args()

    report = audit_agents_dir(args.agents_dir)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(report), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
