# AI Radar Dashboard

Portable, zero-CDN interactive intelligence dashboard tracking primary AI labs, coding agent harnesses, MCP registries, protocols, agent infrastructure, benchmarks, and multi-platform tool discovery.

- **Live site (GitHub Pages):** http://coolcode.me/ai-radar-dashboard/ *(or `https://k1174.github.io/ai-radar-dashboard/` if custom domain is removed)*
- **Auto-refresh:** Every alternate day GitHub Actions workflow (`0 6 */2 * *`, 06:00 UTC / 11:30 AM IST) plus manual `workflow_dispatch`.

## Local Usage

```bash
python scripts/fetch_radar.py --profile core,protocols,infra,models-api,papers,community --discover-new --snapshot --mark-seen
python scripts/render_dashboard.py --out index.html
```
