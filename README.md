# AI Radar Dashboard

Portable, zero-CDN interactive intelligence dashboard tracking primary AI labs, coding agent harnesses, MCP registries, protocols, agent infrastructure, benchmarks, and multi-platform tool discovery.

- **Live site (GitHub Pages):** https://k1174.github.io/ai-radar-dashboard/
- **Auto-refresh:** Bi-weekly GitHub Actions workflow (1st & 15th of each month at 06:00 UTC) plus manual `workflow_dispatch`.

## Local Usage

```bash
python scripts/fetch_radar.py --profile core,protocols,infra,models-api,papers,community --discover-new --snapshot --mark-seen
python scripts/render_dashboard.py --out index.html
```
