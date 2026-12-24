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

## Acknowledgments

A huge thank you to **[WyccStreams aka Alex(GoD) aka darthalex2014](https://github.com/darthalex2014/Remake-For-Ai-Studio)** for creating the original **Remake for AI Studio** userscript (`v2.0.0`) — this V2 fork wouldn't exist without that incredible foundation!

---

## What's New vs. Original v2.0.0?

Remake for AI Studio V2 transforms upstream `v2.0.0` (`38,135` lines / `2.03 MB`) into a **`70,147`-line (`3.36 MB`)** engineering workspace (**`+32,012` lines**, **`+452` new functions**, **`+63` preference keys**, **`+16` agentic protocol directives**), plus an optional sanitized **`python-vertex/`** companion bridge (**27** core Python modules).

| Area | Highlights |
| :--- | :--- |
| **Obsidian Run Settings UI** | Grouped collapsible sections (*Capabilities*, *Automation*, *Workspace & bridges*), crisp SVG icons, glowing bridge cards, inline permission pills, and responsive topbar fit. |
| **Local Tools Bridge** | Optional `python-vertex/` companion server (`127.0.0.1:8090`) enabling local file read/outline/grep/edit and shell commands with **Review / Auto / Turbo** permission modes & optional Trusted Folders gate, plus non-FC text-mode fallback (e.g., Gemma). |
| **Custom MCP Manager** | Configure HTTP, SSE, or stdio MCP servers directly from the UI with OS-protected secrets (Windows DPAPI), JSON import/export, and Microsoft Learn Docs integration (`@` autocomplete + cached subsection titles). |
| **Google Docs & Drive Writeback** | Search, read, append, comment, and sync Markdown via `gdocs` CLI; cloud-first Google Drive writeback with configurable local fallback root. |
| **Drive File Tools & Code Graph** | On-demand Drive file reading (`FIND` / `OUTLINE` / `GREP` / `READ` slices, PDF ToUnicode/OCR & PowerShell `[PS-SCOPE]` envelopes), Native RPC Function Calling toggle, Drive Coverage Patch Timeline, and optional SQLite+FTS5 Power Apps Code Graph with SHA-256 freshness validation. |
| **Smart Orchestrator Mode** | Keep your flagship reasoning model on round-1 triage & final synthesis while delegating multi-round file/doc gathering to a faster, cheaper executor model — visualized with an animated SVG pipeline card. |
| **Execution Plan & Thought Board** | Live streaming Execution Plan KPI card + animated SVG Thought Discovery & Gap Board with cumulative multi-round tabs, **Live Loop-Kill**, hidden-loop compression ratio, drift detection, and **Rescue Checkpoints** (with side-by-side A/B model reruns). |
| **Lossless Compact & Index-Compact** | Non-destructive conversation compaction (Phases 1 & 2, Restore original, Archived turns bar, custom prompt presets) plus standalone File/Artifact Index-Compact with size/AND-OR/excluded filters. |
| **Conversation Mode & Quotes** | Minimal chat-bubble HUD toggle with `"Typing..."` toggle, auto-collapsed previous turns with token breakdowns, Antigravity-style unlimited collapsible quotes (`Q1`, `Q2`...) with Add/Edit modals, and unified GFM/Diff/PowerShell/Power Fx code cards. |
| **Context, Artifacts & Notes** | 3-column Context Breakdown & Artifacts manager (`Thoughts` filter, ZIP download, jump-to-turn), Composer Notepad `.txt` attachments, edit-message attachments + clipboard image paste, and local Prompt File Resync. |
| **Quota Tracker & Resilience** | Persistent Pacific-Time daily per-model quota & 429 tracker (with 7-day stats & inline model dropdown stats), dynamic `ListModels` thinking-level detection (XHigh fix), smart Auto-Continue/Rescue, and AI Studio Drive Sync + multi-format export. |

See **[CHANGELOG.md](CHANGELOG.md)** for the exhaustive item-by-item breakdown.

---

## Screenshots

### Thought Board & Smart Orchestrator
![Thought Board, Smart Orchestrator SVG pipeline, and Execution Plan live telemetry](docs/screenshots/thought-board-orchestrator.jpg)

Live thought discovery nodes (`Bugs`, `Catches`, `Found`, `Plan/Code`), animated `Triage → Gather → Synthesize` pipeline with round savings, and live Execution Plan bar.

### Streaming Thought Board & Execution Plan
![Thought Board streaming response with resumed Execution Plan checklist](docs/screenshots/thought-board-execution-plan.jpg)

Real-time thought classification during streaming alongside a multi-step `3 / 4 done` resumed Execution Plan checklist. 
The language is based on the generate content. Don't be scared of my hungarian language ;)

### Execution Plan & Targeted File Analysis
![Execution Plan showing grep search, targeted TXT line reads, and paginated Power Apps YAML slices](docs/screenshots/execution-plan-file-analysis.png)
On-demand file reading inside the Execution Plan activity timeline: `grep` search (`9 hits`), targeted `.txt` line reads (`#L938-1001`, `#L1101-1176`), and paginated Power Apps `PA Slice` reads (`scrOffers.pa.yaml L1814-1828`, `L1829-1845` with character-offset continuation), completing `4 / 4 done` in `148.1s` across `2 rounds` (`Thought for 126.0s`). *Note: The display language in the Execution Plan and step labels is not hardcoded — it dynamically follows the language of the generated response (shown in Hungarian here because the prompt/response was in Hungarian).*

### Loop Detection & Quick Rescue
![Thought Board showing loop detection, SNR badge, Quick Rescue, and collapsed synonym-cycle clusters](docs/screenshots/thought-board-loop-detection.jpg)

Collapses spin-loop clusters (`×10` synonym cycles), shows SNR & phase/error chips, and provides `Checkpoints` & `Quick Rescue (trimmed)`.

### Conversation Mode + Local Tools
![Conversation Mode chat bubbles running Local Tools PowerShell queries and summarizing a script](docs/screenshots/conversation-mode-local-tools.jpg)

Distraction-free chat-bubble HUD executing local system queries, listing scripts, and summarizing files via the optional PythonVertex bridge.

### Conversation Mode + Google Docs & Drive
![Conversation Mode showing Google Docs tools and Google Drive File Tools search results](docs/screenshots/conversation-mode-gdocs-gdrive.jpg)

Clean Q&A using native Google Docs tools (`gdocs_sync_md`, `gdocs_sed`, `gdocs_append`, `gdocs_add_comment`, `gdocs_search`) and on-demand Drive file lookup.

### Context Window & Token Breakdown
![Context Window and Token Breakdown 3-column Overview modal](docs/screenshots/context-breakdown-overview.jpg)

3-column inspector for `Messages`/`Thoughts`, `Files` (with duplicate cleanup), and `AI`/`User Artifacts` with per-item Save, Exclude, and Delete controls.

### Drive Coverage & Defrag Line Map
![Drive Coverage and Defrag Line Coverage Map showing read slices, stale snapshots, and patch timeline](docs/screenshots/drive-coverage-defrag-map.jpg)

KPI summary, per-file coverage map (`Fresh READ`, `Outline / Grep`, `Stale`, `Missing`), 1-click `Read missing` / `Restore`, and Patch Timeline.

### Index-Compact Files & Artifacts
![Index-Compact Files and Artifacts modal with size filters and live token savings estimate](docs/screenshots/index-compact-files-artifacts.jpg)

Replaces heavy code blocks/files with tiny stubs while keeping prose 100% untouched (`~88k → ~1.9k tok`, 1-click restore).

### Lossless Compact Mode
![Lossless Compact Mode modal with editable summary preview and preservation policies](docs/screenshots/lossless-compact-mode.jpg)

Non-destructive compaction with safety guards, artifact/user preservation policies, summarizer model picker, and editable preview (`-43%` tokens).

### PowerShell 5.1 Audit
![PowerShell 5.1 Audit modal showing local syntax check and Microsoft Learn MCP verification at zero AI cost](docs/screenshots/powershell-51-audit-modal.jpg)

Local AST syntax validation + free Microsoft Learn MCP verification (`0 AI cost`) with `Repair-Syntax`, `Copy MD`, and `Insert to Composer`.

### Obsidian Run Settings & Bridges
<p align="center">
  <img src="docs/screenshots/run-settings-obsidian.png" alt="Obsidian Run settings panel with Model quota mini-stat, Capabilities, and Automation groups" width="380" />
</p>
<p align="center"><sub><strong>Obsidian Run settings</strong> — model quota mini-stat, collapsible groups, and inline toggles</sub></p>

<p align="center">
  <img src="docs/screenshots/run-settings-bridges.png" alt="Workspace & bridges cards showing Local tools, MCP tools, Google Docs, and Learn MCP" width="380" />
</p>
<p align="center"><sub><strong>Workspace &amp; bridges</strong> — Local tools, MCP tools, Google Docs, and Learn MCP with live status &amp; permission pills</sub></p>

---

## Real-World Use Case Scenarios

### 1. Editing Large Codebases Without Full File Uploads
**Problem:** Uploading ten 2,000-line `.yaml`, `.ps1`, or `.ts` files into every turn burns hundreds of thousands of tokens and degrades reasoning quality.  
**Workflow:**
1. Enable **Drive file tools** + **Smart Orchestrator mode** (e.g., flagship reasoning model for triage/synthesis, fast Flash Lite model for gathering).
2. Ask your question normally (e.g., *"Find why the export handler drops empty metadata and patch only the affected block"*).
3. The gatherer autonomously runs `[[FIND]]` / `[[OUTLINE]]` / `[[GREP]]` / `[[READ]]` slices on Google Drive (with automatic `[PS-SCOPE]` envelopes for PowerShell files and PDF ToUnicode/OCR fallback for specs), deduplicates already-read lines, and hands exact snippets to your flagship model.
4. Track every read range and patch status in the **Drive Coverage Patch Timeline** (`Mark applied` / `Mark pending`).

### 2. Local Debugging & Patching With Antigravity-Style Approvals
**Problem:** Copy-pasting snippets between AI Studio and PowerShell/VS Code slows down iterative debugging.  
**Workflow:**
1. Start the optional `python-vertex/` bridge (`.\start.ps1`) and enable **Local tools** in **Workspace & bridges**.
2. Keep permission set to **Review** (default) for safe daily work — every file edit shows a diff approval modal and every shell command requires explicit confirmation — or switch to **Turbo** for hands-free loops.
3. Let the AI inspect logs, run syntax/AST checks, edit files directly, and verify test output inside one chat.

### 3. Official Docs Research + Internal Specs (Zero Hallucinations)
**Problem:** Models occasionally mix outdated framework APIs with your internal architecture decisions.  
**Workflow:**
1. Enable **Learn MCP** (free official Microsoft Learn docs) and **Google Docs** (`gdocs` CLI).
2. Type `@` in the composer to reference cached Learn subsections directly, and let the AI pull open comments/headings from your Google Docs design spec.
3. When **Orchestrator mode** moves to the final turn, it suppresses redundant web searches when cached Learn docs already answer the query — saving both time and tokens.

### 4. Rescuing Long Reasoning Runs & Comparing Models A/B
**Problem:** High-thinking turns can occasionally spin in loops, hit AI Studio's ~10-minute timeout, or return a 429 quota error after minutes of reasoning.  
**Workflow:**
1. Watch live progress on the **Execution Plan** card (`Thinking...` timer + thought tokens) and the **Thought Discovery & Gap Board** (cumulative `R1`/`R2` tabs).
2. **Live Loop-Kill** automatically detects synonym cycles or hidden loops and halts wasted tokens.
3. Click **Rescue from thoughts** or pick any checkpoint to fork a **side-by-side A/B run** on an alternate model while checking your **Pacific-Time daily quota** directly inside the model dropdown.

### 5. Keeping Multi-Hour Engineering Chats Lean & Fast
**Problem:** After 50+ turns with code blocks, logs, and screenshots, context windows fill up and responses slow down.  
**Workflow:**
1. Open **Index-Compact** first to replace bulky old code blocks/attachments with tiny indexed stubs — **all prose remains untouched** and every block is 1-click restorable.
2. When needed, run **Lossless Compact** (Phases 1 & 2) to summarize older turns into a collapsible **Archived turns** bar using your preferred summarizer model & custom prompt preset — non-destructively, with **Restore original** anytime.

### 6. Distraction-Free Reading, Multi-Quoting & Clean Reviews
**Problem:** Power-user tool telemetry is awesome while building, but noisy when reviewing architecture or brainstorming.  
**Workflow:**
1. Toggle **Chat** (**Conversation Mode**) in the topbar to hide tool drawers, plans, thoughts, and token pills into clean human-to-human chat bubbles (with optional hidden `"Typing..."` indicator).
2. Highlight multiple sections in long answers and click **`""` Quote** (or paste external logs with the composer **Quote** button — **no character limit**). Each excerpt becomes a numbered, collapsible card (`[Q1]`, `[Q2]`) so the AI responds to every point accurately.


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
