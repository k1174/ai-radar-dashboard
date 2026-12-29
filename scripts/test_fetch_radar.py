"""Offline unit tests for fetch_radar.py and audit_agents.py."""

from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import audit_agents as aa  # noqa: E402
import fetch_radar as fr  # noqa: E402


class FetchRadarTests(unittest.TestCase):
    def test_parse_atom_extracts_entry_fields(self) -> None:
        xml_bytes = b"""<?xml version="1.0" encoding="utf-8"?>
        <feed xmlns="http://www.w3.org/2005/Atom">
          <entry>
            <id>tag:github.com,2008:Repository/1/v1.2.3</id>
            <title>v1.2.3</title>
            <link rel="alternate" href="https://github.com/org/repo/releases/tag/v1.2.3"/>
            <updated>2026-12-18T10:00:00Z</updated>
            <content type="html">&lt;p&gt;Added &lt;b&gt;MCP lazy loading&lt;/b&gt;.&lt;/p&gt;</content>
          </entry>
        </feed>"""
        src = {"id": "repo", "name": "Repo", "category": "harnesses", "url": "https://github.com/org/repo/releases.atom"}
        items = fr.parse_atom(xml_bytes, src)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "v1.2.3")
        self.assertEqual(items[0]["url"], "https://github.com/org/repo/releases/tag/v1.2.3")
        self.assertEqual(items[0]["summary"], "Added MCP lazy loading.")

    def test_parse_rss_extracts_item_fields(self) -> None:
        rss_bytes = b"""<?xml version="1.0" encoding="utf-8"?>
        <rss version="2.0"><channel><item>
          <guid>https://example.com/post-1</guid>
          <title>New Agent Model</title>
          <link>https://example.com/post-1</link>
          <pubDate>Fri, 18 Dec 2026 09:00:00 GMT</pubDate>
          <description>&lt;p&gt;Supports tool calling.&lt;/p&gt;</description>
        </item></channel></rss>"""
        src = {"id": "lab", "name": "Lab", "category": "labs", "url": "https://example.com/rss.xml"}
        items = fr.parse_rss(rss_bytes, src)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["item_id"], "https://example.com/post-1")
        self.assertEqual(items[0]["summary"], "Supports tool calling.")

    def test_parse_antigravity_changelog_extracts_body(self) -> None:
        html_bytes = b"""
        <article class="rn-row release-entry" id="rel-hub-2.42.0">
          <a class="rn-version-tag" href="/releases?version=2.42.0">v2.42.0</a>
          <time class="rn-date-text">December 17, 2026</time>
          <h3 class="rn-headline">Sectioned settings and browser picker</h3>
          <div class="rn-summary"><p>Adds interactive cards and 16 plugins.</p></div>
        </article>"""
        src = {"id": "ag", "name": "AG", "category": "harnesses", "url": "https://antigravity.google/docs/changelog"}
        items = fr.parse_antigravity_changelog(html_bytes, src)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["title"], "v2.42.0 - Sectioned settings and browser picker")
        self.assertEqual(items[0]["published"], "December 17, 2026")
        self.assertEqual(items[0]["summary"], "Adds interactive cards and 16 plugins.")

    def test_parse_html_links_filters_and_resolves(self) -> None:
        html_bytes = b"""
        <a href="/news/announcements">Announcements</a>
        <a href="/news/model-hardware-standard">Advancing Model Hardware Standard</a>
        <a href="/other/ignore">Ignore Me</a>"""
        src = {
            "id": "anth",
            "name": "Anthropic",
            "category": "labs",
            "url": "https://www.anthropic.com/news",
            "link_regex": "^/news/[a-z0-9-]+$",
            "exclude_url_patterns": ["/news/announcements$"],
        }
        parsed = fr.parse_html_links(html_bytes, src)
        filtered = [i for i in parsed if fr.item_matches_filters(i, src)]
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["url"], "https://www.anthropic.com/news/model-hardware-standard")

    def test_filters_skip_prereleases_and_pr_noise(self) -> None:
        codex_src = {"exclude_title_patterns": ["(?i)(alpha|nightly|canary)"]}
        alpha_item = {"title": "rust-v0.180.0-alpha.7", "url": "https://github.com/openai/codex/releases/tag/a7", "summary": ""}
        stable_item = {"title": "0.179.0", "url": "https://github.com/openai/codex/releases/tag/0.179.0", "summary": "New Features"}
        self.assertFalse(fr.item_matches_filters(alpha_item, codex_src, include_prereleases=False))
        self.assertTrue(fr.item_matches_filters(alpha_item, codex_src, include_prereleases=True))
        self.assertTrue(fr.item_matches_filters(stable_item, codex_src, include_prereleases=False))

        # URL tag carrying -rc1 even when title omits it (e.g. Ollama v0.40.26 -> .../v0.40.26-rc1)
        ollama_src = {"exclude_title_patterns": ["(?i)(-rc\\d*$)"]}
        rc_url_item = {
            "title": "v0.40.26",
            "url": "https://github.com/ollama/ollama/releases/tag/v0.40.26-rc1",
            "summary": "Release candidate",
        }
        stable_ollama = {
            "title": "v0.40.25",
            "url": "https://github.com/ollama/ollama/releases/tag/v0.40.25",
            "summary": "Stable",
        }
        self.assertFalse(fr.item_matches_filters(rc_url_item, ollama_src, include_prereleases=False))
        self.assertTrue(fr.item_matches_filters(rc_url_item, ollama_src, include_prereleases=True))
        self.assertTrue(fr.item_matches_filters(stable_ollama, ollama_src, include_prereleases=False))

        lab_src = {
            "exclude_url_patterns": ["/business/customer-stories/"],
            "include_keywords": ["gpt", "codex", "agent"],
        }
        pr_story = {"title": "Matcha brand scales with Codex", "url": "https://openai.com/business/customer-stories/tea", "summary": "codex"}
        election_post = {"title": "Global post-election report", "url": "https://openai.com/index/election", "summary": "voters"}
        model_post = {"title": "Introducing GPT-6.1 Sol", "url": "https://openai.com/index/gpt-6-1-sol", "summary": "coding and agent work"}
        self.assertFalse(fr.item_matches_filters(pr_story, lab_src))
        self.assertFalse(fr.item_matches_filters(election_post, lab_src))
        self.assertTrue(fr.item_matches_filters(model_post, lab_src))

    def test_merge_sources_and_select_profiles(self) -> None:
        base = [
            {"id": "a", "profile": "core", "url": "https://base/a"},
            {"id": "b", "profile": "evals", "url": "https://base/b"},
        ]
        local = [
            {"id": "b", "profile": "evals", "url": "https://local/b"},
            {"id": "c", "profile": "stack", "url": "https://local/c"},
        ]
        merged = fr.merge_sources(base, local)
        self.assertEqual([s["id"] for s in merged], ["a", "b", "c"])
        self.assertEqual(merged[1]["url"], "https://local/b")
        self.assertEqual([s["id"] for s in fr.select_sources_by_profile(merged, "core,stack")], ["a", "c"])
        self.assertEqual([s["id"] for s in fr.select_sources_by_profile(merged, "all")], ["a", "b", "c"])

    def test_update_state_preserves_idempotency(self) -> None:
        state = {"sources": {"repo": ["id-2", "id-1"]}}
        updated = fr.update_state(state, {"repo": ["id-3", "id-2"]})
        self.assertEqual(updated["sources"]["repo"], ["id-3", "id-2", "id-1"])
        self.assertIn("last_checked_utc", updated)

    def test_clean_html_truncates_and_fixes_punctuation_spacing(self) -> None:
        raw = "<p>Hello <b>world</b> .</p>"
        self.assertEqual(fr.clean_html(raw), "Hello world.")
        long_raw = "<p>" + ("a " * 500) + "</p>"
        cleaned = fr.clean_html(long_raw)
        self.assertLessEqual(len(cleaned), fr.MAX_SUMMARY_CHARS)
        self.assertTrue(cleaned.endswith("..."))


class AuditAgentsTests(unittest.TestCase):
    def test_audit_detects_broken_link_and_missing_frontmatter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / ".agents"
            (root / "skills" / "ok-skill").mkdir(parents=True)
            (root / "skills" / "bad-skill").mkdir(parents=True)
            (root / "AGENTS.md").write_text("# Rules\nKeep it concise.\n", encoding="utf-8")
            (root / "skills" / "ok-skill" / "SKILL.md").write_text(
                "---\nname: ok-skill\ndescription: Clean skill.\n---\n# Body\n",
                encoding="utf-8",
            )
            (root / "skills" / "bad-skill" / "SKILL.md").write_text(
                "See [missing](MISSING.md)\n",
                encoding="utf-8",
            )
            report = aa.audit_agents_dir(root)
            self.assertEqual(len(report["rule_files"]), 1)
            self.assertEqual(len(report["skills"]), 2)
            msgs = [f["message"] for f in report["findings"]]
            self.assertTrue(any("Missing frontmatter `name`" in m for m in msgs))
            self.assertTrue(any("Broken relative link: MISSING.md" in m for m in msgs))

    def test_audit_detects_missing_workspace_path_and_skill_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)
            root = repo / ".agents"
            (root / "skills" / "ui-a").mkdir(parents=True)
            (root / "skills" / "ui-b").mkdir(parents=True)
            (root / "AGENTS.md").write_text("Run `tools/missing.py` first.\n", encoding="utf-8")
            (root / "skills" / "ui-a" / "SKILL.md").write_text(
                "---\nname: ui-a\ndescription: Polish frontend animation springs hover transitions.\n---\nBody\n",
                encoding="utf-8",
            )
            (root / "skills" / "ui-b" / "SKILL.md").write_text(
                "---\nname: ui-b\ndescription: Review frontend animation springs hover transitions.\n---\nBody\n",
                encoding="utf-8",
            )
            report = aa.audit_agents_dir(root)
            msgs = [f["message"] for f in report["findings"]]
            self.assertTrue(any("tools/missing.py" in m for m in msgs))
            self.assertTrue(any("share keywords" in m for m in msgs))

    def test_velocity_and_snapshot_and_dashboard_render(self) -> None:
        from datetime import datetime, timezone
        import render_dashboard as rd  # noqa: E402

        now = datetime(2026, 12, 24, tzinfo=timezone.utc)
        vel = rd_vel = fr.compute_stars_per_day(900, "2026-12-15T00:00:00Z", now=now)
        self.assertEqual(vel, 100.0)
        self.assertEqual(rd_vel, 100.0)

        with tempfile.TemporaryDirectory() as tmp:
            snaps_dir = Path(tmp) / "snaps"
            snap_path = fr.save_snapshot(
                {
                    "checked_at": "2026-12-24T00:00:00+00:00",
                    "profile": "core",
                    "total_sources": 1,
                    "new_count": 1,
                    "error_count": 0,
                    "new_items": [{"title": "demo"}],
                },
                snapshots_dir=snaps_dir,
            )
            self.assertTrue(snap_path.exists())
            loaded = rd.load_snapshots(snaps_dir)
            self.assertEqual(len(loaded), 1)

        html = rd.render_html({"evil": "</script><script>alert(1)"})
        self.assertNotIn("</script><script>alert(1)", html)
        self.assertIn("<\\/script>", html)

    def test_openrouter_and_hf_papers_json_parsers(self) -> None:
        or_bytes = b"""{
          "data": [
            {"id": "old/m", "name": "Old", "created": 100, "context_length": 8192, "pricing": {"prompt": "0", "completion": "0"}, "supported_parameters": []},
            {"id": "new/m", "name": "New Fast", "created": 1798000000, "context_length": 1048576, "pricing": {"prompt": "0.00000004", "completion": "0.00000014"}, "supported_parameters": ["tools", "reasoning"], "description": "Fast model"}
          ]
        }"""
        or_src = {"id": "or", "name": "OR", "category": "models_api", "url": "https://openrouter.ai/api/v1/models"}
        or_items = fr.parse_openrouter_json(or_bytes, or_src)
        self.assertEqual(or_items[0]["item_id"], "openrouter::new/m")
        self.assertIn("$0.04/$0.14 per Mtok", or_items[0]["summary"])
        self.assertIn("tools, reasoning", or_items[0]["summary"])

        hf_bytes = b"""[
          {"paper": {"id": "2612.1", "title": "Low Vote", "upvotes": 5, "publishedAt": "2026-12-22T00:00:00Z", "ai_summary": "A"}},
          {"paper": {"id": "2612.2", "title": "WebsiteBench", "upvotes": 190, "publishedAt": "2026-12-23T00:00:00Z", "ai_summary": "Browser bench"}}
        ]"""
        hf_src = {"id": "hf", "name": "HF", "category": "papers", "url": "https://huggingface.co/api/daily_papers"}
        hf_items = fr.parse_hf_papers_json(hf_bytes, hf_src)
        self.assertEqual(hf_items[0]["title"], "WebsiteBench (190 upvotes)")
        self.assertEqual(hf_items[0]["url"], "https://huggingface.co/papers/2612.2")

    def test_az_dynamic_discovery_parsers(self) -> None:
        ch = fr.parse_clawhub_top({"items": [{"ownerHandle": "pskoett", "slug": "self-improving-agent", "summary": "Learn.", "stats": {"downloads": 500912, "installs": 18588}}]})
        self.assertEqual(ch[0]["item_id"], "claw::pskoett/self-improving-agent")

        dk = fr.parse_docker_mcp_top({"results": [{"name": "signatures", "pull_count": 999}, {"name": "playwright", "pull_count": 3372849, "description": "PW", "last_updated": "2026-12-01T00:00:00Z"}]})
        self.assertEqual(len(dk), 1)
        self.assertEqual(dk[0]["item_id"], "dockermcp::playwright")

        hs = fr.parse_hf_spaces_top([{"id": "Agents-MCP-Hackathon/Graphify", "likes": 205, "sdk": "gradio", "tags": ["mcp-server"]}])
        self.assertEqual(hs[0]["item_id"], "hfspace::agents-mcp-hackathon/graphify")

        br = fr.parse_homebrew_ai([{"name": "cc-switch-cli", "desc": "Switch Claude/Codex", "versions": {"stable": "1.0.0"}}])
        self.assertEqual(br[0]["item_id"], "brew::cc-switch-cli")

        ov = fr.parse_openvsx_top({"extensions": [{"namespace": "Anthropic", "name": "claude-code", "downloadCount": 72607376, "description": "CC"}]})
        self.assertEqual(ov[0]["item_id"], "ovsx::anthropic.claude-code")

        dv = fr.parse_devto_top([{"id": 123, "title": "MCP Bridge", "url": "https://dev.to/a/b", "public_reactions_count": 33, "published_timestamp": "2026-12-24T00:00:00Z", "description": "Safe."}])
        self.assertEqual(dv[0]["item_id"], "devto::123")

        gl = fr.parse_gitlab_top([{"path_with_namespace": "fforster/gitlab-mcp", "web_url": "https://gitlab.com/fforster/gitlab-mcp", "star_count": 85, "last_activity_at": "2026-12-24T00:00:00Z", "description": "GL"}])
        self.assertEqual(gl[0]["item_id"], "gitlab::fforster/gitlab-mcp")

    def test_merge_snapshot_discovery_items_dedupes_and_maps(self) -> None:
        import render_dashboard as rd  # noqa: E402

        data = {
            "discovery_items": [
                {"id": "d-existing", "title": "Existing Repo", "url": "https://github.com/org/existing/"}
            ]
        }
        snapshots = [
            {
                "date": "2026-12-29",
                "items": [
                    {
                        "source_id": "dynamic-github",
                        "category": "rising_skills",
                        "title": "Existing Repo (100 stars, 10/day)",
                        "url": "https://github.com/org/existing",
                        "published": "2026-12-28",
                        "summary": "Duplicate should be skipped.",
                    },
                    {
                        "source_id": "dynamic-github",
                        "category": "rising_skills",
                        "title": "neworg/cool-skill (12,345 stars, 250.0/day)",
                        "url": "https://github.com/neworg/cool-skill",
                        "published": "2026-12-28",
                        "summary": "Frontend UI skill.",
                    },
                    {
                        "source_id": "dynamic-docker-mcp",
                        "category": "docker_mcp",
                        "title": "mcp/newtool (45,000 pulls)",
                        "url": "https://hub.docker.com/r/mcp/newtool",
                        "published": "2026-12-20",
                        "summary": "Sandboxed MCP.",
                    },
                ],
            }
        ]
        added = rd.merge_snapshot_discovery_items(data, snapshots)
        self.assertEqual(added, 2)
        added_titles = [d["title"] for d in data["discovery_items"][1:]]
        self.assertIn("neworg/cool-skill (12,345 stars, 250.0/day)", added_titles)
        self.assertEqual(data["discovery_items"][1]["metricVal"], 12345)
        self.assertEqual(data["discovery_items"][1]["platform"], "Skill Registries")
        self.assertEqual(data["discovery_items"][2]["platform"], "MCP & Containers")
        self.assertIn("Cosign Sandbox", data["discovery_items"][2]["flags"])

    def test_enrich_discovery_items_normalizes_units_and_smart_rank(self) -> None:
        import render_dashboard as rd  # noqa: E402

        items = [
            {
                "id": "d-dl",
                "title": "Mega Extension (72,607,376 downloads)",
                "metricLabel": "72,607,376 dl",
                "metricVal": 72607376,
                "date": "2026-12-20",
                "flags": ["Live Feed"],
            },
            {
                "id": "d-paper",
                "title": "WebsiteBench (190 upvotes)",
                "metricLabel": "190 upvotes",
                "metricVal": 190,
                "date": "2026-12-29",
                "flags": ["HF Paper"],
            },
            {
                "id": "snap-2026-12-29-0-gh",
                "title": "Leonxlnx/taste-skill (134,757 stars, 431.3/day)",
                "metricLabel": "134,757 stars",
                "metricVal": 134757,
                "date": "2026-12-28",
                "flags": ["Verify SKILL.md"],
            },
            {
                "id": "d-sec",
                "title": "4k malicious agent skills",
                "metricLabel": "334 pts",
                "metricVal": 334,
                "date": "2026-12-21",
                "flags": ["Security Alert"],
                "alert": True,
            },
        ]
        rd.enrich_discovery_items(items, ref_date="2026-12-29")
        self.assertEqual(items[0]["metricUnit"], "dl")
        self.assertEqual(items[0]["metricFormatted"], "73M dl")
        self.assertEqual(items[1]["metricUnit"], "upvotes")
        self.assertEqual(items[1]["metricFormatted"], "190 upvotes")
        self.assertEqual(items[1]["title"], "WebsiteBench")
        self.assertEqual(items[2]["title"], "Leonxlnx/taste-skill")
        self.assertEqual(items[2]["platform"], "Packages & Code")
        # High-upvote fresh paper should stay competitive with a 72M-download extension
        self.assertGreaterEqual(items[1]["signalScore"], 80)
        self.assertEqual(items[2]["velocityPerDay"], 431.3)
        self.assertEqual(items[2]["riskLevel"], "verify")
        self.assertEqual(items[2]["origin"], "snapshot")
        self.assertEqual(items[3]["riskLevel"], "alert")
        self.assertGreaterEqual(items[3]["signalScore"], 92)
        self.assertEqual(rd._clean_summary("Auto-ingested from GH (2026-12-29 snapshot)."), "")
        self.assertEqual(rd._clean_summary("release: v2.7.0"), "")
        self.assertEqual(rd._infer_platform({"channel": "HN Signals"}), "Community & Launches")
        self.assertEqual(rd._infer_platform({"channel": "skills.sh"}), "Skill Registries")

    def test_snapshot_deltas_and_safe_audit_and_bundle_guards(self) -> None:
        import render_dashboard as rd  # noqa: E402

        snaps = [
            {
                "date": "2026-12-29",
                "total_sources": 2,
                "new_count": 2,
                "error_count": 0,
                "items": [
                    {"source_name": "OpenCode Releases", "category": "harnesses", "title": "v2.7.0", "url": "https://example.com/oc", "published": "2026-12-29T01:00:00Z"},
                    {"source_name": "MCP Servers", "category": "standards_tools", "title": "mcp-server-git vulnerability fix", "url": "https://example.com/sec", "published": "2026-12-25T01:00:00Z"},
                ],
            }
        ]
        disc = [{"id": "snap-oc", "url": "https://example.com/oc/"}]
        deltas = rd.compute_snapshot_deltas(snaps, disc)
        self.assertEqual(len(deltas), 1)
        labels = [g["label"] for g in deltas[0]["groups"]]
        self.assertEqual(labels[0], "Security")
        self.assertIn("Harnesses", labels)
        self.assertEqual(deltas[0]["groups"][1]["items"][0]["matched_id"], "snap-oc")
        self.assertEqual(deltas[0]["groups"][1]["items"][0]["title"], "OpenCode: v2.7.0")

        with tempfile.TemporaryDirectory() as tmp:
            missing_report = rd.safe_audit_agents(Path(tmp) / ".agents")
            self.assertFalse(missing_report["available"])
            self.assertEqual(missing_report["total_tokens_est"], 0)

        errs = rd.validate_bundle('<div id="a"></div><div id="a"></div>', '', "document.getElementById('missing')")
        self.assertTrue(any("Duplicate DOM IDs" in e for e in errs))
        self.assertTrue(any("Missing DOM IDs" in e for e in errs))
        cdn_errs = rd.validate_bundle('<script src="https://cdn.example.com/x.js"></script>', '', '')
        self.assertTrue(any("External CDN" in e for e in cdn_errs))

    def test_tool_agnostic_ai_filter_and_code_search_parser(self) -> None:
        self.assertTrue(fr._is_ai_dev_repo("cursor/plugins", "Agent plugins and skills", []))
        self.assertFalse(fr._is_ai_dev_repo("chef/recipes", "Sourdough bread recipes", ["cooking"]))
        # Substring "ai" inside "available" and evergreen tutorial repos must NOT match
        self.assertFalse(fr._is_ai_dev_repo("EbookFoundation/free-programming-books", "Freely available programming books", []))
        self.assertFalse(fr._is_ai_dev_repo("freeCodeCamp/freeCodeCamp", "Learn math, programming, and computer science", []))
        self.assertFalse(fr._is_ai_dev_repo("codecrafters-io/build-your-own-x", "Master programming by recreating technologies", []))
        hits = fr.parse_github_code_search(
            {
                "items": [
                    {"path": "pstack/SKILL.md", "repository": {"full_name": "cursor/plugins", "html_url": "https://github.com/cursor/plugins", "description": "Cursor plugins"}},
                    {"path": "other/SKILL.md", "repository": {"full_name": "cursor/plugins", "html_url": "https://github.com/cursor/plugins", "description": "Dup"}},
                ]
            }
        )
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["item_id"], "gh::cursor/plugins")

    def test_clean_summary_and_owner_repo_and_kind(self) -> None:
        import render_dashboard as rd  # noqa: E402

        self.assertEqual(
            rd._clean_summary("RE anything from app behavior down to native binaries. Discord: https://discord.gg/reatools"),
            "RE anything from app behavior down to native binaries.",
        )
        self.assertEqual(rd._clean_summary(":books: Freely available programming books"), "Freely available programming books")
        self.assertEqual(rd._split_owner_repo("morluto/rea"), ("rea", "morluto"))
        self.assertEqual(rd._infer_kind({"title": "morluto/rea", "channel": "Rising Skills"}), "Skills")
        self.assertEqual(rd._infer_kind({"title": "mcp/playwright", "channel": "Docker Hub MCP"}), "MCP")
        self.assertEqual(rd._infer_kind({"title": "3DGameAgentBench", "channel": "HF Daily Papers"}), "Papers")

    def test_v8_hygiene_and_description_first_kind(self) -> None:
        import render_dashboard as rd  # noqa: E402

        # Stray variation selector U+FE0F and ZWJ U+200D stripped cleanly
        self.assertEqual(rd._clean_summary("\ufe0f\u200d The BEST Web Scraping framework"), "The BEST Web Scraping framework")
        # License-only repos excluded
        self.assertFalse(fr._is_ai_dev_repo("the-shop/mitnc", "MIT + No Capture License (MITNC-1.1): permissive license", []))
        self.assertTrue(rd.NOISE_REPO_RE.search("the-shop/mitnc MIT + No Capture License"))
        # Description-first classification avoids Rising MCP channel pollution
        self.assertEqual(
            rd._infer_kind({"title": "google-gemini/gemini-cli", "desc": "An open-source AI agent in your terminal", "channel": "Rising MCP"}),
            "Harnesses",
        )
        self.assertEqual(
            rd._infer_kind({"title": "ruvnet/ruflo", "desc": "The original agent harness. Deploy intelligent multi-player swarms.", "channel": "Rising MCP"}),
            "Harnesses",
        )
        self.assertEqual(
            rd._infer_kind({"title": "D4Vinci/Scrapling", "desc": "The BEST Web Scraping framework", "channel": "Rising MCP"}),
            "UI",
        )
        self.assertEqual(
            rd._infer_kind({"title": "pbakaus/impeccable", "desc": "The design vocabulary for your coding agent.", "channel": "Rising Skills"}),
            "Skills",
        )
        # Default origin is 'catalog' (not falsely 'curated' / Verified)
        sample = [{"id": "disc-x", "title": "foo/bar", "metricLabel": "1,000 stars", "metricVal": 1000, "date": "2026-12-29"}]
        rd.enrich_discovery_items(sample, ref_date="2026-12-29")
        self.assertEqual(sample[0]["origin"], "catalog")

    def test_2axis_taxonomy_and_patch_collapse_and_cleanup(self) -> None:
        import render_dashboard as rd  # noqa: E402

        self.assertEqual(rd._clean_summary("Offline speech to text Discussion | Link"), "Offline speech to text")
        self.assertTrue(rd.OFF_TOPIC_RE.search("Dinghy Chat"))
        self.assertTrue(rd.OFF_TOPIC_RE.search("weavon/weavon (Rust Pandoc)"))

        # Papers always locked to Papers & Evals even when mentioning model/harness
        t, tags = rd.classify_type_and_tags({"title": "Evo4D", "desc": "video generators", "channel": "arXiv Papers"})
        self.assertEqual(t, "Papers & Evals")
        self.assertIn("#diagrams-media", tags)
        self.assertEqual(rd.classify_type_and_tags({"title": "The Harness", "channel": "arXiv Papers"})[0], "Papers & Evals")

        # Agents vs MCP vs SDKs vs Skills vs Dev Tools
        self.assertEqual(rd.classify_type_and_tags({"title": "saoudrizwan.claude-dev (Cline)", "channel": "Open VSX"})[0], "Agents & Harnesses")
        self.assertEqual(rd.classify_type_and_tags({"title": "openclaw/openclaw", "channel": "GitHub 14d Breakout"})[0], "Agents & Harnesses")
        self.assertEqual(rd.classify_type_and_tags({"title": "rmcp v3.17.0 & agent-client-protocol", "channel": "crates.io"})[0], "Protocols & SDKs")
        self.assertEqual(rd.classify_type_and_tags({"title": "microsoft/playwright-cli", "channel": "AllAgentSkills"})[0], "Apps & Dev Tools")
        self.assertIn("#frontend-ui", rd.classify_type_and_tags({"title": "microsoft/playwright-cli", "channel": "AllAgentSkills"})[1])
        t_esp, tg_esp = rd.classify_type_and_tags({"title": "adamlipecz/esp32-firmware-engineer-skill", "channel": "skills.sh"})
        self.assertEqual(t_esp, "Skills & Packs")
        self.assertIn("#esp32", tg_esp)
        self.assertEqual(rd.classify_type_and_tags({"title": "MCP Registry v1.8.42 Moderation", "category": "Skills & Discovery"})[0], "Protocols & SDKs")

        # Collapse MCP Registry patch releases to newest
        collapsed = rd.collapse_patch_releases([
            {"id": "a", "title": "MCP Registry: v1.8.49"},
            {"id": "b", "title": "MCP Registry: v1.8.52"},
            {"id": "c", "title": "MCP Registry: v1.8.50"},
            {"id": "d", "title": "Other Tool"},
        ])
        self.assertEqual([x["id"] for x in collapsed], ["b", "d"])

        # Regression: never strip significant trailing zeros from rounded integers
        self.assertEqual(rd._format_compact(360_401), "360k")
        self.assertEqual(rd._format_compact(539_743), "540k")
        self.assertEqual(rd._format_compact(10_000_000), "10M")
        self.assertEqual(rd._format_compact(7_500), "7.5k")
        self.assertEqual(rd._format_compact(7_000), "7k")

    def test_query_free_trending_meta_index_and_sitemap_parsers(self) -> None:
        import render_dashboard as rd  # noqa: E402

        tr_html = """
        <article class="Box-row">
          <h2><a href="/0x0funky/agent-sprite-forge">0x0funky / agent-sprite-forge</a></h2>
          <p class="col-9">AI sprite generator skill for pixel art agents</p>
          <a href="/0x0funky/agent-sprite-forge/stargazers">1,240</a>
          <span>310 stars today</span>
        </article>
        <article class="Box-row">
          <h2><a href="/chef/pasta-recipes">chef / pasta-recipes</a></h2>
          <p class="col-9">Traditional Italian cooking notes</p>
          <a href="/chef/pasta-recipes/stargazers">900</a>
          <span>50 stars today</span>
        </article>
        """
        tr_out = fr.parse_github_trending(tr_html, since_label="daily", limit=10)
        self.assertEqual(len(tr_out), 1)
        self.assertEqual(tr_out[0]["title"], "0x0funky/agent-sprite-forge (1,240 stars, 310/day)")
        self.assertEqual(rd._map_snapshot_item(tr_out[0], "2026-12-29")[:2], ("Packages & Code", "GitHub Trending"))

        md = """
        - [Anatomy](https://github.com/wheresryan22/anatomy)
        - [Self](https://github.com/VoltAgent/awesome-agent-skills)
        - [Topics](https://github.com/topics/ai)
        - [Dup](https://github.com/wheresryan22/anatomy.git)
        """
        meta_out = fr.parse_meta_index_links(md, "VoltAgent/awesome-agent-skills")
        self.assertEqual([x["title"] for x in meta_out], ["wheresryan22/anatomy"])
        self.assertEqual(rd._map_snapshot_item(meta_out[0], "2026-12-29")[:2], ("Skill Registries", "Meta-Index Graph"))

        sm_xml = """
        <urlset>
          <url><loc>https://www.skills.sh/org/repo/skill-a</loc></url>
          <url><loc>https://www.skills.sh/org/repo/skill-b</loc></url>
          <url><loc>https://www.skills.sh/other/pack/one</loc></url>
        </urlset>
        """
        sm_out = fr.parse_skills_sh_sitemap(sm_xml)
        self.assertEqual(len(sm_out), 2)
        self.assertEqual(sm_out[0]["item_id"], "ssmap::org/repo")
        self.assertEqual(rd._map_snapshot_item(sm_out[0], "2026-12-29")[:2], ("Skill Registries", "skills.sh Sitemap"))

    def test_skills_sh_and_mcp_registry_parsers_and_snapshot_errors(self) -> None:
        import json as _json  # noqa: E402
        import render_dashboard as rd  # noqa: E402

        sk_out = fr.parse_skills_sh_search(
            {
                "skills": [
                    {"id": "org/repo/low", "source": "org/repo", "installs": 100},
                    {"id": "org/repo/high", "source": "org/repo", "installs": 50000},
                    {"id": "other/sk/a", "source": "other/sk", "installs": 2500},
                ]
            },
            limit=5,
        )
        self.assertEqual(len(sk_out), 2)
        self.assertEqual(sk_out[0]["title"], "org/repo/high (50,000 installs)")
        self.assertEqual(sk_out[0]["source_id"], "dynamic-skillssh")
        self.assertEqual(rd._map_snapshot_item(sk_out[0], "2026-12-29")[:2], ("Skill Registries", "skills.sh"))

        reg_out = fr.parse_official_mcp_registry(
            {
                "servers": [
                    {"server": {"name": "io.example/srv", "version": "1.2.0", "description": "Example MCP", "repository": {"url": "https://github.com/example/srv"}}},
                    {"server": {"name": "io.example/srv", "version": "1.1.0", "description": "Dup"}},
                    {"server": {"name": "io.other/tool", "version": "0.4.0", "description": "Second"}},
                ]
            },
            limit=5,
        )
        self.assertEqual(len(reg_out), 2)
        self.assertEqual(reg_out[0]["title"], "io.example/srv v1.2.0")
        self.assertEqual(reg_out[0]["url"], "https://github.com/example/srv")
        self.assertEqual(rd._map_snapshot_item(reg_out[0], "2026-12-29")[:2], ("MCP & Containers", "MCP Registry"))

        with tempfile.TemporaryDirectory() as tmp:
            sp = fr.save_snapshot(
                {
                    "checked_at": "2026-12-29T12:00:00Z",
                    "profile": "core+discover",
                    "total_sources": 1,
                    "new_count": 0,
                    "error_count": 1,
                    "errors": [{"source_id": "discover:rising_skills", "error": "HTTP 403"}],
                    "new_items": [],
                },
                snapshots_dir=Path(tmp),
            )
            saved = _json.loads(sp.read_text(encoding="utf-8"))
            self.assertEqual(len(saved["errors"]), 1)
            self.assertEqual(saved["errors"][0]["error"], "HTTP 403")


if __name__ == "__main__":
    unittest.main()
