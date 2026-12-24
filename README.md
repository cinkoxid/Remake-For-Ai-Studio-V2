<div align="center">
  <h1>Remake for AI Studio V2</h1>
  <p><strong>An IDE-grade upgrade to Google AI Studio + optional local PythonVertex bridge</strong></p>
  <p>
    <a href="https://raw.githubusercontent.com/cinkoxid/Remake-For-Ai-Studio-V2/main/Remake_for_AI_Studio.user.js"><strong>Install Userscript</strong></a> ·
    <a href="CHANGELOG.md"><strong>Full Changelog (vs v2.0.0)</strong></a> ·
    <a href="python-vertex/README.md"><strong>PythonVertex Setup</strong></a>
  </p>
</div>

> Forked from **[darthalex2014/Remake-For-Ai-Studio](https://github.com/darthalex2014/Remake-For-Ai-Studio)** (v2.0.0) under the **PolyForm Noncommercial License 1.0.0**. All original copyright notices are preserved in [LICENSE.md](LICENSE.md) and [NOTICE](NOTICE). This project is not affiliated with or endorsed by Google.

---

## What's New vs. Original v2.0.0?

Remake for AI Studio V2 builds on upstream v2.0.0 with **57 tracked upgrades** focused on software engineering, agentic workflows, token efficiency, and clean UX:

| Area | Highlights |
| :--- | :--- |
| **Obsidian Run Settings UI** | Grouped collapsible sections (*Capabilities*, *Automation*, *Workspace & bridges*), crisp SVG icons, glowing bridge cards, inline permission pills, and responsive topbar fit. |
| **Local Tools Bridge** | Optional `python-vertex/` companion server (`127.0.0.1:8090`) enabling local file read/outline/grep/edit and shell commands with **Ask / Review / Turbo** permission modes & optional Trusted Folders gate. |
| **Custom MCP Manager** | Configure HTTP, SSE, or stdio MCP servers directly from the UI with OS-protected secrets (Windows DPAPI), JSON import/export, and Microsoft Learn Docs integration. |
| **Google Docs & Drive Writeback** | Search, read, append, and check open comments via `gdocs` CLI; cloud-first Google Drive writeback with configurable local fallback root. |
| **Drive File Tools & Code Graph** | On-demand Drive file reading (`OUTLINE` / `GREP` / `READ` slices, PDF & PowerShell scope envelopes), Native RPC Function Calling toggle, and optional SQLite+FTS5 Power Apps Code Graph with SHA-256 freshness validation. |
| **Smart Orchestrator Mode** | Run round-1 triage/tool-gathering on a fast, cheap executor model and reserve your flagship reasoning model for the final response — visualized with an animated SVG pipeline card. |
| **Execution Plan & Thought Board** | Live streaming Execution Plan KPI card + animated SVG Thought Discovery & Gap Board with **Live Loop-Kill**, hidden-loop compression ratio, drift detection, and **Rescue Checkpoints** (including A/B model reruns). |
| **Lossless Compact & Index-Compact** | Non-destructive conversation compaction (Phases 1 & 2, Restore original, Archived turns bar, custom prompt presets) plus standalone File/Artifact Index-Compact. |
| **Conversation Mode & Quotes** | Minimal chat-bubble HUD toggle, auto-collapsed previous turns with token breakdowns, Antigravity-style unlimited collapsible quotes (`Q1`, `Q2`...) with Add/Edit modals, and unified GFM/Diff/PowerShell code cards. |
| **Quota Tracker & Resilience** | Persistent Pacific-Time daily per-model quota & 429 tracker (with 7-day stats & inline model dropdown stats), smart Auto-Continue/Rescue, and Long Decode continuation loops. |

See **[CHANGELOG.md](CHANGELOG.md)** for the complete item-by-item breakdown.

---

## Quick Install

### 1. Userscript (Browser — required)

1. Install **[Tampermonkey](https://www.tampermonkey.net/)** (Chrome, Edge, Brave, Firefox, Comet, Opera) or **[Violentmonkey](https://violentmonkey.github.io/)**.
   - On Chromium browsers, enable **Developer mode** in `chrome://extensions` (and **Allow User Scripts** on Chromium 138+).
2. Click to install:
   **[Install Remake_for_AI_Studio.user.js](https://raw.githubusercontent.com/cinkoxid/Remake-For-Ai-Studio-V2/main/Remake_for_AI_Studio.user.js)**
3. Open **[Google AI Studio](https://aistudio.google.com/)**.

*(No server required for UI redesign, Conversation Mode, Compact Mode, Quotes, Quota Tracker, Execution Plan, Thought Board, or Smart Orchestrator!)*

### 2. PythonVertex Companion Bridge (optional)

Only needed if you want **Local Tools**, **Custom MCP servers**, **Google Docs bridge**, **local Power Apps Code Graph**, or the **Vertex AI Console / Multi-Agent Swarm Dashboard**.

```powershell
git clone https://github.com/cinkoxid/Remake-For-Ai-Studio-V2.git
cd Remake-For-Ai-Studio-V2\python-vertex
.\install.ps1
.\start.ps1
```

`install.ps1` creates `.venv`, installs dependencies, and generates a fresh random bearer token in `Config\local_bridge_config.json`. Paste that token into **Run settings → Local tools → Settings** in AI Studio.

See **[python-vertex/README.md](python-vertex/README.md)** for full details.

---

## Privacy & Security

- This repository contains **no personal data, API keys, OAuth tokens, DPAPI vaults, emails, chat histories, or machine-specific paths**.
- `python-vertex/Config/` ships only with `.example.json` templates; live configs and secrets are strictly `.gitignore`d.
- The local bridge listens on **`127.0.0.1` only** and requires a random bearer token generated on your machine.
- In `Review` (default) mode, every local file edit and shell command requires your explicit approval in a modal before execution.

---

## License & Attribution

- **License:** [PolyForm Noncommercial License 1.0.0](LICENSE.md)
- **Original Author:** Copyright (c) 2026 WyccStreams aka Alex(GoD) aka darthalex2014 ([upstream repository](https://github.com/darthalex2014/Remake-For-Ai-Studio))
- **V2 Enhancements & PythonVertex Bridge:** [cinkoxid](https://github.com/cinkoxid/Remake-For-Ai-Studio-V2)
