# PythonVertex Companion Bridge & Swarm Dashboard

An optional, local-first Python backend that connects **Remake for AI Studio V2** (running inside your browser on `https://aistudio.google.com`) to:

- **Local Tools** — Read, outline, grep, edit, and run commands locally with Antigravity-style permission modes (`Ask`, `Review`, `Turbo`) and optional Trusted Folders enforcement.
- **Custom MCP Server Manager** — Connect HTTP, SSE, or stdio MCP servers with OS-protected secret storage (Windows DPAPI vault via `McpSecretVault.py` when `pywin32` is installed) and JSON config import.
- **Google Docs CLI Bridge** — Search, read, append, and inspect open comments on Google Docs via the `gdocs` CLI.
- **Google Drive Writeback** — Cloud-first Drive updates with a configurable local Drive root fallback.
- **Power Apps / Code Graph Acceleration** — Optional local SQLite + FTS5 acceleration endpoints for instant outlines, slices, and SHA-256 freshness validation.
- **Vertex AI Console & Multi-Agent Swarm Dashboard** — Optional local web UI at `http://127.0.0.1:8090` with token counting, cost tracking, OpenAI-compatible `/v1/chat/completions` proxy, and multi-agent Swarm orchestration.

> **Privacy First:** This package ships with **zero** credentials, API keys, emails, chat histories, or personal paths. Everything runs locally on `127.0.0.1:8090`.

---

## Requirements

- **Python 3.10+** (tested on Python 3.12 on Windows)
- **PowerShell 5.1+** (for the helper scripts) or any shell
- *(Optional)* A Google Cloud Service Account JSON key **only** if you want to use the Vertex AI Console / Multi-Agent Swarm features. Local Tools, MCP tools, and the Google Docs bridge work without a GCP key.
- *(Optional)* `gdocs` / `gdrive` CLIs on `PATH` for Google Docs & Drive CLI writeback features.

---

## Quick Start (Windows)

```powershell
cd python-vertex
.\install.ps1
.\start.ps1
```

What `install.ps1` does:
1. Creates a local virtual environment (`.venv`).
2. Installs dependencies from `requirements.txt`.
3. Ensures runtime directories exist under `Config/`.
4. Generates `Config\local_bridge_config.json` with a fresh random **64-char hex bearer token** (and prints it so you can paste it into the userscript).

### Connect from Remake for AI Studio V2

1. Open [Google AI Studio](https://aistudio.google.com/) with the userscript installed.
2. In the right **Run settings** panel under **Workspace & bridges**:
   - Toggle **Local tools** on → click **Settings** → enter the bridge URL (`http://127.0.0.1:8090` or `http://localhost:8090`) and paste the generated token from `Config\local_bridge_config.json`.
   - Choose your permission preset (`Review` recommended, or `Turbo` for unrestricted local access).
   - *(Optional)* Open **MCP tools → Manage servers** to configure custom MCP servers.

---

## Optional: Vertex AI Console & Swarm

1. Copy `Config\gcp_vertex_sa.example.json` → `Config\gcp_vertex_sa.json`.
2. Fill in your Google Cloud Service Account credentials and project ID.
3. Restart with `.\start.ps1` and open `http://127.0.0.1:8090/`.

## Optional: Custom MCP Servers

Copy `Config\mcp_servers.example.json` → `Config\mcp_servers.json` (or manage servers directly from the userscript modal).

### Playwright CDP Helper (`Scripts/RunPlaywrightCdp.py`)

When running PythonVertex as a Windows background service (Session 0), `@playwright/mcp --extension` cannot cross Windows Session 0 Isolation to reach your interactive browser. `Scripts/RunPlaywrightCdp.py` solves this by reading your Chromium/Comet browser's live `DevToolsActivePort` file (`port` + `/devtools/browser/<guid>`) and launching `@playwright/mcp@latest --cdp-endpoint ws://127.0.0.1:<port>/devtools/browser/<guid>` over localhost TCP/WebSocket (with automatic fallback to `http://127.0.0.1:9222`).

Example custom stdio MCP entry:
```json
{
  "id": "playwright-cdp",
  "name": "Playwright (CDP)",
  "transport": "stdio",
  "command": "python",
  "args": [
    "Scripts/RunPlaywrightCdp.py",
    "--devtools-port-file",
    "%LOCALAPPDATA%\\Perplexity\\Comet\\User Data\\DevToolsActivePort"
  ],
  "enabled": true
}
```

---

## Security Notes

- `Config\gcp_vertex_sa.json`, `Config\local_bridge_config.json`, `Config\mcp_servers.json`, secrets, logs, sessions, and caches are all listed in `.gitignore`.
- **Never commit** your generated bearer token or GCP Service Account key.
- The server binds to `127.0.0.1` by default (localhost only).
