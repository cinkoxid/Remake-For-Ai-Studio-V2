# Changelog — Remake for AI Studio V2

All notable changes in **Remake for AI Studio V2** compared to upstream **`v2.0.0`** (`d6bf8f8`, `darthalex2014/Remake-For-Ai-Studio`).

> **Codebase delta vs. upstream `v2.0.0`:**
> - **Userscript (`Remake_for_AI_Studio.user.js`):** `38,135` lines (`2.03 MB`) → **`70,147` lines (`3.36 MB`)** (**`+32,012` lines**, **`+1.33 MB`**)
> - **New functions:** **`+452`**
> - **New persistent settings (`DEFAULT_PREFS`):** **`+63`**
> - **New agentic protocol directives (`[[...]]`):** **`+16`** (`PLAN`, `STEP`, `FOCUS`, `READY`, `FIND`, `GREP`, `OUTLINE`, `READ`, `LEARN_SEARCH`, `LEARN_FETCH`, `LEARN_CODE`, `PA_UI`, `PA_LOGIC`, `PA_SLICE`, `PA_IMPACT`, `PA_TRACE`)
> - **Companion bridge (`python-vertex/`):** **27** core Python modules + modular Web console (`Web/`) + 9 MCP JSON schemas + Windows PowerShell installers (`install.ps1`, `start.ps1`)

---

## [2.1.0] — 2026-12-24 (Exhaustive V2 Rollup vs. `v2.0.0`)

### 1. Obsidian Right-Sidebar Redesign & Layout / Conversation Mode
- **Obsidian `Run settings` & `Tools` Panel Redesign (`#56`, `#57`):**
  - Reorganized the right sidebar into 3 collapsible, scannable groups: **Capabilities**, **Automation**, and **Workspace & bridges**, each with live active-count pills (`N on`).
  - Crisp inline monochrome SVG icons for every tool row, soft blue/emerald/purple glow states on active bridge cards (**Local tools**, **MCP tools**, **Google Docs**), inline permission dropdowns & compact `Settings` / `Manage servers` / `Status` actions.
  - Fixed dropdown chevron rotation and native select arrow rendering inside pill dropdowns.
  - Made the entire right panel cleanly scrollable with collapsible `Tools` section and `Collapse right sidebar` toggle (`#11` earlier chat).
- **Conversation Mode (Minimal Chat-Bubble HUD) (`#52`, `#53`):**
  - Non-destructive toggle in the topbar that transforms the workspace into a clean human-to-human chat bubble view.
  - Hides tool activity drawers, Execution Plans, Thought Boards, token pills, card headers/footers, and empty/tool-only turns while keeping collapsed Q/A answers visible.
  - Replaces raw `"Generating..."` with a friendly `"Typing..."` indicator, with a **Layout & Code** popover toggle (`convShowTyping`) to hide it completely.
- **Responsive Topbar & Antigravity Legacy Dark Visual Parity:**
  - Compact/responsive topbar layout so right-side icons stay inside the viewport on narrower browser panes (`#53`).
  - Removed legacy default background wallpaper for a pure dark obsidian canvas (earlier chat `25a62068`).
  - **Antigravity Legacy Dark** palette & typography parity across chat cards, Markdown headings, lists (`26px` L1 / `24px` nested, uniform disc markers, left-gutter collapsible heading chevrons), loose/nested list blank-line preservation, and flat `8px` code cards (`#141414` / `#1b1b1b` / `#292929`) (`#17`, `#21`).
  - **Semantic GFM Markdown Tables (`#18`):** Proper `thead`/`tbody`/`th`/`td`, column alignment, escaped/code-span pipes, outer-pipe-optional parsing, and prevention of squeezed min-content columns.
  - **Turn Header Collapse / Expand & Auto-Collapse:** Click any turn header to expand/collapse, **auto-collapse previous turns** when a new AI response arrives, and **open conversations with all turns collapsed except the latest** while showing minimal summary stats (token count, artifacts, Drive queries).

### 2. Model Selector, Thinking Levels & Daily Quota Telemetry
- **Dynamic Thinking Level Detection (`ListModels` Observer):**
  - Replaced hardcoded thinking-level lists with live `ListModels` / SDK-aware parsing (`installListModelsObserver`, `normalizeThinkingLevelForModel`, `getCompactThinkingLevelsForModel`).
  - Fixed `HTTP 400` / `RPC error 3` failures when selecting **Extra High (`XHIGH`)** on models that require specific enum mappings (earlier chats `933ed113`, `25a62068`).
  - Added configurable max output tokens (default **`150,000`** with one-click reset).
  - Full `'Extra High'` label preserved in Orchestrator cards (`#32`).
- **Persistent Pacific-Time (PT) Daily Quota & 429 Tracker (`#47`, `#48`, `#54`):**
  - Tracks per-model daily requests (`RPD`), tokens (`TPD`), and rate-limit events (`RPM` / `TPM` / `RPD` / `TPD` / `IPM` / Spend-based 429) with live Pacific Midnight reset countdown.
  - **Inline quota stats directly inside the Model Selector** (`<option>` labels + tooltips) plus a compact live mini-stat card beneath it (`Today: N req · Reset Xh Ym · Stats ↗`).
  - **7-day weekly quota usage history** popover (`getModelQuotaWeeklyStats`).

### 3. Smart Orchestrator Mode & Execution Plan Timeline
- **Smart Orchestrator Mode (`#27`, `#28`, `#30`, `#31`, `#32`, `#33`):**
  - **Primary model stays in charge of round 1 & final synthesis** (e.g., high-reasoning model like Neon/Helium XHigh), while optional cheaper/faster **gatherer** models handle multi-round Drive / PA Code Graph / Learn MCP / Local tool loops.
  - Configurable **Smart / On / Off** modes, gatherer model & thinking level, **unlimited re-gather with optional cap** (`orchestratorMaxReGather`), full-content vs. **binary media stub** toggle (`orchestratorStubMedia`), and unified PA+Drive+Learn triage prompt.
  - **One-shot native Google Search preference on final turn** (`orchestratorPreferGoogleOnFinal`, default `true`) when Learn MCP docs were consulted, preventing unnecessary redundant searches.
  - **Animated SVG Orchestrator Pipeline Card** showing live flow (`Triage → Gather → Synthesize`), curved arc labels with pill backdrops (dark & light themes) for bypass / fallback / re-gather paths, duration, and token pills.
  - Fixed fatal `ReferenceError` in `runGenerationCore` `finally{}` by hoisting shared routing variables, wrapped post-stream routing in `try/catch`, and guarded pre-stream exceptions via `allErr` (`#30`, `#31`).
  - Carried `orchestratorFlow`, `reGatherCount`, and `_orchTrace` through `learnToolHandoffToFinal` (`#28`).
- **Option A+B Hybrid Execution Plan & Tool-Loop Timeline (`#05`, `#06`, `#08`, `#29`):**
  - Streaming parser for single-round `[[PLAN]]` / `[[STEP]]` / `[[FOCUS]]` markers inside an **Antigravity Legacy Dark** card.
  - KPI header pills (`done/total`, elapsed time, rounds, `cached` token count), 2px animated progress bar, sticky streaming with internal scroll cap, and auto-collapse on clean finish.
  - **Live Pure-Thinking Telemetry (`#08`):** Displays `Thinking...` pill, live ticking timer (`.zs-plan-live-timer`), optional thought token pill, and pulsing progress bar during pure Thinking phases before text starts streaming.
  - Seamlessly merges resumed Execution Plans after interrupted thinking or auto-continue (`#06`), and marks remaining pending steps done on clean completion (preserving `skipped`) (`#29`).

### 4. Interactive Thought Discovery & Gap Board + Live Loop-Kill + Checkpoints
- **Animated SVG Thought Discovery & Gap Board (`#33`–`#42`, `#44`, `#48`):**
  - Bilingual (EN/HU) visual discovery graph classifying reasoning insights into **Bugs/Root Causes**, **Decisions & Open Questions**, **Exact IDs/Paths/Schemas**, and **TODOs/Next Steps**, with active chapter filtering (`tbCatColor`, `filterThoughtBoardInsights`).
  - **Cumulative multi-round tabs (`All` / `R1` / `R2` ...)** with strictly monotonic round dividers after cross-round deduplication, preserving thoughts across tool handoffs, retries, and auto-continue (`#35`, `#36`).
  - Stays open on the active/latest turn (even in minimal mode) and never auto-collapses at stream end (`#41`).
  - Gap bridge clearance widened so live gap duration pills never overlap insight nodes or terminal output boxes (`#34`).
- **Multi-Signal Spin-Loop Detector & Live Loop-Kill (`#37`, `#38`, `#39`, `#40`, `#41`, `#44`, `#48`):**
  - **Live Loop-Kill** (default ON) monitors live thought streams for synonym cycles, repeated headings, and hidden loops (`tok/char` compression ratio badge), collapsing repeated clusters as `×N` nodes.
  - **QACHK false-positive fix (`#38`):** Retains digits in canonical headings and requires zero new entities before triggering synonym-cycle detection; avoids double-counting `.ps1` filenames as cmdlets; extracts email entities.
  - **Weighted intent-first BUG classifier (`#44`):** Replaced naive keyword-waterfall matching with defensive-phrase dampening, boilerplate n-gram dampening, EN/HU negation stripping, and explainable `why` tags.
  - **Role-drift / premature-closure detector (`#40`, `#48`):** Detects hallucinated approvals on turns where the model prematurely closes — automatically suppressed on legitimate quota/429 interruptions.
  - Terminal statuses show explicit states (`loop-killed`, `hidden-loop`, `drift`) rather than generic `Done` (`#41`).
- **Rescue Checkpoints & Side-by-Side A/B Runs (`#40`, `#48`):**
  - Inline **Rescue Checkpoints** picker inside Thought Board & turn cards to jump back or rescue mid-thought with **`Stop & Rescue`** / **`Rescue from thoughts`** CTAs.
  - **Side-by-Side A/B Comparison (`startCheckpointAbComparison`):** Fork from any checkpoint using an alternate model sharing `abGroupId`.

### 5. Drive File Tools, Native RPC Function Calling & Drive Coverage
- **Autonomous Drive File Tools (`driveFileTools`):**
  - On-demand reading of large Drive files (`.yaml`, `.txt`, `.ps1`, `.json`, `.md`, `.pdf`, `.docx`) without uploading entire files into context.
  - Supports **5 read operations**: `[[FIND]]`, `[[GREP]]`, `[[OUTLINE]]`, `[[READ]]` (with line ranges), and configurable **`drive_write_file`** writeback.
  - **Configurable Auto-Continue Tool Loop:** Dedicated max rounds (`driveFileToolsMaxRounds`), max calls per round (`driveFileToolsMaxCalls`), gatherer model & thinking level selector, and history deduplication (`driveFileToolsHistoryDedupe`).
  - **Optional Native RPC Function Calling (`#07`):** Toggleable `driveFileToolsNativeFc` mode alongside text `[[...]]` markers — preserves `thoughtSignature`, sends `role=user` `functionResponse`, deep-clones JSPB arrays, and reuses `runOneDriveToolCall`.
  - **Smart Activity Drawer (`#51`):** Collapsible Antigravity-style `Inspected N Drive queries / Local ops` summary header with per-round & total token breakdown, cache-hit badges, duration, and delete/exclude controls.
- **PowerShell-Aware Outline & `[PS-SCOPE]` Envelope (`#04`):**
  - Automatically detects `.ps1`, `.psm1`, `.psd1`, and PowerShell-content `.txt` files on Drive.
  - Builds function / `try` / `catch` / `finally` outlines & grep matches, and appends a deduplicated `[PS-SCOPE]` head/tail + enclosing/closing block envelope on partial `READ`s.
- **PDF & DOCX Extraction via Drive:**
  - Local PDF text extraction (`extractPdfTextPages`, `ToUnicode` / `FlateDecode` / `ASCIIHex` / WinAnsi decoding) with Drive OCR fallback (`extractPdfTextViaDriveOcr`).
  - Automatic DOCX → Google Doc / PDF conversion via Drive (`convertDocxViaDriveToPdf`) to preserve visual formatting (earlier chat `25a62068`).
- **Drive Coverage & Patch Timeline (`#02`, `#03`):**
  - Visual per-file coverage report showing exactly which line ranges were read, duplicated, or still unread (`buildDriveCoverageReport`, `mergeDriveLineIntervals`, `subtractDriveLineIntervals`).
  - **Manual patch tracking:** `Mark applied` / `Mark pending` / `Mark all applied` per message/file (`chat.driveAppliedPatches`), excluding transient `tempscript.json` from double-counting.
  - Clean duplicate-read detection with `Hide` / `Restore` / `Permanently delete dup` actions.
- **Smart Tool-Call Deduplication & History Index:**
  - Suppresses redundant re-reads when line ranges are already fresh in chat history, showing exact token savings.
- **Local Drive Writeback Fallback (`#55`):**
  - Primary cloud Drive writeback with configurable local fallback root (`pvLocalDriveRoot`) if cloud auth isn't available.

### 6. Local Tools, Custom MCP Manager, Google Docs & Learn MCP (Companion Bridge)
- **PythonVertex Local Bridge (`python-vertex/`):**
  - Optional local companion server (`http://127.0.0.1:8090` / `localhost:8090`, token-authenticated) exposing safe local tooling, AST verification, RAG, MCP clients, and Google Docs/Drive CLI wrappers to the browser userscript.
- **Local Tools (`#45`, `#46`, `#49`, `#51`, `#55`):**
  - Renamed from *Local File Tools* to **Local Tools** with sentence-case UI headings.
  - Operations: `local_list_dir`, `local_read_lines`, `local_grep_file`, `local_outline_file`, `local_edit_block`, `local_run_cmd`.
  - **Antigravity-style Permission Presets:** *Review (ask)*, *Auto*, and *Turbo (Auto)* with **diff/command approval modals** and **Trusted folders only** toggle (`pvLocalTrustedFolders`, default `true`; Turbo allows unrestricted access when disabled, `#49`).
  - **Text-Mode Fallback for Non-FC Models (`#51`):** Guarded parser allows models without native function calling (e.g., Gemma) to invoke local tools safely.
  - **Configurable Save Paths & Backup Chain:** One-click artifact save to configurable `.ps1` / `.json` targets with optional backup chain (earlier chat `cf9f3b6d`).
  - **Audit & Repair Modals:** Local AST check (`pvCheckAstViaBridge`), FXJSON deep check (`pvDeepCheckFxJsonViaBridge`), best-practice audit (`openPvAuditModal`), and syntax repair (`pvRepairViaBridge`).
- **Custom MCP Tools Manager (`#55`):**
  - Add, configure, enable/disable, and import JSON definitions for custom MCP servers supporting **HTTP / SSE / stdio** transports.
  - **DPAPI-encrypted secret storage** (`McpSecretVault.py`) on Windows so API keys/tokens never sit in plaintext config.
  - Per-server & per-tool token estimates right inside the **MCP tools** Obsidian card.
- **Google Docs CLI Integration (`#55`):**
  - Built-in bridge (`GDocsCliBridge.py`) exposing `gdocs_search`, `gdocs_read`, `gdocs_structure`, `gdocs_list_tabs`, `gdocs_append`, `gdocs_sed`, `gdocs_create`, `gdocs_add_comment`, `gdocs_sync_md` with Review/Auto permission presets and live `Status & test` modal (`openPvGdocsStatusModal`).
- **Microsoft Learn MCP Integration (`#11`, earlier chat `cf9f3b6d`):**
  - Free official docs search (`LEARN_SEARCH`, `LEARN_FETCH`, `LEARN_CODE`) with **composer `@` mention autocomplete**.
  - Per-chat **Learn Sources Cache** modal (`openPvLearnModal`) displaying **cached subsection titles** (extracted from top Markdown heading or humanized URL `#anchor`) with muted parent article subtitle (`#11`).
  - Toggleable auto-tool usage, dedicated gather model/thinking selector, and suppression of redundant Google Search when cached Learn docs already answer the query.
- **Local Power Apps Code Graph (SQLite + FTS5) (`#09`, `#10`):**
  - 5 semantic directives (`[[PA_UI]]`, `[[PA_LOGIC]]`, `[[PA_SLICE]]`, `[[PA_IMPACT]]`, `[[PA_TRACE]]`) backed by local SQLite+FTS5 index via `127.0.0.1:8090`.
  - Live `<5ms` `/api/pa_index/status` freshness check before returning local `[DRIVE-CACHE-HIT]`, stamping per-file `mt: 'pa:<sha256>'` to eliminate stale-cache defects (`#10`).

### 7. Lossless Compact Mode & Standalone File/Artifact Index-Compact
- **Lossless Compact Mode — Phase 1 & Phase 2 (`#14`–`#16`, `#19`, `#20`, `#22`):**
  - Accessible from the topbar **Compact** button and Context Manager.
  - **Non-destructive:** Marks older turns with `compactedIntoId` and `preCompactHidden` — **1-click `Restore original`** brings everything back verbatim.
  - Guards: *Keep last K turns*, *First X messages*, Shielded messages, and Tool Noise guards; User verbatim / `keep_active` retention.
  - **Collapsible Archived Turns Bar** (`buildArchivedTurnsBar`) that auto-expands when jumping to an archived turn (`#20`).
  - **Smart Latest-Version-Only Artifact Dedup** and **Incremental Re-Compact Chain** (`parentCompactionId`) with per-turn **`Compact up to here`** buttons (`#19`).
  - **Customizable Prompts & Summarizer Controls (`#22`):** Edit built-in & custom prompt presets, edit core system/structure prompts (safety rules protected), **Export/Import/Duplicate** presets, and choose summarizer model + thinking level (default **Gemini Helium + High**).
  - Fixed off-by-one trailing-newline line count (`#15`) and tooltip typo (`#16`).
- **Standalone File / Artifact Index-Compact (`#23`, `#25`, `#26`):**
  - Replaces bulky code/artifact blocks with compact indexed stubs while **leaving all surrounding prose untouched** (`m.indexedCodeBlocks`, 1-click restore).
  - Accessible from Context Manager, Breakdown & Artifacts, and the Compact modal.
  - Detects **un-fenced `Attachment: <filename>` blocks** (`#25`), adds **Preview** button, **Sort dropdown** (default Tokens High→Low), **Minimum Size AND/OR toggle** with fixed `0`/empty handling, and **Excluded items filter** (`include`/`exclude`/`only`) with read-only badges and zero fake savings (`#26`).

### 8. Context Breakdown, Artifacts, Notes & Sync
- **3-Column Context Breakdown & User/AI Artifacts Manager (earlier chats `933ed113`, `db96ebdb`):**
  - Full-width modal (`openContextBreakdownModal`) listing messages, thoughts, user attachments, and AI-generated artifacts with per-item token estimates, jump-to-turn, preview, delete, exclude, and **`Thoughts` filter** + hide first X thoughts.
  - **Per-Message Artifacts Modal (`openMessageArtifactsModal`):** Floating turn-bar button to browse, preview, rename, delete, or **ZIP-download all artifacts** from a message or entire chat.
  - Fixed `Z.dom.confirm()` → `Z.confirm()` across 8 delete actions (`#03`) and fixed modal `z-index` & `Escape` stacking (`#25`).
- **Composer Notes Attachments & Edit Attachments (earlier chat `25a62068`):**
  - **Notepad icon** in composer to paste multi-snippet text as `.txt` file attachments (`openAddNotesModal`).
  - **Edit Sent Message Attachments:** Add/remove files and **paste images from clipboard** directly when editing an existing user message.
- **Local Prompt File Resync (`openPromptSyncDb`, `syncPromptFromLocalFile`):**
  - Link any local prompt entry to a file on disk via File System Access API and click the green **Resync** icon to pull updates into AI Studio immediately.
- **AI Studio Cloud Drive Sync & Multi-Format Export (earlier chat `4372eb94`):**
  - Sync local IndexedDB chats to official Google AI Studio Drive folder (`syncChatToAiStudioDrive`, `autoSyncAiStudioDrive`), including system prompt and attachments (`.docx`, `.yaml`, `.txt`, images).
  - **Export Dropdown (`exportActiveChatAs`):** Export active chat or individual subsection as **Word (`.docx`)**, **PDF**, **Markdown (`.md`)**, **Plain Text (`.txt`)**, or **Google Docs**.

### 9. Antigravity-Style Quoting (Composer & Sent Messages)
- **Inline Text-Selection Quoting (`quoteSectionIntoComposer`, earlier chat `4372eb94`):**
  - Highlight any text in a chat message and click the subtle floating **`""` Quote** icon to add multiple independent quotes into the composer (correctly inserts after existing user draft text).
  - Each quote gets a numbered label (`[Q1 · #N Model]`) so the AI always knows which excerpt you are answering.
- **User-Authored Quotes (`#40`, `#43`, `#50`):**
  - Dedicated **Quote button** in the composer toolbar and **Add Quote modal** (`openAddQuoteModal`) for pasting external snippets/logs as structured quotes.
  - **No truncation limit:** Raised from `4,000` → `60,000` → **removed artificial limit** (`#43`, `#50`).
  - **Clean collapsed display:** Sent user quote blocks render as Antigravity-style collapsible cards (default collapsed, preview hidden when expanded to avoid duplication, **Edit** button, size meta).

### 10. Unified Code Cards, Syntax Highlighting & Auto-Recovery
- **Unified Antigravity Legacy Dark Code Cards (`#21`, earlier chats `25a62068`, `933ed113`):**
  - Unified styling for **PowerShell**, **Power Fx**, **Diff**, and **Output/Error** blocks with Dark+ syntax tokens, ghost header buttons (`Copy`, `Wrap`, `Save`), and subtle lint pills.
  - Automatic detection of un-fenced PowerShell blocks, **deferred PowerShell AST syntax checking** (runs when artifact streaming finishes, never mid-stream; earlier chat `cf9f3b6d`), and clean label without legacy `ISE` wording (`#21`).
- **Smart Auto-Continue, Auto-Retry & Thinking Timer (`#12`, `#13`, earlier chat `4372eb94`):**
  - Live elapsed **Thinking Timer** so you can monitor long reasoning runs near AI Studio's ~10-minute server timeout.
  - **Smart Auto-Continue & Auto-Retry (`#12`):** Triggers transient RPC retry when no answer text exists and thought `< 150` chars (preserving substantive thoughts `>= 150` chars); catches silent thinking drops.
  - **Error Card Recovery (`#13`):** Added **`Copy error`**, **`Retry with current model`**, and **`Rescue from thoughts`** buttons on empty interrupted/429 error cards.
  - Suppresses false-positive failure noise from intentional Drive/Learn gatherer & Orchestrator aborts (`#47`).
- **Structured JSON Output Toggle (`structuredOutputEnabled`, `structuredOutputSchema`):**
  - Built-in toggle + JSON Schema editor modal for enforcing structured outputs.
- **Built-in Python Code Execution Toggle (`useCodeExecution`):**
  - Exposed Gemini's native Python sandbox tool directly in the `Capabilities` section.
- **Full-Text Chat Search Scopes (`chatSearchScope`):**
  - Filter sidebar chat search by **All / Title / Content**, plus **Exact word** and **Case-sensitive (`Aa`)** toggles.

### 11. Sanitized Companion Package (`python-vertex/`)
- **Import-graph traced 27 core Python modules** powering the local bridge, AST checker, RAG vector index, Vertex/OpenAI proxy, swarm orchestrator, DPAPI secret vault, MCP client manager, Google Docs CLI bridge, and Google Drive CLI bridge.
- **Modular Web Dashboard (`Web/`):** CSS, HTML partial, and 5 split JS modules compiled to `dashboard_v2.html` via `build_dashboard_v2.py` (`JS errors=0`).
- **Clean Example Configs & Zero-Secret Packaging:** `Config/*.example.json`, empty `.gitkeep` data directories, `McpSchemas/` (9 schemas), `requirements.txt`, `README.md`, and UTF-8 BOM + CRLF verified `install.ps1` & `start.ps1`.
