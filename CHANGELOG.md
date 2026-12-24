# Changelog — Remake for AI Studio V2 (vs. upstream v2.0.0)

This fork extends **[darthalex2014/Remake-For-Ai-Studio](https://github.com/darthalex2014/Remake-For-Ai-Studio) v2.0.0** (`PolyForm-Noncommercial-1.0.0`) with **57 tracked engineering updates**, transforming Google AI Studio into a high-density, IDE-grade coding & multi-agent workspace, plus an optional local **PythonVertex** companion bridge.

> Original copyright and license (`PolyForm-Noncommercial-1.0.0`) are preserved in full. See [LICENSE.md](LICENSE.md) and [NOTICE](NOTICE).

---

## Major Features Added Since v2.0.0

### 1. Run Settings & Tools Panel Redesign (Obsidian UI)
- Complete visual redesign of the right-hand **Run settings** / **Tools** sidebar using clean SVG icons, crisp visual hierarchy, and grouped collapsible sections (**Capabilities**, **Automation**, **Workspace & bridges**).
- Active-state blue/teal/indigo bridge glow cards for **Local tools**, **MCP tools**, and **Google Docs**.
- Compact inline permission pills, live status dots, server/tool counters, and persisted group collapse states (`localStorage`).
- Fixed dropdown chevron alignment and native select arrows across browsers.

### 2. Local Tools Bridge (`python-vertex/` Companion Server)
- Connect Google AI Studio directly to your local filesystem and shell via the optional localhost Python server (`http://127.0.0.1:8090`).
- **Antigravity-style permission presets:** `Ask`, `Review` (diff & command approval modals), and `Turbo` (unrestricted auto-execution).
- **Trusted folders only** toggle (`pvLocalTrustedFolders`) — disable to grant unrestricted path access in Turbo mode.
- Guarded **text-mode local tool call fallback** for non-function-calling models (e.g., Gemma) alongside Native RPC Function Calling.
- Smart Activity Drawer classification (distinguishes local cmd / edit / read vs. Drive / Power Apps / Learn MCP operations).

### 3. Custom MCP Server Manager
- Add, enable/disable, inspect, and audit custom MCP servers directly from the browser (**HTTP**, **SSE**, and **stdio** transports).
- JSON config import/export, live tool token estimates, and OS-protected secret vault support (`McpSecretVault.py` using Windows DPAPI).
- Includes **Microsoft Learn MCP** integration with cached subsection titles and anchor-fragment parsing.

### 4. Google Docs Bridge & Drive Writeback
- **Google Docs tools** (`GDocsCliBridge.py`) for searching, reading, appending, and checking open comments via the `gdocs` CLI with configurable permission level.
- **Google Drive Writeback** with cloud-first Drive updates and a configurable local Drive root fallback path.

### 5. Drive File Tools & Local Code-Graph Acceleration
- Intelligent on-demand reading from Google Drive files (`OUTLINE`, `GREP`, `READ` slices, PDF text extraction, PowerShell `.ps1`/`.psm1`/`.psd1` scope envelopes).
- Optional **Native RPC Function Calling** toggle alongside `[[...]]` text markers, preserving `thoughtSignature` and JSPB array integrity.
- **Power Apps Code Graph** integration (`[[PA_UI]]`, `[[PA_LOGIC]]`, `[[PA_SLICE]]`, `[[PA_IMPACT]]`, `[[PA_TRACE]]`) with local SQLite + FTS5 acceleration and live SHA-256 freshness validation (`mt: 'pa:<sha256>'`).
- **Drive Coverage Patch Timeline** with manual *Mark applied / Mark pending / Mark all applied* controls.
- **Prompt Resync** button to refresh saved system instructions directly from local source files.

### 6. Smart Orchestrator Mode & Multi-Round Execution Plan
- **Smart Orchestrator Mode**: route round-1 triage/tool-gathering through a fast, low-cost executor model while reserving your primary high-reasoning model for the final answer.
- Interactive animated SVG **Orchestrator Pipeline Card** (dark/light themes, clickable nodes, live progress strip, bypass/fallback/re-gather arc labels).
- Optional **Google Search preference** for final-turn documentation lookups (reduces redundant MCP round-trips).
- **Hybrid Execution Plan & Tool-Loop Timeline** card (`[[PLAN]]`, `[[STEP]]`, `[[FOCUS]]`) with live streaming thinking timer, KPI header pills (done / elapsed / rounds / cached), 2px progress bar, and sticky auto-collapse on clean finish.

### 7. Thought Discovery & Gap Board + Live Loop-Kill
- Interactive animated SVG **Thought Discovery & Gap Board** (Auto / Min / Full / Off modes, dark & light themes).
- Cumulative multi-round tabs (`All`, `R1`, `R2`, ...) with monotonic round dividers and cross-round deduplication.
- Weighted intent-first classifier with defensive-phrase dampening, explainable `why` tags, entity chips, cause→resolution arcs, SNR health bar, and sparkline minimap.
- **Live Loop-Kill** (default ON) with multi-signal spin-loop detector, collapsed `×N` clusters, hidden-loop compression ratio badge, and role-drift / premature-closure detection.
- **Rescue Checkpoints** picker inline inside the Thought Board with thinking-level selector, anti-hallucination preamble, and side-by-side **A/B run from Checkpoint** with an alternate model.
- Verified **Long Decode continuation loop** support for MakerSuite `continuationToken`.

### 8. Lossless Compact Mode & Standalone File Index-Compact
- **Lossless Compact Mode (Phases 1 & 2)**: non-destructive compaction with `Restore original`, collapsible *Archived turns* bar, incremental re-compact chains, per-turn *Compact up to here*, editable built-in & custom prompt presets, and thinking-level selector (default fast model + High).
- **Artifact handling**: full verbatim preservation via collision-free nonce placeholders **or** index-only mode with latest-version deduplication.
- **Standalone File/Artifact Index-Compact**: shrink large code/artifact blocks while leaving prose untouched, with Preview button, Sort dropdown (Tokens High→Low), AND/OR Minimum Size filter, and Excluded items filter.

### 9. Conversation Mode (Minimal HUD) & Antigravity UI Polish
- **Conversation Mode** minimal chat-bubble HUD toggle — hides tool drawers, execution plans, thoughts, token chips, headers, and footers for a clean human chat view, with a configurable *Typing...* indicator.
- Responsive topbar layout keeping all action icons cleanly inside the viewport edge.
- **Auto-collapse previous turns** when opening a chat or receiving a new reply, showing compact per-turn token breakdowns.
- **Antigravity Legacy Dark Markdown & Code Cards**: proper nested list indentation, semantic GFM tables with task checkboxes, Trusted-Types-safe diff/patch highlighting, and unified PowerShell / Power Fx / Output-Error cards with CRLF copy and syntax checks.

### 10. Advanced Quoting System
- Antigravity-style collapsible quote chips in both the composer and sent user messages.
- **No artificial quote character limit** (removed legacy 4k/60k truncation).
- User-authored **Quote** button + **Add Quote** / **Edit Quote** modal supporting custom header/label, text, and per-quote notes (`Q1`, `Q2`, ... numbering so the AI knows which quote each reply addresses).
- Duplicate preview suppression when quote cards are expanded.

### 11. Daily Quota Tracker, Smart Auto-Continue & Reliability
- Persistent **Pacific-Time daily per-model quota & 429 rate-limit counter** pill, popover, 7-day weekly usage history, and inline quota stats inside the model selector dropdown.
- **Smart Auto-Continue / Auto-Rescue**: staged backoff (800ms / 2000ms), silent thinking-drop recovery, anti-loop guard, and intentional gatherer/orchestrator abort suppression.
- **Copy error** and **Retry with current model** buttons on empty interrupted error cards (preserving all preceding tool-result rounds).
- Fixed 8 broken `Z.dom.confirm()` calls (`TypeError`) to `Z.confirm()`.
- Fixed cross-IIFE `estimateTokens` export and `runGenerationCore` outer `finally{}` scope `ReferenceError`s (`0` static scope suspects).
