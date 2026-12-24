    // ========================================================
    // WEB PROMPT KONZOL CONTROLLER
    // ========================================================
    let currentConsoleSessionId = null;
    let consoleSessions = [];
    let currentConsoleSessionData = null;
    let consoleSessionSearchQuery = '';
    let stagedAttachments = [];
    let stagedArtifacts = [];
    let _stagedArtifactsOpen = false;
    let pendingAttachmentUploads = new Set();
    let uploadingStagedCount = 0;
    let stagedReferencedSessions = [];
    window._stagedFileTokenCache = window._stagedFileTokenCache || {};
    window._latestServerTokenEstimate = null;
    let _tokenEstimateTimer = null;
    const activeConsoleSends = new Map();
    const activeAsyncSwarmTargets = new Map();
    const queuedConsoleMessages = new Map();
    function isSessionSending(sid = currentConsoleSessionId) {
      return !!(sid && activeConsoleSends.has(sid));
    }
    let currentConsoleMode = 'standard';
    let isWebSearchActive = localStorage.getItem('console_websearch_active') !== null ? (localStorage.getItem('console_websearch_active') === 'true') : true;
    window._rawAnswers = {};

    function _getConsoleModelCaps(modelId) {
      if (window._modelCapabilities && modelId && window._modelCapabilities[modelId]) {
        return window._modelCapabilities[modelId];
      }
      const m = String(modelId || '').toLowerCase();
      if (m.startsWith('gemma-')) {
        return { supported_thinking_levels: [], default_thinking_level: 'NONE', default_output_tokens: 8192, max_output_tokens: 8192, supports_sampling: true, sampling_policy: 'configurable', default_temperature: 0.2, supports_long_decode: false, supports_url_context: false, supports_code_execution: false, supports_search_grounding: false };
      }
      const isG4 = m.includes('gemini-4') || m.includes('neon') || m.includes('carbon') || m.includes('argon') || m.includes('hydrogen');
      const isNeonOrH = m.includes('neon') || m.includes('hydrogen');
      const isLite = m.includes('flash-lite');
      const hasMin = m.includes('3.6') || isLite || m.includes('2.5');
      return {
        supported_thinking_levels: isNeonOrH ? ['LOW', 'MEDIUM', 'HIGH', 'XHIGH'] : (hasMin ? ['MINIMAL', 'LOW', 'MEDIUM', 'HIGH'] : ['LOW', 'MEDIUM', 'HIGH']),
        default_thinking_level: isLite ? 'MINIMAL' : (isNeonOrH || m.includes('3.1-pro') || m.includes('2.5') ? 'HIGH' : 'MEDIUM'),
        default_output_tokens: 65536,
        max_output_tokens: isG4 ? 1048576 : 65536,
        supports_long_decode: isG4,
        supports_sampling: !isG4 && !m.includes('3.8') && !m.includes('3.7') && !m.includes('3.6') && !m.includes('3.5-flash-lite'),
        sampling_policy: (m.includes('3.1') || m.includes('3.5-flash')) && !m.includes('3.5-flash-lite') ? 'default_recommended' : (m.includes('2.5') ? 'configurable' : 'deprecated_omit'),
        default_temperature: m.includes('3.1') ? 1.0 : (m.includes('2.5') ? 0.2 : null),
        supports_search_grounding: true,
        supports_url_context: !m.includes('2.5'),
        supports_code_execution: true,
      };
    }

    function syncThinkingOptions(modelSelectId, thinkingSelectId, applyModelDefault = false) {
      const mSel = document.getElementById(modelSelectId);
      const tSel = document.getElementById(thinkingSelectId);
      if (!mSel || !tSel) return;
      const cap = _getConsoleModelCaps(mSel.value);
      const levels = Array.isArray(cap.supported_thinking_levels) ? cap.supported_thinking_levels : [];
      const currentVal = String(tSel.value || '').toUpperCase();
      const isCompareOnly = thinkingSelectId.includes('compare-thinking');

      if (!levels.length) {
        tSel.innerHTML = '<option value="NONE" selected>Thinking: N/A (Gemma)</option>';
        tSel.disabled = true;
        return;
      }
      tSel.disabled = false;
      const prefix = isCompareOnly ? '' : 'Thinking: ';
      tSel.innerHTML = levels.map(lvl => {
        const defMark = (!isCompareOnly && lvl === cap.default_thinking_level) ? ' (Default)' : '';
        return `<option value="${lvl}">${prefix}${lvl}${defMark}</option>`;
      }).join('');

      if (!applyModelDefault && levels.includes(currentVal)) {
        tSel.value = currentVal;
      } else {
        tSel.value = levels.includes(cap.default_thinking_level) ? cap.default_thinking_level : levels[levels.length - 1];
      }
    }

    function toggleConsoleSdkOptionsPanel(forceState) {
      const panel = document.getElementById('console-sdk-options-panel');
      const chev = document.getElementById('console-sdk-options-chevron');
      if (!panel) return;
      const show = (forceState !== undefined) ? !!forceState : panel.classList.contains('hidden');
      panel.classList.toggle('hidden', !show);
      if (chev) chev.className = show ? 'fa-solid fa-chevron-up text-[9px] txt-muted' : 'fa-solid fa-chevron-down text-[9px] txt-muted';
    }

    function onConsoleMaxTokensPresetChange() {
      const preset = document.getElementById('console-max-tokens-preset')?.value;
      const customEl = document.getElementById('console-max-tokens-custom');
      if (customEl) {
        customEl.classList.toggle('hidden', preset !== 'custom');
        if (preset !== 'custom') customEl.value = preset;
      }
      updateConsoleSdkOptBadge();
    }

    function updateConsoleSdkOptBadge() {
      const badge = document.getElementById('console-sdk-opt-badge');
      if (!badge) return;
      const preset = document.getElementById('console-max-tokens-preset')?.value || '65536';
      const customVal = document.getElementById('console-max-tokens-custom')?.value || '65536';
      const tok = parseInt(preset === 'custom' ? customVal : preset, 10) || 65536;
      badge.textContent = tok >= 1024 ? `${Math.round(tok / 1024)}K` : `${tok}`;
    }

    function syncConsoleSdkOptionsUI(resetForModel = false) {
      const modelId = document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      const cap = _getConsoleModelCaps(modelId);
      const maxCap = cap.max_output_tokens || 65536;
      const defOut = cap.default_output_tokens || 65536;

      const presetEl = document.getElementById('console-max-tokens-preset');
      const customEl = document.getElementById('console-max-tokens-custom');
      if (presetEl) {
        const curVal = presetEl.value;
        const allowed = [32768, 65536, 131072, 262144, 524288, 1048576].filter(v => v <= maxCap);
        if (!allowed.includes(defOut)) allowed.unshift(defOut);
        presetEl.innerHTML = allowed.map(v => {
          const lbl = v === defOut ? `${v.toLocaleString()} (SDK Default)` : (v > 65536 ? `${v.toLocaleString()} (Long Decode)` : v.toLocaleString());
          return `<option value="${v}">${lbl}</option>`;
        }).join('') + '<option value="custom">Custom...</option>';
        if (!resetForModel && curVal && (curVal === 'custom' || allowed.includes(parseInt(curVal, 10)))) {
          presetEl.value = curVal;
        } else {
          presetEl.value = String(defOut);
          if (customEl) { customEl.value = String(defOut); customEl.classList.add('hidden'); }
        }
      }
      if (customEl) customEl.max = String(maxCap);

      const sampWrap = document.getElementById('console-sampling-active-wrap');
      const sampDep = document.getElementById('console-sampling-deprecated-badge');
      const advSamp = document.getElementById('console-advanced-sampling-wrap');
      const tempInp = document.getElementById('console-temperature-input');
      if (cap.supports_sampling) {
        sampWrap?.classList.remove('hidden');
        sampDep?.classList.add('hidden');
        advSamp?.classList.remove('hidden');
        if (tempInp && (resetForModel || tempInp.value === '')) {
          tempInp.value = cap.default_temperature !== null && cap.default_temperature !== undefined ? String(cap.default_temperature) : '1.0';
        }
      } else {
        sampWrap?.classList.add('hidden');
        sampDep?.classList.remove('hidden');
        advSamp?.classList.add('hidden');
        if (tempInp) tempInp.value = '';
      }

      const urlToggle = document.getElementById('console-url-context-toggle');
      const codeToggle = document.getElementById('console-code-exec-toggle');
      const tierEl = document.getElementById('console-service-tier');
      const autoContEl = document.getElementById('console-auto-cont');
      const incThEl = document.getElementById('console-include-thoughts-toggle');
      if (urlToggle) {
        urlToggle.disabled = !cap.supports_url_context;
        if (!cap.supports_url_context) urlToggle.checked = false;
      }
      if (codeToggle) {
        codeToggle.disabled = !cap.supports_code_execution;
        if (!cap.supports_code_execution) codeToggle.checked = false;
      }
      if (tierEl) tierEl.disabled = !cap.supports_service_tier;
      if (autoContEl) autoContEl.disabled = !cap.supports_long_decode;
      if (incThEl) incThEl.disabled = !(Array.isArray(cap.supported_thinking_levels) && cap.supported_thinking_levels.length > 0);

      updateConsoleSdkOptBadge();
    }

    function resetConsoleSdkOptionsToDefaults() {
      const urlToggle = document.getElementById('console-url-context-toggle');
      const codeToggle = document.getElementById('console-code-exec-toggle');
      const incThEl = document.getElementById('console-include-thoughts-toggle');
      const mimeEl = document.getElementById('console-response-mime');
      const tierEl = document.getElementById('console-service-tier');
      const mrEl = document.getElementById('console-media-resolution');
      const autoContEl = document.getElementById('console-auto-cont');
      if (urlToggle) urlToggle.checked = false;
      if (codeToggle) codeToggle.checked = false;
      if (incThEl) incThEl.checked = true;
      if (mimeEl) mimeEl.value = 'text/plain';
      if (tierEl) tierEl.value = 'STANDARD';
      if (mrEl) mrEl.value = 'MEDIA_RESOLUTION_UNSPECIFIED';
      if (autoContEl) autoContEl.value = 'auto';
      ['console-top-p-input', 'console-top-k-input', 'console-seed-input', 'console-temperature-input'].forEach(id => {
        const el = document.getElementById(id);
        if (el) el.value = '';
      });
      syncThinkingOptions('console-model-select', 'console-thinking-select', true);
      syncConsoleSdkOptionsUI(true);
      updateV2OptionSummary();
      if (typeof showV2Toast === 'function') showV2Toast('Reset chat options to official SDK & vendor defaults.', 'info');
    }

    function collectConsoleSdkOptions() {
      const modelId = document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      const cap = _getConsoleModelCaps(modelId);
      const preset = document.getElementById('console-max-tokens-preset')?.value || String(cap.default_output_tokens || 65536);
      const customVal = document.getElementById('console-max-tokens-custom')?.value;
      const maxTokens = parseInt(preset === 'custom' ? (customVal || cap.default_output_tokens) : preset, 10) || cap.default_output_tokens || 65536;

      const opts = {
        max_output_tokens: Math.max(1, Math.min(cap.max_output_tokens || 65536, maxTokens)),
        enable_url_context: !!document.getElementById('console-url-context-toggle')?.checked && !!cap.supports_url_context,
        enable_code_execution: !!document.getElementById('console-code-exec-toggle')?.checked && !!cap.supports_code_execution,
        media_resolution: document.getElementById('console-media-resolution')?.value || 'MEDIA_RESOLUTION_UNSPECIFIED',
        service_tier: document.getElementById('console-service-tier')?.value || 'STANDARD',
        response_mime_type: document.getElementById('console-response-mime')?.value || 'text/plain',
        include_thoughts: document.getElementById('console-include-thoughts-toggle')?.checked !== false,
      };
      const autoCont = document.getElementById('console-auto-cont')?.value || 'auto';
      if (autoCont !== 'auto') opts.automatic_continuation = (autoCont === 'true');

      if (cap.supports_sampling) {
        const tStr = document.getElementById('console-temperature-input')?.value;
        if (tStr !== undefined && tStr !== '') opts.temperature = parseFloat(tStr);
        const tpStr = document.getElementById('console-top-p-input')?.value;
        if (tpStr !== undefined && tpStr !== '') opts.top_p = parseFloat(tpStr);
        const tkStr = document.getElementById('console-top-k-input')?.value;
        if (tkStr !== undefined && tkStr !== '') opts.top_k = parseInt(tkStr, 10);
      }
      const seedStr = document.getElementById('console-seed-input')?.value;
      if (seedStr !== undefined && seedStr !== '') opts.seed = parseInt(seedStr, 10);
      const mcpServers = getSelectedConsoleMcpServers();
      if (mcpServers.length) opts.mcp_servers = mcpServers;
      const msSkills = getSelectedConsoleMsSkills();
      if (msSkills.length) opts.explicit_skills = msSkills;
      return opts;
    }

    let consoleMsSkillsCatalog = [];
    const CONSOLE_MS_SKILLS_STORAGE_KEY = 'pythonvertex_console_ms_skills_v1';

    function getSelectedConsoleMsSkills() {
      try {
        const raw = localStorage.getItem(CONSOLE_MS_SKILLS_STORAGE_KEY);
        if (!raw) return [];
        const arr = JSON.parse(raw);
        return Array.isArray(arr) ? arr.map(x => String(x).trim()).filter(Boolean) : [];
      } catch (e) {
        return [];
      }
    }

    function saveSelectedConsoleMsSkills(list) {
      const clean = Array.from(new Set((list || []).map(x => String(x).trim()).filter(Boolean)));
      try { localStorage.setItem(CONSOLE_MS_SKILLS_STORAGE_KEY, JSON.stringify(clean)); } catch (e) {}
      updateConsoleMsSkillsBadge();
      updateV2OptionSummary();
    }

    function updateConsoleMsSkillsBadge() {
      const badge = document.getElementById('console-ms-skills-badge');
      const selected = getSelectedConsoleMsSkills();
      if (badge) badge.textContent = String(selected.length);
      const btn = document.getElementById('console-ms-skills-toggle-btn');
      if (btn) {
        btn.classList.toggle('border-emerald-500/60', selected.length > 0);
        btn.classList.toggle('bg-emerald-500/10', selected.length > 0);
      }
    }

    function toggleConsoleMsSkillsPanel() {
      const panel = document.getElementById('console-ms-skills-panel');
      const chev = document.getElementById('console-ms-skills-chevron');
      if (!panel) return;
      const isHidden = panel.classList.contains('hidden');
      panel.classList.toggle('hidden', !isHidden);
      if (chev) chev.className = isHidden ? 'fa-solid fa-chevron-up text-[9px] txt-muted' : 'fa-solid fa-chevron-down text-[9px] txt-muted';
      if (isHidden && !consoleMsSkillsCatalog.length) refreshConsoleMsSkills();
    }

    function toggleConsoleMsSkill(skillId, checked) {
      const cur = new Set(getSelectedConsoleMsSkills());
      if (checked) cur.add(skillId);
      else cur.delete(skillId);
      saveSelectedConsoleMsSkills(Array.from(cur));
    }

    function clearConsoleMsSkillsSelection() {
      saveSelectedConsoleMsSkills([]);
      renderConsoleMsSkillsList();
    }

    async function refreshConsoleMsSkills() {
      try {
        const res = await fetch('/api/specialized-skills', { cache: 'no-store' });
        if (res.ok) {
          const data = await res.json();
          consoleMsSkillsCatalog = Array.isArray(data.skills) ? data.skills : [];
          renderConsoleMsSkillsList();
        }
      } catch (e) {
        console.warn('MS Canvas skills discovery error:', e);
      }
    }

    function renderConsoleMsSkillsList() {
      const box = document.getElementById('console-ms-skills-list');
      if (!box) return;
      if (!consoleMsSkillsCatalog.length) {
        box.innerHTML = '<div class="txt-muted italic text-[11px] col-span-2">No Microsoft Canvas skills found.</div>';
        return;
      }
      const selected = new Set(getSelectedConsoleMsSkills());
      box.innerHTML = consoleMsSkillsCatalog.map(sk => {
        const isChecked = selected.has(sk.id);
        const tokLabel = sk.approx_tokens ? `~${Math.max(1, Math.round(sk.approx_tokens / 1000))}k tok` : '';
        return `
          <label class="flex items-start justify-between gap-2 rounded-lg border brd-soft bg-muted/40 px-2.5 py-1.5 cursor-pointer hover:border-emerald-500/40" title="${escapeHtml(sk.description || sk.name)}">
            <div class="flex items-start gap-2 min-w-0">
              <input type="checkbox" ${isChecked ? 'checked' : ''} onchange="toggleConsoleMsSkill(${escapeHtml(JSON.stringify(sk.id))}, this.checked)" class="accent-emerald-500 cursor-pointer mt-0.5 flex-shrink-0">
              <div class="min-w-0">
                <div class="font-semibold txt-main truncate text-[11px]">${escapeHtml(sk.name)}</div>
                <div class="text-[10px] txt-muted truncate">${escapeHtml(sk.description || '')}</div>
              </div>
            </div>
            <div class="flex items-center gap-1 flex-shrink-0">
              <span class="px-1.5 py-0.5 rounded bg-emerald-500/10 text-emerald-500 font-mono text-[9px]">${escapeHtml(sk.category || 'Skill')}</span>
              ${tokLabel ? `<span class="text-[9px] font-mono txt-muted">${tokLabel}</span>` : ''}
            </div>
          </label>
        `;
      }).join('');
    }

    let consoleMcpServers = [];
    const CONSOLE_MCP_STORAGE_KEY = 'pythonvertex_console_mcp_servers_v1';

    function getSelectedConsoleMcpServers() {
      try {
        const raw = localStorage.getItem(CONSOLE_MCP_STORAGE_KEY);
        if (!raw) return [];
        const arr = JSON.parse(raw);
        return Array.isArray(arr) ? arr.map(x => String(x).trim()).filter(Boolean) : [];
      } catch (e) {
        return [];
      }
    }

    function saveSelectedConsoleMcpServers(list) {
      const clean = Array.from(new Set((list || []).map(x => String(x).trim()).filter(Boolean)));
      try { localStorage.setItem(CONSOLE_MCP_STORAGE_KEY, JSON.stringify(clean)); } catch (e) {}
      updateConsoleMcpBadge();
      updateV2OptionSummary();
    }

    function updateConsoleMcpBadge() {
      const badge = document.getElementById('console-mcp-badge');
      const selected = getSelectedConsoleMcpServers();
      if (badge) badge.textContent = String(selected.length);
      const btn = document.getElementById('console-mcp-toggle-btn');
      if (btn) {
        btn.classList.toggle('border-cyan-500/60', selected.length > 0);
        btn.classList.toggle('bg-cyan-500/10', selected.length > 0);
      }
    }

    function toggleConsoleMcpPanel() {
      const panel = document.getElementById('console-mcp-panel');
      const chev = document.getElementById('console-mcp-chevron');
      if (!panel) return;
      const isHidden = panel.classList.contains('hidden');
      panel.classList.toggle('hidden', !isHidden);
      if (chev) chev.className = isHidden ? 'fa-solid fa-chevron-up text-[9px] txt-muted' : 'fa-solid fa-chevron-down text-[9px] txt-muted';
      if (isHidden && !consoleMcpServers.length) refreshConsoleMcpServers(false);
    }

    function toggleConsoleMcpServer(serverId, checked) {
      const cur = new Set(getSelectedConsoleMcpServers());
      if (checked) cur.add(serverId);
      else cur.delete(serverId);
      saveSelectedConsoleMcpServers(Array.from(cur));
    }

    function clearConsoleMcpSelection() {
      saveSelectedConsoleMcpServers([]);
      renderConsoleMcpServersList();
    }

    async function refreshConsoleMcpServers(probeLive = false) {
      const btn = document.getElementById('console-mcp-refresh-btn');
      if (btn && probeLive) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin mr-1"></i> Probing...';
      }
      try {
        const res = probeLive
          ? await fetch('/api/mcp/refresh', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({}),
            })
          : await fetch('/api/mcp/servers', { cache: 'no-store' });
        if (res.ok) {
          const data = await res.json();
          consoleMcpServers = Array.isArray(data.servers) ? data.servers : [];
          renderConsoleMcpServersList();
          if (probeLive && typeof showV2Toast === 'function') {
            showV2Toast(`Refreshed ${consoleMcpServers.length} MCP server(s) for Standard Chat.`, 'info');
          }
        }
      } catch (e) {
        console.warn('Console MCP discovery error:', e);
      } finally {
        if (btn && probeLive) {
          btn.disabled = false;
          btn.innerHTML = '<i class="fa-solid fa-rotate mr-1"></i> Refresh Tools';
        }
      }
    }

    async function probeSingleConsoleMcpServer(serverId) {
      try {
        if (typeof showV2Toast === 'function') showV2Toast(`Probing MCP tools for ${serverId}...`, 'info');
        const res = await fetch('/api/mcp/refresh', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ server_id: serverId }),
        });
        if (res.ok) {
          const data = await res.json();
          if (Array.isArray(data.servers)) consoleMcpServers = data.servers;
          renderConsoleMcpServersList();
          if (typeof showV2Toast === 'function') {
            if (data.success) showV2Toast(`${serverId}: ${data.tool_count || 0} tools discovered.`, 'info');
            else showV2Toast(`${serverId} probe failed: ${data.error || 'Unknown error'}`, 'error');
          }
        }
      } catch (e) {
        if (typeof showV2Toast === 'function') showV2Toast(`MCP probe error: ${e.message}`, 'error');
      }
    }

    // --- Context Scope (Per-Message History & File Checkboxes + No-History Mode) ---
    let consoleScopeState = {
      sessionId: null,
      messagesMode: 'all', // 'all' | 'custom'
      selectedMessageIds: new Set(),
      filesMode: 'all', // 'all' | 'custom'
      selectedFiles: new Set(),
      knownStagedFiles: new Set()
    };

    function _normScopePath(p) {
      return String(p || '').trim().replace(/^["']|["']$/g, '').replace(/\\/g, '/').toLowerCase();
    }

    function getConsoleScopeCandidates() {
      const msgs = Array.isArray(currentConsoleSessionData?.messages) ? currentConsoleSessionData.messages : [];
      const exclSet = new Set((currentConsoleSessionData?.excluded_context_files || []).map(_normScopePath));
      const exclDriveSet = new Set((currentConsoleSessionData?.excluded_drive_attachments || []).map(x => String(x || '').trim()));
      const files = [];
      const seen = new Set();
      const byKey = new Map();
      const cache = window._stagedFileTokenCache || {};
      const addFile = (p, isStaged, opts = {}) => {
        const raw = String(p || '').trim();
        if (!raw) return;
        const key = _normScopePath(raw);
        if (!key) return;
        if (seen.has(key)) {
          const existing = byKey.get(key);
          if (existing && !existing.approxTokens && opts.approxTokens) {
            existing.approxTokens = Number(opts.approxTokens) || 0;
          }
          return;
        }
        seen.add(key);
        const name = opts.name || raw.split(/[\\/]/).pop() || raw;
        const cachedInfo = cache[raw] || cache[raw.toLowerCase()];
        const approxTok = Number(opts.approxTokens || (cachedInfo ? cachedInfo.approx_tokens : 0) || 0);
        const item = {
          path: raw,
          key,
          name,
          isStaged: !!isStaged,
          excluded: !isStaged && (!!opts.excluded || exclSet.has(key)),
          approxTokens: approxTok
        };
        files.push(item);
        byKey.set(key, item);
      };
      (Array.isArray(stagedAttachments) ? stagedAttachments : []).forEach(p => addFile(p, true));
      msgs.forEach(m => {
        (Array.isArray(m?.attachments) ? m.attachments : []).forEach(p => addFile(p, false));
        (Array.isArray(m?.drive_attachments) ? m.drive_attachments : []).forEach(da => {
          if (!da || typeof da !== 'object') return;
          const did = String(da.id || '').trim();
          const cIdx = da.chunk_idx;
          const p = da.local_path || da.path || (did ? `gdrive://${did}` : (da.name || ''));
          const isExcl = (did && exclDriveSet.has(did)) || (cIdx !== undefined && cIdx !== null && exclDriveSet.has(String(cIdx)));
          const tok = Number(da.token_count || 0) || Math.ceil(Number(da.size_bytes || 0) / 3.8);
          addFile(p, false, { name: da.name || (did ? `Drive_${did}` : 'Drive attachment'), excluded: isExcl, approxTokens: tok });
        });
      });
      if (typeof latestContextBreakdown !== 'undefined' && latestContextBreakdown && latestContextBreakdown.session_id === currentConsoleSessionId && Array.isArray(latestContextBreakdown.files_breakdown)) {
        latestContextBreakdown.files_breakdown.forEach(fb => {
          if (!fb || !fb.path) return;
          addFile(fb.path, false, { name: fb.name, excluded: !!fb.excluded, approxTokens: Number(fb.approx_tokens || 0) });
        });
      }
      return { msgs, files };
    }

    function syncConsoleScopeForSession(resetToDefault = false) {
      if (resetToDefault || consoleScopeState.sessionId !== currentConsoleSessionId) {
        consoleScopeState.sessionId = currentConsoleSessionId;
        consoleScopeState.messagesMode = 'all';
        consoleScopeState.selectedMessageIds = new Set();
        consoleScopeState.filesMode = 'all';
        consoleScopeState.selectedFiles = new Set();
        consoleScopeState.knownStagedFiles = new Set((stagedAttachments || []).map(String));
        const noHistEl = document.getElementById('console-no-history-toggle');
        if (noHistEl) noHistEl.checked = false;
        const sysEl = document.getElementById('console-scope-sys-toggle');
        if (sysEl) sysEl.checked = true;
      } else if (consoleScopeState.filesMode === 'custom') {
        (stagedAttachments || []).forEach(p => {
          const sp = String(p);
          if (!consoleScopeState.knownStagedFiles.has(sp)) {
            consoleScopeState.selectedFiles.add(sp);
            consoleScopeState.knownStagedFiles.add(sp);
          }
        });
      }
      renderConsoleContextScopePanel();
    }

    function toggleConsoleContextScopePanel() {
      const panel = document.getElementById('console-context-scope-panel');
      const chev = document.getElementById('console-scope-chevron');
      if (!panel) return;
      const isHidden = panel.classList.contains('hidden');
      panel.classList.toggle('hidden', !isHidden);
      if (chev) chev.className = isHidden ? 'fa-solid fa-chevron-up text-[9px] txt-muted' : 'fa-solid fa-chevron-down text-[9px] txt-muted';
      if (isHidden) renderConsoleContextScopePanel();
    }

    function onConsoleNoHistoryToggle(checked) {
      if (checked) {
        consoleScopeState.messagesMode = 'custom';
        consoleScopeState.selectedMessageIds.clear();
      } else {
        consoleScopeState.messagesMode = 'all';
      }
      renderConsoleContextScopePanel();
    }

    function setConsoleContextScopePreset(preset) {
      const noHistEl = document.getElementById('console-no-history-toggle');
      const sysEl = document.getElementById('console-scope-sys-toggle');
      if (preset === 'all') {
        consoleScopeState.messagesMode = 'all';
        consoleScopeState.filesMode = 'all';
        if (noHistEl) noHistEl.checked = false;
        if (sysEl) sysEl.checked = true;
      } else if (preset === 'no_history') {
        consoleScopeState.messagesMode = 'custom';
        consoleScopeState.selectedMessageIds.clear();
        consoleScopeState.filesMode = 'all';
        if (noHistEl) noHistEl.checked = true;
        if (sysEl) sysEl.checked = true;
      } else if (preset === 'new_only') {
        consoleScopeState.messagesMode = 'custom';
        consoleScopeState.selectedMessageIds.clear();
        consoleScopeState.filesMode = 'custom';
        consoleScopeState.selectedFiles = new Set((stagedAttachments || []).map(String));
        if (noHistEl) noHistEl.checked = true;
        if (sysEl) sysEl.checked = true;
      }
      renderConsoleContextScopePanel();
    }

    function selectScopeMessages(mode) {
      const { msgs } = getConsoleScopeCandidates();
      if (mode === 'all') {
        consoleScopeState.messagesMode = 'all';
      } else if (mode === 'none') {
        consoleScopeState.messagesMode = 'custom';
        consoleScopeState.selectedMessageIds.clear();
      } else if (mode === 'last2') {
        consoleScopeState.messagesMode = 'custom';
        consoleScopeState.selectedMessageIds = new Set(msgs.slice(-2).map(m => String(m.id || '')));
      }
      const noHistEl = document.getElementById('console-no-history-toggle');
      if (noHistEl) noHistEl.checked = (consoleScopeState.messagesMode === 'custom' && consoleScopeState.selectedMessageIds.size === 0);
      renderConsoleContextScopePanel();
    }

    function selectScopeFiles(mode) {
      if (mode === 'all') {
        consoleScopeState.filesMode = 'all';
      } else if (mode === 'none') {
        consoleScopeState.filesMode = 'custom';
        consoleScopeState.selectedFiles.clear();
      } else if (mode === 'staged') {
        consoleScopeState.filesMode = 'custom';
        consoleScopeState.selectedFiles = new Set((stagedAttachments || []).map(String));
      }
      renderConsoleContextScopePanel();
    }

    function toggleScopeMessageItem(msgId, checked) {
      const { msgs } = getConsoleScopeCandidates();
      if (consoleScopeState.messagesMode === 'all') {
        consoleScopeState.messagesMode = 'custom';
        consoleScopeState.selectedMessageIds = new Set(msgs.map(m => String(m.id || '')));
      }
      if (checked) consoleScopeState.selectedMessageIds.add(String(msgId));
      else consoleScopeState.selectedMessageIds.delete(String(msgId));
      const noHistEl = document.getElementById('console-no-history-toggle');
      if (noHistEl) noHistEl.checked = (consoleScopeState.selectedMessageIds.size === 0);
      renderConsoleContextScopePanel();
    }

    function toggleScopeFileItem(fileIdx, checked) {
      const { files } = getConsoleScopeCandidates();
      const target = files[fileIdx];
      if (!target) return;
      if (consoleScopeState.filesMode === 'all') {
        consoleScopeState.filesMode = 'custom';
        consoleScopeState.selectedFiles = new Set(files.filter(f => !f.excluded).map(f => f.path));
      }
      if (checked) consoleScopeState.selectedFiles.add(target.path);
      else {
        for (const p of Array.from(consoleScopeState.selectedFiles)) {
          if (_normScopePath(p) === target.key) consoleScopeState.selectedFiles.delete(p);
        }
      }
      renderConsoleContextScopePanel();
    }

    function updateConsoleScopeBadge() {
      const { msgs, files } = getConsoleScopeCandidates();
      const sysChecked = document.getElementById('console-scope-sys-toggle')?.checked !== false;
      const selMsgCount = consoleScopeState.messagesMode === 'all'
        ? msgs.length
        : msgs.filter(m => consoleScopeState.selectedMessageIds.has(String(m.id || ''))).length;
      const selFileKeys = new Set(Array.from(consoleScopeState.selectedFiles).map(_normScopePath));
      const selFileCount = consoleScopeState.filesMode === 'all'
        ? files.filter(f => !f.excluded).length
        : files.filter(f => selFileKeys.has(f.key)).length;

      const msgCountEl = document.getElementById('console-scope-msg-count');
      if (msgCountEl) msgCountEl.textContent = `${selMsgCount}/${msgs.length}`;
      const fileCountEl = document.getElementById('console-scope-file-count');
      if (fileCountEl) fileCountEl.textContent = `${selFileCount}/${files.length}`;

      const badge = document.getElementById('console-scope-badge');
      const btn = document.getElementById('console-scope-toggle-btn');
      const noHistLbl = document.getElementById('console-no-history-lbl');
      const isNoHist = (consoleScopeState.messagesMode === 'custom' && selMsgCount === 0);
      const isCustom = !sysChecked || consoleScopeState.messagesMode === 'custom' || consoleScopeState.filesMode === 'custom';

      if (badge) {
        if (!isCustom) badge.textContent = 'All';
        else if (isNoHist && consoleScopeState.filesMode === 'all' && sysChecked) badge.textContent = 'No History';
        else badge.textContent = `${selMsgCount}/${msgs.length}m · ${selFileCount}/${files.length}f${sysChecked ? '' : ' · NoSys'}`;
      }
      if (btn) {
        btn.classList.toggle('border-amber-500/60', isCustom);
        btn.classList.toggle('bg-amber-500/10', isCustom);
      }
      if (noHistLbl) {
        noHistLbl.classList.toggle('border-amber-500/60', isNoHist);
        noHistLbl.classList.toggle('bg-amber-500/10', isNoHist);
      }
      if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
    }

    function renderConsoleContextScopePanel() {
      const { msgs, files } = getConsoleScopeCandidates();
      const msgBox = document.getElementById('console-scope-messages-list');
      const fileBox = document.getElementById('console-scope-files-list');

      if (msgBox) {
        if (!msgs.length) {
          msgBox.innerHTML = '<div class="txt-muted italic text-[10px]">No history messages in this session.</div>';
        } else {
          msgBox.innerHTML = msgs.map((m, idx) => {
            const mid = String(m.id || `idx_${idx}`);
            const checked = consoleScopeState.messagesMode === 'all' || consoleScopeState.selectedMessageIds.has(mid);
            const isUser = m.role === 'user';
            const roleTag = isUser ? 'User' : (m.model || 'Model');
            const roleCls = isUser ? 'text-indigo-400' : 'text-emerald-400';
            const rawTxt = String(m.text || m.answer_text || m.content || '').replace(/\s+/g, ' ').trim();
            const preview = rawTxt ? (rawTxt.length > 68 ? rawTxt.slice(0, 68) + '...' : rawTxt) : '(attachment / empty)';
            return `<label class="flex items-start gap-1.5 p-1 rounded hover:bg-muted/80 cursor-pointer text-[10px]">
              <input type="checkbox" class="mt-0.5 cursor-pointer" ${checked ? 'checked' : ''} onchange="toggleScopeMessageItem('${escapeHtml(mid)}', this.checked)">
              <div class="min-w-0 flex-1">
                <span class="font-mono font-bold ${roleCls}">#${idx + 1} [${escapeHtml(roleTag)}]</span>
                <span class="txt-sec break-all ml-1">${escapeHtml(preview)}</span>
              </div>
            </label>`;
          }).join('');
        }
      }

      if (fileBox) {
        if (!files.length) {
          fileBox.innerHTML = '<div class="txt-muted italic text-[10px]">No files attached in this session.</div>';
        } else {
          const selKeys = new Set(Array.from(consoleScopeState.selectedFiles).map(_normScopePath));
          fileBox.innerHTML = files.map((f, idx) => {
            const checked = consoleScopeState.filesMode === 'all' ? !f.excluded : selKeys.has(f.key);
            const tag = f.isStaged
              ? '<span class="px-1 py-0.2 rounded bg-emerald-500/20 text-emerald-400 font-mono text-[9px] ml-1">NEW</span>'
              : (f.excluded ? '<span class="px-1 py-0.2 rounded bg-slate-500/20 txt-muted font-mono text-[9px] ml-1">EXCL</span>' : '');
            return `<label class="flex items-center gap-1.5 p-1 rounded hover:bg-muted/80 cursor-pointer text-[10px]" title="${escapeHtml(f.path)}">
              <input type="checkbox" class="cursor-pointer" ${checked ? 'checked' : ''} onchange="toggleScopeFileItem(${idx}, this.checked)">
              <i class="fa-regular fa-file text-[10px] txt-muted"></i>
              <span class="txt-main truncate flex-1 font-mono">${escapeHtml(f.name)}</span>${tag}
            </label>`;
          }).join('');
        }
      }
      updateConsoleScopeBadge();
    }

    function collectConsoleContextScopePayload() {
      const include_system_prompt = document.getElementById('console-scope-sys-toggle')?.checked !== false;
      let include_history = true;
      let included_message_ids = null;
      if (consoleScopeState.messagesMode === 'custom') {
        if (consoleScopeState.selectedMessageIds.size === 0) {
          include_history = false;
          included_message_ids = [];
        } else {
          include_history = true;
          included_message_ids = Array.from(consoleScopeState.selectedMessageIds);
        }
      }
      let included_files = null;
      if (consoleScopeState.filesMode === 'custom') {
        included_files = Array.from(consoleScopeState.selectedFiles);
      }
      return { include_history, include_system_prompt, included_message_ids, included_files };
    }

    function renderModalMcpServersList(containerId, preselected = null) {
      const box = document.getElementById(containerId);
      if (!box) return;
      if (!consoleMcpServers.length) {
        box.innerHTML = '<div class="txt-muted italic text-[11px] col-span-2">Loading MCP servers...</div>';
        refreshModalMcpServers(containerId, false, preselected);
        return;
      }
      const selected = new Set(Array.isArray(preselected) ? preselected : getSelectedConsoleMcpServers());
      box.innerHTML = consoleMcpServers.map(srv => {
        const isChecked = selected.has(srv.id);
        const isHttp = srv.transport === 'streamable_http';
        const trBadge = isHttp
          ? '<span class="px-1 py-0.2 rounded bg-teal-500/15 text-teal-500 font-mono text-[9px]">HTTP</span>'
          : '<span class="px-1 py-0.2 rounded bg-indigo-500/15 text-indigo-500 font-mono text-[9px]">STDIO</span>';
        const selfBadge = srv.self_bridge
          ? '<span class="px-1 py-0.2 rounded bg-amber-500/15 text-amber-500 font-mono text-[9px]" title="Local self-bridge">SELF</span>'
          : '';
        const tools = Array.isArray(srv.tools) ? srv.tools : [];
        const toolTip = tools.length
          ? tools.slice(0, 12).map(t => t.name).join(', ') + (tools.length > 12 ? ` (+${tools.length - 12} more)` : '')
          : (srv.description || 'Tools not probed yet');
        return `
          <label class="flex items-center justify-between gap-2 rounded-lg border brd-soft bg-muted/40 px-2 py-1 cursor-pointer hover:border-cyan-500/40" title="${escapeHtml(toolTip)}">
            <div class="flex items-center gap-1.5 min-w-0">
              <input type="checkbox" value="${escapeHtml(srv.id)}" ${isChecked ? 'checked' : ''} class="accent-cyan-500 cursor-pointer flex-shrink-0">
              <span class="font-semibold txt-main truncate text-[11px]">${escapeHtml(srv.id)}</span>
              ${trBadge}${selfBadge}
            </div>
            <span class="text-[10px] font-mono txt-muted flex-shrink-0">${tools.length}t</span>
          </label>
        `;
      }).join('');
    }

    function getModalSelectedMcpServers(containerId) {
      const box = document.getElementById(containerId);
      if (!box) return getSelectedConsoleMcpServers();
      return Array.from(box.querySelectorAll('input[type="checkbox"]:checked')).map(el => el.value).filter(Boolean);
    }

    async function refreshModalMcpServers(containerId, probeLive = false, preselected = null) {
      await refreshConsoleMcpServers(probeLive);
      renderModalMcpServersList(containerId, preselected);
    }

    function renderConsoleMcpServersList() {
      const box = document.getElementById('console-mcp-servers-list');
      if (!box) return;
      if (!consoleMcpServers.length) {
        box.innerHTML = '<div class="txt-muted italic text-[11px] col-span-2">No MCP servers detected on this machine.</div>';
        return;
      }
      const selected = new Set(getSelectedConsoleMcpServers());
      box.innerHTML = consoleMcpServers.map(srv => {
        const isChecked = selected.has(srv.id);
        const isHttp = srv.transport === 'streamable_http';
        const trBadge = isHttp
          ? '<span class="px-1 py-0.2 rounded bg-teal-500/15 text-teal-500 font-mono text-[9px]">HTTP</span>'
          : '<span class="px-1 py-0.2 rounded bg-indigo-500/15 text-indigo-500 font-mono text-[9px]">STDIO</span>';
        const selfBadge = srv.self_bridge
          ? '<span class="px-1 py-0.2 rounded bg-amber-500/15 text-amber-500 font-mono text-[9px]" title="Local self-bridge">SELF</span>'
          : '';
        const tools = Array.isArray(srv.tools) ? srv.tools : [];
        const toolTip = tools.length
          ? tools.slice(0, 12).map(t => t.name).join(', ') + (tools.length > 12 ? ` (+${tools.length - 12} more)` : '')
          : (srv.description || 'Tools not probed yet');
        return `
          <label class="flex items-center justify-between gap-2 rounded-lg border brd-soft bg-muted/40 px-2 py-1.5 cursor-pointer hover:border-cyan-500/40" title="${escapeHtml(toolTip)}">
            <div class="flex items-center gap-1.5 min-w-0">
              <input type="checkbox" ${isChecked ? 'checked' : ''} onchange="toggleConsoleMcpServer(${escapeHtml(JSON.stringify(srv.id))}, this.checked)" class="accent-cyan-500 cursor-pointer flex-shrink-0">
              <span class="font-semibold txt-main truncate text-[11px]">${escapeHtml(srv.id)}</span>
              ${trBadge}${selfBadge}
            </div>
            <div class="flex items-center gap-1 flex-shrink-0">
              <span class="text-[10px] font-mono txt-muted">${tools.length}t</span>
              <button type="button" onclick="event.preventDefault(); event.stopPropagation(); probeSingleConsoleMcpServer(${escapeHtml(JSON.stringify(srv.id))})" class="px-1.5 py-0.5 rounded bg-muted border brd-soft text-[9px] txt-sec hover:txt-main cursor-pointer" title="Probe tools from this MCP server">Probe</button>
            </div>
          </label>
        `;
      }).join('');
    }

    async function refreshConsoleModelOptions() {
      const selectIds = [
        'console-model-select',
        'console-compare-model-select',
        'modal-compare-regen-model',
        'modal-regen-single-model',
        'deploy-ai-model-select',
        'compact-model-select',
        'compact-single-model-select',
      ];
      const selectors = selectIds
        .map(id => document.getElementById(id))
        .filter(Boolean);
      selectors.forEach(select => { select.disabled = true; });

      try {
        const [response, capsResp] = await Promise.all([
          fetch('/v1/models', { cache: 'no-store' }),
          fetch('/api/models/capabilities', { cache: 'no-store' }).catch(() => null),
        ]);
        if (!response.ok) throw new Error(`Model catalog request failed (${response.status}).`);
        const payload = await response.json();
        if (capsResp && capsResp.ok) {
          const capsData = await capsResp.json();
          if (capsData && typeof capsData.capabilities === 'object') {
            window._modelCapabilities = capsData.capabilities;
            window.getModelCapabilities = (id) => (window._modelCapabilities?.[id] || _getConsoleModelCaps(id));
          }
        }
        const models = Array.isArray(payload.data)
          ? payload.data.filter(model => model && typeof model.id === 'string' && model.id)
          : [];
        if (!models.length) throw new Error('The active engine returned no chat models.');

        const primarySelect = document.getElementById('console-model-select');
        const primaryCurrent = primarySelect?.value;
        const preferred = ['gemini-3.8-flash', 'gemini-4-hydrogen', 'gemini-3.5-flash-lite', 'gemini-4-carbon'];
        const defaultModel = preferred.find(id => models.some(model => model.id === id)) || models[0].id;

        for (const select of selectors) {
          const current = select.value;
          const isCompare = select.id.includes('compare');
          const fallback = isCompare
            ? (models.find(model => model.id !== (primaryCurrent || defaultModel))?.id || defaultModel)
            : defaultModel;
          select.replaceChildren(...models.map(model => {
            const option = document.createElement('option');
            option.value = model.id;
            option.textContent = model.display_name || model.id;
            return option;
          }));
          select.value = models.some(model => model.id === current) ? current : fallback;
          select.disabled = false;
        }

        syncThinkingOptions('console-model-select', 'console-thinking-select');
        syncThinkingOptions('console-compare-model-select', 'console-compare-thinking-select');
        syncThinkingOptions('modal-compare-regen-model', 'modal-compare-regen-thinking');
        syncThinkingOptions('modal-regen-single-model', 'modal-regen-single-thinking');
        syncThinkingOptions('deploy-ai-model-select', 'deploy-ai-thinking-select');
        syncConsoleSdkOptionsUI(false);
        updateV2OptionSummary();
        if (typeof window.refreshBuilderModels === 'function') {
          window.refreshBuilderModels();
        }
        return true;
      } catch (error) {
        selectors.forEach(select => { select.disabled = true; });
        console.error('Failed to load models for the active AI engine:', error);
        if (typeof showV2Toast === 'function') {
          showV2Toast('Could not load models for the active AI engine. Model selection is disabled.', 'error');
        }
        return false;
      }
    }
    window.refreshConsoleModelOptions = refreshConsoleModelOptions;

    let activeConsoleCustomSwarmConfig = null;
    let activeConsoleCustomSwarmLabel = '';

    function updateV2OptionSummary() {
      const m = document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      const t = document.getElementById('console-thinking-select')?.value || 'HIGH';
      const mShort = document.getElementById('console-model-select')?.selectedOptions?.[0]?.textContent || m;
      const modeLbl = currentConsoleMode === 'auto_orchestrator' ? 'Auto Orchestrator'
        : currentConsoleMode === 'grill_me' ? 'Grill Me'
        : currentConsoleMode === 'plan' ? 'Plan'
        : currentConsoleMode === 'debate_v2' ? 'Debate V2'
        : currentConsoleMode === 'ensemble_audit' ? 'Ensemble Audit'
        : currentConsoleMode === 'coding_v2' ? 'Coding V2'
        : currentConsoleMode === 'pa_yaml_audit' ? 'PA YAML Audit'
        : currentConsoleMode === 'custom_swarm' ? (activeConsoleCustomSwarmLabel || 'Custom Swarm')
        : 'Standard';
      const mcpCount = getSelectedConsoleMcpServers().length;
      const mcpSuffix = mcpCount > 0 ? ` • MCP:${mcpCount}` : '';
      const isSingleMode = (currentConsoleMode === 'standard' || currentConsoleMode === 'grill_me' || currentConsoleMode === 'plan');
      const summaryText = isSingleMode
        ? `${mShort} • ${t} • ${modeLbl}${mcpSuffix}`
        : `🐝 Swarm: ${modeLbl}`;
      const pill = document.getElementById('v2-opt-summary-pill');
      if (pill) pill.innerText = summaryText;
      const pillInner = document.getElementById('v2-opt-summary-pill-inner');
      if (pillInner) pillInner.innerText = summaryText;
    }

    function selectConsoleMode(mode, customConfig, customLabel) {
      const modeMap = { grill: 'grill_me', 'grill-me': 'grill_me', grill_me: 'grill_me', plan: 'plan', orchestrator: 'auto_orchestrator', auto_orchestrator: 'auto_orchestrator', coding: 'coding_v2', patch: 'coding_v2', refine: 'coding_v2', debate: 'debate_v2', blueprint: 'ensemble_audit', swarm: 'ensemble_audit' };
      const effMode = modeMap[mode] || mode;
      currentConsoleMode = effMode;
      if (customConfig !== undefined) {
        activeConsoleCustomSwarmConfig = customConfig;
      }
      if (customLabel !== undefined) {
        activeConsoleCustomSwarmLabel = customLabel || '';
      }

      const isSingle = (effMode === 'standard' || effMode === 'grill_me' || effMode === 'plan');
      const singleClsMap = {
        standard: 'bg-indigo-600 text-white',
        grill_me: 'bg-amber-600 text-white',
        plan: 'bg-teal-600 text-white',
        auto_orchestrator: 'bg-emerald-600 text-white',
      };
      ['standard', 'grill_me', 'plan', 'auto_orchestrator'].forEach(k => {
        const b = document.getElementById('pill-mode-' + k);
        if (b) {
          b.className = (k === effMode)
            ? `px-3 py-1 rounded-full text-xs font-semibold ${singleClsMap[k]} cursor-pointer`
            : 'px-3 py-1 rounded-full text-xs font-semibold bg-muted txt-sec hover:txt-main cursor-pointer';
        }
      });
      const isSwarmDropdown = !isSingle && effMode !== 'auto_orchestrator';
      const swTrig = document.getElementById('pill-mode-swarm-trigger');
      const swBadge = document.getElementById('pill-mode-swarm-badge');
      if (swTrig) {
        swTrig.className = isSwarmDropdown
          ? 'px-3 py-1 rounded-full text-xs font-semibold bg-indigo-600 text-white border border-indigo-500 cursor-pointer flex items-center gap-1.5'
          : 'px-3 py-1 rounded-full text-xs font-semibold bg-muted txt-sec hover:txt-main border brd-soft cursor-pointer flex items-center gap-1.5';
      }
      const modeNames = {
        debate_v2: 'Debate V2',
        ensemble_audit: 'Ensemble Audit',
        coding_v2: 'Coding V2',
        pa_yaml_audit: 'PA YAML Audit',
        custom_swarm: activeConsoleCustomSwarmLabel || 'Custom Swarm',
      };
      if (swBadge) {
        if (isSwarmDropdown) {
          swBadge.textContent = modeNames[effMode] || effMode;
          swBadge.classList.remove('hidden');
        } else {
          swBadge.classList.add('hidden');
        }
      }

      ['debate_v2', 'ensemble_audit', 'coding_v2', 'pa_yaml_audit', 'custom_swarm'].forEach(k => {
        const b = document.getElementById('pill-mode-' + k);
        if (b) {
          b.classList.toggle('border-indigo-500', k === effMode);
          b.classList.toggle('bg-indigo-500/15', k === effMode);
        }
      });

      // Hide Model & Thinking row when a Swarm mode is active
      document.getElementById('console-standard-model-row')?.classList.toggle('hidden', !isSingle);
      document.getElementById('console-active-swarm-bar')?.classList.toggle('hidden', isSingle);
      const cfgBtn = document.getElementById('console-active-swarm-cfg-btn');
      const isCustom = effMode === 'custom_swarm';
      if (cfgBtn) cfgBtn.classList.toggle('hidden', !isCustom);
      document.getElementById('console-auto-orch-options')?.classList.toggle('hidden', effMode !== 'auto_orchestrator');

      const descEl = document.getElementById('console-active-swarm-desc');
      if (descEl && !isSingle) {
        const descMap = {
          auto_orchestrator: 'Auto Orchestrator active — Pre-Flight + Director dynamically plans waves & local file tools.',
          debate_v2: 'Debate V2 active — Parallel Pro vs Con dialectic debate + Moderator synthesis.',
          ensemble_audit: 'Ensemble Audit active — 4-phase dual-solver audit, web verification & master contract.',
          coding_v2: 'Coding V2 active — 6-phase closed-loop planning, coding, shadow sandbox & audit.',
          pa_yaml_audit: 'PA YAML Audit active — Power Apps YAML & logic audit grounded in Microsoft Learn MCP.',
          custom_swarm: `Custom Swarm active (${activeConsoleCustomSwarmLabel || 'Configured agents'}) — Model & Thinking per agent.`,
        };
        descEl.textContent = descMap[effMode] || 'Swarm mode active — Model & Thinking are controlled by the Swarm pipeline.';
      }

      updateV2OptionSummary();
    }

    async function toggleConsoleSwarmMenu(forceState) {
      const menu = document.getElementById('console-swarm-mode-menu');
      if (!menu) return;
      const show = (forceState !== undefined) ? !!forceState : menu.classList.contains('hidden');
      menu.classList.toggle('hidden', !show);
      if (show) {
        await loadConsoleSwarmTemplates();
      }
    }

    let _consoleSwarmTemplatesCache = [];
    async function loadConsoleSwarmTemplates() {
      const container = document.getElementById('console-swarm-templates-list');
      if (!container) return;
      try {
        const r = await fetch('/api/swarm/builder/templates');
        const d = await r.json();
        _consoleSwarmTemplatesCache = Array.isArray(d.templates) ? d.templates : [];
        if (!_consoleSwarmTemplatesCache.length) {
          container.innerHTML = '<div class="px-3 py-1.5 text-[10px] txt-muted">No saved templates yet.</div>';
          return;
        }
        container.innerHTML = _consoleSwarmTemplatesCache.map(t => {
          const stagesCount = (t.stages || []).length;
          const nodesCount = (t.stages || []).reduce((acc, s) => acc + ((s.nodes || []).length), 0);
          return `<button type="button" onclick="selectConsoleSwarmTemplate('${escapeHtml(t.id)}'); toggleConsoleSwarmMenu(false);" class="w-full px-3 py-1.5 rounded-xl text-left hover:bg-muted cursor-pointer transition-all" title="${escapeHtml(t.description || t.name)}">
            <div class="font-semibold text-[11px] txt-main flex items-center justify-between">
              <span class="truncate">⚡ ${escapeHtml(t.name)}</span>
              <span class="text-[9px] font-mono txt-muted ml-2">${stagesCount}S / ${nodesCount}A</span>
            </div>
            ${t.description ? `<div class="text-[10px] txt-muted truncate">${escapeHtml(t.description)}</div>` : ''}
          </button>`;
        }).join('');
      } catch (e) {
        container.innerHTML = `<div class="px-3 py-1.5 text-[10px] text-rose-400">Failed to load templates</div>`;
      }
    }

    function selectConsoleSwarmTemplate(tplId) {
      const tpl = _consoleSwarmTemplatesCache.find(t => t.id === tplId);
      if (!tpl) return;
      const cfg = {
        title: tpl.name,
        stages: JSON.parse(JSON.stringify(tpl.stages || [])),
      };
      selectConsoleMode('custom_swarm', cfg, tpl.name);
      if (typeof showV2Toast === 'function') showV2Toast(`Swarm template loaded: ${tpl.name}`);
    }

    function syncWebSearchUI() {
      const btn = document.getElementById('console-websearch-btn');
      const lbl = document.getElementById('console-websearch-label');
      if (btn) btn.className = isWebSearchActive
        ? 'px-2.5 py-0.5 rounded-full bg-teal-500/15 border border-teal-500/30 text-teal-600 font-semibold cursor-pointer flex items-center gap-1'
        : 'px-2.5 py-0.5 rounded-full bg-muted border brd-soft txt-muted font-semibold cursor-pointer flex items-center gap-1';
      if (lbl) lbl.innerText = isWebSearchActive ? tr('Keresés: BE','Search: ON') : tr('Keresés: KI','Search: OFF');
    }
    function toggleWebSearch() { isWebSearchActive = !isWebSearchActive; try { localStorage.setItem('console_websearch_active', String(isWebSearchActive)); } catch(e){} syncWebSearchUI(); }
    function toggleCompareMode(en) { document.getElementById('console-compare-model-container')?.classList.toggle('hidden', !en); }

    function toggleConsoleTopToolbar(forceState) {
      const bar = document.getElementById('console-top-tools-bar');
      const btn = document.getElementById('console-top-tools-toggle-btn');
      const chevron = document.getElementById('console-top-tools-chevron');
      if (!bar) return;
      const willShow = (forceState !== undefined) ? !!forceState : bar.classList.contains('hidden');
      bar.classList.toggle('hidden', !willShow);
      if (chevron) {
        chevron.className = willShow ? 'fa-solid fa-chevron-up text-[9px] txt-muted' : 'fa-solid fa-chevron-down text-[9px] txt-muted';
      }
      if (btn) {
        btn.classList.toggle('bg-indigo-500/15', willShow);
        btn.classList.toggle('border-indigo-500/30', willShow);
      }
    }

    function toggleComposerOptionsIsland(forceState) {
      const island = document.getElementById('v2-composer-options-island');
      const btn = document.getElementById('console-options-toggle-btn');
      const chevron = document.getElementById('console-options-chevron');
      if (!island) return;
      const willShow = (forceState !== undefined) ? !!forceState : island.classList.contains('hidden');
      island.classList.toggle('hidden', !willShow);
      if (chevron) {
        chevron.className = willShow ? 'fa-solid fa-chevron-down text-[9px] txt-muted' : 'fa-solid fa-chevron-up text-[9px] txt-muted';
      }
      if (btn) {
        btn.classList.toggle('bg-indigo-500/15', willShow);
        btn.classList.toggle('border-indigo-500/30', willShow);
      }
    }

    let _stagedAttachmentsOpen = false;
    function toggleStagedAttachments(forceState) {
      const box = document.getElementById('console-staged-container');
      const chevron = document.getElementById('console-staged-badge-chevron');
      if (!box) return;
      _stagedAttachmentsOpen = (forceState !== undefined) ? !!forceState : !_stagedAttachmentsOpen;
      box.classList.toggle('hidden', !_stagedAttachmentsOpen);
      if (chevron) {
        chevron.className = _stagedAttachmentsOpen ? 'fa-solid fa-chevron-down text-[9px]' : 'fa-solid fa-chevron-up text-[9px]';
      }
    }

    function resetConsoleInputTextarea(el) {
      if (!el) el = document.getElementById('console-input-textarea');
      if (!el) return;
      el.value = '';
      window._taExp = false;
      el.style.height = '';
      const icon = document.getElementById('console-textarea-expand-icon');
      if (icon) icon.className = 'fa-solid fa-expand';
      if (typeof onConsoleInputTyping === 'function') onConsoleInputTyping();
    }

    function autoResizeTextarea(el) {
      if (!el || window._taExp) return;
      if (!el.value) {
        el.style.height = '';
        return;
      }
      el.style.height = 'auto';
      el.style.height = Math.min(Math.max(el.scrollHeight, 40), 240) + 'px';
    }

    function toggleTextareaExpand() {
      window._taExp = !window._taExp;
      const el = document.getElementById('console-input-textarea');
      const icon = document.getElementById('console-textarea-expand-icon');
      if (el) {
        el.style.height = window._taExp ? '260px' : '';
        if (!window._taExp) autoResizeTextarea(el);
      }
      if (icon) icon.className = window._taExp ? 'fa-solid fa-compress' : 'fa-solid fa-expand';
    }

    function toggleAttachMenu() { document.getElementById('console-attach-menu')?.classList.toggle('hidden'); }
    function toggleExportMenu() { document.getElementById('console-export-menu')?.classList.toggle('hidden'); }

    function closeConsoleUploadMenu() {
      document.getElementById('console-upload-menu')?.classList.add('hidden');
      const chev = document.getElementById('console-upload-menu-chevron');
      if (chev) chev.style.transform = '';
    }

    function toggleConsoleUploadMenu(ev) {
      if (ev) ev.stopPropagation();
      const menu = document.getElementById('console-upload-menu');
      if (!menu) return;
      const willOpen = menu.classList.contains('hidden');
      menu.classList.toggle('hidden', !willOpen);
      const chev = document.getElementById('console-upload-menu-chevron');
      if (chev) chev.style.transform = willOpen ? 'rotate(180deg)' : '';
    }

    document.addEventListener('click', (ev) => {
      const wrap = document.getElementById('console-upload-menu-wrap');
      if (wrap && !wrap.contains(ev.target)) {
        closeConsoleUploadMenu();
      }
    });

    function triggerLocalChatFilePicker() {
      const inp = document.getElementById('console-local-chat-file-input');
      if (inp) {
        inp.value = '';
        inp.click();
      }
    }

    async function handleLocalChatFileUpload(inputEl) {
      const file = inputEl?.files?.[0];
      if (!file) return;
      const btn = document.getElementById('console-upload-menu-btn');
      if (btn) btn.disabled = true;
      showV2Toast(`Uploading & parsing "${file.name}"...`);
      try {
        const text = await file.text();
        const r = await fetch('/api/console/aistudio/import', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            filename: file.name,
            file_content: text,
            use_system_prompt: true
          })
        });
        const ns = await r.json();
        if (ns.error) {
          alert('Import error: ' + ns.error);
          return;
        }
        currentConsoleSessionId = ns.session_id;
        currentConsoleSessionData = ns;
        await loadConsoleSessions(false);
        renderConsoleChat();
        if (typeof loadContextBreakdown === 'function') loadContextBreakdown(true);
        showV2Toast(`✓ Imported "${ns.title || file.name}" (${(ns.messages || []).length} messages)!`);
      } catch (e) {
        alert('Upload error: ' + e.message);
      } finally {
        if (inputEl) inputEl.value = '';
        if (btn) btn.disabled = false;
      }
    }

    async function initConsole() {
      refreshConsoleModelOptions();
      refreshConsoleMcpServers(false);
      updateConsoleMcpBadge();
      refreshConsoleMsSkills();
      updateConsoleMsSkillsBadge();
      syncThinkingOptions('console-model-select', 'console-thinking-select');
      syncThinkingOptions('console-compare-model-select', 'console-compare-thinking-select');
      syncWebSearchUI();
      updateV2OptionSummary();
      const aiToggle = document.getElementById('console-autoinject-toggle');
      if (aiToggle && !aiToggle.dataset.bound) {
        aiToggle.dataset.bound = '1';
        aiToggle.addEventListener('change', async (ev) => {
          if (!currentConsoleSessionId) return;
          const val = !!ev.target.checked;
          if (currentConsoleSessionData) currentConsoleSessionData.auto_inject = val;
          try {
            await fetch('/api/console/session/autoinject', {
              method: 'POST',
              headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({ session_id: currentConsoleSessionId, auto_inject: val })
            });
            if (typeof loadContextBreakdown === 'function') loadContextBreakdown(false);
          } catch(e) {}
        });
      }
      await loadConsoleSessions(true);
      initDragAndDrop();
      initClipboardImagePaste();
    }

    async function loadConsoleSessions(autoSelect = false) {
      try {
        const r = await fetch('/api/console/sessions');
        if (!r.ok) return;
        consoleSessions = await r.json();
        renderConsoleSessionsList();
        if (autoSelect && !currentConsoleSessionId && consoleSessions.length > 0) selectConsoleSession(consoleSessions[0].session_id);
      } catch(e) {}
    }
    function filterConsoleSessions(q) { consoleSessionSearchQuery = (q || '').toLowerCase(); renderConsoleSessionsList(); }

    function renderConsoleSessionsList() {
      const el = document.getElementById('console-sessions-list');
      if (!el) return;
      const list = consoleSessionSearchQuery ? consoleSessions.filter(s => (s.title||'').toLowerCase().includes(consoleSessionSearchQuery)) : consoleSessions;
      if (!list.length) { el.innerHTML = `<div class="text-xs txt-muted text-center p-4">${tr('Nincs csevegés.','No chats.')}</div>`; return; }
      el.innerHTML = list.map(s => {
        const sel = s.session_id === currentConsoleSessionId;
        const hasErr = s.has_error || (s.error_count > 0);
        const runBadge = s.async_running ? `<span class="px-1.5 py-0.5 rounded-full bg-indigo-500/15 text-indigo-500 text-[9px] font-bold flex items-center gap-1 flex-shrink-0"><span class="w-1.5 h-1.5 rounded-full bg-indigo-500 animate-ping"></span>${tr('Fut','Run')}</span>` : '';
        const errBadge = hasErr ? `<span class="px-1.5 py-0.5 rounded-full bg-rose-500/15 text-rose-500 text-[9px] font-bold flex-shrink-0" title="${escapeHtml(s.last_error || tr('Hiba történt a csevegésben','Error in conversation'))}">⚠️ ${tr('Hiba','Error')}</span>` : '';
        const attBadge = (s.attachment_count > 0) ? `<span class="px-1.5 py-0.2 rounded-full bg-teal-500/15 text-teal-600 dark:text-teal-400 font-mono text-[9px] font-bold flex items-center gap-0.5 flex-shrink-0" title="${s.attachment_count} ${tr('csatolmány','attachments')} (${(s.attachment_tokens||0).toLocaleString()} tok)"><i class="fa-solid fa-paperclip text-[8px]"></i>${s.attachment_count}</span>` : '';
        return `<div onclick="selectConsoleSession('${escapeHtml(s.session_id)}')" class="group px-3 py-2 rounded-2xl border cursor-pointer transition-all flex items-center justify-between gap-2 ${sel ? 'border-indigo-500 bg-indigo-500/10' : 'border-transparent hover:bg-muted'}"><div class="min-w-0 flex-1"><div class="flex items-center gap-1.5"><div class="text-xs font-semibold txt-main truncate">${escapeHtml(s.title||tr('Új beszélgetés','New conversation'))}</div>${runBadge}${errBadge}${attBadge}</div><div class="text-[10px] txt-muted flex items-center gap-1.5 mt-0.5"><span>${s.message_count||0} ${tr('üzenet','messages')}</span><span>•</span><span class="font-mono text-teal-600 dark:text-teal-400">${(s.total_tokens||0).toLocaleString()} tok</span></div></div><button type="button" onclick="event.stopPropagation(); deleteConsoleSession('${escapeHtml(s.session_id)}')" class="opacity-0 group-hover:opacity-100 txt-muted hover:text-rose-500 text-xs cursor-pointer p-1" title="${tr('Beszélgetés törlése','Delete conversation')}"><i class="fa-solid fa-trash"></i></button></div>`;
      }).join('');
    }

    async function selectConsoleSession(sid) {
      currentConsoleSessionId = sid;
      consoleDiagBannerMode = 'auto';
      renderConsoleSessionsList();
      stagedAttachments = [];
      stagedArtifacts = [];
      _stagedArtifactsOpen = false;
      stagedReferencedSessions = [];
      renderStagedAttachments();
      renderStagedArtifacts();
      if (typeof renderConsoleLiveActivity === 'function') renderConsoleLiveActivity();
      const r = await fetch(`/api/console/session?id=${encodeURIComponent(sid)}&_ts=${Date.now()}`, { cache: 'no-store' });
      if (!r.ok || currentConsoleSessionId !== sid) return;
      currentConsoleSessionData = await r.json();
      const aiChk = document.getElementById('console-autoinject-toggle');
      if (aiChk) {
        aiChk.checked = (currentConsoleSessionData.auto_inject !== undefined) ? !!currentConsoleSessionData.auto_inject : false;
      }
      renderConsoleChat();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(true);
      if (typeof renderTimelineDrawer === 'function') renderTimelineDrawer();
      const savedDraft = localStorage.getItem('console_draft_' + sid);
      const inp = document.getElementById('console-input-textarea');
      if (savedDraft) {
        const msgs = Array.isArray(currentConsoleSessionData?.messages) ? currentConsoleSessionData.messages : [];
        let lastUserText = '';
        for (let i = msgs.length - 1; i >= 0; i--) {
          if (msgs[i] && msgs[i].role === 'user') {
            lastUserText = String(msgs[i].text || msgs[i].content || '').trim();
            break;
          }
        }
        if (lastUserText && lastUserText === savedDraft.trim()) {
          localStorage.removeItem('console_draft_' + sid);
          if (inp) resetConsoleInputTextarea(inp);
        } else if (inp && !inp.value) {
          inp.value = savedDraft;
          autoResizeTextarea(inp);
        }
      } else if (inp) {
        resetConsoleInputTextarea(inp);
      }
      if (currentConsoleSessionData.async_running && currentConsoleSessionData.swarm_session_id) {
        activeAsyncSwarmTargets.set(sid, { swSessionId: currentConsoleSessionData.swarm_session_id, lastProbeAt: 0 });
        startConsoleLivePolling(sid, { mode: currentConsoleSessionData.execution_mode || 'swarm' });
      } else {
        activeAsyncSwarmTargets.delete(sid);
        if (!isSessionSending(sid)) {
          document.getElementById('console-loading-indicator')?.classList.add('hidden');
        }
      }
      document.getElementById('console-steering-bar')?.classList.toggle('hidden', !(isSessionSending(sid) && inp?.value.trim()));
      if (typeof renderConsoleLiveActivity === 'function') renderConsoleLiveActivity();
      if (typeof refreshMetaCopilotLiveUI === 'function') refreshMetaCopilotLiveUI();
      if (typeof renderMetaCopilotFeed === 'function') renderMetaCopilotFeed();
      if (typeof loadContextBreakdown === 'function') loadContextBreakdown(false);
      if (typeof refreshLiveTokenEstimateFromServer === 'function') refreshLiveTokenEstimateFromServer();
    }

    async function createNewConsoleSession() {
      stagedAttachments = [];
      stagedArtifacts = [];
      _stagedArtifactsOpen = false;
      stagedReferencedSessions = [];
      renderStagedAttachments();
      renderStagedArtifacts();
      resetConsoleInputTextarea();
      const m = document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      const r = await fetch('/api/console/session/new', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ model: m, title: tr('Új beszélgetés','New conversation') }) });
      if (!r.ok) return;
      const ns = await r.json();
      await loadConsoleSessions(false);
      selectConsoleSession(ns.session_id);
    }

    async function deleteConsoleSession(sid) {
      if (!confirm(tr('Törlöd ezt a beszélgetést?','Delete this conversation?'))) return;
      stagedAttachments = [];
      stagedArtifacts = [];
      _stagedArtifactsOpen = false;
      stagedReferencedSessions = [];
      renderStagedAttachments();
      renderStagedArtifacts();
      await fetch('/api/console/session/delete', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ id: sid }) });
      if (currentConsoleSessionId === sid) { currentConsoleSessionId = null; currentConsoleSessionData = null; }
      await loadConsoleSessions(false);
      if (!currentConsoleSessionId && consoleSessions.length > 0) await selectConsoleSession(consoleSessions[0].session_id);
      else renderConsoleChat();
    }

    async function renameActiveConsoleSession() {
      if (!currentConsoleSessionId) return;
      const nt = prompt(tr('Új cím:','New title:'), currentConsoleSessionData?.title || tr('Csevegés','Chat'));
      if (!nt || !nt.trim()) return;
      const r = await fetch('/api/console/session/rename', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ session_id: currentConsoleSessionId, title: nt.trim() }) });
      if (r.ok) { currentConsoleSessionData = await r.json(); renderConsoleChat(); loadConsoleSessions(false); }
    }

    async function reloadCurrentImportedSession() {
      if (!currentConsoleSessionId) return;
      const btn = document.getElementById('console-reload-imported-btn');
      const icon = document.getElementById('console-reload-icon');
      if (icon) icon.classList.add('fa-spin');
      if (btn) btn.disabled = true;
      try {
        const res = await fetch('/api/console/session/reload', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: currentConsoleSessionId })
        });
        const data = await res.json();
        if (!data.success) {
          showV2Toast(data.error || tr('Hiba történt a frissítés során', 'Failed to reload session'));
          return;
        }
        // Azonnali in-place élő UI frissítés a legfrissebb session adatokkal (nem kell átváltani másik chatre!):
        if (data.session) {
          currentConsoleSessionData = data.session;
          renderConsoleChat(true);
          if (typeof renderConsoleLiveActivity === 'function') renderConsoleLiveActivity();
          if (typeof refreshMetaCopilotLiveUI === 'function') refreshMetaCopilotLiveUI();
          if (typeof loadContextBreakdown === 'function') loadContextBreakdown(false);
        }
        await loadConsoleSessions(false);
        showV2Toast(data.message || tr('Csevegés sikeresen frissítve a legfrissebb forrásból', 'Session successfully reloaded from source'));
      } catch (err) {
        console.error('Reload error:', err);
        showV2Toast(tr('Hálózati hiba a csevegés frissítésekor: ', 'Network error during reload: ') + err.message);
      } finally {
        if (icon) icon.classList.remove('fa-spin');
        if (btn) btn.disabled = false;
      }
    }

    let timelineCompactMode = true;

    function toggleTimelineMode() {
      timelineCompactMode = !timelineCompactMode;
      const sb = document.getElementById('console-timeline-sidebar');
      const ctrlExp = document.getElementById('timeline-controls-expanded');
      const icon = document.getElementById('timeline-mode-toggle-icon');
      const lbl = document.getElementById('timeline-mode-toggle-label');
      if (sb) {
        if (timelineCompactMode) {
          sb.classList.remove('w-80', 'lg:w-96');
          sb.classList.add('w-56', 'lg:w-64');
        } else {
          sb.classList.remove('w-56', 'lg:w-64');
          sb.classList.add('w-80', 'lg:w-96');
        }
      }
      if (ctrlExp) ctrlExp.classList.toggle('hidden', timelineCompactMode);
      if (icon) icon.className = timelineCompactMode ? 'fa-solid fa-up-right-and-down-left-from-center' : 'fa-solid fa-down-left-and-up-right-to-center';
      if (lbl) lbl.innerText = timelineCompactMode ? 'Expand' : 'Compact';
      renderTimelineDrawer();
    }

    function toggleTimelineDrawer() {
      const sb = document.getElementById('console-timeline-sidebar');
      const btn = document.getElementById('console-timeline-toggle-btn');
      if (!sb) return;
      const willBeOpen = sb.classList.contains('hidden');
      sb.classList.toggle('hidden');
      if (btn) {
        if (willBeOpen) {
          btn.classList.add('bg-indigo-500/20', 'border-indigo-500/40', 'text-indigo-600', 'dark:text-indigo-400');
          btn.classList.remove('bg-muted', 'txt-sec');
        } else {
          btn.classList.remove('bg-indigo-500/20', 'border-indigo-500/40', 'text-indigo-600', 'dark:text-indigo-400');
          btn.classList.add('bg-muted', 'txt-sec');
        }
      }
      if (willBeOpen) renderTimelineDrawer();
    }

    function extractMarkdownHeadings(rawMd) {
      if (!rawMd) return [];
      const lines = rawMd.split('\n');
      let inCode = false;
      const out = [];
      let idx = 0;
      for (const line of lines) {
        if (/^\s*```/.test(line)) { inCode = !inCode; continue; }
        if (inCode) continue;
        const m = line.match(/^(#{1,4})\s+(.+)$/);
        if (m) {
          out.push({ index: idx, level: m[1].length, title: m[2].replace(/[#*_`]/g, '').trim() });
          idx++;
        }
      }
      return out;
    }

    function scrollToMessageHeading(msgId, headingIdx) {
      window._expandedMessages = window._expandedMessages || new Set();
      if (!window._expandedMessages.has(msgId)) {
        toggleMessageExpand(msgId);
      }
      const card = document.getElementById('cmsg-' + msgId);
      if (!card) return;
      const headings = card.querySelectorAll('.v2-markdown h1, .v2-markdown h2, .v2-markdown h3, .v2-markdown h4');
      const target = headings[headingIdx];
      if (!target) { scrollToConsoleMessage(msgId); return; }
      if (target.classList.contains('v2-sec-hidden')) {
        headings.forEach(h => {
          if (h.dataset.collapsed === 'true') toggleMarkdownSection(h);
        });
      }
      target.scrollIntoView({ behavior: 'smooth', block: 'center' });
      target.classList.add('ring-2', 'ring-indigo-500');
      setTimeout(() => target.classList.remove('ring-2', 'ring-indigo-500'), 2000);
    }

    function scrollToConsoleMessage(msgId) {
      const el = document.getElementById('cmsg-' + msgId);
      if (!el) return;
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
      el.classList.add('ring-2', 'ring-indigo-500', 'rounded-2xl');
      setTimeout(() => el.classList.remove('ring-2', 'ring-indigo-500', 'rounded-2xl'), 2200);
    }

    async function deleteAttachmentFromMessage(msgId, filePath, isDrive, driveId, chunkIdx) {
      if (!confirm(tr('Biztosan törlöd ezt a csatolmányt a csevegésből?','Delete this attachment from chat?'))) return;
      if (!currentConsoleSessionId) return;
      const action = isDrive ? 'remove_drive_attachment' : 'remove_attachment';
      const payload = {
        session_id: currentConsoleSessionId,
        action: action,
        message_id: msgId,
        file_path: filePath,
        drive_id: driveId,
        chunk_idx: chunkIdx
      };
      try {
        const r = await fetch('/api/console/session/context_prune', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        if (r.ok) {
          currentConsoleSessionData = await r.json();
          renderConsoleChat();
          renderTimelineDrawer();
          loadConsoleSessions(false);
          loadContextBreakdown(false);
        }
      } catch(e) {
        console.error('Hiba a csatolmány törlésekor:', e);
      }
    }

    async function autoGenerateActiveSessionTitle(btn) {
      if (!currentConsoleSessionId) return;
      const icon = btn?.querySelector('i');
      if (icon) icon.className = 'fa-solid fa-spinner fa-spin';
      if (btn) btn.disabled = true;
      try {
        const r = await fetch('/api/console/session/generate_title', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: currentConsoleSessionId })
        });
        if (r.ok) {
          const data = await r.json();
          if (data && data.title) {
            currentConsoleSessionData = data;
            const titleEl = document.getElementById('console-chat-title-text');
            if (titleEl) titleEl.innerText = data.title;
            loadConsoleSessions(false);
          }
        }
      } catch(e) {
        console.error('Hiba a címgeneráláskor:', e);
      } finally {
        if (icon) icon.className = 'fa-solid fa-wand-magic-sparkles';
        if (btn) btn.disabled = false;
      }
    }

    function renderTimelineDrawer() {
      const el = document.getElementById('console-timeline-items');
      if (!el) return;
      if (!currentConsoleSessionData || !currentConsoleSessionData.messages || !currentConsoleSessionData.messages.length) {
        el.innerHTML = `<div class="p-6 text-center text-xs txt-muted space-y-2"><i class="fa-solid fa-timeline text-2xl opacity-40 block mb-1"></i><span>${tr('Ebben a beszélgetésben még nincsenek üzenetek.','No messages in this chat yet.')}</span></div>`;
        const statTurnsEl = document.getElementById('tl-stat-turns');
        if (statTurnsEl) statTurnsEl.innerText = `0 ${tr('fordulat','turns')}`;
        const statTokEl = document.getElementById('tl-stat-tokens');
        if (statTokEl) statTokEl.innerText = '0 tok';
        const statAttEl = document.getElementById('tl-stat-atts');
        if (statAttEl) statAttEl.classList.add('hidden');
        const cntEl = document.getElementById('timeline-item-count');
        if (cntEl) cntEl.innerText = '0 db';
        return;
      }

      const allMsgs = currentConsoleSessionData.messages || [];
      const bmOnly = document.getElementById('timeline-bookmarks-only')?.checked;
      const attOnly = document.getElementById('timeline-attachments-only')?.checked;
      const q = (document.getElementById('timeline-search-input')?.value || '').toLowerCase().trim();

      // Stats bar calculation
      let totalAttCount = 0;
      let totalAttTokens = 0;
      allMsgs.forEach(m => {
        const atts = m.attachment_details || [];
        totalAttCount += atts.length;
        atts.forEach(a => totalAttTokens += (a.tokens || 0));
      });

      const statTurnsEl = document.getElementById('tl-stat-turns');
      if (statTurnsEl) statTurnsEl.innerText = `${allMsgs.length} ${tr('fordulat','turns')}`;
      const statTokEl = document.getElementById('tl-stat-tokens');
      const totalTok = currentConsoleSessionData.aggregated_stats?.total_tokens || 0;
      if (statTokEl) statTokEl.innerText = `${totalTok.toLocaleString()} tok`;
      const statAttEl = document.getElementById('tl-stat-atts');
      if (statAttEl) {
        if (totalAttCount > 0) {
          statAttEl.classList.remove('hidden');
          statAttEl.innerText = `📎 ${totalAttCount} csat. (${totalAttTokens.toLocaleString()} tok)`;
          statAttEl.title = `${totalAttCount} ${tr('csatolmány', 'attachments')} • ~${totalAttTokens.toLocaleString()} ${tr('token', 'tokens')}`;
        } else {
          statAttEl.classList.add('hidden');
        }
      }

      const filtered = allMsgs.map((m, idx) => ({ msg: m, originalIndex: idx })).filter(({ msg }) => {
        if (bmOnly && !msg.bookmarked) return false;
        const atts = msg.attachment_details || [];
        if (attOnly && atts.length === 0) return false;
        if (q) {
          const txt = (msg.text || msg.answer_text || '').toLowerCase();
          const thought = (msg.thought_text || '').toLowerCase();
          const attNames = atts.map(a => (a.name || '').toLowerCase()).join(' ');
          if (!txt.includes(q) && !thought.includes(q) && !attNames.includes(q)) return false;
        }
        return true;
      });

      const cntEl = document.getElementById('timeline-item-count');
      if (cntEl) cntEl.innerText = `${filtered.length} / ${allMsgs.length}`;

      if (!filtered.length) {
        el.innerHTML = `<div class="p-6 text-center text-xs txt-muted space-y-1"><i class="fa-solid fa-filter text-xl opacity-40 block mb-1"></i><span>${tr('Nincs a szűrésnek megfelelő üzenet.','No messages match the filter.')}</span></div>`;
        return;
      }

      el.innerHTML = filtered.map(({ msg: m, originalIndex: idx }) => {
        const isUser = m.role === 'user';
        if (timelineCompactMode) {
          const rawContent = isUser ? (m.text || '') : (m.answer_text || m.text || '');
          let shortPreview = rawContent.replace(/```[a-zA-Z]*\n[\s\S]*?\n```/g, '[code]').replace(/[#*_`>]/g, '').replace(/\s+/g, ' ').trim();
          if (shortPreview.length > 52) shortPreview = shortPreview.slice(0, 49) + '...';
          if (!shortPreview) shortPreview = isUser ? 'User message' : 'AI response';
          const tokVal = isUser ? (m.approx_tokens || Math.round((m.text || '').length / 3.8)) : (m.tokens?.total || m.approx_tokens || 0);
          return `
            <div onclick="scrollToConsoleMessage('${m.id}')" class="px-2.5 py-2 rounded-xl bg-island border brd-soft hover:border-indigo-500/50 hover:bg-muted/25 transition-all cursor-pointer space-y-1">
              <div class="flex items-center justify-between gap-1 text-[10px]">
                <span class="font-mono font-bold ${isUser ? 'text-indigo-500' : 'text-purple-500'}">#${idx + 1} ${isUser ? '👤' : '🤖'}</span>
                <div class="flex items-center gap-1">
                  ${m.bookmarked ? '<i class="fa-solid fa-star text-amber-500 text-[9px]"></i>' : ''}
                  <span class="font-mono txt-muted">${tokVal.toLocaleString()}t</span>
                </div>
              </div>
              <div class="text-[11px] txt-main truncate">${escapeHtml(shortPreview)}</div>
            </div>
          `;
        }

        const roleBadge = isUser
          ? `<span class="px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-500 font-semibold text-[10px] flex items-center gap-1">👤 ${tr('User','User')}</span>`
          : `<span class="px-2 py-0.5 rounded-full bg-purple-500/15 text-purple-600 dark:text-purple-400 font-mono font-bold text-[10px] flex items-center gap-1">🤖 ${escapeHtml(m.model || 'Gemini')}</span>`;

        // Token display
        let tokBadge = '';
        let tokBreakdown = '';
        if (isUser) {
          const userTok = m.approx_tokens || Math.round((m.text || '').length / 3.8);
          tokBadge = `<span class="px-2 py-0.5 rounded-full bg-island border brd-soft font-mono font-semibold text-indigo-500 text-[10px]"><i class="fa-solid fa-pen-nib text-[9px] mr-1"></i>~${userTok.toLocaleString()} tok</span>`;
        } else {
          const mTotal = m.tokens?.total || m.approx_tokens || 0;
          tokBadge = `<span class="px-2 py-0.5 rounded-full bg-island border brd-soft font-mono font-semibold text-teal-600 dark:text-teal-400 text-[10px]"><i class="fa-solid fa-microchip text-[9px] mr-1"></i>${mTotal.toLocaleString()} tok</span>`;
          if (m.tokens && (m.tokens.prompt || m.tokens.candidate)) {
            tokBreakdown = `<div class="text-[9px] txt-muted font-mono flex items-center gap-1.5"><span>In: ${m.tokens.prompt || 0}</span><span>•</span><span>Out: ${m.tokens.candidate || 0}</span>${m.tokens.thoughts ? `<span>•</span><span>Th: ${m.tokens.thoughts}</span>` : ''}${m.cost_usd ? `<span>•</span><span>$${Number(m.cost_usd).toFixed(4)}</span>` : ''}</div>`;
          }
        }

        // Preview snippet
        let rawContent = isUser ? (m.text || '') : (m.answer_text || m.text || '');
        let cleanPreview = rawContent.replace(/```[a-zA-Z]*\n[\s\S]*?\n```/g, tr('[kódblokk]', '[code block]')).replace(/[#*_`>]/g, '').trim();
        if (cleanPreview.length > 150) cleanPreview = cleanPreview.slice(0, 147) + '...';
        if (!cleanPreview) cleanPreview = `<span class="italic txt-muted">${tr('Nincs szöveges tartalom','No text content')}</span>`;

        // Attachments
        const atts = m.attachment_details || [];
        let attsHtml = '';
        if (atts.length > 0) {
          const totalAttTok = atts.reduce((acc, a) => acc + (a.tokens || 0), 0);
          attsHtml = `
            <div class="pt-2 border-t brd-soft space-y-1.5" onclick="event.stopPropagation()">
              <div class="text-[10px] font-bold text-amber-500 uppercase tracking-wider flex items-center justify-between">
                <span class="flex items-center gap-1"><i class="fa-solid fa-paperclip"></i> ${tr('Csatolmányok','Attachments')} (${atts.length})</span>
                <span class="font-mono text-teal-600 dark:text-teal-400">~${totalAttTok.toLocaleString()} tok</span>
              </div>
              <div class="space-y-1">
                ${atts.map(a => {
                  const isImg = /\.(png|jpe?g|webp|gif)$/i.test(a.name);
                  const isPdf = /\.pdf$/i.test(a.name);
                  const isDoc = /\.(docx?|odt)$/i.test(a.name);
                  const isXls = /\.(xlsx?|csv)$/i.test(a.name);
                  const fileIcon = isImg ? 'fa-regular fa-image text-purple-400' : isPdf ? 'fa-regular fa-file-pdf text-rose-400' : isDoc ? 'fa-regular fa-file-word text-blue-400' : isXls ? 'fa-regular fa-file-excel text-emerald-400' : 'fa-regular fa-file-lines text-indigo-400';
                  return `
                    <div class="flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-xl bg-island-soft border brd-soft text-xs hover:border-indigo-500/30 transition-all">
                      <div class="flex items-center gap-2 min-w-0">
                        <i class="fa-solid ${fileIcon} text-xs flex-shrink-0"></i>
                        <div class="min-w-0">
                          <div class="font-medium txt-main truncate text-[11px]" title="${escapeHtml(a.name)}">${escapeHtml(a.name)}</div>
                          <div class="text-[9px] txt-muted font-mono flex items-center gap-1.5">
                            <span class="text-teal-600 dark:text-teal-400 font-semibold">~${(a.tokens || 0).toLocaleString()} tok</span>
                            ${a.size_kb ? `<span>•</span><span>${a.size_kb} KB</span>` : ''}
                          </div>
                        </div>
                      </div>
                      <button type="button" onclick="deleteAttachmentFromMessage('${m.id}', '${escapeHtml(a.path)}', ${a.is_drive}, '${escapeHtml(a.drive_id || '')}', ${a.chunk_idx ?? 'null'})" class="w-6 h-6 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-500 flex items-center justify-center cursor-pointer transition-all flex-shrink-0" title="${tr('Csatolmány törlése ebből az üzenetből','Remove attachment from this message')}">
                        <i class="fa-solid fa-trash-can text-[10px]"></i>
                      </button>
                    </div>
                  `;
                }).join('')}
              </div>
            </div>
          `;
        }

        // AI Artifacts in Timeline Drawer
        let tlArtifactsHtml = '';
        if (!isUser && typeof extractArtifactsFromMessage === 'function') {
          const msgArts = extractArtifactsFromMessage(m, idx + 1, new Set());
          if (msgArts.length > 0) {
            msgArts.forEach(a => {
              window._timelineArtifactsById = window._timelineArtifactsById || {};
              window._timelineArtifactsById[a.id] = a;
            });
            tlArtifactsHtml = `
              <div class="pt-2 border-t brd-soft space-y-1.5" onclick="event.stopPropagation()">
                <div class="text-[10px] font-bold text-purple-500 uppercase tracking-wider flex items-center justify-between">
                  <span class="flex items-center gap-1"><i class="fa-solid fa-cubes"></i> ${tr('AI Artifactok','AI Artifacts')} (${msgArts.length})</span>
                </div>
                <div class="space-y-1">
                  ${msgArts.map(a => `
                    <div class="flex items-center justify-between gap-1.5 px-2.5 py-1.5 rounded-xl bg-island-soft border brd-soft text-xs hover:border-purple-500/40 transition-all ${a.excluded ? 'opacity-50' : ''}">
                      <div onclick="openArtifactPreviewById('${escapeHtml(a.id)}')" class="flex items-center gap-2 min-w-0 flex-1 cursor-pointer group" title="${tr('Artifact megtekintése','Preview artifact')}">
                        <i class="fa-solid fa-file-code text-purple-500 text-xs flex-shrink-0"></i>
                        <div class="min-w-0">
                          <div class="font-medium font-mono txt-main group-hover:text-purple-500 truncate text-[11px]" title="${escapeHtml(a.name)}">${escapeHtml(a.name)}</div>
                          <div class="text-[9px] txt-muted font-mono">${escapeHtml(a.lang || 'text')} • ${a.lines} ${tr('sor','lines')} • ${a.size_kb} KB${a.excluded ? ` • <span class="text-rose-500 font-bold">${tr('KIZÁRVA','EXCLUDED')}</span>` : ''}</div>
                        </div>
                      </div>
                      <div class="flex items-center gap-1 flex-shrink-0">
                        <button type="button" onclick="downloadArtifactById('${escapeHtml(a.id)}')" class="w-6 h-6 rounded-lg bg-indigo-500/10 hover:bg-indigo-500/20 text-indigo-500 flex items-center justify-center cursor-pointer transition-all" title="${tr('Artifact mentése (letöltés)','Save / Download artifact')}">
                          <i class="fa-solid fa-download text-[10px]"></i>
                        </button>
                        <button type="button" onclick="pruneToggleArtifactExclude('${escapeHtml(a.msg_id)}', ${a.block_idx}, ${!a.excluded})" class="w-6 h-6 rounded-lg ${a.excluded ? 'bg-teal-500/15 text-teal-600' : 'bg-amber-500/10 text-amber-600'} hover:opacity-80 flex items-center justify-center cursor-pointer transition-all" title="${a.excluded ? tr('Artifact visszavétele a kontextusba','Include artifact in context') : tr('Artifact kizárása a kontextusból','Exclude artifact from context')}">
                          <i class="fa-solid ${a.excluded ? 'fa-eye' : 'fa-eye-slash'} text-[10px]"></i>
                        </button>
                        <button type="button" onclick="pruneDeleteArtifact('${escapeHtml(a.msg_id)}', ${a.block_idx}, '${escapeHtml(a.name)}')" class="w-6 h-6 rounded-lg bg-rose-500/10 hover:bg-rose-500/20 text-rose-500 flex items-center justify-center cursor-pointer transition-all" title="${tr('Artifact végleges törlése','Delete artifact permanently')}">
                          <i class="fa-solid fa-trash-can text-[10px]"></i>
                        </button>
                      </div>
                    </div>
                  `).join('')}
                </div>
              </div>
            `;
          }
        }

        const expandedActionsHtml = isUser ? `
          <div class="flex flex-wrap items-center gap-1 pt-1.5 border-t brd-soft text-[10px]" onclick="event.stopPropagation()">
            <button type="button" onclick="editConsoleUserMessage('${m.id}')" class="px-2 py-0.5 rounded-lg bg-muted hover:bg-indigo-500/15 txt-sec hover:text-indigo-500 cursor-pointer" title="Edit &amp; Rewrite"><i class="fa-solid fa-pen"></i> Edit</button>
            <button type="button" onclick="branchConsoleSession('${m.id}')" class="px-2 py-0.5 rounded-lg bg-muted hover:bg-indigo-500/15 txt-sec hover:text-indigo-500 cursor-pointer" title="Fork / Branch"><i class="fa-solid fa-code-branch"></i> Fork</button>
            <button type="button" onclick="openSingleMessageCompactModal('${m.id}')" class="px-2 py-0.5 rounded-lg bg-muted hover:bg-emerald-500/15 txt-sec hover:text-emerald-500 cursor-pointer" title="Compress message"><i class="fa-solid fa-compress"></i> Compact</button>
          </div>
        ` : `
          <div class="flex flex-wrap items-center gap-1 pt-1.5 border-t brd-soft text-[10px]" onclick="event.stopPropagation()">
            <button type="button" onclick="copyFullMessage('${m.id}', 'md', this)" class="px-1.5 py-0.5 rounded-lg bg-muted txt-sec hover:txt-main cursor-pointer font-mono" title="Copy Markdown">MD</button>
            <button type="button" onclick="copyFullMessage('${m.id}', 'text', this)" class="px-1.5 py-0.5 rounded-lg bg-muted txt-sec hover:txt-main cursor-pointer" title="Copy Text">Text</button>
            <button type="button" onclick="pinMessageToKnowledge('${m.id}', this)" class="w-6 h-6 rounded-lg bg-muted txt-sec hover:text-indigo-500 cursor-pointer" title="Pin to knowledge"><i class="fa-solid fa-thumbtack"></i></button>
            <button type="button" onclick="openCompareRegenerateModal('${m.id}')" class="w-6 h-6 rounded-lg bg-muted txt-sec hover:text-teal-500 cursor-pointer" title="Compare with another model"><i class="fa-solid fa-scale-balanced"></i></button>
            <button type="button" onclick="regenerateConsoleMessage('${m.id}')" class="w-6 h-6 rounded-lg bg-muted txt-sec hover:text-indigo-500 cursor-pointer" title="Rewrite / Regenerate"><i class="fa-solid fa-rotate-right"></i></button>
            <button type="button" onclick="branchConsoleSession('${m.id}')" class="w-6 h-6 rounded-lg bg-muted txt-sec hover:text-indigo-500 cursor-pointer" title="Fork / Branch"><i class="fa-solid fa-code-branch"></i></button>
            <button type="button" onclick="openSingleMessageCompactModal('${m.id}')" class="w-6 h-6 rounded-lg bg-muted txt-sec hover:text-emerald-500 cursor-pointer" title="Compress message"><i class="fa-solid fa-compress"></i></button>
          </div>
        `;

        return `
          <div onclick="scrollToConsoleMessage('${m.id}')" class="p-3 rounded-2xl bg-island border brd-soft hover:border-indigo-500/50 hover:bg-muted/15 transition-all cursor-pointer space-y-2 group shadow-xs">
            <div class="flex items-center justify-between gap-1.5">
              <div class="flex items-center gap-1.5 min-w-0">
                ${roleBadge}
                <span class="font-mono text-[10px] txt-muted">#${idx + 1}</span>
                <span class="text-[10px] txt-muted truncate">${escapeHtml(m.timestamp ? m.timestamp.split(' ')[1] || m.timestamp : '')}</span>
              </div>
              <div class="flex items-center gap-1 flex-shrink-0" onclick="event.stopPropagation()">
                <button type="button" onclick="toggleBookmarkMessage('${m.id}')" class="w-6 h-6 rounded-lg hover:bg-muted flex items-center justify-center cursor-pointer transition-all ${m.bookmarked ? 'text-amber-500' : 'txt-muted hover:text-amber-400'}" title="${tr('Könyvjelző','Bookmark')}">
                  <i class="fa-${m.bookmarked ? 'solid' : 'regular'} fa-star text-[11px]"></i>
                </button>
                <button type="button" onclick="deleteConsoleMessage('${m.id}')" class="w-6 h-6 rounded-lg hover:bg-rose-500/15 text-slate-400 hover:text-rose-500 flex items-center justify-center cursor-pointer transition-all" title="${tr('Üzenet törlése','Delete message')}">
                  <i class="fa-solid fa-trash-can text-[10px]"></i>
                </button>
              </div>
            </div>

            <div class="flex flex-wrap items-center justify-between gap-1">
              ${tokBadge}
              ${tokBreakdown}
            </div>

            <div class="text-xs txt-main leading-relaxed line-clamp-3 bg-muted/30 p-2 rounded-xl border brd-soft font-normal">
              ${cleanPreview}
            </div>

            ${!isUser ? (() => {
              const hs = extractMarkdownHeadings(rawContent);
              if (!hs.length) return '';
              return `<div class="flex flex-wrap gap-1 pt-1" onclick="event.stopPropagation()">${hs.slice(0, 10).map(h => `<button type="button" onclick="scrollToMessageHeading('${m.id}', ${h.index})" class="px-1.5 py-0.5 rounded-md bg-muted/70 hover:bg-indigo-500/15 text-[10px] txt-sec hover:text-indigo-500 truncate max-w-[140px] cursor-pointer border brd-soft" title="${escapeHtml(h.title)}">${'#'.repeat(h.level)} ${escapeHtml(h.title)}</button>`).join('')}</div>`;
            })() : ''}

            ${expandedActionsHtml}
            ${attsHtml}
            ${tlArtifactsHtml}
          </div>
        `;
      }).join('');
    }

    async function toggleBookmarkMessage(msgId) {
      if (!currentConsoleSessionData || !currentConsoleSessionId) return;
      const msg = (currentConsoleSessionData.messages || []).find(m => m.id === msgId);
      if (!msg) return;
      msg.bookmarked = !msg.bookmarked;
      renderTimelineDrawer(); renderConsoleChat(false);
      await fetch('/api/console/message/bookmark', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ session_id: currentConsoleSessionId, message_id: msgId, bookmarked: msg.bookmarked }) });
    }

    let consoleDiagBannerMode = 'auto'; // 'auto' | 'open' | 'collapsed'
    let lastRenderedConsoleDiags = [];

    function _getDismissedDiagsKey(sid) {
      return 'console_dismissed_diags_' + (sid || 'default');
    }

    function _getDismissedDiagsSet(sid) {
      try {
        const raw = localStorage.getItem(_getDismissedDiagsKey(sid));
        const arr = raw ? JSON.parse(raw) : [];
        return new Set(Array.isArray(arr) ? arr : []);
      } catch (e) {
        return new Set();
      }
    }

    function _saveDismissedDiagsSet(sid, setObj) {
      try {
        localStorage.setItem(_getDismissedDiagsKey(sid), JSON.stringify(Array.from(setObj).slice(-100)));
      } catch (e) {}
    }

    function _clearDismissedMsgDiag(sid, msgId) {
      if (!sid || !msgId) return;
      const setObj = _getDismissedDiagsSet(sid);
      setObj.delete(msgId);
      setObj.delete('diag_msg_' + msgId);
      _saveDismissedDiagsSet(sid, setObj);
    }

    function toggleConsoleDiagnostics() {
      const banner = document.getElementById('console-diagnostics-banner');
      const isVisible = banner && !banner.classList.contains('hidden');
      consoleDiagBannerMode = isVisible ? 'collapsed' : 'open';
      renderConsoleDiagnostics(currentConsoleSessionData, true);
    }

    function _classifyConsoleMessageError(m) {
      if (!m || m.role !== 'model') return null;
      const rawAns = String(m.answer_text || '');
      const ans = rawAns.trim();
      const th = String(m.thought_text || '').trim();
      const err = m.error ? String(m.error).trim() : '';

      const isSwarmInterrupt = /^⚠️\s*(?:\*\*)?(?:A Swarm futás|Swarm futás|Hiba történt)/i.test(ans);
      const isDirectApiError = /^Hiba történt(?:\s+a\s+hívás\s+során|\s+a\s+modell|\s*:)/i.test(ans);
      const isPlaceholderInterrupt = ans === '*[A modell elmentette a belső gondolatmenetét, de a szöveges válasz generálása megszakadt.]*'
        || /^\*\[[^\]]*(?:megszakadt|interrupted)[^\]]*\]\*$/i.test(ans);
      const isManualStop = /^A hívást a felhasználó .*manuálisan leállította/i.test(ans);
      const isEmptyThoughtInterrupt = !ans && th.includes('Megszak');

      if (!err && !isSwarmInterrupt && !isDirectApiError && !isPlaceholderInterrupt && !isManualStop && !isEmptyThoughtInterrupt) {
        return null;
      }

      const kind = (isSwarmInterrupt || isPlaceholderInterrupt || isManualStop || isEmptyThoughtInterrupt) ? 'interrupted' : 'error';
      const cleanedAns = ans.replace(/^⚠️\s*/, '');
      const fullMessage = err || cleanedAns || th || '';
      return { kind, fullMessage };
    }

    function renderConsoleDiagnostics(sessionData, fromToggle = false) {
      const badge = document.getElementById('console-diag-badge');
      const dot = document.getElementById('console-diag-dot');
      const text = document.getElementById('console-diag-text');
      const banner = document.getElementById('console-diagnostics-banner');

      if (!sessionData) {
        lastRenderedConsoleDiags = [];
        if (badge) badge.classList.add('hidden');
        if (banner) {
          banner.classList.add('hidden');
          banner.innerHTML = '';
        }
        return;
      }

      const sid = sessionData.session_id || currentConsoleSessionId;
      const dismissedSet = _getDismissedDiagsSet(sid);
      let diags = (Array.isArray(sessionData.diagnostics) ? [...sessionData.diagnostics] : [])
        .filter(d => d && !dismissedSet.has(d.id) && (!d.target_msg_id || !dismissedSet.has(d.target_msg_id)));

      const msgs = sessionData.messages || [];
      msgs.forEach((m, idx) => {
        if (m.role === 'model') {
          const errInfo = _classifyConsoleMessageError(m);
          const synthId = `diag_msg_${m.id}`;
          const isDismissed = dismissedSet.has(synthId) || dismissedSet.has(m.id);
          if (errInfo && !isDismissed && !diags.some(d => d.target_msg_id === m.id)) {
            diags.push({
              id: synthId,
              timestamp: m.timestamp || '',
              severity: 'error',
              source: m.model?.startsWith('swarm-') ? 'swarm_orchestrator' : 'vertex_api',
              title: errInfo.kind === 'interrupted' ? tr('Folyamat megszakadt','Process interrupted') : tr('Hiba történt a válaszban','Error in model response'),
              message: errInfo.fullMessage || tr('Ismeretlen hiba történt','An unknown error occurred'),
              details: `${tr('Üzenet', 'Message')} #${idx+1} (${m.model || 'Gemini'})`,
              target_msg_id: m.id,
              recoverable: true
            });
          }
        }
      });

      lastRenderedConsoleDiags = diags;
      const errCount = diags.filter(d => d.severity === 'error').length;
      const warnCount = diags.filter(d => d.severity === 'warning').length;
      const totalCount = diags.length;

      if (badge && dot && text) {
        if (totalCount > 0) {
          badge.classList.remove('hidden');
          if (errCount > 0) {
            badge.className = 'px-3 py-1.5 rounded-full border text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition-all shadow-xs bg-rose-500/15 border-rose-500/40 text-rose-500';
            dot.className = 'w-2 h-2 rounded-full bg-rose-500 animate-ping';
            text.innerText = `${errCount} ${tr('hiba','error' + (errCount > 1 ? 's' : ''))}${warnCount > 0 ? ` • ${warnCount} figy.` : ''}`;
          } else {
            badge.className = 'px-3 py-1.5 rounded-full border text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition-all shadow-xs bg-amber-500/15 border-amber-500/40 text-amber-600 dark:text-amber-400';
            dot.className = 'w-2 h-2 rounded-full bg-amber-500';
            text.innerText = `${warnCount} ${tr('figyelmeztetés','warning' + (warnCount > 1 ? 's' : ''))}`;
          }
        } else {
          badge.classList.add('hidden');
        }
      }

      if (banner) {
        if (totalCount === 0) {
          consoleDiagBannerMode = 'auto';
          banner.classList.add('hidden');
          banner.innerHTML = '';
          return;
        }

        const shouldShow = consoleDiagBannerMode === 'open' || (consoleDiagBannerMode !== 'collapsed' && errCount > 0);
        if (!shouldShow) {
          banner.classList.add('hidden');
          return;
        }

        banner.classList.remove('hidden');
        const itemsHtml = diags.map(d => {
          const isErr = d.severity === 'error';
          const srcLabel = d.source === 'server_lifecycle' ? tr('🖥️ Szerver Életciklus','🖥️ Server Lifecycle') :
                           d.source === 'swarm_orchestrator' ? tr('🐝 Swarm Orkesztrátor','🐝 Swarm Orchestrator') :
                           d.source === 'ast_gate' ? tr('🛡️ AST Ellenőrző','🛡️ AST Gate') :
                           d.source === 'vertex_api' ? tr('☁️ Vertex AI API','☁️ Vertex AI API') :
                           d.source === 'deploy' ? tr('🚀 Deploy Munkatér','🚀 Deploy Workspace') : escapeHtml(d.source || 'Diagnosztika');

          const retryBtn = (d.recoverable && d.target_msg_id) ? `
            <button type="button" onclick="regenerateConsoleMessage('${escapeHtml(d.target_msg_id)}')" class="px-2.5 py-1 rounded-lg bg-indigo-600 hover:bg-indigo-700 text-white font-semibold text-[11px] flex items-center gap-1 cursor-pointer transition-all shadow-xs">
              <i class="fa-solid fa-rotate-right text-[10px]"></i> ${tr('Újrapróbálás','Retry')}
            </button>` : '';

          const copyBtn = `
            <button type="button" onclick="copyDiagnosticText('${escapeHtml(d.id)}', this)" class="px-2.5 py-1 rounded-lg bg-muted border brd-soft txt-sec hover:txt-main font-semibold text-[11px] flex items-center gap-1 cursor-pointer transition-all">
              <i class="fa-solid fa-copy text-[10px]"></i> ${tr('Másolás','Copy')}
            </button>`;

          const dismissBtn = `
            <button type="button" onclick="dismissConsoleDiagnostic('${escapeHtml(d.id)}')" class="px-2 py-1 text-xs txt-muted hover:text-rose-500 cursor-pointer" title="${tr('Elrejtés','Dismiss')}">
              <i class="fa-solid fa-xmark"></i>
            </button>`;

          return `
            <div id="diag-item-${escapeHtml(d.id)}" class="p-3 rounded-2xl border ${isErr ? 'border-rose-500/30 bg-rose-500/10' : 'border-amber-500/30 bg-amber-500/10'} space-y-2 text-xs">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex items-center gap-2">
                  <span class="px-2 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider ${isErr ? 'bg-rose-500 text-white' : 'bg-amber-500 text-white'}">
                    ${isErr ? tr('HIBA','ERROR') : tr('FIGYELMEZTETÉS','WARNING')}
                  </span>
                  <span class="font-mono text-[11px] txt-sec font-semibold">${srcLabel}</span>
                  ${d.timestamp ? `<span class="txt-muted text-[10px]">• ${escapeHtml(d.timestamp)}</span>` : ''}
                </div>
                <div class="flex items-center gap-1.5">
                  ${retryBtn}
                  ${copyBtn}
                  ${dismissBtn}
                </div>
              </div>
              <div class="space-y-1">
                <div class="font-bold txt-main text-xs">${escapeHtml(d.title || tr('Rendszer esemény','System event'))}</div>
                <div class="txt-sec text-xs leading-relaxed whitespace-pre-wrap break-words max-h-40 overflow-y-auto custom-scroll">${escapeHtml(d.message || '')}</div>
                ${d.details ? `<div class="text-[11px] txt-muted font-mono pt-1 border-t brd-soft break-words">${escapeHtml(d.details)}</div>` : ''}
              </div>
            </div>`;
        }).join('');

        banner.innerHTML = `
          <div class="max-w-4xl mx-auto space-y-2.5">
            <div class="flex items-center justify-between">
              <div class="flex items-center gap-2">
                <span class="font-bold txt-main text-xs flex items-center gap-1.5">
                  <i class="fa-solid fa-triangle-exclamation text-rose-500"></i>
                  ${tr('Session Diagnosztikai és Hibakonzol','Session Diagnostics & Error Console')}
                </span>
                <span class="px-2 py-0.5 rounded-full bg-muted font-mono text-[10px] font-bold txt-sec">${totalCount} ${tr('esemény','event' + (totalCount > 1 ? 's' : ''))}</span>
              </div>
              <div class="flex items-center gap-2 text-xs">
                <button type="button" onclick="dismissConsoleDiagnostic('all')" class="txt-muted hover:text-rose-500 text-[11px] cursor-pointer">
                  ${tr('Összes elrejtése','Dismiss all')}
                </button>
                <button type="button" onclick="toggleConsoleDiagnostics()" class="txt-muted hover:txt-main p-1 cursor-pointer">
                  <i class="fa-solid fa-chevron-up text-xs"></i>
                </button>
              </div>
            </div>
            <div class="space-y-2">
              ${itemsHtml}
            </div>
          </div>`;
      }
    }

    async function dismissConsoleDiagnostic(diagId) {
      if (!currentConsoleSessionId) return;
      const sid = currentConsoleSessionId;
      const dismissedSet = _getDismissedDiagsSet(sid);
      const serverDiagsBefore = Array.isArray(currentConsoleSessionData?.diagnostics) ? currentConsoleSessionData.diagnostics : [];

      if (diagId === 'all') {
        lastRenderedConsoleDiags.forEach(d => {
          if (d?.id) dismissedSet.add(d.id);
          if (d?.target_msg_id) {
            dismissedSet.add(d.target_msg_id);
            dismissedSet.add('diag_msg_' + d.target_msg_id);
          }
        });
        serverDiagsBefore.forEach(d => {
          if (d?.id) dismissedSet.add(d.id);
          if (d?.target_msg_id) {
            dismissedSet.add(d.target_msg_id);
            dismissedSet.add('diag_msg_' + d.target_msg_id);
          }
        });
        consoleDiagBannerMode = 'auto';
      } else {
        dismissedSet.add(diagId);
        if (String(diagId).startsWith('diag_msg_')) {
          dismissedSet.add(String(diagId).slice('diag_msg_'.length));
        }
        const matched = lastRenderedConsoleDiags.find(d => d.id === diagId) || serverDiagsBefore.find(d => d.id === diagId);
        if (matched?.target_msg_id) {
          dismissedSet.add(matched.target_msg_id);
          dismissedSet.add('diag_msg_' + matched.target_msg_id);
        }
      }
      _saveDismissedDiagsSet(sid, dismissedSet);

      const isServerDiag = serverDiagsBefore.some(d => d.id === diagId);
      if (currentConsoleSessionData && Array.isArray(currentConsoleSessionData.diagnostics)) {
        currentConsoleSessionData.diagnostics = (diagId === 'all')
          ? []
          : currentConsoleSessionData.diagnostics.filter(d => d.id !== diagId);
      }
      renderConsoleDiagnostics(currentConsoleSessionData);

      // Ha az utolsó szerveroldali diagnosztikát zártuk be, küldjünk 'all'-t is, hogy a futó backend biztosan nullázza a last_error mezőt
      const shouldSendAllToServer = (diagId === 'all') || (isServerDiag && serverDiagsBefore.filter(d => d.id !== diagId).length === 0);
      const shouldCallServer = shouldSendAllToServer || isServerDiag;
      if (!shouldCallServer) {
        return;
      }

      try {
        const r = await fetch('/api/console/diagnostics/dismiss', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: sid, diagnostic_id: shouldSendAllToServer ? 'all' : diagId })
        });
        if (r.ok) {
          const res = await r.json();
          if (currentConsoleSessionId === sid) {
            currentConsoleSessionData = res;
            renderConsoleDiagnostics(currentConsoleSessionData);
          }
          loadConsoleSessions(false);
        }
      } catch (e) {
        console.error('Error dismissing diagnostic:', e);
      }
    }

    async function copyDiagnosticText(diagId, btn) {
      if (!currentConsoleSessionData) return;
      const diags = lastRenderedConsoleDiags.length ? lastRenderedConsoleDiags : (currentConsoleSessionData.diagnostics || []);
      const d = diags.find(item => item.id === diagId) || (currentConsoleSessionData.diagnostics || []).find(item => item.id === diagId);
      const textToCopy = d ? `[${d.severity.toUpperCase()}] ${d.title}\nIdőpont: ${d.timestamp}\nForrás: ${d.source}\nÜzenet: ${d.message}\nRészletek: ${d.details || 'N/A'}` : 'Hiba részletek nem találhatók.';
      await navigator.clipboard.writeText(textToCopy);
      if (btn) {
        const orig = btn.innerHTML;
        btn.innerHTML = '<i class="fa-solid fa-check text-[10px]"></i> OK!';
        setTimeout(() => btn.innerHTML = orig, 1500);
      }
    }

    async function copyV2SwarmErrorDetails(swId, btn) {
      const s = knownSessions[swId];
      if (!s) return;
      const failed = (s.nodes || []).filter(n => n.status === 'FAILED');
      const textToCopy = `Swarm Session: ${s.session_id}\nCél: ${s.goal}\nÁllapot: ${s.current_phase_name}\nKezdés: ${s.start_time}\nHibás ágensek:\n` +
        failed.map(n => `- ${n.name} (${n.model}): ${n.error || 'FAILED'}`).join('\n') +
        `\nUtolsó hiba: ${s.last_error || 'N/A'}`;
      await navigator.clipboard.writeText(textToCopy);
      if (btn) {
        const orig = btn.innerHTML;
        btn.innerHTML = '<i class="fa-solid fa-check text-[10px]"></i> OK!';
        setTimeout(() => btn.innerHTML = orig, 1500);
      }
    }

    function renderConsoleChat(autoScroll = true) {
      window._codeSnippets = {};
      const container = document.getElementById('console-messages-container');
      const reloadBtn = document.getElementById('console-reload-imported-btn');
      const syncAiStudioBtn = document.getElementById('console-sync-aistudio-btn');
      const restoreCompactHeaderBtn = document.getElementById('console-restore-compact-btn');
      const restoreCompactDrawerBtn = document.getElementById('v2-cb-restore-compact-btn');
      if (!currentConsoleSessionData) {
        if (reloadBtn) reloadBtn.classList.add('hidden');
        if (syncAiStudioBtn) syncAiStudioBtn.classList.add('hidden');
        if (restoreCompactHeaderBtn) restoreCompactHeaderBtn.classList.add('hidden');
        if (restoreCompactDrawerBtn) restoreCompactDrawerBtn.classList.add('hidden');
        document.getElementById('console-chat-title-text').innerText = tr('Új beszélgetés','New conversation');
        document.getElementById('console-chat-turns-count').innerText = `0 ${tr('üzenet','messages')}`;
        document.getElementById('console-chat-tokens-val').innerText = '0 tok ($0.0000)';
        if (container) container.innerHTML = `<div class="text-xs txt-muted italic text-center py-12">${tr('Nincs aktív beszélgetés. Indíts egyet a bal oldalon!','No active conversation. Start one on the left!')}</div>`;
        return;
      }
      const hasSessionRestore = !!(currentConsoleSessionData?.is_compacted || currentConsoleSessionData?.has_precompact_backup || (currentConsoleSessionData?.messages || []).some(m => m.is_compact_summary));
      if (restoreCompactHeaderBtn) restoreCompactHeaderBtn.classList.toggle('hidden', !hasSessionRestore);
      if (restoreCompactDrawerBtn) restoreCompactDrawerBtn.classList.toggle('hidden', !hasSessionRestore);
      if (reloadBtn) {
        const isVertexStudioLinked = !!(
          currentConsoleSessionData?.source === 'vertex_studio' ||
          currentConsoleSessionData?.imported_vertex_dataset ||
          currentConsoleSessionData?.published_vertex_dataset ||
          currentConsoleSessionData?.session_id?.startsWith('vertexstudio_')
        );
        const isImported = !!(
          isVertexStudioLinked ||
          currentConsoleSessionData?.source === 'antigravity' ||
          currentConsoleSessionData?.source_conv_id ||
          currentConsoleSessionData?.session_id?.startsWith('agy_') ||
          currentConsoleSessionData?.source === 'aistudio' ||
          currentConsoleSessionData?.source === 'google_drive' ||
          currentConsoleSessionData?.imported_from ||
          currentConsoleSessionData?.imported_gdrive_id ||
          currentConsoleSessionData?.session_id?.startsWith('aistudio_')
        );
        if (reloadBtn) {
          if (isImported) reloadBtn.classList.remove('hidden');
          else reloadBtn.classList.add('hidden');
        }
      }
      if (syncAiStudioBtn) {
        const isVertexStudioLinked = !!(
          currentConsoleSessionData?.source === 'vertex_studio' ||
          currentConsoleSessionData?.imported_vertex_dataset ||
          currentConsoleSessionData?.published_vertex_dataset ||
          currentConsoleSessionData?.session_id?.startsWith('vertexstudio_')
        );
        const isAiStudioImport = !isVertexStudioLinked && !!(
          currentConsoleSessionData?.imported_gdrive_id ||
          currentConsoleSessionData?.source === 'aistudio' ||
          currentConsoleSessionData?.session_id?.startsWith('aistudio_') ||
          (currentConsoleSessionData?.imported_from &&
           currentConsoleSessionData?.source !== 'antigravity' &&
           !currentConsoleSessionData?.source_conv_id &&
           !currentConsoleSessionData?.session_id?.startsWith('agy_'))
        );
        syncAiStudioBtn.classList.toggle('hidden', !isAiStudioImport);
        const syncVertexBtn = document.getElementById('console-sync-vertexstudio-btn');
        if (syncVertexBtn) syncVertexBtn.classList.toggle('hidden', !isVertexStudioLinked);
      }
      document.getElementById('console-chat-title-text').innerText = currentConsoleSessionData.title || tr('Új beszélgetés','New conversation');
      document.getElementById('console-chat-created').innerText = currentConsoleSessionData.created_at || tr('Nemrég','Recently');
      const msgs = currentConsoleSessionData.messages || [];
      document.getElementById('console-chat-turns-count').innerText = `${msgs.length} ${tr('üzenet','messages')}`;
      const st = currentConsoleSessionData.aggregated_stats || {};
      const tokVal = (st.context_tokens || st.total_tokens || 0);
      document.getElementById('console-chat-tokens-val').innerText = `${tokVal.toLocaleString()} tok ($${Number(st.cost_usd||0).toFixed(4)})`;
      if (currentConsoleSessionData.current_model) {
        const sel = document.getElementById('console-model-select');
        if (sel && Array.from(sel.options).some(option => option.value === currentConsoleSessionData.current_model)) {
          sel.value = currentConsoleSessionData.current_model;
          syncThinkingOptions('console-model-select', 'console-thinking-select');
        }
      }
      if (currentConsoleSessionData.current_thinking_level) {
        const thSel = document.getElementById('console-thinking-select');
        if (thSel) thSel.value = currentConsoleSessionData.current_thinking_level;
      }
      updateV2OptionSummary();
      renderTimelineDrawer();
      renderConsoleDiagnostics(currentConsoleSessionData);

      if (!msgs.length) {
        container.innerHTML = `<div class="max-w-xl mx-auto text-center py-14 space-y-4"><div class="w-14 h-14 mx-auto rounded-full bg-gradient-to-tr from-indigo-500/15 to-teal-500/15 border border-indigo-500/20 flex items-center justify-center text-indigo-500 text-xl"><i class="fa-solid fa-sparkles"></i></div><h3 class="text-base font-bold txt-main">${tr('Üdvözöl a VertexStudio AI Workspace','Welcome to VertexStudio AI Workspace')}</h3><p class="text-xs txt-sec leading-relaxed">${tr('Használj Standard chatet, vagy válassz az Opciók szigetben <strong>Ensemble Audit</strong>, <strong>Debate V2</strong> és <strong>Coding V2</strong> módok közül.','Use Standard chat, or open Options to run <strong>Ensemble Audit</strong>, <strong>Debate V2</strong>, or <strong>Coding V2</strong>.')}</p></div>`;
        return;
      }

      window._rawAnswers = {};
      window._expandedMessages = window._expandedMessages || new Set();
      window._userCollapsedMessages = window._userCollapsedMessages || new Set();

      // Always expand the freshest (latest) AI response unless explicitly collapsed by user in this session:
      let latestAiMsgId = null;
      for (let i = msgs.length - 1; i >= 0; i--) {
        if (msgs[i] && msgs[i].role !== 'user' && (msgs[i].answer_text || msgs[i].text)) {
          latestAiMsgId = msgs[i].id;
          break;
        }
      }
      if (latestAiMsgId && !window._userCollapsedMessages.has(latestAiMsgId)) {
        window._expandedMessages.add(latestAiMsgId);
      }

      container.innerHTML = `<div class="max-w-4xl mx-auto space-y-5">` + msgs.map((m, idx) => _renderV2MessageCard(m, idx)).join('') + `</div>`;
      attachSectionCopyButtons(container);
      applyMessageLineClamps(container);
      syncInlineArtifactStates(container);
      if (!globalThoughtsVisible) {
        container.querySelectorAll('.v2-thought-card').forEach(c => c.style.display = 'none');
      }
      if (autoScroll) container.scrollTop = container.scrollHeight;
    }

    function syncInlineArtifactStates(containerEl) {
      if (!containerEl) return;
      const msgs = (currentConsoleSessionData && currentConsoleSessionData.messages) || [];
      const msgsById = {};
      msgs.forEach(m => { if (m && m.id) msgsById[m.id] = m; });
      const artNames = (currentConsoleSessionData && currentConsoleSessionData.artifact_names) || {};

      containerEl.querySelectorAll('.v2-markdown[data-msg-id]').forEach(mdEl => {
        const msgId = mdEl.getAttribute('data-msg-id');
        if (!msgId) return;
        const m = msgsById[msgId];
        const exclSet = new Set(((m && m.excluded_artifacts) || []).map(x => Number(x)));
        const pres = Array.from(mdEl.querySelectorAll('pre[id^="pre-"]'));
        pres.forEach((pre, blockIdx) => {
          const snippetId = pre.id.replace(/^pre-/, '');
          const isExcluded = exclSet.has(blockIdx);
          const card = document.getElementById('code-card-' + snippetId);
          const badge = document.getElementById('art-excl-badge-' + snippetId);
          const exclBtn = document.getElementById('art-excl-btn-' + snippetId);
          const delBtn = document.getElementById('art-del-btn-' + snippetId);

          if (card) card.classList.toggle('opacity-55', isExcluded);
          if (badge) badge.classList.toggle('hidden', !isExcluded);
          if (exclBtn) {
            exclBtn.classList.remove('hidden');
            exclBtn.setAttribute('data-msg-id', msgId);
            exclBtn.setAttribute('data-block-idx', String(blockIdx));
            if (isExcluded) {
              exclBtn.className = 'px-2 py-0.5 rounded-full bg-teal-500/25 hover:bg-teal-500/40 text-teal-300 border border-teal-500/40 text-[10px] font-mono font-bold cursor-pointer transition flex items-center gap-1';
              exclBtn.title = tr('Artifact visszavétele a kontextusba', 'Include artifact in context');
              exclBtn.innerHTML = `<i class="fa-solid fa-eye text-[9px]"></i><span>${tr('Visszaállít','Include')}</span>`;
            } else {
              exclBtn.className = 'px-2 py-0.5 rounded-full bg-rose-500/20 hover:bg-rose-500/35 text-rose-300 border border-rose-500/30 text-[10px] font-mono font-bold cursor-pointer transition flex items-center gap-1';
              exclBtn.title = tr('Artifact kizárása a kontextusból', 'Exclude artifact from context');
              exclBtn.innerHTML = `<i class="fa-solid fa-eye-slash text-[9px]"></i><span>${tr('Kizárás','Exclude')}</span>`;
            }
          }
          if (delBtn) {
            delBtn.classList.remove('hidden');
            delBtn.setAttribute('data-msg-id', msgId);
            delBtn.setAttribute('data-block-idx', String(blockIdx));
            const savedName = artNames[`${msgId}_${blockIdx}`] || '';
            if (savedName) delBtn.setAttribute('data-art-name', savedName);
          }
        });
      });
    }

    function _resolveInlineArtifactInfo(snippetId, btn) {
      let msgId = btn ? btn.getAttribute('data-msg-id') : '';
      let bIdxStr = btn ? btn.getAttribute('data-block-idx') : '';
      if (!msgId || bIdxStr === '' || bIdxStr === null) {
        const pre = document.getElementById('pre-' + snippetId);
        const mdEl = pre ? pre.closest('.v2-markdown[data-msg-id]') : null;
        if (mdEl) {
          msgId = mdEl.getAttribute('data-msg-id') || '';
          const pres = Array.from(mdEl.querySelectorAll('pre[id^="pre-"]'));
          bIdxStr = String(pres.indexOf(pre));
        }
      }
      const blockIdx = Number(bIdxStr);
      if (!msgId || Number.isNaN(blockIdx) || blockIdx < 0) return null;
      const msgs = (currentConsoleSessionData && currentConsoleSessionData.messages) || [];
      const m = msgs.find(x => x && x.id === msgId);
      const exclSet = new Set(((m && m.excluded_artifacts) || []).map(x => Number(x)));
      const savedName = (btn && btn.getAttribute('data-art-name'))
        || (currentConsoleSessionData && currentConsoleSessionData.artifact_names && currentConsoleSessionData.artifact_names[`${msgId}_${blockIdx}`])
        || `artifact #${blockIdx + 1}`;
      return { msgId, blockIdx, isExcluded: exclSet.has(blockIdx), artName: savedName };
    }

    function handleInlineArtifactExclude(snippetId, btn) {
      const info = _resolveInlineArtifactInfo(snippetId, btn);
      if (!info) return;
      pruneToggleArtifactExclude(info.msgId, info.blockIdx, !info.isExcluded);
    }

    function handleInlineArtifactDelete(snippetId, btn) {
      const info = _resolveInlineArtifactInfo(snippetId, btn);
      if (!info) return;
      pruneDeleteArtifact(info.msgId, info.blockIdx, info.artName);
    }

    function applyMessageLineClamps(containerEl) {
      if (!containerEl) return;
      containerEl.querySelectorAll('[data-clamp-target]').forEach(bodyEl => {
        const msgId = bodyEl.getAttribute('data-clamp-target');
        const btn = containerEl.querySelector(`[data-expand-btn="${msgId}"]`);
        const topBtn = containerEl.querySelector(`[data-expand-top-btn="${msgId}"]`);
        if (!btn && !topBtn) return;
        const isExpanded = window._expandedMessages.has(msgId);
        if (isExpanded) {
          if (btn) btn.classList.remove('hidden');
          if (topBtn) topBtn.classList.remove('hidden');
          return;
        }
        const overflows = bodyEl.scrollHeight > bodyEl.clientHeight + 6;
        if (btn) btn.classList.toggle('hidden', !overflows);
        if (topBtn) topBtn.classList.toggle('hidden', !overflows);
      });
    }

    function toggleMessageExpand(msgId) {
      window._expandedMessages = window._expandedMessages || new Set();
      window._userCollapsedMessages = window._userCollapsedMessages || new Set();
      const bodyEl = document.querySelector(`[data-clamp-target="${msgId}"]`);
      const btn = document.querySelector(`[data-expand-btn="${msgId}"]`);
      const topBtn = document.querySelector(`[data-expand-top-btn="${msgId}"]`);
      if (!bodyEl || (!btn && !topBtn)) return;
      const roleKind = bodyEl.getAttribute('data-clamp-role') || 'ai';
      const clampClass = roleKind === 'user' ? 'v2-msg-clamped-5-user' : 'v2-msg-clamped-5-ai';
      const willExpand = !window._expandedMessages.has(msgId);
      if (willExpand) {
        window._expandedMessages.add(msgId);
        window._userCollapsedMessages.delete(msgId);
        bodyEl.classList.remove(clampClass);
        if (btn) btn.innerHTML = '<i class="fa-solid fa-chevron-up text-[10px]"></i> Show less';
        if (topBtn) {
          topBtn.innerHTML = '<i class="fa-solid fa-chevron-up"></i>';
          topBtn.title = 'Collapse message';
        }
      } else {
        window._expandedMessages.delete(msgId);
        window._userCollapsedMessages.add(msgId);
        bodyEl.classList.add(clampClass);
        if (btn) btn.innerHTML = '<i class="fa-solid fa-chevron-down text-[10px]"></i> Show more';
        if (topBtn) {
          topBtn.innerHTML = '<i class="fa-solid fa-chevron-down"></i>';
          topBtn.title = 'Expand message';
        }
      }
    }

    let _compactSingleTargetMsgId = null;

    function openSingleMessageCompactModal(msgId) {
      if (!currentConsoleSessionId || !currentConsoleSessionData) return;
      const msg = (currentConsoleSessionData.messages || []).find(m => m.id === msgId);
      if (!msg) return;
      _compactSingleTargetMsgId = msgId;
      const infoEl = document.getElementById('compact-single-msg-info');
      const isUser = msg.role === 'user';
      const tok = isUser ? (msg.approx_tokens || Math.round((msg.text || '').length / 3.8)) : (msg.tokens?.total || msg.approx_tokens || 0);
      const rawText = (isUser ? (msg.text || '') : (msg.answer_text || msg.text || '')).replace(/\s+/g, ' ').trim();
      const preview = rawText.length > 140 ? rawText.slice(0, 137) + '...' : rawText;
      if (infoEl) {
        infoEl.innerHTML = `
          <div class="flex items-center justify-between font-semibold txt-main">
            <span>${isUser ? '👤 User Message' : '🤖 ' + escapeHtml(msg.model || 'AI Response')}</span>
            <span class="font-mono text-teal-500">~${tok.toLocaleString()} tok</span>
          </div>
          <div class="text-[11px] txt-muted">${escapeHtml(preview || '(empty)')}</div>
        `;
      }
      document.getElementById('modal-compact-single-message')?.classList.remove('hidden');
    }

    function closeSingleMessageCompactModal() {
      document.getElementById('modal-compact-single-message')?.classList.add('hidden');
      _compactSingleTargetMsgId = null;
    }

    async function executeSingleMessageCompact() {
      if (!currentConsoleSessionId || !_compactSingleTargetMsgId) return;
      const model = document.getElementById('compact-single-model-select')?.value || 'gemini-3.8-flash';
      const preserveAtts = document.getElementById('compact-single-preserve-attachments')?.checked !== false;
      const preserveArtifacts = document.getElementById('compact-single-preserve-artifacts')?.checked !== false;
      const btn = document.getElementById('compact-single-submit-btn');
      const icon = document.getElementById('compact-single-submit-icon');
      if (btn) btn.disabled = true;
      if (icon) icon.className = 'fa-solid fa-spinner fa-spin';
      try {
        const r = await fetch('/api/console/message/compact', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            session_id: currentConsoleSessionId,
            message_id: _compactSingleTargetMsgId,
            model: model,
            preserve_attachments: preserveAtts,
            preserve_artifacts: preserveArtifacts
          })
        });
        if (!r.ok) {
          throw new Error(`HTTP ${r.status} (server restart may be required for new endpoint)`);
        }
        const d = await r.json();
        if (!d.success) {
          alert('Compression error: ' + (d.error || 'Unknown error'));
          return;
        }
        closeSingleMessageCompactModal();
        currentConsoleSessionData = d.session;
        await loadConsoleSessions(false);
        renderConsoleChat(false);
        if (typeof loadContextBreakdown === 'function') loadContextBreakdown(true);
        showV2Toast(`✓ Message compressed: ${Number(d.pre_tokens).toLocaleString()} tok ➔ ${Number(d.post_tokens).toLocaleString()} tok (-${d.reduction_pct}%)`);
      } catch (e) {
        alert('Compression failed: ' + e.message);
      } finally {
        if (btn) btn.disabled = false;
        if (icon) icon.className = 'fa-solid fa-compress';
      }
    }

    let _allMessagesExpanded = false;
    let _globalCodeCollapsed = false;

    function toggleAllMessagesExpand() {
      _allMessagesExpanded = !_allMessagesExpanded;
      const msgs = (currentConsoleSessionData && currentConsoleSessionData.messages) || [];
      window._expandedMessages = window._expandedMessages || new Set();
      window._userCollapsedMessages = window._userCollapsedMessages || new Set();
      if (_allMessagesExpanded) {
        msgs.forEach(m => {
          window._expandedMessages.add(m.id);
          window._userCollapsedMessages.delete(m.id);
        });
      } else {
        window._expandedMessages.clear();
        msgs.forEach(m => window._userCollapsedMessages.add(m.id));
      }
      const lbl = document.getElementById('console-expand-all-label');
      const icon = document.getElementById('console-expand-all-icon');
      if (lbl) lbl.innerText = _allMessagesExpanded ? 'Collapse All' : 'Expand All';
      if (icon) icon.className = _allMessagesExpanded ? 'fa-solid fa-angles-up text-indigo-500 text-[11px]' : 'fa-solid fa-angles-down text-indigo-500 text-[11px]';
      renderConsoleChat(false);
    }

    function toggleGlobalCodeBlocksCollapse() {
      _globalCodeCollapsed = !_globalCodeCollapsed;
      const container = document.getElementById('console-messages-container');
      const btn = document.getElementById('console-code-collapse-btn');
      const lbl = document.getElementById('console-code-collapse-label');
      if (container) container.classList.toggle('v2-code-collapsed', _globalCodeCollapsed);
      if (lbl) lbl.innerText = _globalCodeCollapsed ? 'Code: Compact' : 'Code: Full';
      if (btn) {
        btn.classList.toggle('bg-teal-500/15', _globalCodeCollapsed);
        btn.classList.toggle('border-teal-500/40', _globalCodeCollapsed);
      }
    }

    async function restoreSingleMessageCompact(msgId) {
      if (!currentConsoleSessionId) return;
      try {
        const r = await fetch('/api/console/message/restore_compact', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: currentConsoleSessionId, message_id: msgId })
        });
        if (!r.ok) throw new Error(`HTTP ${r.status} (server restart may be required for new endpoint)`);
        const d = await r.json();
        if (!d.success) { alert('Restore error: ' + (d.error || 'Unknown error')); return; }
        currentConsoleSessionData = d.session;
        await loadConsoleSessions(false);
        renderConsoleChat(false);
        if (typeof loadContextBreakdown === 'function') loadContextBreakdown(true);
        showV2Toast(`✓ Message restored (${Number(d.restored_tokens).toLocaleString()} tok)`);
      } catch (e) {
        alert('Restore failed: ' + e.message);
      }
    }

    function _renderV2MessageCard(m, idx) {
      const isExpanded = window._expandedMessages && window._expandedMessages.has(m.id);
      const compactBadge = m.is_compact_summary
        ? `<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-500 font-mono text-[10px] font-semibold">Compacted Session<button type="button" onclick="restoreSessionCompact()" class="ml-1 underline hover:text-emerald-300 cursor-pointer" title="Restore full session from PreCompact backup">Restore</button></span>`
        : (m.is_compacted_message
          ? `<span class="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-500/15 text-emerald-500 font-mono text-[10px] font-semibold">Compacted<button type="button" onclick="restoreSingleMessageCompact('${m.id}')" class="ml-1 underline hover:text-emerald-300 cursor-pointer" title="Restore original pre-compact message">Restore</button></span>`
          : '');
      if (m.role === 'user') {
        const rawAtts = m.attachments || [];
        const imgAtts = rawAtts.filter(a => isImagePath(a)).map(a => {
          const fname = a.split(/[\\/]/).pop();
          const url = getAttachmentPreviewUrl(a);
          return `<button type="button" onclick="openImageLightbox(${escapeHtml(JSON.stringify(url))}, ${escapeHtml(JSON.stringify(fname))})" class="group/img relative rounded-2xl overflow-hidden border border-white/25 bg-black/20 hover:border-white/60 transition-all cursor-zoom-in" title="${escapeHtml(fname)}"><img src="${url}" alt="${escapeHtml(fname)}" class="max-h-40 max-w-[220px] object-contain block" loading="lazy" /><span class="block px-2 py-0.5 text-[9px] font-mono text-indigo-100/90 truncate max-w-[220px] bg-black/35">${escapeHtml(fname)}</span></button>`;
        }).join('');
        const fileAtts = rawAtts.filter(a => !isImagePath(a)).map(a => `<span class="px-2 py-0.5 rounded-full bg-white/15 text-[10px] font-mono">📎 ${escapeHtml(a.split(/[\\/]/).pop())}</span>`).join('');
        const userClampCls = isExpanded ? '' : 'v2-msg-clamped-5-user';
        return `<div id="cmsg-${m.id}" class="flex justify-end group"><div id="cmsg-bubble-${m.id}" class="max-w-[85%] rounded-3xl rounded-tr-md px-4 py-3 bg-gradient-to-br from-indigo-600 to-indigo-700 text-white shadow-sm space-y-2">${m.text ? `<div class="flex items-start justify-between gap-2"><div id="cmsg-body-${m.id}" data-clamp-target="${m.id}" data-clamp-role="user" class="flex-1 min-w-0 text-sm whitespace-pre-wrap leading-relaxed ${userClampCls}">${escapeHtml(m.text || '')}</div><button type="button" data-expand-top-btn="${m.id}" onclick="toggleMessageExpand('${m.id}')" class="hidden shrink-0 w-6 h-6 rounded-full bg-white/15 hover:bg-white/25 text-indigo-100 hover:text-white cursor-pointer transition-all inline-flex items-center justify-center text-[10px]" title="${isExpanded ? 'Collapse message' : 'Expand message'}"><i class="fa-solid fa-chevron-${isExpanded ? 'up' : 'down'}"></i></button></div><button type="button" data-expand-btn="${m.id}" onclick="toggleMessageExpand('${m.id}')" class="hidden text-[11px] font-semibold text-indigo-100 hover:text-white bg-white/15 hover:bg-white/25 px-2.5 py-0.5 rounded-full cursor-pointer transition-all inline-flex items-center gap-1"><i class="fa-solid fa-chevron-${isExpanded ? 'up' : 'down'} text-[10px]"></i> ${isExpanded ? 'Show less' : 'Show more'}</button>` : ''}${imgAtts ? `<div class="flex flex-wrap gap-2 pt-1">${imgAtts}</div>` : ''}${fileAtts ? `<div class="flex flex-wrap gap-1 pt-1">${fileAtts}</div>` : ''}<div class="v2-user-sticky-actions flex items-center justify-end gap-2.5 text-[10px] text-indigo-100/85 opacity-90 group-hover:opacity-100 bg-indigo-700/85 backdrop-blur-sm px-2 py-0.5 rounded-full">${compactBadge}<span>#${idx+1} • ${escapeHtml(m.timestamp || '')}</span><button onclick="toggleBookmarkMessage('${m.id}')" class="hover:text-amber-300 cursor-pointer" title="${tr('Könyvjelző','Bookmark')}"><i class="fa-${m.bookmarked?'solid text-amber-300':'regular'} fa-star"></i></button><button onclick="openSingleMessageCompactModal('${m.id}')" class="hover:text-emerald-300 cursor-pointer" title="Compress this message"><i class="fa-solid fa-compress"></i></button><button onclick="editConsoleUserMessage('${m.id}')" class="hover:text-white cursor-pointer" title="${tr('Üzenet helyben szerkesztése és újragenerálás','Edit message inline & regenerate')}"><i class="fa-solid fa-pen"></i></button><button onclick="branchConsoleSession('${m.id}')" class="hover:text-white cursor-pointer" title="${tr('Új beszélgetési ág indítása innen','Branch conversation from here')}"><i class="fa-solid fa-code-branch"></i></button><button onclick="deleteConsoleMessage('${m.id}')" class="hover:text-rose-200 cursor-pointer" title="${tr('Üzenet törlése','Delete message')}"><i class="fa-solid fa-trash"></i></button></div></div></div>`;
      }
      const ans = m.answer_text || m.text || '';
      window._rawAnswers[m.id] = ans;
      const errInfo = _classifyConsoleMessageError(m);
      const isFailedOrInterrupted = !!errInfo;
      const errorCallout = isFailedOrInterrupted ? `
        <div class="p-3.5 rounded-2xl border border-rose-500/40 bg-rose-500/10 space-y-2 mb-3">
          <div class="flex items-center justify-between gap-2">
            <span class="font-bold text-rose-500 text-xs flex items-center gap-1.5">
              <i class="fa-solid fa-triangle-exclamation"></i>
              ${errInfo.kind === 'error' ? tr('Hiba történt a válaszban','Error in model response') : tr('A válasz generálása megszakadt vagy hibára futott','Response generation was interrupted or failed')}
            </span>
            <button onclick="regenerateConsoleMessage('${m.id}')" class="px-3 py-1 rounded-xl bg-rose-600 hover:bg-rose-700 text-white font-semibold text-xs flex items-center gap-1.5 cursor-pointer transition-all shadow-xs">
              <i class="fa-solid fa-rotate-right text-[11px]"></i> ${tr('Újrapróbálás / Újragenerálás','Retry / Regenerate')}
            </button>
          </div>
          <div class="text-xs txt-sec leading-relaxed whitespace-pre-wrap break-words">${escapeHtml(errInfo.fullMessage || m.answer_text || m.thought_text || tr('A folyamat váratlanul leállt.','Process stopped unexpectedly.'))}</div>
        </div>` : '';
      const thHtml = m.thought_text ? `<details class="v2-thought-card mb-3 island-soft px-3.5 py-2 text-xs"><summary class="cursor-pointer font-semibold text-indigo-500 select-none"><i class="fa-solid fa-brain mr-1"></i> ${tr('Belső gondolatfolyam megtekintése','View internal reasoning')}</summary><div class="mt-2 pt-2 border-t brd-soft font-mono txt-sec whitespace-pre-wrap max-h-60 overflow-y-auto custom-scroll">${escapeHtml(m.thought_text)}</div></details>` : '';
      const rawDebRounds = Array.isArray(m.debate_rounds) ? (ans ? m.debate_rounds.filter(r => !String(r.role || '').toLowerCase().includes('független döntőbíró')) : m.debate_rounds) : [];
      const debRounds = rawDebRounds.length ? `<div class="mb-3 space-y-1.5">${rawDebRounds.map(r => `<details class="island-soft px-3.5 py-2 text-xs"><summary class="cursor-pointer font-semibold text-rose-500 select-none">⚖️ ${escapeHtml(r.role || tr('Vita kör','Debate round'))}</summary><div class="mt-2 pt-2 border-t brd-soft v2-markdown">${renderMarkdownSafe(r.text || '')}</div></details>`).join('')}</div>` : '';
      const cmp = m.compare_data || m.compare_result;
      const cmpDiffId = `cmp-diff-${m.id}`;
      const cmpThHtml = (cmp && cmp.thought_text) ? `<details class="v2-thought-card mb-2 island-soft px-3 py-1.5 text-xs"><summary class="cursor-pointer font-semibold text-teal-500 select-none"><i class="fa-solid fa-brain mr-1"></i> View comparison reasoning</summary><div class="mt-2 pt-2 border-t brd-soft font-mono txt-sec whitespace-pre-wrap max-h-52 overflow-y-auto custom-scroll">${escapeHtml(cmp.thought_text)}</div></details>` : '';
      const cmpCostStr = (cmp && cmp.cost_usd !== undefined && cmp.cost_usd !== null) ? ` • $${Number(cmp.cost_usd || 0).toFixed(4)}` : '';
      const cmpMcpRow = (cmp && cmp.mcp_calls && cmp.mcp_calls.length) ? `<div class="flex flex-wrap gap-1 pb-2">${cmp.mcp_calls.map(mc=>`<span class="px-2 py-0.5 rounded-full bg-teal-500/10 border border-teal-500/20 text-teal-400 text-[10px] font-mono" title="${escapeHtml(JSON.stringify(mc.arguments||{}))}">🔌 ${escapeHtml(mc.server_id)}/${escapeHtml(mc.tool)} (${mc.elapsed_ms||0}ms)</span>`).join('')}</div>` : '';
      const cmpHtml = cmp ? `<div class="mt-4 pt-4 border-t brd-soft"><div class="flex items-center justify-between mb-2"><div class="text-xs font-bold text-teal-600">⚔️ ${tr('Összehasonlítás','Compare')}: ${escapeHtml(cmp.model || '')} (${(cmp.tokens?.total||0).toLocaleString()} tok${cmpCostStr})</div><button type="button" onclick="toggleCompareDiff('${m.id}', '${cmpDiffId}')" class="px-2.5 py-0.5 rounded-full bg-muted border brd-soft text-[10px] font-mono txt-sec hover:txt-main cursor-pointer" title="${tr('Modell válaszok közötti eltérések (diff) ki/be','Toggle diff between model responses')}">${tr('Diff nézet','Diff view')}</button></div><div id="${cmpDiffId}" class="hidden mb-2 text-xs font-mono"></div>${cmpMcpRow}${cmpThHtml}<div class="island-soft p-4 v2-markdown">${renderMarkdownSafe(cmp.answer_text || '')}</div></div>` : '';
      const hasCode = /```(?:powershell|ps1|yaml|pa\.yaml|fx)/i.test(ans);
      const astBtn = hasCode ? `<button onclick="runAstCheckOnMessage('${m.id}')" class="px-2 py-1 rounded-full bg-muted text-teal-600 font-mono text-[10px] cursor-pointer" title="${tr('Determinisztikus PowerShell / .pa.yaml AST ellenőrzés','Deterministic PowerShell / .pa.yaml AST validation')}"><i class="fa-solid fa-shield-halved"></i> AST</button>` : '';
      const pinBtn = `<button onclick="pinMessageToKnowledge('${m.id}', this)" class="w-7 h-7 rounded-full bg-muted txt-sec hover:text-indigo-500 cursor-pointer" title="${tr('Rögzítés a session tudástárába (1-click Pin)','Pin to session knowledge (1-click Pin)')}"><i class="fa-solid fa-thumbtack"></i></button>`;
      const skillsRow = (m.injected_skills && m.injected_skills.length) ? `<div class="flex flex-wrap gap-1 pt-1">${m.injected_skills.map(sk=>`<span class="px-2 py-0.5 rounded-full bg-purple-500/10 text-purple-500 text-[10px] font-mono">🛠️ ${escapeHtml(sk.name||sk.id)}</span>`).join('')}</div>` : '';
      const mcpCallsRow = (m.mcp_calls && m.mcp_calls.length) ? `<div class="flex flex-wrap gap-1 pt-1">${m.mcp_calls.map(mc=>`<span class="px-2 py-0.5 rounded-full bg-teal-500/10 border border-teal-500/20 text-teal-400 text-[10px] font-mono" title="${escapeHtml(JSON.stringify(mc.arguments||{}))}">🔌 ${escapeHtml(mc.server_id)}/${escapeHtml(mc.tool)} (${mc.elapsed_ms||0}ms)</span>`).join('')}</div>` : '';
      const aiClampCls = isExpanded ? '' : 'v2-msg-clamped-5-ai';
      const modePill = m.execution_mode === 'grill_me'
        ? `<span class="px-2 py-0.5 rounded-full bg-amber-500/15 text-amber-500 text-[10px] font-bold">🔥 Grill Me</span>`
        : m.execution_mode === 'plan'
        ? `<span class="px-2 py-0.5 rounded-full bg-teal-500/15 text-teal-500 text-[10px] font-bold">📐 Plan</span>`
        : '';
      const grillPlanBar = buildGrillPlanActionBar(m, ans);
      return `<div id="cmsg-${m.id}" class="island p-5 space-y-2"><div class="v2-msg-sticky-header flex flex-wrap items-center justify-between gap-2 border-b brd-soft text-xs"><div class="flex items-center gap-2"><span class="px-2.5 py-0.5 rounded-full bg-indigo-500/10 text-indigo-500 font-mono font-bold">${escapeHtml(m.model || 'Gemini')}</span>${modePill}${compactBadge}<span class="text-[11px] txt-muted font-mono">#${idx+1} • ${escapeHtml(m.timestamp || '')} • ${(m.tokens?.total||0).toLocaleString()} tok ($${Number(m.cost_usd||0).toFixed(4)})</span></div><div class="flex flex-wrap items-center gap-1.5 text-[11px]">${astBtn}<button onclick="copyFullMessage('${m.id}', 'md', this)" class="px-2.5 py-1 rounded-full bg-muted txt-sec cursor-pointer" title="${tr('Teljes válasz másolása Markdownként','Copy full response as Markdown')}">MD</button><button onclick="copyFullMessage('${m.id}', 'text', this)" class="px-2.5 py-1 rounded-full bg-muted txt-sec cursor-pointer" title="${tr('Teljes válasz másolása tiszta szövegként','Copy full response as plain text')}">${tr('Szöveg','Text')}</button>${pinBtn}<button onclick="toggleBookmarkMessage('${m.id}')" class="w-7 h-7 rounded-full bg-muted ${m.bookmarked?'text-amber-500':'txt-muted'} cursor-pointer" title="${tr('Könyvjelző','Bookmark')}"><i class="fa-solid fa-star"></i></button><button onclick="openCompareRegenerateModal('${m.id}')" class="w-7 h-7 rounded-full bg-muted txt-sec cursor-pointer" title="${tr('Összehasonlító válasz generálása másik modellel','Generate comparison response with another model')}"><i class="fa-solid fa-scale-balanced"></i></button><button onclick="regenerateConsoleMessage('${m.id}')" class="w-7 h-7 rounded-full bg-muted txt-sec cursor-pointer" title="${tr('Válasz újragenerálása','Regenerate response')}"><i class="fa-solid fa-rotate-right"></i></button><button onclick="branchConsoleSession('${m.id}')" class="w-7 h-7 rounded-full bg-muted txt-sec cursor-pointer" title="${tr('Új ág indítása ebből a pontból','Branch from this message')}"><i class="fa-solid fa-code-branch"></i></button><button onclick="openSingleMessageCompactModal('${m.id}')" class="w-7 h-7 rounded-full bg-muted txt-sec hover:text-emerald-500 cursor-pointer" title="Compress this message"><i class="fa-solid fa-compress"></i></button><button onclick="deleteConsoleMessage('${m.id}')" class="w-7 h-7 rounded-full bg-muted txt-muted hover:text-rose-500 cursor-pointer" title="${tr('Üzenet törlése','Delete message')}"><i class="fa-solid fa-trash"></i></button><button type="button" data-expand-top-btn="${m.id}" onclick="toggleMessageExpand('${m.id}')" class="hidden w-7 h-7 rounded-full bg-muted txt-sec hover:text-indigo-500 cursor-pointer inline-flex items-center justify-center" title="${isExpanded ? 'Collapse message' : 'Expand message'}"><i class="fa-solid fa-chevron-${isExpanded ? 'up' : 'down'}"></i></button></div></div>${skillsRow}${mcpCallsRow}${errorCallout}${thHtml}${debRounds}<div class="v2-markdown ${aiClampCls}" data-msg-id="${m.id}" data-clamp-target="${m.id}" data-clamp-role="ai">${renderMarkdownSafe(ans)}</div><button type="button" data-expand-btn="${m.id}" onclick="toggleMessageExpand('${m.id}')" class="hidden text-xs font-semibold text-indigo-500 hover:text-indigo-400 bg-indigo-500/10 hover:bg-indigo-500/20 border border-indigo-500/25 px-3 py-1 rounded-full cursor-pointer transition-all inline-flex items-center gap-1.5"><i class="fa-solid fa-chevron-${isExpanded ? 'up' : 'down'} text-[10px]"></i> ${isExpanded ? 'Show less' : 'Show more'}</button>${grillPlanBar}${cmpHtml}</div>`;
    }

    function buildGrillPlanActionBar(m, ans) {
      const mode = m.execution_mode || '';
      if (mode !== 'grill_me' && mode !== 'plan') return '';
      const txt = String(ans || '');
      const hasLockedOrPlan = /##\s*(Locked Spec|Step-by-Step Implementation Plan)|###\s*Ready Execution Prompt/i.test(txt);
      let optionBtns = '';
      if (mode === 'grill_me' && !hasLockedOrPlan) {
        const lines = txt.split(/\r?\n/);
        const opts = [];
        for (const ln of lines) {
          const match = ln.match(/^\s*(?:[-*]|\d+[.)])\s+(.+)$/);
          if (match) {
            const rawOpt = match[1].replace(/\*\*/g, '').replace(/`/g, '').trim();
            if (rawOpt.length >= 3 && rawOpt.length <= 180) opts.push(rawOpt);
          }
        }
        if (opts.length >= 2 && opts.length <= 5) {
          optionBtns = `<div class="flex flex-wrap gap-1.5 mb-2">${opts.map((opt, i) => {
            const isRec = /\(Recommended\)/i.test(opt) || i === 0;
            const cls = isRec
              ? 'px-3 py-1.5 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/40 text-amber-400 text-xs font-semibold cursor-pointer text-left'
              : 'px-3 py-1.5 rounded-xl bg-muted hover:bg-indigo-500/15 border brd-soft txt-sec hover:txt-main text-xs cursor-pointer text-left';
            const shortLbl = opt.length > 78 ? opt.slice(0, 75) + '...' : opt;
            return `<button type="button" onclick="replyGrillOption('${m.id}', ${i})" class="${cls}" title="${escapeHtml(opt)}">${escapeHtml(shortLbl)}</button>`;
          }).join('')}</div>`;
          window._grillOptions = window._grillOptions || {};
          window._grillOptions[m.id] = opts;
        }
      }
      const handoffBtns = (hasLockedOrPlan || mode === 'plan') ? `
        <div class="flex flex-wrap items-center gap-2">
          <button type="button" onclick="handoffGrillOrPlanToMode('${m.id}', 'auto_orchestrator')" class="px-3.5 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold cursor-pointer flex items-center gap-1.5 shadow-xs">
            <i class="fa-solid fa-rocket"></i> Launch Auto-Orchestrator
          </button>
          <button type="button" onclick="handoffGrillOrPlanToMode('${m.id}', 'standard')" class="px-3.5 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold cursor-pointer flex items-center gap-1.5 shadow-xs">
            <i class="fa-solid fa-play"></i> Execute in Standard Chat
          </button>
        </div>` : '';
      if (!optionBtns && !handoffBtns) return '';
      return `<div class="mt-3 pt-3 border-t brd-soft space-y-2">${optionBtns}${handoffBtns}</div>`;
    }

    function replyGrillOption(msgId, idx) {
      const opts = (window._grillOptions && window._grillOptions[msgId]) || [];
      const chosen = opts[idx];
      if (!chosen) return;
      const inp = document.getElementById('console-input-textarea');
      if (!inp) return;
      selectConsoleMode('grill_me');
      inp.value = chosen;
      sendConsoleMessage();
    }

    function handoffGrillOrPlanToMode(msgId, targetMode) {
      const raw = (window._rawAnswers && window._rawAnswers[msgId]) || '';
      const readyMatch = raw.match(/###\s*Ready Execution Prompt[\r\n]+([\s\S]+)$/i);
      const execBody = (readyMatch ? readyMatch[1].replace(/^```[a-zA-Z]*\r?\n/, '').replace(/\r?\n```\s*$/, '').trim() : '') || raw.trim();
      const inp = document.getElementById('console-input-textarea');
      if (!inp) return;
      selectConsoleMode(targetMode);
      inp.value = targetMode === 'auto_orchestrator'
        ? `/orchestrator Execute the approved specification/plan below:\n\n${execBody}`
        : `Execute the approved specification/plan below:\n\n${execBody}`;
      sendConsoleMessage();
    }

    async function copyFullMessage(msgId, fmt, btn) {
      const raw = window._rawAnswers[msgId] || '';
      if (!raw) return;
      const txt = fmt === 'text' ? raw.replace(/```[a-zA-Z]*\n[\s\S]*?\n```/g, m => m.replace(/```[a-zA-Z]*\n?/g, '')).replace(/[#*_`>]/g, '').trim() : raw;
      await navigator.clipboard.writeText(txt);
      if (btn) { const o = btn.innerText; btn.innerText = 'OK!'; setTimeout(() => btn.innerText = o, 1500); }
    }

    async function exportChatAs(fmt) {
      if (!currentConsoleSessionData) return;
      if (fmt === 'docx') { window.location.href = `/api/console/export/docx?id=${encodeURIComponent(currentConsoleSessionId)}`; return; }
      if (fmt === 'pdf') { window.location.href = `/api/console/export/pdf?id=${encodeURIComponent(currentConsoleSessionId)}`; return; }
      const title = currentConsoleSessionData.title || tr('Csevegés','Chat');
      let out = `# ${title}\n\n`;
      (currentConsoleSessionData.messages || []).forEach(m => {
        out += `### ${m.role === 'user' ? tr('👤 Felhasználó','👤 User') : '🤖 ' + (m.model || 'AI')} (${m.timestamp || ''})\n\n${m.text || m.answer_text || ''}\n\n---\n\n`;
      });
      if (fmt === 'gdoc') { await navigator.clipboard.writeText(out); alert(tr('Vágólapra másolva! Illeszd be a Google Docs-ba.','Copied to clipboard! Paste into Google Docs.')); return; }
      const blob = new Blob([out], { type: 'text/plain;charset=utf-8' });
      const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = `${title.replace(/[^a-zA-Z0-9_-]/g,'_')}.${fmt}`; a.click();
    }

    function onConsoleInputKeydown(e) { if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); sendConsoleMessage(); } }
    function onConsoleInputTyping() {
      const inp = document.getElementById('console-input-textarea'), sb = document.getElementById('console-steering-bar');
      if (!inp) return;
      if (inp.value.trim()) localStorage.setItem('console_draft_' + (currentConsoleSessionId || 'default'), inp.value);
      else localStorage.removeItem('console_draft_' + (currentConsoleSessionId || 'default'));
      if (sb) sb.classList.toggle('hidden', !(isSessionSending(currentConsoleSessionId) && inp.value.trim()));
      if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
    }

    function abortCurrentConsoleCall() {
      const sid = currentConsoleSessionId;
      const directCid = window._activeConsoleDirectCallId || null;
      const sendState = sid ? activeConsoleSends.get(sid) : null;
      if (sendState?.abortController) { sendState.abortController.abort(); }
      if (sid) {
        abortedConsoleSessions.add(sid);
        activeAsyncSwarmTargets.delete(sid);
        queuedConsoleMessages.delete(sid);
      }
      if (currentConsoleSessionData && currentConsoleSessionData.session_id === sid) {
        currentConsoleSessionData.async_running = false;
        currentConsoleSessionData.swarm_session_id = null;
      }
      stopConsoleLivePolling(sid);
      document.getElementById('console-loading-indicator')?.classList.add('hidden');
      document.getElementById('console-steering-bar')?.classList.add('hidden');
      const inp = document.getElementById('console-input-textarea');
      if (inp && !inp.value && sendState?.inflightPrompt) inp.value = sendState.inflightPrompt;
      if (directCid) {
        fetch(`/api/direct/kill?id=${encodeURIComponent(directCid)}`).catch(() => {});
        if (window._activeConsoleDirectCallId === directCid) window._activeConsoleDirectCallId = null;
      }
      if (sid) {
        fetch('/api/console/session/abort', {
          method: 'POST',
          headers: {'Content-Type':'application/json'},
          body: JSON.stringify({ session_id: sid })
        }).then(r => r.ok ? r.json() : null).then(d => {
          if (d && currentConsoleSessionId === sid) currentConsoleSessionData = d;
          loadConsoleSessions(false);
        }).catch(() => {});
      }
    }

    async function forceKillCurrentConsoleCall(targetCallId = null) {
      const sid = currentConsoleSessionId;
      let cid = (typeof targetCallId === 'string' && targetCallId.trim()) ? targetCallId.trim() : (window._activeConsoleDirectCallId || null);

      let stateData = null;
      try {
        const stRes = await fetch('/api/state');
        if (stRes.ok) stateData = await stRes.json();
      } catch (e) {}

      const directObj = stateData?.direct_activity || latestDirectData;
      const activeCallsList = Object.values(directObj?.active_calls || {}).filter(c => c && c.status === 'RUNNING');

      if (!cid && sid) {
        const matchingForChat = activeCallsList.filter(c => c.conversation_id === sid);
        if (matchingForChat.length > 0) {
          cid = matchingForChat[matchingForChat.length - 1].call_id;
        }
      }

      let killedCallId = null;
      if (cid) {
        try {
          const kr = await fetch(`/api/direct/kill?id=${encodeURIComponent(cid)}`);
          if (kr.ok) killedCallId = cid;
        } catch (e) {}
        if (window._activeConsoleDirectCallId === cid) window._activeConsoleDirectCallId = null;
      }

      const remainingForChat = sid ? activeCallsList.filter(c => c.conversation_id === sid && c.call_id !== cid) : [];
      const activeSwarm = sid ? (stateData?.sessions || latestSessionsData || []).find(s =>
        s && s.active && (s.conversation_id === sid || (s.session_id && s.session_id.includes(sid)))
      ) : null;

      if (!cid && activeSwarm) {
        try {
          await fetch('/api/swarm/resume', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ session_id: activeSwarm.session_id, reply: '', extra_files: [], abort: true })
          });
          killedCallId = activeSwarm.session_id;
        } catch (e) {}
      }

      if (remainingForChat.length === 0) {
        const sendState = sid ? activeConsoleSends.get(sid) : null;
        if (sendState?.abortController) {
          try { sendState.abortController.abort(); } catch (e) {}
        }
        if (sid) {
          activeConsoleSends.delete(sid);
          abortedConsoleSessions.add(sid);
          activeAsyncSwarmTargets.delete(sid);
          queuedConsoleMessages.delete(sid);
        }
        if (currentConsoleSessionData && currentConsoleSessionData.session_id === sid) {
          currentConsoleSessionData.async_running = false;
          currentConsoleSessionData.swarm_session_id = null;
        }
        stopConsoleLivePolling(sid);
        document.getElementById('console-loading-indicator')?.classList.add('hidden');
        document.getElementById('console-steering-bar')?.classList.add('hidden');
        document.getElementById('console-live-swarm-widget')?.classList.add('hidden');
        document.getElementById('console-pause-island')?.classList.add('hidden');
        document.getElementById('console-ai-suggestions')?.classList.add('hidden');
        const inp = document.getElementById('console-input-textarea');
        if (inp && !inp.value && sendState?.inflightPrompt) inp.value = sendState.inflightPrompt;
        if (sid && (!cid || activeSwarm)) {
          try {
            const abRes = await fetch('/api/console/session/abort', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({ session_id: sid })
            });
            if (abRes.ok) {
              const d = await abRes.json();
              if (d && currentConsoleSessionId === sid) currentConsoleSessionData = d;
            }
          } catch (e) {}
        }
      }

      if (typeof updateDashboard === 'function') await updateDashboard();
      if (typeof loadConsoleSessions === 'function') loadConsoleSessions(false);
      if (typeof showV2Toast === 'function') {
        showV2Toast(killedCallId ? `Force killed ${killedCallId}.` : 'No active call found for this chat.');
      }
    }

    async function sendMidFlightSteer() {
      const inp = document.getElementById('console-input-textarea');
      const txt = inp ? inp.value.trim() : '';
      if (!txt) return;
      const activeSwarms = (latestSessionsData || []).filter(s => !!s.active);
      const sw = currentConsoleSessionId ? activeSwarms.find(s => s.session_id && s.session_id.includes(currentConsoleSessionId)) : null;
      if (sw) {
        await fetch('/api/swarm/steer', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ session_id: sw.session_id, text: txt }) });
      } else if (currentConsoleSessionId) {
        await fetch('/api/console/message/steer_append', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({ session_id: currentConsoleSessionId, text: txt }) });
      }
      resetConsoleInputTextarea(inp);
      document.getElementById('console-steering-bar')?.classList.add('hidden');
      showV2Toast(tr('✓ Hozzáfűzve a futó folyamathoz (eddigi munka megtartva)!','✓ Appended to running process (existing work preserved)!'));
      if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
    }

    function queueConsoleMessage() {
      const inp = document.getElementById('console-input-textarea');
      if (!inp || !inp.value.trim() || !currentConsoleSessionId) return;
      queuedConsoleMessages.set(currentConsoleSessionId, inp.value.trim());
      resetConsoleInputTextarea(inp);
      document.getElementById('console-steering-bar')?.classList.add('hidden');
    }

    async function saveConsoleMessageDraft(btn) {
      if (pendingAttachmentUploads.size > 0) {
        await Promise.allSettled(Array.from(pendingAttachmentUploads));
      }
      const inp = document.getElementById('console-input-textarea');
      const rawText = inp ? inp.value.trim() : '';
      const artifactBlocks = (stagedArtifacts || []).map(buildArtifactMarkdownBlock).filter(Boolean).join('\n\n');
      const text = (rawText && artifactBlocks) ? `${rawText}\n\n${artifactBlocks}` : (rawText || artifactBlocks);
      if (!text && !stagedAttachments.length && !stagedReferencedSessions.length) {
        showV2Toast(tr('Nincs mit elmenteni (üres üzenet).', 'Nothing to save (empty message).'));
        return;
      }
      if (!currentConsoleSessionId) await createNewConsoleSession();
      const targetSid = currentConsoleSessionId;
      const orig = btn ? btn.innerHTML : '';
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin text-[11px]"></i><span>Saving...</span>';
      }
      try {
        const resp = await fetch('/api/console/message/save_draft', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            session_id: targetSid,
            prompt: text,
            attachments: stagedAttachments,
            referenced_sessions: stagedReferencedSessions
          })
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          throw new Error(data.error || 'Failed to save message');
        }
        if (currentConsoleSessionId === targetSid && data.session) {
          currentConsoleSessionData = data.session;
          localStorage.removeItem('console_draft_' + (targetSid || 'default'));
          if (inp) resetConsoleInputTextarea(inp);
          stagedAttachments = [];
          stagedArtifacts = [];
          stagedReferencedSessions = [];
          _stagedAttachmentsOpen = false;
          _stagedArtifactsOpen = false;
          renderStagedAttachments();
          renderStagedArtifacts();
          renderConsoleChat();
          if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
          if (typeof loadContextBreakdown === 'function') loadContextBreakdown(false);
          if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
        }
        loadConsoleSessions(false);
        showV2Toast(tr('💾 Üzenet elmentve a chatbe (AI-válasz nélkül).', '💾 Message saved to chat (without AI reply).'));
      } catch (e) {
        alert('Save error: ' + e.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = orig;
        }
      }
    }

    async function sendConsoleMessage() {
      if (isSessionSending(currentConsoleSessionId) || isCurrentChatJobRunning()) {
        const inpCheck = document.getElementById('console-input-textarea');
        const txtCheck = inpCheck ? inpCheck.value.trim() : '';
        if (txtCheck) {
          await sendMidFlightSteer();
          return;
        }
        notifyActiveChatJobExists();
        return;
      }
      if (pendingAttachmentUploads.size > 0) {
        await Promise.allSettled(Array.from(pendingAttachmentUploads));
      }
      const inp = document.getElementById('console-input-textarea');
      const rawText = inp ? inp.value.trim() : '';
      const artifactBlocks = (stagedArtifacts || []).map(buildArtifactMarkdownBlock).filter(Boolean).join('\n\n');
      const text = (rawText && artifactBlocks) ? `${rawText}\n\n${artifactBlocks}` : (rawText || artifactBlocks);
      if (!text && !stagedAttachments.length && !stagedReferencedSessions.length) return;
      if (!currentConsoleSessionId) await createNewConsoleSession();

      const targetSid = currentConsoleSessionId;
      const isCmp = document.getElementById('console-compare-toggle')?.checked;
      const isSlashOrch = text && text.trim().toLowerCase().startsWith('/orchestrator');
      const isSlashGrill = text && /^\/grill(-me)?(\s|$)/i.test(text.trim());
      const isSlashPlan = text && /^\/plan(\s|$)/i.test(text.trim());
      const effectiveExecMode = isSlashOrch ? 'auto_orchestrator' : isSlashGrill ? 'grill_me' : isSlashPlan ? 'plan' : currentConsoleMode;
      const isSingleExec = (effectiveExecMode === 'standard' || effectiveExecMode === 'grill_me' || effectiveExecMode === 'plan');
      const orchSdkOpts = (effectiveExecMode === 'auto_orchestrator') ? {
        review_plan: !!document.getElementById('console-orch-review-plan')?.checked || /\s--review(\s|$)/i.test(text),
        allow_file_edits: !!document.getElementById('console-orch-allow-edits')?.checked || /\s--(edit|edits|write)(\s|$)/i.test(text),
        orchestrator_model: document.getElementById('console-orch-model-select')?.value || 'gemini-4-neon',
      } : null;
      const payload = {
        session_id: targetSid,
        prompt: text,
        model: document.getElementById('console-model-select')?.value || 'gemini-4-neon',
        thinking_level: document.getElementById('console-thinking-select')?.value || 'HIGH',
        attachments: stagedAttachments,
        compare_model: isCmp ? document.getElementById('console-compare-model-select')?.value : null,
        compare_thinking_level: isCmp ? (document.getElementById('console-compare-thinking-select')?.value || 'HIGH') : 'HIGH',
        referenced_sessions: stagedReferencedSessions,
        web_search: isWebSearchActive,
        execution_mode: effectiveExecMode,
        custom_swarm_config: (effectiveExecMode === 'custom_swarm' && activeConsoleCustomSwarmConfig) ? activeConsoleCustomSwarmConfig : null,
        sdk_options: isSingleExec ? collectConsoleSdkOptions() : orchSdkOpts,
        enable_checkpoints: !!document.getElementById('console-checkpoints-toggle')?.checked,
        use_rag: !!document.getElementById('console-rag-toggle')?.checked,
        auto_inject: !!document.getElementById('console-autoinject-toggle')?.checked,
        circuit_breaker_usd: parseFloat(document.getElementById('console-circuit-breaker')?.value || '0') || 0,
        ...collectConsoleContextScopePayload()
      };

      const abortCtrl = new AbortController();
      document.getElementById('console-loading-indicator')?.classList.remove('hidden');
      localStorage.removeItem('console_draft_' + (targetSid || 'default'));
      resetConsoleInputTextarea(inp);
      startConsoleLivePolling(targetSid, { abortController: abortCtrl, inflightPrompt: text, mode: payload.execution_mode });

      let keptAsyncRunning = false;
      try {
        const useSseStream = (isSingleExec && !payload.compare_model);
        const endpointUrl = useSseStream ? '/api/console/message/stream' : '/api/console/message/send';
        const resp = await fetch(endpointUrl, { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload), signal:abortCtrl.signal });
        if (resp.ok) {
          let data = null;
          const ct = (resp.headers.get('content-type') || '').toLowerCase();
          if (useSseStream && ct.includes('text/event-stream') && resp.body && typeof resp.body.getReader === 'function') {
            const reader = resp.body.getReader();
            const decoder = new TextDecoder('utf-8');
            let buf = '';
            let liveThoughtChars = 0;
            let liveAnswerChars = 0;
            let liveAnswerPreview = '';
            const loadTxt = document.getElementById('console-loading-text');
            while (true) {
              const { value, done } = await reader.read();
              if (done) break;
              buf += decoder.decode(value, { stream: true });
              const frames = buf.split('\n\n');
              buf = frames.pop() || '';
              for (const frame of frames) {
                const lines = frame.split('\n');
                let evName = 'message';
                let dataLine = '';
                for (const ln of lines) {
                  if (ln.startsWith('event:')) evName = ln.slice(6).trim();
                  else if (ln.startsWith('data:')) dataLine += ln.slice(5).trim();
                }
                if (!dataLine) continue;
                try {
                  const evObj = JSON.parse(dataLine);
                  if (evName === 'thought' && evObj.delta) {
                    liveThoughtChars += evObj.delta.length;
                    if (loadTxt && currentConsoleSessionId === targetSid) {
                      loadTxt.innerText = `Thinking... (${liveThoughtChars.toLocaleString()} chars)`;
                    }
                  } else if (evName === 'answer' && evObj.delta) {
                    liveAnswerChars += evObj.delta.length;
                    liveAnswerPreview = (liveAnswerPreview + evObj.delta).slice(-140).replace(/\s+/g, ' ');
                    if (loadTxt && currentConsoleSessionId === targetSid) {
                      loadTxt.innerText = `Streaming answer (${liveAnswerChars.toLocaleString()} chars): ${liveAnswerPreview}`;
                    }
                  } else if (evName === 'interaction_request' && evObj.interaction_id) {
                    if (currentConsoleSessionId === targetSid) {
                      renderInteractiveQuestionCard(evObj);
                      if (loadTxt) loadTxt.innerText = 'Waiting for your answer...';
                    }
                  } else if (evName === 'interaction_resolved' && evObj.interaction_id) {
                    clearInteractiveQuestionCard(evObj.interaction_id);
                    if (loadTxt && currentConsoleSessionId === targetSid) {
                      loadTxt.innerText = 'Answer received — continuing...';
                    }
                  } else if (evName === 'done' && evObj.session) {
                    data = evObj.session;
                  } else if (evName === 'error') {
                    throw new Error(evObj.error || 'Stream error');
                  }
                } catch (parseErr) {
                  if (evName === 'error') throw parseErr;
                }
              }
            }
          } else {
            data = await resp.json();
          }
          if (!data) throw new Error('Empty response from server');
          const st = activeConsoleSends.get(targetSid);
          if (st) st.inflightPrompt = '';
          if (data.async_running && data.swarm_session_id) {
            keptAsyncRunning = true;
            activeAsyncSwarmTargets.set(targetSid, { swSessionId: data.swarm_session_id, lastProbeAt: 0 });
          }
          if (currentConsoleSessionId === targetSid) {
            currentConsoleSessionData = data;
            localStorage.removeItem('console_draft_' + (targetSid || 'default'));
            stagedAttachments = []; stagedArtifacts = []; stagedReferencedSessions = [];
            _stagedAttachmentsOpen = false;
            _stagedArtifactsOpen = false;
            const newMsgs = data.messages || [];
            for (let i = newMsgs.length - 1; i >= 0; i--) {
              if (newMsgs[i].role !== 'user') {
                window._userCollapsedMessages?.delete(newMsgs[i].id);
                window._expandedMessages?.add(newMsgs[i].id);
                break;
              }
            }
            renderStagedAttachments(); renderStagedArtifacts(); renderConsoleChat();
            if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
            if (!keptAsyncRunning && typeof loadContextBreakdown === 'function') loadContextBreakdown(false);
            if (!keptAsyncRunning && debugLoopState.active && debugLoopState.awaitingAiResponse) {
              setTimeout(() => onDebugLoopAiResponseReceived(), 500);
            }
          }
          loadConsoleSessions(false);
        } else {
          const err = await resp.json().catch(()=>({error:resp.statusText}));
          if (currentConsoleSessionId === targetSid && inp && text) inp.value = text;
          if (debugLoopState.awaitingAiResponse) {
            debugLoopState.awaitingAiResponse = false;
            debugLoopState.active = false;
            _updateDebugLoopBadge();
          }
          alert(tr('Hiba: ','Error: ') + (err.error || resp.statusText));
        }
      } catch(e) {
        if (e.name !== 'AbortError') alert(tr('Hálózati hiba: ','Network error: ') + e.message);
        if (currentConsoleSessionId === targetSid && inp && text) inp.value = text;
        if (debugLoopState.awaitingAiResponse) {
          debugLoopState.awaitingAiResponse = false;
          debugLoopState.active = false;
          _updateDebugLoopBadge();
        }
      } finally {
        if (!keptAsyncRunning) {
          stopConsoleLivePolling(targetSid);
          if (currentConsoleSessionId === targetSid) {
            clearInteractiveQuestionCard();
            document.getElementById('console-steering-bar')?.classList.add('hidden');
            const queued = queuedConsoleMessages.get(targetSid);
            if (queued) {
              queuedConsoleMessages.delete(targetSid);
              setTimeout(() => { if (inp && currentConsoleSessionId === targetSid) { inp.value = queued; sendConsoleMessage(); } }, 300);
            }
          }
        }
      }
    }

    function clearInteractiveQuestionCard(ixId) {
      const card = document.getElementById('console-interaction-card');
      if (!card) return;
      if (ixId && card.dataset.interactionId && card.dataset.interactionId !== ixId) return;
      card.remove();
    }

    function renderInteractiveQuestionCard(evObj) {
      clearInteractiveQuestionCard();
      const loadingBar = document.getElementById('console-loading-indicator');
      if (!loadingBar || !loadingBar.parentNode) return;
      const ixId = evObj.interaction_id;
      const sid = evObj.session_id || currentConsoleSessionId;
      const qText = String(evObj.question || '').trim();
      const opts = Array.isArray(evObj.options) ? evObj.options : [];
      const multi = !!evObj.allow_multi_select;
      const recIdx = Number.isInteger(evObj.recommended_index) ? evObj.recommended_index : 0;

      window._activeInteraction = { interaction_id: ixId, session_id: sid, options: opts, multi };

      const card = document.createElement('div');
      card.id = 'console-interaction-card';
      card.dataset.interactionId = ixId;
      card.className = 'mx-5 my-3 p-4 rounded-2xl border border-amber-500/40 bg-amber-500/10 space-y-3 shadow-sm flex-shrink-0';

      const optsHtml = opts.map((opt, i) => {
        const isRec = i === recIdx;
        if (multi) {
          return `<label class="flex items-start gap-2.5 p-2.5 rounded-xl border ${isRec ? 'border-amber-500/50 bg-amber-500/10' : 'brd-soft bg-surface'} cursor-pointer hover:border-indigo-500/50 text-xs">
            <input type="checkbox" class="mt-0.5 accent-amber-500 ix-multi-cb" value="${escapeHtml(opt)}">
            <span class="txt-main">${escapeHtml(opt)}</span>
          </label>`;
        }
        const btnCls = isRec
          ? 'w-full text-left px-3.5 py-2 rounded-xl bg-amber-500/20 hover:bg-amber-500/30 border border-amber-500/50 text-amber-200 text-xs font-semibold cursor-pointer transition-all'
          : 'w-full text-left px-3.5 py-2 rounded-xl bg-surface hover:bg-indigo-500/15 border brd-soft txt-main text-xs cursor-pointer transition-all';
        return `<button type="button" onclick="submitInteractiveQuestionReply('${escapeHtml(ixId)}', { optionIndex: ${i} })" class="${btnCls}">${escapeHtml(opt)}</button>`;
      }).join('');

      const multiSubmitHtml = multi
        ? `<button type="button" onclick="submitInteractiveQuestionReply('${escapeHtml(ixId)}', { multi: true })" class="px-3.5 py-1.5 rounded-xl bg-amber-600 hover:bg-amber-500 text-white text-xs font-semibold cursor-pointer">Submit Selection</button>`
        : '';

      card.innerHTML = `
        <div class="flex items-center justify-between gap-2">
          <div class="flex items-center gap-2 text-xs font-bold text-amber-400">
            <i class="fa-solid fa-circle-question"></i>
            <span>Grill-Me Interactive Question</span>
          </div>
          <button type="button" onclick="submitInteractiveQuestionReply('${escapeHtml(ixId)}', { skipped: true })" class="px-2.5 py-1 rounded-lg bg-muted txt-muted hover:txt-main text-[11px] cursor-pointer">Skip</button>
        </div>
        <div class="text-sm font-medium txt-main leading-relaxed">${escapeHtml(qText)}</div>
        <div class="space-y-1.5">${optsHtml}</div>
        <div class="flex flex-wrap items-center gap-2 pt-1">
          ${multiSubmitHtml}
          <input id="ix-freeform-input-${escapeHtml(ixId)}" type="text" placeholder="Or type a custom answer..." onkeydown="if(event.key==='Enter'){event.preventDefault();submitInteractiveQuestionReply('${escapeHtml(ixId)}',{freeform:true});}" class="flex-1 min-w-[200px] px-3 py-1.5 rounded-xl bg-surface border brd-soft text-xs txt-main focus:outline-none focus:border-amber-500" />
          <button type="button" onclick="submitInteractiveQuestionReply('${escapeHtml(ixId)}', { freeform: true })" class="px-3.5 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold cursor-pointer">Send</button>
        </div>
      `;
      loadingBar.parentNode.insertBefore(card, loadingBar);
      const msgsEl = document.getElementById('console-messages-container');
      if (msgsEl) msgsEl.scrollTop = msgsEl.scrollHeight;
    }

    async function submitInteractiveQuestionReply(ixId, modeOpts) {
      const card = document.getElementById('console-interaction-card');
      const st = window._activeInteraction || {};
      const sid = st.session_id || currentConsoleSessionId;
      const opts = st.options || [];
      let selectedOptions = [];
      let freeform = '';
      let skipped = false;

      if (modeOpts && modeOpts.skipped) {
        skipped = true;
      } else if (modeOpts && modeOpts.multi) {
        if (card) {
          card.querySelectorAll('.ix-multi-cb:checked').forEach(cb => selectedOptions.push(cb.value));
        }
        const inpEl = document.getElementById('ix-freeform-input-' + ixId);
        if (inpEl && inpEl.value.trim()) freeform = inpEl.value.trim();
        if (!selectedOptions.length && !freeform) return;
      } else if (modeOpts && modeOpts.freeform) {
        const inpEl = document.getElementById('ix-freeform-input-' + ixId);
        freeform = (inpEl ? inpEl.value : '').trim();
        if (!freeform) return;
      } else if (modeOpts && Number.isInteger(modeOpts.optionIndex)) {
        const picked = opts[modeOpts.optionIndex];
        if (picked) selectedOptions = [picked];
      }

      if (card) {
        card.querySelectorAll('button, input').forEach(el => { el.disabled = true; });
      }
      try {
        await fetch('/api/console/interaction_reply', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            session_id: sid,
            interaction_id: ixId,
            selected_options: selectedOptions,
            freeform_response: freeform,
            skipped,
          }),
        });
      } catch (err) {
        console.error('Interaction reply failed:', err);
      }
    }

    async function deleteConsoleMessage(msgId) {
      if (!confirm(tr('Törlöd ezt az üzenetet?','Delete this message?'))) return;
      const r = await fetch('/api/console/message/delete', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ session_id: currentConsoleSessionId, message_id: msgId }) });
      if (r.ok) { currentConsoleSessionData = await r.json(); renderConsoleChat(); loadConsoleSessions(false); loadContextBreakdown(false); }
    }

    window._inlineEditState = window._inlineEditState || {};

    function renderInlineEditAttachments(msgId) {
      const cont = document.getElementById('inline-edit-attachments-' + msgId);
      if (!cont) return;
      const st = window._inlineEditState?.[msgId];
      if (!st || !st.attachments || !st.attachments.length) {
        cont.innerHTML = `<span class="text-[11px] txt-muted italic">${tr('Nincsenek csatolt fájlok','No attached files')}</span>`;
        return;
      }
      cont.innerHTML = st.attachments.map((p, idx) => {
        const fname = p.split(/[\\/]/).pop();
        const isImg = isImagePath(p);
        const thumb = isImg
          ? `<img src="${getAttachmentPreviewUrl(p)}" alt="${escapeHtml(fname)}" onclick="openImageLightbox(${escapeHtml(JSON.stringify(getAttachmentPreviewUrl(p)))}, ${escapeHtml(JSON.stringify(fname))})" class="w-6 h-6 rounded object-cover border border-white/25 cursor-zoom-in" />`
          : '📄';
        return `
        <span class="px-2.5 py-0.5 rounded-full bg-white/10 border border-white/20 text-xs font-mono flex items-center gap-1.5 shadow-xs">
          ${thumb} ${escapeHtml(fname)}
          <button type="button" onclick="removeInlineEditAttachment('${msgId}', ${idx})" class="text-rose-300 hover:text-rose-100 cursor-pointer ml-0.5" title="${tr('Fájl eltávolítása','Remove file')}">
            <i class="fa-solid fa-xmark text-[10px]"></i>
          </button>
        </span>`;
      }).join('');
    }

    function removeInlineEditAttachment(msgId, idx) {
      if (!window._inlineEditState?.[msgId]) return;
      window._inlineEditState[msgId].attachments.splice(idx, 1);
      renderInlineEditAttachments(msgId);
    }

    function handleInlineEditFileInput(msgId, ev) {
      const files = ev.target?.files;
      if (!files || !files.length || !window._inlineEditState?.[msgId]) return;
      uploadFilesToInlineEdit(msgId, Array.from(files));
      if (ev.target) ev.target.value = '';
    }

    function uploadFilesToInlineEdit(msgId, files) {
      if (!window._inlineEditState?.[msgId]) return;
      Array.from(files || []).forEach(async file => {
        try {
          const uploadBody = await fileToUploadPayload(file);
          const r = await fetch('/api/console/upload', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(uploadBody)
          });
          if (r.ok) {
            const d = await r.json();
            if (d.path && !window._inlineEditState[msgId].attachments.includes(d.path)) {
              window._inlineEditState[msgId].attachments.push(d.path);
              renderInlineEditAttachments(msgId);
            }
          }
        } catch (err) {
          console.error('File upload error for inline edit:', err);
        }
      });
    }

    function openRegenSelectorForInlineEdit(msgId) {
      openRegenerateSelectorModal(msgId, 'inline_edit');
    }

    function editConsoleUserMessage(msgId) {
      const messages = currentConsoleSessionData?.messages || [];
      const idx = messages.findIndex(m => m.id === msgId);
      const msg = idx !== -1 ? messages[idx] : null;
      const bubble = document.getElementById('cmsg-bubble-' + msgId);
      if (!msg || !bubble) return;

      // Detect original response model or swarm mode
      const aiMsg = messages.slice(idx + 1).find(m => m.role !== 'user');
      let origMode = null;
      let origModel = 'gemini-4-argon';
      let origThinking = 'HIGH';
      if (aiMsg) {
        if (aiMsg.execution_mode) {
          origMode = aiMsg.execution_mode;
          origModel = 'swarm-' + origMode;
        } else if (aiMsg.model && aiMsg.model.startsWith('swarm-')) {
          origMode = aiMsg.model.replace('swarm-', '');
          origModel = aiMsg.model;
        } else if (aiMsg.model) {
          origModel = aiMsg.model;
        }
        if (aiMsg.thinking_level) origThinking = aiMsg.thinking_level;
      } else {
        if (typeof currentConsoleExecutionMode !== 'undefined' && currentConsoleExecutionMode && currentConsoleExecutionMode !== 'standard') {
          origMode = currentConsoleExecutionMode;
          origModel = 'swarm-' + origMode;
        } else {
          origModel = document.getElementById('console-model-select')?.value || 'gemini-4-argon';
          origThinking = document.getElementById('console-thinking-select')?.value || 'HIGH';
        }
      }

      window._inlineEditState[msgId] = {
        text: msg.text || '',
        attachments: [...(msg.attachments || [])],
        origMode: origMode,
        origModel: origModel,
        origThinking: origThinking,
        selectedMode: origMode,
        selectedModel: origModel,
        selectedThinking: origThinking
      };

      bubble.className = 'w-full rounded-3xl p-4 island border-2 border-indigo-500/50 space-y-3 shadow-lg';
      bubble.innerHTML = `
        <div class="flex items-center justify-between pb-1 border-b brd-soft text-xs">
          <span class="font-bold text-indigo-500 flex items-center gap-1.5"><i class="fa-solid fa-pen"></i> ${tr('Üzenet helyben szerkesztése (az alatta lévő válaszok újragenerálódnak)','Edit message inline (following responses will regenerate)')}</span>
          <button type="button" onclick="openRegenSelectorForInlineEdit('${msgId}')" class="px-2.5 py-1 rounded-full text-xs font-mono font-bold bg-indigo-500/15 hover:bg-indigo-500/25 text-indigo-400 border border-indigo-500/30 flex items-center gap-1.5 transition-all cursor-pointer shadow-xs" title="${tr('Kattints a válaszadó modell vagy Swarm módosításához','Click to change responding model or Swarm')}">
            <span id="inline-edit-badge-${msgId}">${formatModelOrSwarmName(origMode, origModel)}</span>
            <i class="fa-solid fa-gear text-[10px] opacity-75"></i>
          </button>
        </div>
        <textarea id="inline-edit-ta-${msgId}" rows="5" class="w-full rounded-2xl bg-muted border brd-soft p-3 text-sm txt-main font-sans focus:outline-none focus:ring-2 focus:ring-indigo-500/40 resize-y custom-scroll" placeholder="${tr('Írd be a módosított üzenetet...','Enter modified message...')}"></textarea>
        
        <div class="space-y-1.5 pt-1">
          <div class="flex items-center justify-between text-xs txt-muted font-medium">
            <span class="flex items-center gap-1"><i class="fa-solid fa-paperclip"></i> ${tr('Csatolt fájlok:','Attached files:')}</span>
            <div class="flex items-center gap-1.5">
              <label class="px-2.5 py-1 rounded-full bg-amber-500/10 hover:bg-amber-500/20 border border-amber-500/30 text-[11px] font-semibold text-amber-600 dark:text-amber-400 cursor-pointer flex items-center gap-1 shadow-xs transition-all" title="${tr('Szöveges fájl (.txt, .json, .yaml, .ps1, .md...) beszúrása Markdown Artifactként az üzenetbe','Insert text file as Markdown Artifact into message')}">
                <i class="fa-solid fa-code"></i> ${tr('Artifact beszúrása','Insert Artifact')}
                <input type="file" multiple accept=".txt,.json,.yaml,.yml,.ps1,.psm1,.psd1,.md,.py,.js,.ts,.tsx,.jsx,.css,.html,.htm,.xml,.csv,.tsv,.sql,.fx,.sh,.bat,.cmd,.ini,.cfg,.toml,.log,.env,.gitignore" class="hidden" onchange="handleInlineEditArtifactInput('${msgId}', event)">
              </label>
              <label class="px-2.5 py-1 rounded-full bg-muted border brd-soft text-[11px] font-semibold txt-sec hover:txt-main cursor-pointer flex items-center gap-1 shadow-xs transition-all">
                <i class="fa-solid fa-plus text-indigo-400"></i> ${tr('Fájl feltöltése','Upload file')}
                <input type="file" multiple class="hidden" onchange="handleInlineEditFileInput('${msgId}', event)">
              </label>
            </div>
          </div>
          <div id="inline-edit-attachments-${msgId}" class="flex flex-wrap items-center gap-1.5 min-h-[26px]"></div>
        </div>

        <div class="flex items-center justify-between pt-2 border-t brd-soft text-xs">
          <span class="text-[11px] txt-muted italic">${tr('Húzz ide fájlokat (Drag & Drop) a csatoláshoz','Drag & drop files here to attach')}</span>
          <div class="flex items-center gap-2">
            <button type="button" onclick="cancelInlineEditMessage()" class="px-3.5 py-1.5 rounded-full bg-muted border brd-soft text-xs font-semibold txt-sec hover:txt-main cursor-pointer" title="${tr('Szerkesztés elvetése','Cancel editing')}">${tr('Mégse','Cancel')}</button>
            <button type="button" onclick="saveInlineEditMessage('${msgId}', true)" class="px-3.5 py-1.5 rounded-full bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold shadow-sm cursor-pointer flex items-center gap-1.5" title="${tr('Módosítás mentése újragenerálás nélkül','Save changes without regenerating')}"><i class="fa-solid fa-floppy-disk"></i> ${tr('Mentés','Save')}</button>
            <button type="button" onclick="saveInlineEditMessage('${msgId}', false)" class="px-4 py-1.5 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold shadow-sm cursor-pointer flex items-center gap-1.5" title="${tr('Módosítás mentése és újragenerálás','Save changes and regenerate')}"><i class="fa-solid fa-check"></i> ${tr('Mentés és újragenerálás','Save & regenerate')}</button>
          </div>
        </div>
      `;

      const ta = document.getElementById('inline-edit-ta-' + msgId);
      if (ta) {
        ta.value = msg.text || '';
        ta.style.height = Math.min(Math.max(ta.scrollHeight + 12, 110), 420) + 'px';
        ta.focus();
        ta.addEventListener('dragover', e => { e.preventDefault(); ta.classList.add('ring-2', 'ring-indigo-500'); });
        ta.addEventListener('dragleave', e => { e.preventDefault(); ta.classList.remove('ring-2', 'ring-indigo-500'); });
        ta.addEventListener('drop', e => {
          e.preventDefault();
          ta.classList.remove('ring-2', 'ring-indigo-500');
          if (e.dataTransfer?.files?.length) {
            uploadFilesToInlineEdit(msgId, Array.from(e.dataTransfer.files));
          }
        });
        ta.addEventListener('paste', e => {
          const imgs = extractClipboardImageFiles(e.clipboardData);
          if (imgs.length) {
            if (!e.clipboardData?.getData('text/plain')) e.preventDefault();
            uploadFilesToInlineEdit(msgId, imgs);
            showV2Toast(tr(`📋 ${imgs.length} kép beillesztve a szerkesztett üzenetbe`, `📋 Pasted ${imgs.length} image(s) into edited message`));
          }
        });
      }
      renderInlineEditAttachments(msgId);
    }

    function cancelInlineEditMessage() {
      window._inlineEditState = {};
      renderConsoleChat(false);
    }

    function isCurrentChatJobRunning() {
      if (isSessionSending(currentConsoleSessionId)) return true;
      if (currentConsoleSessionData && currentConsoleSessionData.async_running) return true;
      if (currentConsoleSessionId && Array.isArray(latestSessionsData)) {
        const sw = latestSessionsData.find(s => s && s.active && (
          (s.conversation_id && s.conversation_id === currentConsoleSessionId) ||
          (s.session_id && s.session_id.includes(currentConsoleSessionId))
        ));
        if (sw) return true;
      }
      return false;
    }

    function notifyActiveChatJobExists() {
      const msg = tr(
        'Ehhez a chathez már fut egy aktív folyamat! Egyszerre csak 1 aktív job tartozhat egy chathez.',
        'An active job is already running for this chat! Only 1 active job is allowed per chat.'
      );
      if (typeof showV2Toast === 'function') showV2Toast(msg, 'warning');
      else alert(msg);
    }

    async function saveInlineEditMessage(msgId, saveOnly = false) {
      if (!saveOnly && isCurrentChatJobRunning()) { notifyActiveChatJobExists(); return; }
      const ta = document.getElementById('inline-edit-ta-' + msgId);
      const msg = (currentConsoleSessionData?.messages || []).find(m => m.id === msgId);
      const st = window._inlineEditState?.[msgId];
      if (!ta || !msg) return;
      const nt = ta.value.trim();
      if (!nt) { alert(tr('Az üzenet nem lehet üres.','Message cannot be empty.')); return; }

      const atts = st ? st.attachments : (msg.attachments || []);
      const mode = st ? st.selectedMode : null;
      const model = st ? st.selectedModel : null;
      const thinking = st ? st.selectedThinking : null;

      const textChanged = nt !== (msg.text || '').trim();
      const attsChanged = JSON.stringify(atts) !== JSON.stringify(msg.attachments || []);
      const configChanged = !saveOnly && ((mode && mode !== st?.origMode) || (model && model !== st?.origModel));
      if (!textChanged && !attsChanged && !configChanged) {
        cancelInlineEditMessage();
        return;
      }

      const targetSid = currentConsoleSessionId;
      if (!saveOnly) {
        document.getElementById('console-loading-indicator')?.classList.remove('hidden');
        startConsoleLivePolling(targetSid, { mode: mode || currentConsoleMode });
      }
      let keptAsyncRunning = false;
      try {
        const payload = saveOnly ? {
          session_id: targetSid,
          message_id: msgId,
          new_text: nt,
          attachments: atts,
          save_only: true
        } : {
          session_id: targetSid,
          message_id: msgId,
          new_text: nt,
          attachments: atts,
          execution_mode: mode,
          model: model,
          thinking_level: thinking,
          custom_swarm_config: (mode === 'custom_swarm' && activeConsoleCustomSwarmConfig) ? activeConsoleCustomSwarmConfig : null,
          sdk_options: (!mode || mode === 'standard') ? collectConsoleSdkOptions() : null,
        };
        const r = await fetch('/api/console/message/edit', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        if (r.ok) {
          const d = await r.json();
          if (!saveOnly && d.async_running && d.swarm_session_id) {
            keptAsyncRunning = true;
            activeAsyncSwarmTargets.set(targetSid, { swSessionId: d.swarm_session_id, lastProbeAt: 0 });
          }
          if (currentConsoleSessionId === targetSid) {
            currentConsoleSessionData = d;
            window._inlineEditState = {};
            renderConsoleChat(!saveOnly);
            if (!keptAsyncRunning) loadContextBreakdown(false);
            if (saveOnly && typeof showV2Toast === 'function') showV2Toast(tr('✓ Üzenet mentve', '✓ Message saved'));
          }
          loadConsoleSessions(false);
        } else {
          const err = await r.json().catch(() => ({ error: r.statusText }));
          alert(tr('Hiba a szerkesztés mentése során: ', 'Error saving message edit: ') + (err.error || r.statusText));
        }
      } catch (e) {
        alert(tr('Hálózati hiba: ', 'Network error: ') + e.message);
      } finally {
        if (!saveOnly && !keptAsyncRunning) {
          stopConsoleLivePolling(targetSid);
        }
      }
    }

    let latestContextBreakdown = null;
    let _cbFilesSortMode = 'default';
    let _cbMessagesSortMode = 'default';
    let _cbArtifactsSortMode = 'default';
    let _cbArtifactsTab = 'ai';

    function setContextArtifactsTab(tab) {
      _cbArtifactsTab = (tab === 'user') ? 'user' : 'ai';
      if (latestContextBreakdown) renderContextBreakdown(latestContextBreakdown);
    }

    function setContextFilesSort(mode) {
      _cbFilesSortMode = mode || 'default';
      if (latestContextBreakdown) renderContextBreakdown(latestContextBreakdown);
    }

    function setContextMessagesSort(mode) {
      _cbMessagesSortMode = mode || 'default';
      if (latestContextBreakdown) renderContextBreakdown(latestContextBreakdown);
    }

    function setContextArtifactsSort(mode) {
      _cbArtifactsSortMode = mode || 'default';
      if (latestContextBreakdown) renderContextBreakdown(latestContextBreakdown);
    }

    function toggleContextBreakdownDrawer() {
      const dr = document.getElementById('v2-context-breakdown-modal');
      if (!dr) return;
      const wasHidden = dr.classList.contains('hidden');
      dr.classList.toggle('hidden');
      if (wasHidden) loadContextBreakdown(true);
    }

    async function loadContextBreakdown(forceRenderDetails = false) {
      if (!currentConsoleSessionId) return;
      const model = document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      try {
        const r = await fetch(`/api/console/session/context_breakdown?id=${encodeURIComponent(currentConsoleSessionId)}&model=${encodeURIComponent(model)}`);
        if (!r.ok) return;
        const d = await r.json();
        if (d.error) return;
        latestContextBreakdown = d;
        const lbl = document.getElementById('v2-ctx-window-label');
        const btn = document.getElementById('v2-ctx-window-btn');
        const tokSpan = document.getElementById('console-chat-tokens-val');
        if (tokSpan && d.total_tokens_est && currentConsoleSessionData && currentConsoleSessionData.aggregated_stats) {
          const cost = Number(currentConsoleSessionData.aggregated_stats.cost_usd || 0).toFixed(4);
          tokSpan.innerText = `${Number(d.total_tokens_est).toLocaleString()} tok ($${cost})`;
        }
        const totK = d.total_tokens_est >= 1000 ? (d.total_tokens_est / 1000).toFixed(1) + 'k' : d.total_tokens_est;
        const limM = (d.context_window_limit / 1000000).toFixed(1) + 'M';
        if (lbl) lbl.innerText = `${totK} / ${limM} tok (${d.usage_percent}%)`;
        if (btn) {
          btn.className = d.usage_percent >= 85
            ? 'px-3 py-1.5 rounded-full bg-rose-500/15 border border-rose-500/40 text-xs font-mono font-bold text-rose-500 flex items-center gap-1.5 cursor-pointer'
            : (d.usage_percent >= 65
              ? 'px-3 py-1.5 rounded-full bg-amber-500/15 border border-amber-500/40 text-xs font-mono font-bold text-amber-600 flex items-center gap-1.5 cursor-pointer'
              : 'px-3 py-1.5 rounded-full bg-muted border brd-soft text-xs font-mono font-medium txt-sec hover:txt-main flex items-center gap-1.5 cursor-pointer');
        }
        const dr = document.getElementById('v2-context-breakdown-modal');
        if (forceRenderDetails || (dr && !dr.classList.contains('hidden'))) {
          renderContextBreakdown(d);
        }
        if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
      } catch(e) { console.error('Breakdown err:', e); }
    }

    function renderContextBreakdown(d) {
      const sumEl = document.getElementById('v2-cb-summary');
      const barEl = document.getElementById('v2-cb-stacked-bar');
      const legEl = document.getElementById('v2-cb-legend');
      const listsEl = document.getElementById('v2-cb-lists');
      if (!d || !barEl || !legEl || !listsEl) return;

      const lim = d.context_window_limit || 2000000;
      const cats = d.categories || {};
      const am = d.ai_studio_meta || {};
      if (sumEl) {
        if (am && am.total_tokens) {
          sumEl.innerText = `${Number(am.total_tokens).toLocaleString()} / ${lim.toLocaleString()} ${tr('AI Studio token','AI Studio tokens')} (${d.usage_percent}%) • In: ${Number(am.input_tokens||0).toLocaleString()} | Out: ${Number(am.output_tokens||0).toLocaleString()}`;
        } else {
          sumEl.innerText = `${(d.total_tokens_est||0).toLocaleString()} / ${lim.toLocaleString()} ${tr('becsült token','est. tokens')} (${d.usage_percent}%)`;
        }
      }

      const segs = [
        { key: 'messages', label: tr('Üzenetek','Messages'), tok: cats.messages?.tokens || 0, cls: 'bg-indigo-500' },
        { key: 'files', label: tr('Fájlok','Files'), tok: cats.files?.tokens || 0, cls: 'bg-teal-500' },
        { key: 'skills', label: tr('Skillek','Skills'), tok: cats.skills?.tokens || 0, cls: 'bg-purple-500' },
        { key: 'system', label: 'System', tok: cats.system?.tokens || 0, cls: 'bg-amber-500' },
        { key: 'knowledge', label: tr('Tudástár','Knowledge'), tok: cats.knowledge?.tokens || 0, cls: 'bg-rose-500' }
      ];

      barEl.innerHTML = segs.map(s => {
        const w = s.tok > 0 ? Math.max(0.5, (s.tok / lim) * 100) : 0;
        return w > 0 ? `<div class="${s.cls} h-full" style="width:${w}%" title="${s.label}: ${s.tok.toLocaleString()} tok"></div>` : '';
      }).join('');

      const cs = d.cache_stats || {};
      const cachePill = `
        <div class="w-full flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 rounded-lg bg-indigo-500/10 border border-indigo-500/25 text-[11px] font-mono mt-1">
          <div class="flex items-center gap-2">
            <span class="text-indigo-600 dark:text-indigo-400 font-bold flex items-center gap-1">
              <i class="fa-solid fa-layer-group text-amber-500"></i> Vertex AI Caching:
            </span>
            <span>${tr('Gyorsítótárazva:','Cached:')} <strong>${Number(cs.total_cached_tokens || 0).toLocaleString()}</strong> tok (${cs.cache_hit_rate_pct || 0}%)</span>
            ${cs.estimated_savings_usd > 0 ? `<span class="text-emerald-500 font-semibold">• ${tr('Megtakarítás:','Savings:')} ~$${Number(cs.estimated_savings_usd).toFixed(4)}</span>` : ''}
          </div>
          <div class="flex items-center gap-1.5 text-[10px]">
            <span class="px-2 py-0.5 rounded-full ${cs.meets_explicit_threshold_4k ? 'bg-emerald-500/15 text-emerald-600 font-bold' : 'bg-muted txt-muted'}">
              ${cs.meets_explicit_threshold_4k ? tr('✓ Fix prefix cache-kész (≥4k tok)','✓ Static prefix cache-ready (≥4k tok)') : tr('Fix prefix < 4k küszöb','Static prefix < 4k threshold')}
            </span>
            <span class="txt-muted">(${Number(cs.prefix_cacheable_tokens || 0).toLocaleString()} tok)</span>
          </div>
        </div>
      `;

      const allArtifactsList = extractSessionArtifacts(currentConsoleSessionData);
      const userArtifactsList = allArtifactsList.filter(a => a.role === 'user');
      const artifactsList = allArtifactsList.filter(a => a.role === 'model');
      const aiArtTokens = artifactsList.filter(a => !a.excluded).reduce((s, a) => s + Number(a.approx_tokens || 0), 0);
      const userArtTokens = userArtifactsList.filter(a => !a.excluded).reduce((s, a) => s + Number(a.approx_tokens || 0), 0);
      const totalArtTokens = aiArtTokens + userArtTokens;
      window._cbArtifacts = allArtifactsList;
      const artLegendPill = artifactsList.length > 0
        ? `<span class="flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-full bg-fuchsia-500"></span>${tr('AI Artifactok','AI Artifacts')}: <strong>${artifactsList.length}</strong> ${tr('db','items')} (${aiArtTokens.toLocaleString()} tok)</span>`
        : '';
      const userArtLegendPill = userArtifactsList.length > 0
        ? `<span class="flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-full bg-teal-500"></span>User Artifacts: <strong>${userArtifactsList.length}</strong> items (${userArtTokens.toLocaleString()} tok)</span>`
        : '';

      legEl.innerHTML = segs.map(s => `<span class="flex items-center gap-1.5"><span class="w-2.5 h-2.5 rounded-full ${s.cls}"></span>${s.label}: <strong>${s.tok.toLocaleString()}</strong> tok</span>`).join('') + artLegendPill + userArtLegendPill + cachePill;

      const aiBar = document.getElementById('v2-cb-aistudio-bar');
      const isAgSession = !!(d.source === 'antigravity' || d.source_conv_id || (currentConsoleSessionId && currentConsoleSessionId.startsWith('agy_')));
      if (aiBar) {
        if (am.is_ai_studio) {
          aiBar.classList.remove('hidden');
          const hasSys = !!(am.ai_studio_system_prompt && am.ai_studio_system_prompt.trim());
          const sysAct = !!am.ai_studio_sys_active;
          const canCloud = !!(am.imported_gdrive_id || am.is_ai_studio);
          aiBar.innerHTML = `
            <div class="flex items-center gap-2 text-xs">
              <span class="px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-500 font-bold">🤖 ${tr('AI Studio import','AI Studio import')}</span>
              ${canCloud ? `<span class="font-mono text-[10px] txt-muted">Drive ID: ${escapeHtml(am.imported_gdrive_id.slice(0, 14))}...</span>` : ''}
              ${am.total_tokens ? `<span class="px-2 py-0.5 rounded bg-muted font-mono text-[11px] txt-sec border brd-soft">📥 In: <strong>${Number(am.input_tokens).toLocaleString()}</strong> • 📤 Out: <strong>${Number(am.output_tokens).toLocaleString()}</strong> • 🎯 Total: <strong>${Number(am.total_tokens).toLocaleString()}</strong></span>` : ''}
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <button type="button" onclick="reloadCurrentImportedSession()" class="px-2.5 py-1 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-[11px] cursor-pointer flex items-center gap-1 transition-all" data-i18n-title="tt_reload_btn" title="${tr('Frissítés a legfrissebb forrásból (felülírja a helyi módosításokat)','Reload from freshest source (overwrites local edits)')}"><i class="fa-solid fa-arrows-rotate text-[10px]"></i> ${tr('Újratöltés forrásból','Reload from source')}</button>
              ${hasSys ? `<button type="button" onclick="toggleAiStudioSystemPrompt(${!sysAct})" class="px-2.5 py-1 rounded-full ${sysAct ? 'bg-teal-600 text-white' : 'bg-muted border brd-soft txt-main'} font-semibold text-[11px] cursor-pointer" title="${tr('Az eredeti AI Studio system prompt egy kattintásos be/kikapcsolása','Toggle original AI Studio system prompt')}">${sysAct ? tr('✓ AI Studio system prompt aktív','✓ AI Studio system prompt active') : tr('AI Studio system prompt aktiválása','Activate AI Studio system prompt')}</button>` : ''}
              ${canCloud ? `<button type="button" onclick="syncAiStudioToCloud(this)" class="px-2.5 py-1 rounded-full bg-amber-500 hover:bg-amber-600 text-white font-semibold text-[11px] cursor-pointer" title="${tr('A törölt üzenetek és fájlok végleges szinkronizálása a felhős Google AI Studio fájlba','Sync deleted messages and files back to the Google AI Studio file on Drive')}"><i class="fa-solid fa-cloud-arrow-up mr-1"></i>${tr('Felhős AI Studio frissítése','Sync to cloud AI Studio')}</button>` : ''}
            </div>`;
        } else if (isAgSession) {
          aiBar.classList.remove('hidden');
          aiBar.innerHTML = `
            <div class="flex items-center gap-2 text-xs">
              <span class="px-2 py-0.5 rounded-full bg-purple-500/15 text-purple-500 font-bold">✨ ${tr('Antigravity szál import','Antigravity thread import')}</span>
              <span class="font-mono text-[10px] txt-muted">${escapeHtml(d.source_conv_id || currentConsoleSessionId || '')}</span>
            </div>
            <div class="flex flex-wrap items-center gap-1.5">
              <button type="button" onclick="reloadCurrentImportedSession()" class="px-2.5 py-1 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white font-semibold text-[11px] cursor-pointer flex items-center gap-1 transition-all" data-i18n-title="tt_reload_btn" title="${tr('Frissítés a legfrissebb forrásból (felülírja a helyi módosításokat)','Reload from freshest source (overwrites local edits)')}"><i class="fa-solid fa-arrows-rotate text-[10px]"></i> ${tr('Újratöltés forrásból','Reload from source')}</button>
            </div>`;
        } else {
          aiBar.classList.add('hidden');
        }
      }

      window._cbMessages = d.messages_breakdown || [];
      const sessMsgsById = {};
      ((currentConsoleSessionData && currentConsoleSessionData.messages) || []).forEach(sm => { if (sm && sm.id) sessMsgsById[sm.id] = sm; });
      const sortedMessages = window._cbMessages.map((m, origIdx) => ({ m, origIdx }));
      if (_cbMessagesSortMode === 'size_desc') {
        sortedMessages.sort((a, b) => Number(b.m.approx_tokens || 0) - Number(a.m.approx_tokens || 0));
      } else if (_cbMessagesSortMode === 'size_asc') {
        sortedMessages.sort((a, b) => Number(a.m.approx_tokens || 0) - Number(b.m.approx_tokens || 0));
      } else if (_cbMessagesSortMode === 'newest') {
        sortedMessages.sort((a, b) => Number(b.m.turn || 0) - Number(a.m.turn || 0));
      }

      const msgsHtml = sortedMessages.map(({ m, origIdx: idx }) => {
        const isCompacted = !!(m.is_compacted_message || (sessMsgsById[m.id] && sessMsgsById[m.id].is_compacted_message));
        const compactBtnHtml = isCompacted
          ? `<button type="button" onclick="restoreSingleMessageCompact('${escapeHtml(m.id)}')" class="px-2.5 py-1 rounded-full bg-amber-500/15 hover:bg-amber-500/25 text-amber-600 dark:text-amber-400 font-semibold text-[10px] flex-shrink-0 cursor-pointer flex items-center gap-1" title="${tr('Eredeti üzenet visszaállítása','Restore original pre-compact message')}"><i class="fa-solid fa-rotate-left text-[9px]"></i> ${tr('Visszaállít','Restore')}</button>`
          : `<button type="button" onclick="openSingleMessageCompactModal('${escapeHtml(m.id)}')" class="px-2.5 py-1 rounded-full bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-600 dark:text-emerald-400 font-semibold text-[10px] flex-shrink-0 cursor-pointer flex items-center gap-1" title="${tr('Üzenet tömörítése Gemini segítségével','Compact this message using Gemini')}"><i class="fa-solid fa-compress text-[9px]"></i> ${tr('Tömörítés','Compact')}</button>`;
        return `
        <div class="island p-2.5 flex items-center justify-between gap-2">
          <div class="min-w-0">
            <div class="font-semibold txt-main flex items-center gap-1.5 flex-wrap">
              <span>#${m.turn} ${m.role==='user'?tr('👤 Felhasználó','👤 User'):'🤖 '+escapeHtml(m.model||'AI')}</span>
              <span class="font-mono text-indigo-500">(${m.approx_tokens.toLocaleString()} tok)</span>
              ${isCompacted ? `<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 text-[9px] font-bold">${tr('Tömörítve','Compacted')}</span>` : ''}
            </div>
            <div class="text-[11px] txt-muted truncate">${escapeHtml(m.preview||'')}</div>
          </div>
          <div class="flex items-center gap-1.5 flex-shrink-0">
            ${compactBtnHtml}
            <button type="button" onclick="pruneMsgByIndex(${idx})" class="px-2.5 py-1 rounded-full bg-rose-500/10 hover:bg-rose-500/20 text-rose-500 font-semibold text-[10px] flex-shrink-0 cursor-pointer" title="${tr('Üzenet törlése a kontextusból','Delete message from context')}">${tr('Törlés','Delete')}</button>
          </div>
        </div>`;
      }).join('') || `<div class="txt-muted italic">${tr('Nincs üzenet.','No messages.')}</div>`;

      window._cbFiles = d.files_breakdown || [];
      const sortedFiles = window._cbFiles.map((f, origIdx) => ({ f, origIdx }));
      if (_cbFilesSortMode === 'size_desc') {
        sortedFiles.sort((a, b) => (Number(b.f.approx_tokens || 0) - Number(a.f.approx_tokens || 0)) || (Number(b.f.size_kb || 0) - Number(a.f.size_kb || 0)));
      } else if (_cbFilesSortMode === 'size_asc') {
        sortedFiles.sort((a, b) => (Number(a.f.approx_tokens || 0) - Number(b.f.approx_tokens || 0)) || (Number(a.f.size_kb || 0) - Number(b.f.size_kb || 0)));
      }

      const filesHtml = sortedFiles.map(({ f, origIdx: idx }) => {
        const dupBadge = f.is_duplicate ? (
          f.is_latest
            ? `<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-600 text-[9px] font-bold" title="${tr(`Ez a legfrissebb előfordulás (#${f.turn}. fordulat)`,`Latest occurrence (turn #${f.turn})`)}">${tr(`✓ Legfrissebb (#${f.turn})`,`✓ Latest (#${f.turn})`)}</span>`
            : `<span class="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-600 text-[9px] font-bold" title="${tr(`Korábbi duplikátum (#${f.turn}. fordulat). Legfrissebb: #${f.latest_turn}`,`Older duplicate (turn #${f.turn}). Latest: #${f.latest_turn}`)}">${tr(`⚠️ Régebbi másolat (#${f.turn})`,`⚠️ Older copy (#${f.turn})`)}</span>`
        ) : '';

        const fMsgId = f.msg_id || f.message_id || '';
        const fTurn = f.turn || '';
        const fJumpBadge = fMsgId
          ? `<button type="button" onclick="event.stopPropagation(); jumpToContextMessage('${escapeHtml(fMsgId)}')" class="px-1.5 py-0.5 rounded bg-teal-500/15 hover:bg-teal-500/30 text-teal-600 dark:text-teal-400 text-[9px] font-bold cursor-pointer flex items-center gap-1" title="${tr('Ugrás a chat üzenethez (#','Jump to chat message (#')}${fTurn || '?'})"><i class="fa-solid fa-location-crosshairs text-[8px]"></i>#${fTurn || '?'}</button>`
          : '';

        if (f.is_drive_att) {
          return `
            <div class="island p-2.5 flex flex-col gap-1.5 ${f.excluded ? 'opacity-50' : ''}">
              <div onclick="openContextFilePreview(${idx})" class="flex items-center justify-between gap-2 cursor-pointer group min-w-0" title="${tr('Kattints a tartalom megtekintéséhez: ','Click to preview content: ')}${escapeHtml(f.path)}">
                <span class="font-mono font-semibold txt-main group-hover:text-teal-500 transition-colors truncate">☁️ ${escapeHtml(f.name)}</span>
                <div class="flex items-center gap-1.5 flex-shrink-0">
                  ${dupBadge}
                  ${fJumpBadge}
                  <span class="font-mono text-[10px] font-bold text-teal-600 dark:text-teal-400 bg-teal-500/10 px-1.5 py-0.5 rounded">${f.approx_tokens.toLocaleString()} tok</span>
                  <i class="fa-regular fa-eye text-[10px] opacity-60 group-hover:opacity-100 text-teal-500"></i>
                </div>
              </div>
              <div class="flex items-center justify-between gap-2 pt-1 border-t brd-soft/40">
                <div class="text-[10px] txt-muted truncate min-w-0">${escapeHtml(f.source)} • ${f.size_kb} KB ${f.excluded ? `• <span class="text-rose-500 font-bold">[${tr('KIZÁRVA','EXCLUDED')}]</span>` : ''}</div>
                <div class="flex items-center gap-1.5 flex-shrink-0">
                  <button type="button" onclick="pruneFileByIndex(${idx})" class="px-2 py-0.5 rounded-full ${f.excluded ? 'bg-teal-500/15 text-teal-600' : 'bg-rose-500/10 text-rose-500'} font-semibold text-[10px] cursor-pointer" title="${f.excluded ? tr('Csatolt fájl visszakapcsolása','Include attached file in context') : tr('Csatolt fájl inaktiválása a kontextusból','Exclude attached file from context')}">${f.excluded ? tr('Visszaállít','Include') : tr('Kizárás','Exclude')}</button>
                  <button type="button" onclick="pruneRemoveDriveAtt(${idx})" class="px-1.5 py-0.5 rounded-full bg-muted hover:bg-rose-500/20 txt-muted hover:text-rose-500 font-semibold text-[10px] cursor-pointer" title="${tr('Csatolt fájl végleges törlése a beszélgetésből','Permanently remove attached file from conversation')}"><i class="fa-solid fa-trash-can"></i></button>
                </div>
              </div>
            </div>`;
        }
        return `
        <div class="island p-2.5 flex flex-col gap-1.5 ${f.excluded?'opacity-50':''}">
          <div onclick="openContextFilePreview(${idx})" class="flex items-center justify-between gap-2 cursor-pointer group min-w-0" title="${tr('Kattints a tartalom megtekintéséhez: ','Click to preview content: ')}${escapeHtml(f.path)}">
            <span class="font-mono font-semibold txt-main group-hover:text-teal-500 transition-colors truncate">📄 ${escapeHtml(f.name)}</span>
            <div class="flex items-center gap-1.5 flex-shrink-0">
              ${dupBadge}
              ${fJumpBadge}
              <span class="font-mono text-[10px] font-bold text-teal-600 dark:text-teal-400 bg-teal-500/10 px-1.5 py-0.5 rounded">${f.approx_tokens.toLocaleString()} tok</span>
              <i class="fa-regular fa-eye text-[10px] opacity-60 group-hover:opacity-100 text-teal-500"></i>
            </div>
          </div>
          <div class="flex items-center justify-between gap-2 pt-1 border-t brd-soft/40">
            <div class="text-[10px] txt-muted truncate min-w-0">${escapeHtml(f.source)} • ${f.size_kb} KB ${f.excluded?`• <span class="text-rose-500 font-bold">[${tr('KIZÁRVA','EXCLUDED')}]</span>`:''}</div>
            <button type="button" onclick="pruneFileByIndex(${idx})" class="px-2 py-0.5 rounded-full ${f.excluded?'bg-teal-500/15 text-teal-600':'bg-rose-500/10 text-rose-500'} font-semibold text-[10px] flex-shrink-0 cursor-pointer" title="${tr(f.excluded ? 'Fájl visszavétele a kontextusba' : 'Fájl ideiglenes kizárása a kontextusból', f.excluded ? 'Restore file to context' : 'Exclude file from context')}">${f.excluded?tr('Visszaállít','Include'):tr('Kizárás','Exclude')}</button>
          </div>
        </div>`;
      }).join('') || `<div class="txt-muted italic">${tr('Nincs detektált vagy csatolt fájl.','No detected or attached files.')}</div>`;

      window._cbSkills = d.skills_breakdown || [];
      const skillsHtml = (d.skills_breakdown || []).map((sk, idx) => `
        <div class="island p-2 flex items-center justify-between gap-2 ${sk.excluded?'opacity-50':''}">
          <span class="truncate">🛠️ ${escapeHtml(sk.name)} <span class="font-mono text-purple-500">(${sk.approx_tokens.toLocaleString()} tok)</span></span>
          <button type="button" onclick="pruneSkillByIndex(${idx})" class="px-2 py-0.5 rounded-full ${sk.excluded?'bg-teal-500/15 text-teal-600':'bg-rose-500/10 text-rose-500'} font-semibold text-[10px] cursor-pointer" title="${tr(sk.excluded ? 'Skill visszavétele a kontextusba' : 'Skill ideiglenes kizárása a kontextusból', sk.excluded ? 'Restore skill to context' : 'Exclude skill from context')}">${sk.excluded?tr('Be','On'):tr('Ki','Off')}</button>
        </div>`).join('');

      const dupStats = d.duplicate_stats || {};
      const dupBanner = (dupStats.has_duplicates) ? `
        <div class="p-2 rounded-xl bg-amber-500/10 border border-amber-500/30 flex items-center justify-between gap-2 flex-shrink-0">
          <div class="text-[11px] text-amber-600 dark:text-amber-400 font-semibold flex items-center gap-1.5 min-w-0">
            <i class="fa-solid fa-triangle-exclamation flex-shrink-0"></i>
            <span class="truncate">${dupStats.duplicate_files_count} ${tr('duplikált fájl','duplicate files')} (${dupStats.redundant_count} ${tr('régebbi másolat','older copies')})</span>
          </div>
          <button type="button" onclick="pruneDeduplicateFiles()" class="px-2.5 py-1 rounded-full bg-amber-500 hover:bg-amber-600 text-white font-semibold text-[10px] cursor-pointer flex items-center gap-1 shadow-xs transition-all flex-shrink-0" title="${tr('A régebbi azonos nevű fájlok eltávolítása az előzményekből, kizárólag a legfrissebb megtartásával','Remove older file duplicates from history, keeping only the latest version')}">
            <i class="fa-solid fa-broom"></i> ${tr('Duplikátumok tisztítása','Clean duplicates')}
          </button>
        </div>
      ` : '';

      const sortSelectHtml = `
        <select id="v2-cb-files-sort" onchange="setContextFilesSort(this.value)" class="px-2 py-0.5 rounded-lg bg-muted border brd-soft text-[10px] font-medium txt-sec hover:txt-main cursor-pointer outline-none" title="${tr('Csatolt fájlok rendezése méret vagy sorrend szerint','Sort attached files by size or default order')}">
          <option value="default" ${_cbFilesSortMode === 'default' ? 'selected' : ''}>${tr('Sorrend: Alapértelmezett', 'Sort: Default')}</option>
          <option value="size_desc" ${_cbFilesSortMode === 'size_desc' ? 'selected' : ''}>${tr('Méret: Legnagyobb elöl', 'Size: Largest first')}</option>
          <option value="size_asc" ${_cbFilesSortMode === 'size_asc' ? 'selected' : ''}>${tr('Méret: Legkisebb elöl', 'Size: Smallest first')}</option>
        </select>
      `;

      const msgSortSelectHtml = `
        <select id="v2-cb-messages-sort" onchange="setContextMessagesSort(this.value)" class="px-2 py-0.5 rounded-lg bg-muted border brd-soft text-[10px] font-medium txt-sec hover:txt-main cursor-pointer outline-none" title="${tr('Üzenetek rendezése','Sort messages')}">
          <option value="default" ${_cbMessagesSortMode === 'default' ? 'selected' : ''}>${tr('Sorrend: Időrend (#1→#N)', 'Sort: Oldest first')}</option>
          <option value="newest" ${_cbMessagesSortMode === 'newest' ? 'selected' : ''}>${tr('Sorrend: Legújabb elöl', 'Sort: Newest first')}</option>
          <option value="size_desc" ${_cbMessagesSortMode === 'size_desc' ? 'selected' : ''}>${tr('Token: Legnagyobb elöl', 'Tokens: Largest first')}</option>
          <option value="size_asc" ${_cbMessagesSortMode === 'size_asc' ? 'selected' : ''}>${tr('Token: Legkisebb elöl', 'Tokens: Smallest first')}</option>
        </select>
      `;

      const artSortSelectHtml = `
        <select id="v2-cb-artifacts-sort" onchange="setContextArtifactsSort(this.value)" class="px-2 py-0.5 rounded-lg bg-muted border brd-soft text-[10px] font-medium txt-sec hover:txt-main cursor-pointer outline-none" title="${tr('Artifactok rendezése','Sort artifacts')}">
          <option value="default" ${_cbArtifactsSortMode === 'default' ? 'selected' : ''}>${tr('Sorrend: Alapértelmezett', 'Sort: Default')}</option>
          <option value="size_desc" ${_cbArtifactsSortMode === 'size_desc' ? 'selected' : ''}>${tr('Méret: Legnagyobb elöl', 'Size: Largest first')}</option>
          <option value="size_asc" ${_cbArtifactsSortMode === 'size_asc' ? 'selected' : ''}>${tr('Méret: Legkisebb elöl', 'Size: Smallest first')}</option>
          <option value="name_asc" ${_cbArtifactsSortMode === 'name_asc' ? 'selected' : ''}>${tr('Név: A → Z', 'Name: A → Z')}</option>
        </select>
      `;

      const sortedArtifacts = artifactsList.slice();
      const sortedUserArtifacts = userArtifactsList.slice();
      if (_cbArtifactsSortMode === 'size_desc') {
        sortedArtifacts.sort((a, b) => (Number(b.approx_tokens || 0) - Number(a.approx_tokens || 0)) || (Number(b.chars || 0) - Number(a.chars || 0)));
        sortedUserArtifacts.sort((a, b) => (Number(b.approx_tokens || 0) - Number(a.approx_tokens || 0)) || (Number(b.chars || 0) - Number(a.chars || 0)));
      } else if (_cbArtifactsSortMode === 'size_asc') {
        sortedArtifacts.sort((a, b) => (Number(a.approx_tokens || 0) - Number(b.approx_tokens || 0)) || (Number(a.chars || 0) - Number(b.chars || 0)));
        sortedUserArtifacts.sort((a, b) => (Number(a.approx_tokens || 0) - Number(b.approx_tokens || 0)) || (Number(a.chars || 0) - Number(b.chars || 0)));
      } else if (_cbArtifactsSortMode === 'name_asc') {
        sortedArtifacts.sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), undefined, { sensitivity: 'base' }));
        sortedUserArtifacts.sort((a, b) => String(a.name || '').localeCompare(String(b.name || ''), undefined, { sensitivity: 'base' }));
      }

      const userArtifactsHtml = sortedUserArtifacts.map(a => `
        <div class="island p-2.5 flex flex-col gap-1.5 hover:border-teal-500/40 transition-all ${a.excluded ? 'opacity-50' : ''}">
          <div onclick="openArtifactPreviewById('${escapeHtml(a.id)}')" class="flex items-center justify-between gap-2 cursor-pointer group min-w-0" title="Click to preview content: ${escapeHtml(a.name)}">
            <span class="font-mono font-semibold txt-main group-hover:text-teal-500 transition-colors truncate">👤 ${escapeHtml(a.name)}</span>
            <div class="flex items-center gap-1.5 flex-shrink-0">
              <button type="button" onclick="event.stopPropagation(); jumpToContextMessage('${escapeHtml(a.msg_id)}', ${a.block_idx})" class="px-1.5 py-0.5 rounded bg-teal-500/15 hover:bg-teal-500/30 text-teal-600 dark:text-teal-400 text-[9px] font-bold cursor-pointer flex items-center gap-1" title="Jump to user message (#${a.turn})"><i class="fa-solid fa-location-crosshairs text-[8px]"></i>Turn #${a.turn}</button>
              <span class="font-mono text-[10px] font-bold text-indigo-600 dark:text-indigo-400 bg-indigo-500/10 px-1.5 py-0.5 rounded">~${(a.approx_tokens || 0).toLocaleString()} tok</span>
              <i class="fa-regular fa-eye text-[10px] opacity-60 group-hover:opacity-100 text-teal-500"></i>
            </div>
          </div>
          <div class="flex items-center justify-between gap-2 pt-1 border-t brd-soft/40">
            <div class="text-[10px] txt-muted truncate font-mono min-w-0">${escapeHtml(a.lang || 'text')} • ${a.lines} lines • ${a.size_kb} KB ${a.excluded ? '• <span class="text-rose-500 font-bold">[EXCLUDED]</span>' : ''}</div>
            <div class="flex items-center gap-1 flex-shrink-0">
              <button type="button" onclick="renameArtifactPrompt('${escapeHtml(a.msg_id)}', ${a.block_idx}, '${escapeHtml(a.name)}')" class="px-1.5 py-0.5 rounded-full bg-muted hover:bg-teal-500/20 txt-muted hover:text-teal-500 font-semibold text-[10px] cursor-pointer" title="Rename user artifact"><i class="fa-solid fa-pen text-[9px]"></i></button>
              <button type="button" onclick="downloadArtifactById('${escapeHtml(a.id)}')" class="px-2 py-0.5 rounded-full bg-indigo-500/15 hover:bg-indigo-500/25 text-indigo-600 dark:text-indigo-400 font-semibold text-[10px] cursor-pointer flex items-center gap-1" title="Save / Download user artifact"><i class="fa-solid fa-download text-[9px]"></i> Save</button>
              <button type="button" onclick="pruneToggleArtifactExclude('${escapeHtml(a.msg_id)}', ${a.block_idx}, ${!a.excluded})" class="px-2 py-0.5 rounded-full ${a.excluded ? 'bg-teal-500/15 text-teal-600' : 'bg-rose-500/10 text-rose-500'} font-semibold text-[10px] cursor-pointer" title="${a.excluded ? 'Include user artifact in context' : 'Exclude user artifact from context'}">${a.excluded ? 'Include' : 'Exclude'}</button>
              <button type="button" onclick="pruneDeleteArtifact('${escapeHtml(a.msg_id)}', ${a.block_idx}, '${escapeHtml(a.name)}')" class="px-1.5 py-0.5 rounded-full bg-muted hover:bg-rose-500/20 txt-muted hover:text-rose-500 font-semibold text-[10px] cursor-pointer" title="Permanently delete user artifact from message"><i class="fa-solid fa-trash-can"></i></button>
            </div>
          </div>
        </div>
      `).join('') || `<div class="txt-muted italic">No user code artifacts detected in this chat yet.</div>`;

      const artifactsHtml = sortedArtifacts.map((a) => `
        <div class="island p-2.5 flex flex-col gap-1.5 hover:border-purple-500/40 transition-all ${a.excluded ? 'opacity-50' : ''}">
          <div onclick="openArtifactPreviewById('${escapeHtml(a.id)}')" class="flex items-center justify-between gap-2 cursor-pointer group min-w-0" title="${tr('Kattints a tartalom megtekintéséhez: ','Click to preview content: ')}${escapeHtml(a.name)}">
            <span class="font-mono font-semibold txt-main group-hover:text-purple-500 transition-colors truncate">${a.ai_named ? '✨' : '🧩'} ${escapeHtml(a.name)}</span>
            <div class="flex items-center gap-1.5 flex-shrink-0">
              <button type="button" onclick="event.stopPropagation(); jumpToContextMessage('${escapeHtml(a.msg_id)}', ${a.block_idx})" class="px-1.5 py-0.5 rounded bg-purple-500/15 hover:bg-purple-500/30 text-purple-600 dark:text-purple-400 text-[9px] font-bold cursor-pointer flex items-center gap-1" title="${tr('Ugrás a chat üzenethez (#','Jump to chat message (#')}${a.turn})"><i class="fa-solid fa-location-crosshairs text-[8px]"></i>${tr('Turn','Turn')} #${a.turn}</button>
              <span class="font-mono text-[10px] font-bold text-indigo-600 dark:text-indigo-400 bg-indigo-500/10 px-1.5 py-0.5 rounded">~${(a.approx_tokens || 0).toLocaleString()} tok</span>
              <i class="fa-regular fa-eye text-[10px] opacity-60 group-hover:opacity-100 text-purple-500"></i>
            </div>
          </div>
          <div class="flex items-center justify-between gap-2 pt-1 border-t brd-soft/40">
            <div class="text-[10px] txt-muted truncate font-mono min-w-0">${escapeHtml(a.lang || 'text')} • ${a.lines} ${tr('sor','lines')} • ${a.size_kb} KB ${a.excluded ? `• <span class="text-rose-500 font-bold">[${tr('KIZÁRVA','EXCLUDED')}]</span>` : ''}</div>
            <div class="flex items-center gap-1 flex-shrink-0">
              <button type="button" onclick="renameArtifactPrompt('${escapeHtml(a.msg_id)}', ${a.block_idx}, '${escapeHtml(a.name)}')" class="px-1.5 py-0.5 rounded-full bg-muted hover:bg-purple-500/20 txt-muted hover:text-purple-500 font-semibold text-[10px] cursor-pointer" title="${tr('Artifact átnevezése','Rename artifact')}">
                <i class="fa-solid fa-pen text-[9px]"></i>
              </button>
              <button type="button" onclick="downloadArtifactById('${escapeHtml(a.id)}')" class="px-2 py-0.5 rounded-full bg-indigo-500/15 hover:bg-indigo-500/25 text-indigo-600 dark:text-indigo-400 font-semibold text-[10px] cursor-pointer flex items-center gap-1" title="${tr('Artifact mentése fájlba','Save / Download artifact')}">
                <i class="fa-solid fa-download text-[9px]"></i> ${tr('Mentés','Save')}
              </button>
              <button type="button" onclick="pruneToggleArtifactExclude('${escapeHtml(a.msg_id)}', ${a.block_idx}, ${!a.excluded})" class="px-2 py-0.5 rounded-full ${a.excluded ? 'bg-teal-500/15 text-teal-600' : 'bg-rose-500/10 text-rose-500'} font-semibold text-[10px] cursor-pointer" title="${a.excluded ? tr('Artifact visszavétele a kontextusba','Include artifact in context') : tr('Artifact kizárása a kontextusból','Exclude artifact from context')}">
                ${a.excluded ? tr('Visszaállít','Include') : tr('Kizárás','Exclude')}
              </button>
              <button type="button" onclick="pruneDeleteArtifact('${escapeHtml(a.msg_id)}', ${a.block_idx}, '${escapeHtml(a.name)}')" class="px-1.5 py-0.5 rounded-full bg-muted hover:bg-rose-500/20 txt-muted hover:text-rose-500 font-semibold text-[10px] cursor-pointer" title="${tr('Artifact végleges törlése az üzenetből','Permanently delete artifact from message')}">
                <i class="fa-solid fa-trash-can"></i>
              </button>
            </div>
          </div>
        </div>
      `).join('') || `<div class="txt-muted italic">${tr('Az AI még nem írt letölthető kódot vagy artifactot ebben a beszélgetésben.','No AI-generated artifacts or code blocks detected in this chat yet.')}</div>`;

      listsEl.innerHTML = `
        <div class="flex flex-col min-h-0 overflow-hidden space-y-2">
          <div class="font-bold txt-sec flex flex-wrap items-center justify-between gap-2 flex-shrink-0">
            <span>${tr('Üzenetek','Messages')} (${(d.messages_breakdown||[]).length})</span>
            ${(d.messages_breakdown||[]).length > 1 ? msgSortSelectHtml : ''}
          </div>
          <div class="flex-1 min-h-0 space-y-1.5 overflow-y-auto custom-scroll pr-1">${msgsHtml}</div>
        </div>
        <div class="flex flex-col min-h-0 overflow-hidden space-y-2">
          <div class="font-bold txt-sec flex flex-wrap items-center justify-between gap-2 flex-shrink-0">
            <span>${tr('Fájlok és skillek','Files & skills')} (${(d.files_breakdown||[]).length} ${tr('fájl','files')}, ${(d.skills_breakdown||[]).length} ${tr('skill','skills')})</span>
            <div class="flex items-center gap-2">
              ${(d.files_breakdown||[]).length > 1 ? sortSelectHtml : ''}
              ${(d.files_breakdown||[]).length > 1 ? `<button type="button" onclick="pruneDeduplicateFiles()" class="text-[10px] txt-sec hover:text-amber-500 cursor-pointer flex items-center gap-1 font-semibold" title="${tr('Duplikátumok ellenőrzése és tisztítása','Check and remove duplicates')}"><i class="fa-solid fa-broom"></i> ${tr('Duplikátum-szűrés','Deduplicate')}</button>` : ''}
            </div>
          </div>
          ${dupBanner}
          <div class="flex-1 min-h-0 space-y-1.5 overflow-y-auto custom-scroll pr-1">${filesHtml}${skillsHtml}</div>
        </div>
        <div class="flex flex-col min-h-0 overflow-hidden space-y-2">
          <div class="font-bold txt-sec flex flex-wrap items-center justify-between gap-2 flex-shrink-0">
            <div class="flex items-center gap-2 flex-wrap">
              <span class="flex items-center gap-1.5"><i class="fa-solid fa-cubes text-purple-500"></i> Artifacts ${allArtifactsList.length} <span class="text-[11px] font-mono opacity-80">(${totalArtTokens.toLocaleString()} tok)</span></span>
              <div class="inline-flex items-center p-0.5 rounded-lg bg-muted border brd-soft text-[11px] font-semibold">
                <button type="button" id="v2-cb-art-tab-ai" onclick="setContextArtifactsTab('ai')" class="px-2.5 py-0.5 rounded-md cursor-pointer flex items-center gap-1.5 transition-all ${_cbArtifactsTab === 'ai' ? 'bg-purple-500/20 text-purple-600 dark:text-purple-400 shadow-xs' : 'txt-sec hover:txt-main'}" title="Show AI-generated artifacts">
                  <i class="fa-solid fa-cubes text-[10px]"></i> AI ${artifactsList.length} (${aiArtTokens.toLocaleString()} tok)
                </button>
                <button type="button" id="v2-cb-art-tab-user" onclick="setContextArtifactsTab('user')" class="px-2.5 py-0.5 rounded-md cursor-pointer flex items-center gap-1.5 transition-all ${_cbArtifactsTab === 'user' ? 'bg-teal-500/20 text-teal-600 dark:text-teal-400 shadow-xs' : 'txt-sec hover:txt-main'}" title="Show user-provided artifacts">
                  <i class="fa-solid fa-user text-[10px]"></i> User ${userArtifactsList.length} (${userArtTokens.toLocaleString()} tok)
                </button>
              </div>
            </div>
            <div class="flex items-center gap-1.5 flex-wrap">
              ${(_cbArtifactsTab === 'user' ? userArtifactsList.length : artifactsList.length) > 1 ? artSortSelectHtml : ''}
              ${artifactsList.length > 0 ? `<button type="button" onclick="smartAutoNameArtifacts(this)" class="px-2.5 py-0.5 rounded-full bg-purple-500/15 hover:bg-purple-500/25 border border-purple-500/30 text-purple-600 dark:text-purple-400 font-semibold text-[10px] cursor-pointer flex items-center gap-1" title="${tr('Gemini AI segítségével automatikusan pontos, valódi fájlnevet ad az összes artifactnak és elmenti a chatbe','Use Gemini AI to automatically infer and save accurate filenames for all artifacts')}"><i class="fa-solid fa-wand-magic-sparkles text-[9px]"></i> ${tr('AI Névadás','AI Auto-Name')}</button>` : ''}
              ${allArtifactsList.length > 0 ? `<button type="button" onclick="downloadAllSessionArtifacts(this)" class="px-2.5 py-0.5 rounded-full bg-indigo-500/15 hover:bg-indigo-500/25 border border-indigo-500/30 text-indigo-600 dark:text-indigo-400 font-semibold text-[10px] cursor-pointer flex items-center gap-1" title="${tr('Az összes artifact mentése egyesével','Save / Download all artifacts')}"><i class="fa-solid fa-download text-[9px]"></i> ${tr('Összes mentése','Save all')}</button>` : ''}
            </div>
          </div>
          <div class="flex-1 min-h-0 space-y-1.5 overflow-y-auto custom-scroll pr-1">
            ${_cbArtifactsTab === 'user' ? userArtifactsHtml : artifactsHtml}
          </div>
        </div>
      `;
    }

    function pruneMsgByIndex(idx) {
      const m = (window._cbMessages || [])[idx];
      if (!m) return;
      pruneContextItem('delete_message', { message_id: m.id });
    }

    function pruneFileByIndex(idx) {
      const f = (window._cbFiles || [])[idx];
      if (!f) return;
      if (f.is_drive_att) {
        pruneContextItem(f.excluded ? 'include_drive_attachment' : 'exclude_drive_attachment', {
          message_id: f.message_id, drive_id: f.drive_id, chunk_idx: f.chunk_idx
        });
      } else {
        pruneContextItem(f.excluded ? 'include_file' : 'exclude_file', { file_path: f.path });
      }
    }

    function pruneRemoveDriveAtt(idx) {
      const f = (window._cbFiles || [])[idx];
      if (!f || !f.is_drive_att) return;
      if (!confirm(tr(`Véglegesen törlöd ezt a csatolt fájlt (${f.name}) a beszélgetésből?`, `Permanently remove this attached file (${f.name}) from the conversation?`))) return;
      pruneContextItem('remove_drive_attachment', { message_id: f.message_id, drive_id: f.drive_id, chunk_idx: f.chunk_idx });
    }

    function pruneToggleArtifactExclude(msgId, blockIdx, exclude) {
      if (!msgId || blockIdx === undefined || blockIdx === null) return;
      pruneContextItem(exclude ? 'exclude_artifact' : 'include_artifact', { message_id: msgId, block_idx: Number(blockIdx) });
    }

    function pruneDeleteArtifact(msgId, blockIdx, artName) {
      if (!msgId || blockIdx === undefined || blockIdx === null) return;
      if (!confirm(tr(`Véglegesen törlöd ezt az artifactot (${artName || 'artifact'}) az üzenetből?`, `Permanently delete this artifact (${artName || 'artifact'}) from the message?`))) return;
      pruneContextItem('delete_artifact', { message_id: msgId, block_idx: Number(blockIdx) });
    }

    let _latestFilePreviewText = '';
    let _latestFilePreviewFilename = '';
    let _latestFilePreviewDataUrl = '';
    let _latestFilePreviewMsgId = '';
    let _latestFilePreviewBlockIdx = null;
    let _latestFilePreviewTurn = null;

    const _LANG_EXT_MAP = {
      powershell: 'ps1', ps1: 'ps1', pwsh: 'ps1',
      python: 'py', py: 'py',
      yaml: 'yaml', yml: 'yaml', 'pa.yaml': 'pa.yaml',
      json: 'json', jsonc: 'json',
      javascript: 'js', js: 'js', jsx: 'jsx',
      typescript: 'ts', ts: 'ts', tsx: 'tsx',
      html: 'html', htm: 'html',
      css: 'css', scss: 'scss',
      sql: 'sql', tsql: 'sql',
      markdown: 'md', md: 'md',
      bash: 'sh', sh: 'sh', shell: 'sh', zsh: 'sh',
      xml: 'xml', svg: 'svg',
      powerfx: 'fx', fx: 'fx',
      diff: 'patch', patch: 'patch',
      csv: 'csv', ini: 'ini', toml: 'toml', csharp: 'cs', cs: 'cs'
    };

    const _KNOWN_ART_EXT_RE = /(?:pa\.yaml|yaml|yml|ps1|psm1|psd1|py|js|mjs|cjs|jsx|ts|tsx|json|jsonc|html|htm|css|scss|sql|tsql|md|txt|csv|xml|svg|sh|bash|zsh|bat|cmd|fx|cs|java|go|rs|rb|php|toml|ini|env|patch|diff)/i;
    const _LANG_COMPAT_EXTS = {
      powershell: ['ps1', 'psm1', 'psd1'], ps1: ['ps1', 'psm1', 'psd1'], pwsh: ['ps1', 'psm1', 'psd1'],
      json: ['json', 'jsonc'], jsonc: ['json', 'jsonc'],
      yaml: ['pa.yaml', 'yaml', 'yml'], yml: ['pa.yaml', 'yaml', 'yml'], fx: ['pa.yaml', 'fx', 'yaml'],
      python: ['py'], py: ['py'],
      javascript: ['js', 'mjs', 'cjs', 'jsx'], js: ['js', 'mjs', 'cjs', 'jsx'],
      typescript: ['ts', 'tsx'], ts: ['ts', 'tsx'],
      sql: ['sql', 'tsql'], tsql: ['sql', 'tsql'],
      markdown: ['md'], md: ['md'],
      html: ['html', 'htm'], css: ['css', 'scss'], scss: ['scss', 'css'],
      bash: ['sh', 'bash', 'zsh'], sh: ['sh', 'bash', 'zsh'], shell: ['sh', 'bash', 'zsh'],
      xml: ['xml', 'svg'], csv: ['csv']
    };

    function _cleanArtifactBasename(raw) {
      let s = String(raw || '').trim().replace(/^['"`*<\[]+|['"`*>\],:;.)]+$/g, '').trim();
      s = s.replace(/\\/g, '/').split('/').pop().trim();
      return s;
    }

    function _isValidArtifactBasename(cand) {
      if (!cand || cand.startsWith('.') || /\s/.test(cand)) return false;
      if (!/^[A-Za-z0-9_][A-Za-z0-9_.\-]*\.[A-Za-z0-9_.\-]+$/.test(cand)) return false;
      if (/^(?:e\.g|i\.e|etc|v?\d+\.\d+)$/i.test(cand)) return false;
      return true;
    }

    function _extMatchesLang(cand, langL) {
      const allowed = _LANG_COMPAT_EXTS[langL];
      if (!allowed || !allowed.length) return true;
      const lower = cand.toLowerCase();
      return allowed.some(e => lower.endsWith('.' + e));
    }

    function _slugifyTitleToFilename(titleStr, ext, maxWords = 5) {
      const ascii = String(titleStr || '')
        .normalize('NFD').replace(/[\u0300-\u036f]/g, '')
        .replace(/[^A-Za-z0-9]+/g, ' ')
        .trim();
      if (!ascii) return '';
      const stop = new Set(['a', 'az', 'es', 'vagy', 'egy', 'the', 'and', 'for', 'with', 'to', 'in', 'of', 'on', '100', 'csak', 'read', 'only']);
      const words = ascii.split(/\s+/).filter(w => w.length >= 2 && !stop.has(w.toLowerCase())).slice(0, maxWords);
      if (words.length < 2) return '';
      const stem = words.map(w => w.charAt(0).toUpperCase() + w.slice(1)).join('_').slice(0, 48);
      return `${stem}.${ext}`;
    }

    function _inferArtifactFilename(lang, code, contextBeforeLines, turnNum, blockIdx, usedNamesSet) {
      const langL = (lang || '').toLowerCase().trim();
      const ext = _LANG_EXT_MAP[langL] || (langL && /^[a-z0-9]{1,6}$/.test(langL) ? langL : 'txt');
      let name = '';
      let fallbackCand = '';

      // 1. Előtte lévő sorokban fájlnév keresése (max 14 sor, megáll előző kerítésnél/elválasztónál)
      for (let i = contextBeforeLines.length - 1; i >= 0; i--) {
        const line = contextBeforeLines[i].trim();
        if (!line) continue;
        if (/^```/.test(line) || /^---+$/.test(line)) break;

        const mLabel = line.match(/(?:\*\*|__)?(?:File|Filename|Fájl|Fájlnév|Path|Útvonal|Artifact|Script|Szkript|Save\s+as|Mentés\s+mint|Dokumentum|Document)(?:\*\*|__)?\s*[:\-]\s*(?:\*\*|__)?`?([A-Za-z0-9_.\-\\/: ]+\.[A-Za-z0-9_.\-]+)`?/i);
        if (mLabel) {
          const cand = _cleanArtifactBasename(mLabel[1]);
          if (_isValidArtifactBasename(cand)) { name = cand; break; }
        }

        const mXml = line.match(/<artifact[^>]+(?:name|title)=["']([^"']+)["']/i);
        if (mXml) {
          const cand = _cleanArtifactBasename(mXml[1]);
          if (cand && !cand.startsWith('.')) { name = cand.includes('.') ? cand : `${cand}.${ext}`; break; }
        }

        // Backticked filename anywhere in preceding line
        const btMatches = [...line.matchAll(/`([^`]+)`/g)];
        for (const bm of btMatches) {
          const cand = _cleanArtifactBasename(bm[1]);
          const extM = cand.match(new RegExp(`\\.${_KNOWN_ART_EXT_RE.source}$`, 'i'));
          if (extM && _isValidArtifactBasename(cand)) {
            if (_extMatchesLang(cand, langL)) { name = cand; break; }
            if (!fallbackCand && !/\.(?:png|jpg|jpeg|gif|svg|ico|docx|xlsx|pdf|csv|zip)$/i.test(cand)) fallbackCand = cand;
          }
        }
        if (name) break;

        // Bold filename: **Deploy-Schema.ps1**
        const boldMatches = [...line.matchAll(/\*\*([^*]+)\*\*/g)];
        for (const bm of boldMatches) {
          const cand = _cleanArtifactBasename(bm[1]);
          const extM = cand.match(new RegExp(`^[A-Za-z0-9_.-]+\\.${_KNOWN_ART_EXT_RE.source}$`, 'i'));
          if (extM && _isValidArtifactBasename(cand)) {
            if (_extMatchesLang(cand, langL)) { name = cand; break; }
            if (!fallbackCand) fallbackCand = cand;
          }
        }
        if (name) break;

        if (/^#+\s+/.test(line)) {
          const hm = line.match(new RegExp(`([A-Za-z0-9_.\\-\\/\\\\]+\\.${_KNOWN_ART_EXT_RE.source})`, 'i'));
          if (hm) {
            const cand = _cleanArtifactBasename(hm[1]);
            if (_isValidArtifactBasename(cand)) {
              if (_extMatchesLang(cand, langL)) { name = cand; break; }
              if (!fallbackCand) fallbackCand = cand;
            }
          }
        }
      }

      // 2. Kód első 15 sorában komment / útvonal / AST struktúra alapú fájlnév
      const firstLines = code.split(/\r?\n/).slice(0, 15);
      if (!name) {
        for (const fl of firstLines) {
          const s = fl.trim();
          // Comment mentioning any known script/spec file path or filename (e.g. "# 1. SZKRIPT: D:\...\FxYamlEngineV3.ps1")
          if (/^(?:#|\/\/|<!--|--|\/\*|REM)/i.test(s)) {
            const allF = [...s.matchAll(new RegExp(`([A-Za-z0-9_.\\-\\\\/:]+\\.${_KNOWN_ART_EXT_RE.source})`, 'gi'))];
            for (const m of allF) {
              const cand = _cleanArtifactBasename(m[1]);
              if (_isValidArtifactBasename(cand) && _extMatchesLang(cand, langL)) {
                name = cand;
                break;
              }
            }
            if (name) break;
          }
          // Path assignment inside script (e.g. $specPath = '...\spec_4e_reports.json', $out = "...\Audit.ps1")
          const pm = s.match(new RegExp(`['"]([A-Za-z]:\\\\[^'"]+\\.${_KNOWN_ART_EXT_RE.source}|[A-Za-z0-9_.\\-/]+\\.${_KNOWN_ART_EXT_RE.source})['"]`, 'i'));
          if (pm) {
            const cand = _cleanArtifactBasename(pm[1]);
            if (_isValidArtifactBasename(cand) && _extMatchesLang(cand, langL) && !/^(?:App|Coding\d+)\./i.test(cand)) {
              if (!fallbackCand) fallbackCand = cand;
            }
          }
        }
      }

      // 3. Szemantikus AST / struktúra alapú fallback (YAML Screens, PS1 .SYNOPSIS / function, JSON kulcsok, SQL CREATE)
      if (!name) {
        const mScr = code.match(/(?:^|\n)Screens:\s*\n\s{2}([A-Za-z0-9_]+):/);
        if (mScr) name = `${mScr[1]}.pa.yaml`;
        else {
          const mCmp = code.match(/(?:^|\n)ComponentDefinitions:\s*\n\s{2}([A-Za-z0-9_]+):/);
          if (mCmp) name = `${mCmp[1]}.pa.yaml`;
          else if (/(?:^|\n)App:\s*\n\s{2}Properties:/.test(code)) {
            name = 'App.pa.yaml';
          }
        }
      }
      if (!name && (langL === 'powershell' || langL === 'ps1' || langL === 'pwsh')) {
        const synMatch = code.match(/\.SYNOPSIS\s*\r?\n\s*([^\r\n]+)/i);
        if (synMatch) {
          const slug = _slugifyTitleToFilename(synMatch[1], 'ps1', 5);
          if (slug) name = slug;
        }
        if (!name) {
          const fnMatch = code.match(/(?:^|\n)\s*function\s+([A-Za-z]+-[A-Za-z0-9_]+)/i);
          if (fnMatch) name = `${fnMatch[1]}.ps1`;
        }
      }
      if (!name && (langL === 'json' || langL === 'jsonc')) {
        const keyMatch = code.match(/^\s*\{\s*"([A-Za-z0-9_]+)"\s*:/);
        if (keyMatch) {
          const k = keyMatch[1].toLowerCase();
          if (k === 'formulas') name = 'app_formulas_patch.json';
          else if (k === 'controls' || k === 'patches') name = 'controls_patch.json';
          else if (k === 'tables' || k === 'entities') name = 'dataverse_schema.json';
          else name = `${keyMatch[1]}_config.json`;
        }
      }
      if (!name && (langL === 'sql' || langL === 'tsql')) {
        const sqlMatch = code.match(/CREATE\s+(?:OR\s+ALTER\s+)?(?:TABLE|VIEW|PROCEDURE|PROC|FUNCTION)\s+(?:\[?\w+\]?\.)?\[?([A-Za-z0-9_]+)\]?/i);
        if (sqlMatch) name = `${sqlMatch[1]}.sql`;
      }
      if (!name && (langL === 'markdown' || langL === 'md')) {
        const mdMatch = code.match(/^#\s+([^\r\n]+)/m);
        if (mdMatch) {
          const slug = _slugifyTitleToFilename(mdMatch[1], 'md', 5);
          if (slug) name = slug;
        }
      }
      if (!name && fallbackCand) {
        name = fallbackCand;
      }
      if (!name) {
        name = `artifact_t${turnNum}_${blockIdx + 1}.${ext}`;
      }
      if (usedNamesSet) {
        const dotIdx = name.lastIndexOf('.');
        const base = dotIdx > 0 ? name.slice(0, dotIdx) : name;
        const nExt = dotIdx > 0 ? name.slice(dotIdx) : '';
        let cand = name;
        let c = 2;
        while (usedNamesSet.has(cand.toLowerCase())) {
          cand = `${base}_${c}${nExt}`;
          c++;
        }
        usedNamesSet.add(cand.toLowerCase());
        name = cand;
      }
      return name;
    }

    function extractArtifactsFromMessage(m, turnNum, usedNamesSet) {
      if (!m || (m.role !== 'model' && m.role !== 'user')) return [];
      const text = String(m.role === 'model' ? (m.answer_text || m.text || '') : (m.text || m.answer_text || ''));
      if (!text.trim()) return [];
      const excludedSet = new Set((m.excluded_artifacts || []).map(x => Number(x)));
      const savedMap = (currentConsoleSessionData && currentConsoleSessionData.artifact_names) ? currentConsoleSessionData.artifact_names : {};
      const lines = text.split(/\r?\n/);
      const results = [];
      let i = 0;
      let blockIdx = 0;
      while (i < lines.length) {
        const openMatch = lines[i].match(/^\s*(`{3,})\s*([A-Za-z0-9_.+\-]*)\s*$/);
        if (!openMatch) {
          i++;
          continue;
        }
        const fence = openMatch[1];
        const lang = openMatch[2] || '';
        const ctxBefore = lines.slice(Math.max(0, i - 14), i);
        i++;
        const codeLines = [];
        while (i < lines.length) {
          const closeRe = new RegExp(`^\\s*` + '`'.repeat(fence.length) + `\\s*$`);
          if (closeRe.test(lines[i])) {
            i++;
            break;
          }
          codeLines.push(lines[i]);
          i++;
        }
        const code = codeLines.join('\n').trimEnd();
        if (!code.trim()) continue;
        const explicitMarker = ctxBefore.some(l => /\[ARTIFACT\]|(?:File|Fájl|Fájlnév|Filename|Save as|Mentés mint)\s*:|<artifact\b/i.test(l));
        if (!explicitMarker && codeLines.length < 3 && code.length < 120) continue;

        const artKey = `${m.id || ('t' + turnNum)}_${blockIdx}`;
        const persistedName = savedMap[artKey] ? String(savedMap[artKey]).trim() : '';
        let name = '';
        let aiNamed = false;
        if (persistedName && _isValidArtifactBasename(persistedName)) {
          name = persistedName;
          aiNamed = true;
          if (usedNamesSet) usedNamesSet.add(name.toLowerCase());
        } else {
          name = _inferArtifactFilename(lang, code, ctxBefore, turnNum, blockIdx, usedNamesSet);
        }
        const artId = `art_${m.id || ('t' + turnNum)}_${blockIdx}`;
        results.push({
          id: artId,
          block_idx: blockIdx,
          excluded: excludedSet.has(blockIdx),
          ai_named: aiNamed,
          name,
          lang: lang || (name.includes('.') ? name.split('.').pop() : 'text'),
          content: code,
          lines: codeLines.length,
          chars: code.length,
          size_kb: Math.max(0.1, Number((code.length / 1024).toFixed(1))),
          approx_tokens: Math.max(1, Math.round(code.length / 3.8)),
          turn: turnNum,
          msg_id: m.id || '',
          role: m.role,
          model: m.model || 'AI',
          timestamp: m.timestamp || ''
        });
        blockIdx++;
      }
      return results;
    }

    async function smartAutoNameArtifacts(btnEl) {
      if (!currentConsoleSessionId) return;
      const origHtml = btnEl ? btnEl.innerHTML : '';
      if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = `<i class="fa-solid fa-spinner fa-spin text-[9px]"></i> ${tr('AI elnevezés...','Naming...')}`;
      }
      try {
        const res = await fetch('/api/console/session/context_prune', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            session_id: currentConsoleSessionId,
            action: 'smart_name_artifacts',
            only_missing: false,
            model: (document.getElementById('v2-console-model')?.value || (currentConsoleSessionData && currentConsoleSessionData.current_model) || '')
          })
        });
        const data = await res.json();
        if (data.error) throw new Error(data.error);
        if (data.session) currentConsoleSessionData = data.session;
        if (data.breakdown) renderContextBreakdown(data.breakdown);
        if (typeof renderTimelineDrawer === 'function') renderTimelineDrawer();
        if (typeof showToast === 'function') {
          showToast(`✨ ${data.named_count || 0} ${tr('artifact okosan elnevezve','artifacts smart-named')} (${data.model_used || 'Gemini'})`, 'success');
        }
      } catch (e) {
        if (typeof showToast === 'function') showToast(`AI Auto-Name ${tr('hiba','error')}: ${e.message}`, 'error');
      } finally {
        if (btnEl) {
          btnEl.disabled = false;
          btnEl.innerHTML = origHtml;
        }
      }
    }

    function renameArtifactPrompt(msgId, blockIdx, currentName) {
      const next = prompt(tr('Add meg az artifact új fájlnevét:', 'Enter new filename for this artifact:'), currentName || '');
      if (!next || !next.trim() || next.trim() === currentName) return;
      pruneContextItem('rename_artifact', { message_id: msgId, block_idx: blockIdx, name: next.trim() });
    }

    function extractSessionArtifacts(sessionData) {
      const msgs = (sessionData && sessionData.messages) || [];
      const usedNames = new Set();
      const all = [];
      const byId = {};
      msgs.forEach((m, idx) => {
        const items = extractArtifactsFromMessage(m, idx + 1, usedNames);
        items.forEach(item => {
          all.push(item);
          byId[item.id] = item;
        });
      });
      window._sessionArtifacts = all;
      window._sessionArtifactsById = byId;
      return all;
    }

    function saveArtifactBlob(filename, content) {
      const blob = new Blob([content || ''], { type: 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename || 'artifact.txt';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(() => URL.revokeObjectURL(url), 1000);
    }

    function downloadArtifactById(artifactId) {
      const art = (window._sessionArtifactsById && window._sessionArtifactsById[artifactId])
        || (window._timelineArtifactsById && window._timelineArtifactsById[artifactId]);
      if (!art) return;
      saveArtifactBlob(art.name, art.content);
      if (typeof showV2Toast === 'function') showV2Toast(tr(`✓ Mentve: ${art.name}`, `✓ Saved: ${art.name}`));
    }

    async function downloadAllSessionArtifacts(btn) {
      const list = window._sessionArtifacts || extractSessionArtifacts(currentConsoleSessionData);
      if (!list.length) return;
      if (btn) btn.disabled = true;
      try {
        for (let idx = 0; idx < list.length; idx++) {
          saveArtifactBlob(list[idx].name, list[idx].content);
          if (idx < list.length - 1) await new Promise(r => setTimeout(r, 180));
        }
        if (typeof showV2Toast === 'function') showV2Toast(tr(`✓ ${list.length} artifact letöltése elindítva!`, `✓ Started download for ${list.length} artifacts!`));
      } finally {
        if (btn) btn.disabled = false;
      }
    }

    function openArtifactPreviewById(artifactId) {
      const art = (window._sessionArtifactsById && window._sessionArtifactsById[artifactId])
        || (window._timelineArtifactsById && window._timelineArtifactsById[artifactId]);
      if (!art) return;
      const modal = document.getElementById('v2-file-preview-modal');
      const titleEl = document.getElementById('v2-fp-title');
      const metaEl = document.getElementById('v2-fp-meta');
      const bodyEl = document.getElementById('v2-fp-body');
      const copyBtn = document.getElementById('v2-fp-copy-btn');
      const dlBtn = document.getElementById('v2-fp-download-btn');
      const jumpBtn = document.getElementById('v2-fp-jump-btn');
      const jumpLbl = document.getElementById('v2-fp-jump-label');
      if (!modal || !bodyEl) return;

      _latestFilePreviewText = art.content || '';
      _latestFilePreviewFilename = art.name || 'artifact.txt';
      _latestFilePreviewDataUrl = '';
      _latestFilePreviewMsgId = art.msg_id || '';
      _latestFilePreviewBlockIdx = (art.block_idx !== undefined && art.block_idx !== null) ? Number(art.block_idx) : null;
      _latestFilePreviewTurn = art.turn || null;
      if (titleEl) titleEl.innerText = art.name;
      if (metaEl) metaEl.innerText = `AI Artifact • #${art.turn} (${art.model}) • ${art.lang} • ${art.lines} lines • ${art.size_kb} KB`;
      if (copyBtn) copyBtn.classList.remove('hidden');
      if (dlBtn) dlBtn.classList.remove('hidden');
      if (jumpBtn) {
        if (_latestFilePreviewMsgId) {
          jumpBtn.classList.remove('hidden');
          if (jumpLbl) jumpLbl.innerText = tr(`Ugrás az üzenethez (#${_latestFilePreviewTurn || '?'})`, `Jump to message #${_latestFilePreviewTurn || '?'}`);
        } else {
          jumpBtn.classList.add('hidden');
        }
      }
      bodyEl.innerHTML = `<pre class="font-mono text-[11px] leading-relaxed txt-main whitespace-pre-wrap break-words select-text">${escapeHtml(_latestFilePreviewText)}</pre>`;
      modal.classList.remove('hidden');
    }

    async function openContextFilePreview(idx) {
      const f = (window._cbFiles || [])[idx];
      if (!f) return;
      const modal = document.getElementById('v2-file-preview-modal');
      const titleEl = document.getElementById('v2-fp-title');
      const metaEl = document.getElementById('v2-fp-meta');
      const bodyEl = document.getElementById('v2-fp-body');
      const copyBtn = document.getElementById('v2-fp-copy-btn');
      const dlBtn = document.getElementById('v2-fp-download-btn');
      const jumpBtn = document.getElementById('v2-fp-jump-btn');
      const jumpLbl = document.getElementById('v2-fp-jump-label');
      if (!modal || !bodyEl) return;

      _latestFilePreviewText = '';
      _latestFilePreviewFilename = f.name || 'file.txt';
      _latestFilePreviewDataUrl = '';
      _latestFilePreviewMsgId = f.msg_id || f.message_id || '';
      _latestFilePreviewBlockIdx = null;
      _latestFilePreviewTurn = f.turn || null;
      if (titleEl) titleEl.innerText = f.name || f.path || 'File preview';
      if (metaEl) metaEl.innerText = `${f.source || ''} • ${f.size_kb || 0} KB`;
      if (copyBtn) copyBtn.classList.add('hidden');
      if (dlBtn) dlBtn.classList.add('hidden');
      if (jumpBtn) {
        if (_latestFilePreviewMsgId) {
          jumpBtn.classList.remove('hidden');
          if (jumpLbl) jumpLbl.innerText = tr(`Ugrás az üzenethez (#${_latestFilePreviewTurn || '?'})`, `Jump to message #${_latestFilePreviewTurn || '?'}`);
        } else {
          jumpBtn.classList.add('hidden');
        }
      }
      bodyEl.innerHTML = `<div class="txt-muted italic flex items-center gap-2 p-4"><i class="fa-solid fa-spinner fa-spin text-teal-500"></i> ${tr('Fájl tartalmának betöltése...','Loading file content...')}</div>`;
      modal.classList.remove('hidden');

      try {
        const params = new URLSearchParams();
        if (f.path) params.set('path', f.path);
        if (f.is_drive_att && f.drive_id) params.set('drive_id', f.drive_id);
        if (f.name) params.set('name', f.name);
        if (f.mime_type) params.set('mime_type', f.mime_type);
        if (currentConsoleSessionId) params.set('session_id', currentConsoleSessionId);
        if (f.chunk_idx !== undefined && f.chunk_idx !== null) params.set('chunk_idx', String(f.chunk_idx));

        const r = await fetch(`/api/console/file_preview?${params.toString()}`);
        const d = await r.json();
        if (!r.ok || d.error) {
          bodyEl.innerHTML = `<div class="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-500 font-semibold">${escapeHtml(d.error || `HTTP ${r.status}`)}</div>`;
          return;
        }
        _latestFilePreviewFilename = d.name || f.name || 'file.txt';
        if (titleEl) titleEl.innerText = _latestFilePreviewFilename;
        if (metaEl) {
          const truncNote = d.truncated ? ` • [${tr('Csonkolva az első 200k karakterre','Truncated to first 200k chars')}]` : '';
          metaEl.innerText = `${d.path || f.path || ''} • ${d.size_kb || f.size_kb || 0} KB${truncNote}`;
        }
        if (d.is_image && d.data_url) {
          _latestFilePreviewDataUrl = d.data_url;
          if (dlBtn) dlBtn.classList.remove('hidden');
          bodyEl.innerHTML = `<div class="flex items-center justify-center p-2"><img src="${d.data_url}" alt="${escapeHtml(d.name || 'image')}" class="max-w-full max-h-[72vh] rounded-xl shadow-lg object-contain" /></div>`;
          return;
        }
        _latestFilePreviewText = d.content || '';
        if (copyBtn) copyBtn.classList.remove('hidden');
        if (dlBtn) dlBtn.classList.remove('hidden');
        bodyEl.innerHTML = `<pre class="font-mono text-[11px] leading-relaxed txt-main whitespace-pre-wrap break-words select-text">${escapeHtml(_latestFilePreviewText || tr('(Üres fájl)','(Empty file)'))}</pre>`;
      } catch (e) {
        bodyEl.innerHTML = `<div class="p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-500 font-semibold">${escapeHtml(e.message || String(e))}</div>`;
      }
    }

    function closeContextFilePreviewModal() {
      const modal = document.getElementById('v2-file-preview-modal');
      if (modal) modal.classList.add('hidden');
      _latestFilePreviewText = '';
      _latestFilePreviewFilename = '';
      _latestFilePreviewDataUrl = '';
      _latestFilePreviewMsgId = '';
      _latestFilePreviewBlockIdx = null;
      _latestFilePreviewTurn = null;
    }

    function jumpFromFilePreviewToMessage() {
      const msgId = _latestFilePreviewMsgId;
      const blockIdx = _latestFilePreviewBlockIdx;
      if (!msgId) return;
      jumpToContextMessage(msgId, blockIdx);
    }

    function jumpToContextMessage(msgId, blockIdx = null) {
      if (!msgId) return;
      const fpModal = document.getElementById('v2-file-preview-modal');
      if (fpModal && !fpModal.classList.contains('hidden')) {
        closeContextFilePreviewModal();
      }
      const cbModal = document.getElementById('v2-context-breakdown-modal');
      if (cbModal && !cbModal.classList.contains('hidden')) {
        toggleContextBreakdownDrawer();
      }
      setTimeout(() => {
        window._expandedMessages = window._expandedMessages || new Set();
        if (!window._expandedMessages.has(msgId) && typeof toggleMessageExpand === 'function') {
          toggleMessageExpand(msgId);
        }
        const card = document.getElementById('cmsg-' + msgId);
        if (!card) {
          if (typeof showV2Toast === 'function') {
            showV2Toast(tr('Az üzenet nem található a jelenlegi nézetben.', 'Message not found in current chat view.'), true);
          }
          return;
        }
        if (blockIdx !== null && blockIdx !== undefined && Number(blockIdx) >= 0) {
          const pres = card.querySelectorAll('.v2-markdown pre');
          const targetPre = pres[Number(blockIdx)];
          if (targetPre) {
            targetPre.scrollIntoView({ behavior: 'smooth', block: 'center' });
            targetPre.classList.add('ring-2', 'ring-purple-500', 'rounded-xl');
            setTimeout(() => targetPre.classList.remove('ring-2', 'ring-purple-500', 'rounded-xl'), 2400);
            return;
          }
        }
        scrollToConsoleMessage(msgId);
      }, 60);
    }

    function downloadContextFilePreviewContent() {
      if (_latestFilePreviewDataUrl) {
        const a = document.createElement('a');
        a.href = _latestFilePreviewDataUrl;
        a.download = _latestFilePreviewFilename || 'image.png';
        document.body.appendChild(a);
        a.click();
        document.body.removeChild(a);
        return;
      }
      if (!_latestFilePreviewText) return;
      saveArtifactBlob(_latestFilePreviewFilename || 'file.txt', _latestFilePreviewText);
      if (typeof showV2Toast === 'function') showV2Toast(tr(`✓ Mentve: ${_latestFilePreviewFilename}`, `✓ Saved: ${_latestFilePreviewFilename}`));
    }

    async function copyContextFilePreviewContent() {
      if (!_latestFilePreviewText) return;
      try {
        await navigator.clipboard.writeText(_latestFilePreviewText);
        if (typeof showV2Toast === 'function') showV2Toast(tr('✓ Fájltartalom vágólapra másolva!','✓ File content copied to clipboard!'));
      } catch (e) {
        alert('Copy failed: ' + e.message);
      }
    }

    function pruneSkillByIndex(idx) {
      const sk = (window._cbSkills || [])[idx];
      if (!sk) return;
      pruneContextItem(sk.excluded ? 'include_skill' : 'exclude_skill', { skill_id: sk.id });
    }

    async function pruneContextItem(action, extraPayload = {}) {
      if (!currentConsoleSessionId) return;
      const model = document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      const r = await fetch('/api/console/session/context_prune', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify({ session_id: currentConsoleSessionId, action, model, ...extraPayload })
      });
      if (r.ok) {
        const res = await r.json();
        if (res.session) { currentConsoleSessionData = res.session; renderConsoleChat(false); loadConsoleSessions(false); }
        if (res.breakdown) {
          latestContextBreakdown = res.breakdown;
          const lbl = document.getElementById('v2-ctx-window-label');
          const totK = res.breakdown.total_tokens_est >= 1000 ? (res.breakdown.total_tokens_est / 1000).toFixed(1) + 'k' : res.breakdown.total_tokens_est;
          const limM = (res.breakdown.context_window_limit / 1000000).toFixed(1) + 'M';
          if (lbl) lbl.innerText = `${totK} / ${limM} tok (${res.breakdown.usage_percent}%)`;
          renderContextBreakdown(res.breakdown);
        }
        if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
        if (typeof refreshLiveTokenEstimateFromServer === 'function') refreshLiveTokenEstimateFromServer();
      }
    }

    function pruneKeepLastTurns(n) {
      if (!confirm(tr(`Törlöd a régebbi üzeneteket, és csak az utolsó ${n} üzenetet tartod meg ebben a chatben?`, `Delete older messages and keep only the last ${n} messages in this chat?`))) return;
      pruneContextItem('keep_last_n_messages', { keep_n: n });
    }

    function pruneDeleteOldestPrompt() {
      const cnt = (currentConsoleSessionData?.messages || []).length;
      const ans = prompt(tr(`Hány legrégebbi üzenetet töröljünk? (Jelenleg ${cnt} üzenet van a chatben)`, `How many oldest messages to delete? (Currently ${cnt} messages)`), '10');
      if (!ans) return;
      const n = parseInt(ans, 10);
      if (isNaN(n) || n < 1) return;
      pruneContextItem('delete_oldest_n_messages', { oldest_n: n });
      showV2Toast(tr(`🗑️ A legrégebbi ${n} üzenet törölve a munkamenetből.`, `🗑️ Deleted oldest ${n} messages from session.`));
    }

    async function toggleAiStudioSystemPrompt(activate) {
      await pruneContextItem(activate ? 'activate_aistudio_system_prompt' : 'deactivate_aistudio_system_prompt');
      showV2Toast(activate ? tr('✓ AI Studio system prompt aktiválva!', '✓ AI Studio system prompt activated!') : tr('AI Studio system prompt kikapcsolva.', 'AI Studio system prompt deactivated.'));
    }

    // ========================================================
    // CHAT AGENT (LIVE META-COPILOT / THOUGHT INSPECTOR)
    // ========================================================
    let _metaInspectorBusy = false;
    window._metaCopilotHistory = window._metaCopilotHistory || {};

    function _getMetaFeedItems() {
      const key = currentConsoleSessionId || '__global__';
      if (!window._metaCopilotHistory[key]) window._metaCopilotHistory[key] = [];
      return window._metaCopilotHistory[key];
    }

    function toggleMetaCopilotDrawer(forceOpen) {
      const drawer = document.getElementById('console-meta-copilot-drawer');
      if (!drawer) return;
      const shouldOpen = typeof forceOpen === 'boolean' ? forceOpen : drawer.classList.contains('hidden');
      if (shouldOpen) {
        drawer.classList.remove('hidden');
        refreshMetaCopilotLiveUI();
        renderMetaCopilotFeed();
        const inp = document.getElementById('meta-copilot-input');
        if (inp) setTimeout(() => inp.focus(), 50);
      } else {
        drawer.classList.add('hidden');
      }
    }

    function refreshMetaCopilotLiveUI(activeDirectList = null, activeSwarmCount = null) {
      const directList = Array.isArray(activeDirectList)
        ? activeDirectList
        : Object.values(typeof knownDirectCalls !== 'undefined' && knownDirectCalls ? knownDirectCalls : {}).filter(c => c && c.status === 'RUNNING');
      const swarmCount = typeof activeSwarmCount === 'number'
        ? activeSwarmCount
        : (typeof latestSessionsData !== 'undefined' && Array.isArray(latestSessionsData) ? latestSessionsData.filter(s => s && s.active).length : 0);

      const matchedCall = directList.find(c => c && (!currentConsoleSessionId || c.conversation_id === currentConsoleSessionId)) || directList[0] || null;
      const isSending = isSessionSending(currentConsoleSessionId);
      const isLive = directList.length > 0 || swarmCount > 0 || isSending;

      const bottomBadge = document.getElementById('chat-agent-badge');
      const bottomIcon = document.getElementById('chat-agent-icon');
      if (bottomBadge) bottomBadge.classList.toggle('hidden', !isLive);
      if (bottomIcon) {
        bottomIcon.classList.toggle('fa-beat-fade', isLive);
        bottomIcon.classList.toggle('text-amber-500', isLive);
        bottomIcon.classList.toggle('text-indigo-500', !isLive);
      }

      const drawerBadge = document.getElementById('meta-drawer-badge');
      const activeMeta = document.getElementById('meta-drawer-active-meta');
      const tokWrap = document.getElementById('meta-thought-counter');
      const tokVal = document.getElementById('meta-thought-counter-val');

      if (drawerBadge) {
        if (swarmCount > 0) {
          drawerBadge.innerText = 'SWARM LIVE';
          drawerBadge.className = 'px-2 py-0.5 rounded-full bg-indigo-500/20 text-indigo-500 font-mono text-[10px] font-bold';
        } else if (matchedCall) {
          const isThinking = !!(matchedCall.live_thought && !matchedCall.live_answer);
          drawerBadge.innerText = isThinking ? 'THINKING' : 'GENERATING';
          drawerBadge.className = 'px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-600 dark:text-amber-400 font-mono text-[10px] font-bold';
        } else if (isSending) {
          drawerBadge.innerText = 'ACTIVE';
          drawerBadge.className = 'px-2 py-0.5 rounded-full bg-amber-500/20 text-amber-600 dark:text-amber-400 font-mono text-[10px] font-bold';
        } else {
          drawerBadge.innerText = 'STANDBY';
          drawerBadge.className = 'px-2 py-0.5 rounded-full bg-muted font-mono text-[10px] font-semibold txt-sec';
        }
      }

      if (activeMeta) {
        if (matchedCall) {
          const mName = matchedCall.model || 'Gemini';
          const elapsed = matchedCall.timestamp_epoch ? Math.max(0, Math.round(Date.now() / 1000 - matchedCall.timestamp_epoch)) : Math.round(matchedCall.elapsed_sec || 0);
          activeMeta.innerText = `${mName} • ${elapsed}s`;
        } else if (swarmCount > 0) {
          activeMeta.innerText = `Multi-Agent Swarm (${swarmCount} active)`;
        } else {
          const selModel = document.getElementById('console-model-select')?.value || 'Idle';
          activeMeta.innerText = currentConsoleSessionId ? `Session ready • ${selModel}` : 'No active run';
        }
      }

      if (tokWrap && tokVal) {
        const lt = matchedCall && matchedCall.live_thought ? matchedCall.live_thought.trim() : '';
        if (lt) {
          const est = Math.max(1, Math.round(lt.split(/\s+/).length));
          tokVal.innerText = est.toLocaleString();
          tokWrap.classList.remove('hidden');
        } else {
          tokWrap.classList.add('hidden');
        }
      }
    }

    function renderMetaCopilotFeed() {
      const feed = document.getElementById('meta-copilot-feed');
      if (!feed) return;
      const items = _getMetaFeedItems();
      if (!items.length) {
        feed.innerHTML = `
          <div id="meta-copilot-empty" class="text-center py-4 text-xs txt-muted italic">
            <i class="fa-regular fa-comments text-lg mb-1 block opacity-40"></i>
            <span data-i18n="meta_empty_feed">${escapeHtml(V2_I18N?.en?.meta_empty_feed || 'Click one of the quick prompts above, or ask your own question about the active reasoning or chat!')}</span>
          </div>`;
        return;
      }

      feed.innerHTML = items.map(item => {
        const answerHtml = item.pending
          ? `<div class="flex items-center gap-2 text-indigo-500 font-mono text-[11px]"><i class="fa-solid fa-circle-notch fa-spin"></i><span>Analyzing thoughts &amp; session state...</span></div>`
          : (item.error
              ? `<div class="text-rose-500 text-xs">${escapeHtml(item.error)}</div>`
              : `<div class="prose prose-xs dark:prose-invert max-w-none text-xs leading-relaxed">${typeof renderMarkdownSafe === 'function' ? renderMarkdownSafe(item.answer || '') : escapeHtml(item.answer || '')}</div>`);

        const metaLine = item.pending ? '' : `
          <div class="flex items-center gap-2 mt-1.5 text-[10px] font-mono txt-muted">
            <span><i class="fa-solid fa-microchip mr-1 text-indigo-400"></i>${escapeHtml(item.model || 'gemini-3.5-flash-lite')}</span>
            ${item.status ? `<span>• ${escapeHtml(String(item.status).toUpperCase())}</span>` : ''}
            ${typeof item.elapsed_sec === 'number' && item.elapsed_sec > 0 ? `<span>• ${item.elapsed_sec}s</span>` : ''}
          </div>`;

        return `
          <div class="space-y-1.5 pb-2.5 border-b brd-soft last:border-b-0 last:pb-0">
            <div class="flex items-start justify-end gap-2">
              <div class="px-3 py-1.5 rounded-2xl rounded-tr-sm bg-indigo-600/15 border border-indigo-500/25 text-indigo-700 dark:text-indigo-300 font-medium text-xs max-w-[88%]">
                ${escapeHtml(item.question)}
              </div>
            </div>
            <div class="flex items-start gap-2">
              <div class="w-6 h-6 rounded-lg bg-indigo-500/15 text-indigo-500 flex items-center justify-center flex-shrink-0 mt-0.5">
                <i class="fa-solid fa-brain text-[10px]"></i>
              </div>
              <div class="flex-1 min-w-0 px-3 py-2 rounded-2xl rounded-tl-sm bg-muted/60 border brd-soft txt-main">
                ${answerHtml}
                ${metaLine}
              </div>
            </div>
          </div>`;
      }).join('');
      feed.scrollTop = feed.scrollHeight;
    }

    function triggerMetaInspectorChip(chipKey) {
      const prompts = {
        thinking: 'What is the AI thinking about right now?',
        why_long: 'Why is it taking this long? What is it checking or pondering?',
        plan: 'What plan or architectural approach is it following?',
        error: 'Has it encountered any errors, schema conflicts, or dilemmas?',
        summary: 'Summarize the key decisions made so far.'
      };
      const q = prompts[chipKey] || prompts.thinking;
      toggleMetaCopilotDrawer(true);
      submitMetaInspectorQuery(q);
    }

    function handleMetaInputKey(event) {
      if (event && event.key === 'Enter' && !event.shiftKey) {
        event.preventDefault();
        submitMetaInspectorQuery();
      }
    }

    async function submitMetaInspectorQuery(overrideQuestion = null) {
      if (_metaInspectorBusy) return;
      const inp = document.getElementById('meta-copilot-input');
      const rawQ = overrideQuestion !== null ? String(overrideQuestion) : (inp ? inp.value : '');
      const question = rawQ.trim();
      if (!question) return;

      if (overrideQuestion === null && inp) inp.value = '';
      const items = _getMetaFeedItems();
      const entry = { question, pending: true, answer: '', error: '', model: '', status: '', elapsed_sec: 0 };
      items.push(entry);
      renderMetaCopilotFeed();

      _metaInspectorBusy = true;
      const sendBtn = document.getElementById('meta-copilot-send-btn');
      const sendIcon = document.getElementById('meta-send-icon');
      if (sendBtn) sendBtn.disabled = true;
      if (sendIcon) sendIcon.className = 'fa-solid fa-circle-notch fa-spin text-[10px]';

      try {
        const res = await fetch('/api/chat/meta-inspect', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            session_id: currentConsoleSessionId || '',
            question: question,
            lang: 'en'
          })
        });
        const data = await res.json().catch(() => ({ success: false, error: res.statusText || 'Invalid JSON response' }));
        entry.pending = false;
        if (!res.ok || !data.success) {
          entry.error = data.error || `Request failed (${res.status})`;
        } else {
          entry.answer = data.answer || '(No response)';
          entry.model = data.model || 'gemini-3.5-flash-lite';
          entry.status = data.status || '';
          entry.elapsed_sec = Number(data.elapsed_sec || 0);
          const tokWrap = document.getElementById('meta-thought-counter');
          const tokVal = document.getElementById('meta-thought-counter-val');
          if (tokWrap && tokVal && data.thought_tokens_est > 0) {
            tokVal.innerText = Number(data.thought_tokens_est).toLocaleString();
            tokWrap.classList.remove('hidden');
          }
        }
      } catch (err) {
        entry.pending = false;
        entry.error = 'Network error: ' + (err?.message || String(err));
      } finally {
        _metaInspectorBusy = false;
        if (sendBtn) sendBtn.disabled = false;
        if (sendIcon) sendIcon.className = 'fa-solid fa-paper-plane text-[10px]';
        renderMetaCopilotFeed();
      }
    }

    async function syncAiStudioToCloud(btn) {
      if (!currentConsoleSessionId) return;
      if (!confirm(tr('Frissítjük a felhős Google AI Studio fájlt a törölt üzenetek és inaktivált fájlok alapján? (Előtte automatikus biztonsági mentés készül a Backups/AiStudio mappába, és a felhős MIME-típus garantáltan a hivatalos application/vnd.google-makersuite.prompt marad).', 'Sync changes back to the cloud Google AI Studio file? (An automatic backup will be saved in Backups/AiStudio first, and the cloud MIME type is guaranteed to remain application/vnd.google-makersuite.prompt).'))) return;
      const orig = btn ? btn.innerHTML : '';
      if (btn) { btn.disabled = true; btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1"></i>${tr('Szinkronizálás...','Syncing...')}`; }
      try {
        const r = await fetch('/api/console/aistudio/sync', {
          method: 'POST', headers: {'Content-Type':'application/json'},
          body: JSON.stringify({ session_id: currentConsoleSessionId, update_system_prompt: true })
        });
        const d = await r.json();
        if (d.success) {
          showV2Toast(tr(`☁️ AI Studio frissítve! (${d.orig_chunks} → ${d.new_chunks} chunk${d.cloud_synced ? ', Drive felhőben AI Studio promptként mentve' : ''})`, `☁️ AI Studio synced! (${d.orig_chunks} → ${d.new_chunks} chunks${d.cloud_synced ? ', saved to Drive as AI Studio prompt' : ''})`));
        } else {
          alert(tr('Szinkronizálási hiba: ','Sync error: ') + (d.error || tr('ismeretlen','unknown')));
        }
      } catch(e) {
        alert(tr('Hálózati hiba a szinkronizálás során: ','Network error during sync: ') + e.message);
      } finally {
        if (btn) { btn.disabled = false; btn.innerHTML = orig; }
      }
    }

    async function publishSessionToAiStudio(btn) {
      if (!currentConsoleSessionId) return;
      const session = currentConsoleSessionData || {};
      const existingId = session.imported_gdrive_id || '';
      const defaultTitle = session.title || 'PythonVertex Chat';
      let chosenTitle = defaultTitle;
      if (existingId) {
        if (!confirm(`Update the existing Google AI Studio prompt (ID: ${existingId}) with local edits?`)) return;
      } else {
        chosenTitle = prompt('Upload this chat to Google AI Studio as an editable prompt?\n\nPrompt name:', defaultTitle);
        if (chosenTitle === null) return;
      }

      const originalHtml = btn ? btn.innerHTML : '';
      if (btn) {
        btn.disabled = true;
        btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1"></i>${existingId ? 'Syncing...' : 'Uploading...'}`;
      }
      try {
        const response = await fetch('/api/console/aistudio/publish', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            session_id: currentConsoleSessionId,
            title: chosenTitle.trim() || defaultTitle
          })
        });
        const result = await response.json();
        if (result.success) {
          if (result.session) {
            currentConsoleSessionData = result.session;
            if (typeof renderConsoleChat === 'function') renderConsoleChat(false);
          }
          const verb = result.updated ? 'Updated' : 'Uploaded';
          showV2Toast(`☁️ ${verb} in Google AI Studio! (${result.messages_uploaded || result.new_chunks || 0} messages)`);
          if (result.web_link && confirm(`${verb} "${result.display_name || defaultTitle}" in Google AI Studio.\n\nOpen it now?`)) {
            window.open(result.web_link, '_blank', 'noopener');
          }
        } else {
          alert('Google AI Studio upload error: ' + (result.error || 'unknown'));
        }
      } catch (e) {
        alert('Network error during Google AI Studio upload: ' + e.message);
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.innerHTML = originalHtml;
        }
      }
    }

    function formatModelOrSwarmName(mode, model) {
      const m = (mode || '').toLowerCase();
      if (m === 'coding' || model === 'swarm-coding') return '💻 Swarm Coding';
      if (m === 'coding_v2' || model === 'swarm-coding_v2') return '🛠️ Coding V2 (Interactions)';
      if (m === 'blueprint' || model === 'swarm-blueprint') return '🐝 Swarm Blueprint';
      if (m === 'debate' || model === 'swarm-debate') return '⚖️ Dialectic Debate';
      if (m === 'debate_v2' || model === 'swarm-debate_v2') return '🏛️ Debate V2 (Interactions)';
      if (m === 'auto_orchestrator' || model === 'swarm-auto_orchestrator') return '🧠 Auto Orchestrator (Dynamic)';
      if (m === 'ensemble_audit' || model === 'swarm-ensemble_audit') return '🧬 Ensemble Audit (4-Phase)';
      if (m === 'pa_yaml_audit' || model === 'swarm-pa_yaml_audit') return '🛡️ PA YAML Audit (MS Learn MCP)';
      if (m === 'refine' || model === 'swarm-refine') return '🔧 Code Refiner';
      if (!model) return 'Gemini';
      if (model.includes('neon')) return '💎 Gemini 4 Neon';
      if (model.includes('carbon')) return '🔵 Gemini 4 Carbon';
      if (model.includes('argon')) return '🟢 Gemini 4 Argon';
      if (model.includes('hydrogen')) return '🟠 Gemini 4 Hydrogen';
      if (model.includes('3.8-flash')) return '✨ Gemini 3.8 Flash';
      if (model.includes('3.5-flash')) return '🔹 Gemini 3.5 Flash Lite';
      if (model.includes('3.1-pro')) return '🟣 Gemini 3.1 Pro Preview';
      return model;
    }

    let currentRegenOrigConfig = { mode: null, model: 'gemini-4-argon', thinking: 'HIGH' };

    function switchRegenTab(tab) {
      const isSwarm = tab === 'swarm';
      document.getElementById('regen-pane-swarm')?.classList.toggle('hidden', !isSwarm);
      document.getElementById('regen-pane-single')?.classList.toggle('hidden', isSwarm);

      const tabSwarmBtn = document.getElementById('tab-regen-mode-swarm');
      const tabSingleBtn = document.getElementById('tab-regen-mode-single');
      if (tabSwarmBtn) {
        tabSwarmBtn.className = isSwarm
          ? 'px-3 py-1 rounded-full text-[11px] font-semibold bg-indigo-600 text-white cursor-pointer transition-all shadow-xs'
          : 'px-3 py-1 rounded-full text-[11px] font-semibold txt-sec cursor-pointer transition-all';
      }
      if (tabSingleBtn) {
        tabSingleBtn.className = !isSwarm
          ? 'px-3 py-1 rounded-full text-[11px] font-semibold bg-indigo-600 text-white cursor-pointer transition-all shadow-xs'
          : 'px-3 py-1 rounded-full text-[11px] font-semibold txt-sec cursor-pointer transition-all';
      }
    }

    let _regenCustomSwarmConfig = null;
    let _regenOrigCustomSwarmConfig = null;
    let _regenAwaitingQuickSwarm = false;

    function _findCustomSwarmConfigForMessage(msgId) {
      const msgs = currentConsoleSessionData?.messages || [];
      const idx = msgs.findIndex(m => m.id === msgId);
      if (idx < 0) return null;
      const msg = msgs[idx];
      if (msg?.custom_swarm_config && Array.isArray(msg.custom_swarm_config.stages)) {
        return JSON.parse(JSON.stringify(msg.custom_swarm_config));
      }
      if (idx > 0 && msgs[idx - 1]?.role === 'user' && msgs[idx - 1]?.custom_swarm_config && Array.isArray(msgs[idx - 1].custom_swarm_config.stages)) {
        return JSON.parse(JSON.stringify(msgs[idx - 1].custom_swarm_config));
      }
      return null;
    }

    function renderRegenCustomSwarmSummary() {
      const el = document.getElementById('modal-regen-custom-swarm-summary');
      if (!el) return;
      const cfg = _regenCustomSwarmConfig || activeConsoleCustomSwarmConfig;
      if (!cfg || !Array.isArray(cfg.stages) || !cfg.stages.length) {
        el.textContent = 'No Custom Swarm pipeline configured yet — click Edit Pipeline to set one up.';
        return;
      }
      const stCount = cfg.stages.length;
      const nodes = cfg.stages.flatMap(s => s.nodes || []);
      const models = Array.from(new Set(nodes.map(n => `${n.model || 'default'}${n.service_tier && n.service_tier !== 'STANDARD' ? ' [' + n.service_tier + ']' : ''}`)));
      el.textContent = `${cfg.title || 'Custom Swarm'} • ${stCount}S / ${nodes.length}A • ${models.join(', ')}`;
    }

    function editCustomSwarmFromRegenerateModal() {
      const rad = document.querySelector('input[name="regen_swarm_type"][value="custom_swarm"]');
      if (rad) rad.checked = true;
      const cfgToEdit = _regenCustomSwarmConfig || activeConsoleCustomSwarmConfig;
      if (cfgToEdit && Array.isArray(cfgToEdit.stages) && cfgToEdit.stages.length) {
        activeConsoleCustomSwarmConfig = JSON.parse(JSON.stringify(cfgToEdit));
        activeConsoleCustomSwarmLabel = cfgToEdit.title || 'Custom Swarm';
      }
      _regenAwaitingQuickSwarm = true;
      document.getElementById('modal-regenerate-selector')?.classList.add('hidden');
      if (typeof openQuickSwarmModal === 'function') {
        openQuickSwarmModal();
      }
    }

    function resumeRegenerateModalAfterQuickSwarm(appliedCfg) {
      if (!_regenAwaitingQuickSwarm) return false;
      _regenAwaitingQuickSwarm = false;
      if (appliedCfg && Array.isArray(appliedCfg.stages) && appliedCfg.stages.length) {
        _regenCustomSwarmConfig = JSON.parse(JSON.stringify(appliedCfg));
      }
      renderRegenCustomSwarmSummary();
      const rad = document.querySelector('input[name="regen_swarm_type"][value="custom_swarm"]');
      if (rad) rad.checked = true;
      document.getElementById('modal-regenerate-selector')?.classList.remove('hidden');
      return true;
    }

    function openRegenerateSelectorModal(msgId, callerType = 'ai_message') {
      if (callerType !== 'inline_edit' && isCurrentChatJobRunning()) { notifyActiveChatJobExists(); return; }
      const idInput = document.getElementById('modal-regen-msg-id');
      const typeInput = document.getElementById('modal-regen-caller-type');
      if (idInput) idInput.value = msgId;
      if (typeInput) typeInput.value = callerType;

      let origMode = null;
      let origModel = 'gemini-4-argon';
      let origThinking = 'HIGH';
      const msgCustomCfg = _findCustomSwarmConfigForMessage(msgId);
      _regenOrigCustomSwarmConfig = msgCustomCfg ? JSON.parse(JSON.stringify(msgCustomCfg)) : null;
      _regenCustomSwarmConfig = msgCustomCfg
        ? JSON.parse(JSON.stringify(msgCustomCfg))
        : (activeConsoleCustomSwarmConfig ? JSON.parse(JSON.stringify(activeConsoleCustomSwarmConfig)) : null);

      if (callerType === 'ai_message') {
        const msg = (currentConsoleSessionData?.messages || []).find(m => m.id === msgId);
        if (msg) {
          if (msg.execution_mode) {
            origMode = msg.execution_mode;
            origModel = 'swarm-' + origMode;
          } else if (msg.model && msg.model.startsWith('swarm-')) {
            origMode = msg.model.replace('swarm-', '');
            origModel = msg.model;
          } else if (msg.model) {
            origModel = msg.model;
          }
          if (msg.thinking_level) origThinking = msg.thinking_level;
        }
      } else if (callerType === 'inline_edit') {
        const st = window._inlineEditState?.[msgId];
        if (st) {
          origMode = st.origMode;
          origModel = st.origModel;
          origThinking = st.origThinking;
        }
      }

      currentRegenOrigConfig = { mode: origMode, model: origModel, thinking: origThinking };

      const badgeLabel = formatModelOrSwarmName(origMode, origModel);
      const badgeEl = document.getElementById('modal-regen-orig-badge');
      if (badgeEl) badgeEl.innerText = badgeLabel;

      const titleEl = document.getElementById('modal-regen-title');
      const subEl = document.getElementById('modal-regen-context-sub');
      const origIntroEl = document.getElementById('modal-regen-orig-intro');
      const orChooseEl = document.getElementById('modal-regen-or-choose-lbl');
      const tabSwarmEl = document.getElementById('tab-regen-mode-swarm');
      const tabSingleEl = document.getElementById('tab-regen-mode-single');
      const origBtnLabel = document.getElementById('modal-regen-orig-btn-label');
      const customBtnLabel = document.getElementById('modal-regen-custom-btn-label');
      const cancelBtn = document.getElementById('modal-regen-cancel-btn');
      const lblModel = document.getElementById('modal-regen-lbl-model');
      const lblThinking = document.getElementById('modal-regen-lbl-thinking');

      if (origIntroEl) origIntroEl.innerText = tr('Eredeti konfiguráció:', 'Original configuration:');
      if (orChooseEl) orChooseEl.innerText = tr('Vagy válassz másik modellt / Swarmot:', 'Or choose another model / Swarm:');
      if (tabSwarmEl) tabSwarmEl.innerText = tr('🐝 Swarm', '🐝 Swarm');
      if (tabSingleEl) tabSingleEl.innerText = tr('💬 Egyedi Modell', '💬 Single Model');
      if (cancelBtn) cancelBtn.innerText = tr('Mégse', 'Cancel');
      if (lblModel) lblModel.innerText = tr('Vertex AI Modell:', 'Vertex AI Model:');
      if (lblThinking) lblThinking.innerText = tr('Gondolkodási szint (Thinking):', 'Thinking level:');

      const descCodingV2 = document.getElementById('modal-regen-desc-coding-v2');
      const descDebV2 = document.getElementById('modal-regen-desc-debate-v2');
      const descEns = document.getElementById('modal-regen-desc-ensemble-audit');
      if (descCodingV2) descCodingV2.innerText = tr('Closed-Loop V2 (1M limit + Shadow Sandbox 2× + FullFlight + Carbon ERP & DPI Audit)', 'Closed-Loop V2 (1M limit + Shadow Sandbox 2× + FullFlight + Carbon ERP & DPI Audit)');
      if (descDebV2) descDebV2.innerText = tr('Interactions API V2 (94% KV-cache, -57% költség, Neon HIGH/XHIGH)', 'Interactions API V2 (94% KV-cache, -57% cost, Neon HIGH/XHIGH)');
      if (descEns) descEns.innerText = tr('4 fázisú elemző (Neon XHIGH ∥ Carbon HIGH → Search → Cross-Audit → Carbon Contract)', '4-Phase Audit (Neon XHIGH ∥ Carbon HIGH → Search → Cross-Audit → Carbon Contract)');

      if (callerType === 'inline_edit') {
        if (titleEl) titleEl.innerText = tr('Válaszadó Modell / Swarm módosítása', 'Change Responding Model / Swarm');
        if (subEl) subEl.innerText = tr('Válaszd ki, melyik modell vagy Swarm generálja újra a választ a szerkesztett üzenetre.', 'Choose which model or Swarm mode will regenerate the response to your edited message.');
        if (origBtnLabel) origBtnLabel.innerText = tr(`Eredeti konfiguráció megtartása (${badgeLabel})`, `Keep original configuration (${badgeLabel})`);
        if (customBtnLabel) customBtnLabel.innerText = tr('Alkalmazás erre a szerkesztésre', 'Apply to this edit');
      } else {
        if (titleEl) titleEl.innerText = tr('Válasz újragenerálása', 'Regenerate Response');
        if (subEl) subEl.innerText = tr('Válaszd ki az újraíró modellt vagy Swarm módot', 'Select regenerating model or Swarm mode');
        if (origBtnLabel) origBtnLabel.innerText = tr(`Újragenerálás az eredeti konfigurációval (${badgeLabel})`, `Regenerate with original config (${badgeLabel})`);
        if (customBtnLabel) customBtnLabel.innerText = tr('Újragenerálás a kiválasztottal', 'Regenerate with selected');
      }

      let currentMode = origMode;
      let currentModel = origModel;
      let currentThinking = origThinking;
      if (callerType === 'inline_edit' && window._inlineEditState?.[msgId]) {
        const st = window._inlineEditState[msgId];
        currentMode = st.selectedMode;
        currentModel = st.selectedModel;
        currentThinking = st.selectedThinking;
      }

      const swTh = document.getElementById('modal-regen-swarm-thinking');
      document.querySelectorAll('input[name="regen_swarm_type"]').forEach(rad => {
        rad.onchange = null;
      });

      const legacyModeMap = { orchestrator: 'auto_orchestrator', coding: 'coding_v2', patch: 'coding_v2', refine: 'coding_v2', debate: 'debate_v2', blueprint: 'ensemble_audit', swarm: 'ensemble_audit' };
      const mappedMode = legacyModeMap[currentMode] || currentMode;
      if (mappedMode && ['auto_orchestrator', 'coding_v2', 'debate_v2', 'ensemble_audit', 'pa_yaml_audit', 'custom_swarm'].includes(mappedMode)) {
        switchRegenTab('swarm');
        const rad = document.querySelector(`input[name="regen_swarm_type"][value="${mappedMode}"]`);
        if (rad) rad.checked = true;
        if (swTh) swTh.value = currentThinking || 'HIGH';
      } else {
        switchRegenTab('single');
        const sm = document.getElementById('modal-regen-single-model');
        if (sm && currentModel && Array.from(sm.options).some(o => o.value === currentModel)) {
          sm.value = currentModel;
        } else if (sm && !sm.value && sm.options.length) {
          sm.selectedIndex = 0;
        }
        if (typeof syncThinkingOptions === 'function') syncThinkingOptions('modal-regen-single-model', 'modal-regen-single-thinking');
        const sth = document.getElementById('modal-regen-single-thinking');
        if (sth && currentThinking) sth.value = currentThinking;
        if (swTh) swTh.value = 'HIGH';
      }

      renderRegenCustomSwarmSummary();
      renderModalMcpServersList('modal-regen-mcp-list');
      document.getElementById('modal-regenerate-selector')?.classList.remove('hidden');
    }

    function closeRegenerateSelectorModal() {
      _regenAwaitingQuickSwarm = false;
      document.getElementById('modal-regenerate-selector')?.classList.add('hidden');
    }

    function executeRegenerateWithOriginal() {
      const msgId = document.getElementById('modal-regen-msg-id')?.value;
      const callerType = document.getElementById('modal-regen-caller-type')?.value;
      closeRegenerateSelectorModal();

      if (callerType === 'inline_edit') {
        if (window._inlineEditState?.[msgId]) {
          window._inlineEditState[msgId].selectedMode = currentRegenOrigConfig.mode;
          window._inlineEditState[msgId].selectedModel = currentRegenOrigConfig.model;
          window._inlineEditState[msgId].selectedThinking = currentRegenOrigConfig.thinking;
          const badge = document.getElementById('inline-edit-badge-' + msgId);
          if (badge) badge.innerText = formatModelOrSwarmName(currentRegenOrigConfig.mode, currentRegenOrigConfig.model);
        }
      } else {
        submitRegenerate(msgId, currentRegenOrigConfig.model, currentRegenOrigConfig.mode, currentRegenOrigConfig.thinking, _regenOrigCustomSwarmConfig);
      }
    }

    function executeRegenerateWithSelected() {
      const msgId = document.getElementById('modal-regen-msg-id')?.value;
      const callerType = document.getElementById('modal-regen-caller-type')?.value;

      const isSwarm = !document.getElementById('regen-pane-swarm')?.classList.contains('hidden');
      let chosenMode = null;
      let chosenModel = 'gemini-4-argon';
      let chosenThinking = 'HIGH';

      let chosenMcpServers = null;
      if (isSwarm) {
        const checked = document.querySelector('input[name="regen_swarm_type"]:checked');
        chosenMode = checked ? checked.value : 'coding_v2';
        chosenModel = 'swarm-' + chosenMode;
        const swThinkingEl = document.getElementById('modal-regen-swarm-thinking');
        chosenThinking = swThinkingEl?.value || currentRegenOrigConfig?.thinking || 'HIGH';
      } else {
        chosenMode = null;
        chosenModel = document.getElementById('modal-regen-single-model')?.value || 'gemini-4-argon';
        chosenThinking = document.getElementById('modal-regen-single-thinking')?.value || 'HIGH';
        chosenMcpServers = getModalSelectedMcpServers('modal-regen-mcp-list');
      }

      closeRegenerateSelectorModal();

      if (callerType === 'inline_edit') {
        if (window._inlineEditState?.[msgId]) {
          window._inlineEditState[msgId].selectedMode = chosenMode;
          window._inlineEditState[msgId].selectedModel = chosenModel;
          window._inlineEditState[msgId].selectedThinking = chosenThinking;
          const badge = document.getElementById('inline-edit-badge-' + msgId);
          if (badge) badge.innerText = formatModelOrSwarmName(chosenMode, chosenModel);
        }
      } else {
        submitRegenerate(msgId, chosenModel, chosenMode, chosenThinking, chosenMode === 'custom_swarm' ? (_regenCustomSwarmConfig || activeConsoleCustomSwarmConfig) : null, chosenMcpServers);
      }
    }

    async function regenerateConsoleMessage(msgId) {
      openRegenerateSelectorModal(msgId, 'ai_message');
    }

    async function submitRegenerate(msgId, model, executionMode, thinkingLevel, customSwarmOverride = null, mcpServersOverride = null) {
      if (isCurrentChatJobRunning()) { notifyActiveChatJobExists(); return; }
      const targetSid = currentConsoleSessionId;
      _clearDismissedMsgDiag(targetSid, msgId);
      document.getElementById('console-loading-indicator')?.classList.remove('hidden');
      startConsoleLivePolling(targetSid, { mode: executionMode || currentConsoleMode });
      let keptAsyncRunning = false;
      try {
        const effectiveCustomSwarm = executionMode === 'custom_swarm'
          ? (customSwarmOverride || _regenCustomSwarmConfig || activeConsoleCustomSwarmConfig || null)
          : null;
        let regenSdkOpts = (!executionMode || executionMode === 'standard') ? collectConsoleSdkOptions() : null;
        if (regenSdkOpts && Array.isArray(mcpServersOverride)) {
          if (mcpServersOverride.length) regenSdkOpts.mcp_servers = mcpServersOverride;
          else delete regenSdkOpts.mcp_servers;
        }
        const payload = {
          session_id: targetSid,
          message_id: msgId,
          model: model,
          execution_mode: executionMode,
          thinking_level: thinkingLevel,
          custom_swarm_config: effectiveCustomSwarm,
          sdk_options: regenSdkOpts,
        };
        const r = await fetch('/api/console/message/regenerate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        if (r.ok) {
          const d = await r.json();
          if (d.async_running && d.swarm_session_id) {
            keptAsyncRunning = true;
            activeAsyncSwarmTargets.set(targetSid, { swSessionId: d.swarm_session_id, lastProbeAt: 0 });
          }
          if (currentConsoleSessionId === targetSid) {
            currentConsoleSessionData = d;
            window._userCollapsedMessages?.delete(msgId);
            window._expandedMessages?.add(msgId);
            renderConsoleChat();
          }
          loadConsoleSessions(false);
        } else {
          const err = await r.json().catch(() => ({ error: r.statusText }));
          alert(tr('Hiba az újragenerálás során: ', 'Error during regeneration: ') + (err.error || r.statusText));
        }
      } catch (err) {
        alert(tr('Hálózati hiba: ', 'Network error: ') + err.message);
      } finally {
        if (!keptAsyncRunning) {
          stopConsoleLivePolling(targetSid);
        }
      }
    }

    async function branchConsoleSession(msgId) {
      const nt = prompt(tr('Új beszélgetési ág címe:','New branch title:'), (currentConsoleSessionData?.title || tr('Csevegés','Chat')) + tr(' (Ág)',' (Branch)'));
      if (nt === null) return;
      const r = await fetch('/api/console/session/branch', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ session_id: currentConsoleSessionId, message_id: msgId, title: nt.trim() || undefined }) });
      if (r.ok) { const ns = await r.json(); currentConsoleSessionId = ns.session_id; currentConsoleSessionData = ns; await loadConsoleSessions(false); renderConsoleChat(); }
    }

    let _compareCustomSwarmConfig = null;
    let _compareAwaitingQuickSwarm = false;

    function switchCompareRegenTab(tab) {
      const isSwarm = tab === 'swarm';
      document.getElementById('cmp-regen-pane-single')?.classList.toggle('hidden', isSwarm);
      document.getElementById('cmp-regen-pane-swarm')?.classList.toggle('hidden', !isSwarm);
      const tabSingleBtn = document.getElementById('tab-cmp-regen-mode-single');
      const tabSwarmBtn = document.getElementById('tab-cmp-regen-mode-swarm');
      if (tabSingleBtn) {
        tabSingleBtn.className = !isSwarm
          ? 'px-3 py-1 rounded-full text-[11px] font-semibold bg-indigo-600 text-white cursor-pointer transition-all shadow-xs'
          : 'px-3 py-1 rounded-full text-[11px] font-semibold txt-sec cursor-pointer transition-all';
      }
      if (tabSwarmBtn) {
        tabSwarmBtn.className = isSwarm
          ? 'px-3 py-1 rounded-full text-[11px] font-semibold bg-indigo-600 text-white cursor-pointer transition-all shadow-xs'
          : 'px-3 py-1 rounded-full text-[11px] font-semibold txt-sec cursor-pointer transition-all';
      }
    }

    function renderCompareCustomSwarmSummary() {
      const el = document.getElementById('modal-cmp-regen-custom-swarm-summary');
      if (!el) return;
      const cfg = _compareCustomSwarmConfig || activeConsoleCustomSwarmConfig;
      if (!cfg || !Array.isArray(cfg.stages) || !cfg.stages.length) {
        el.textContent = 'No Quick Swarm pipeline configured yet — click Quick Swarm Builder to set one up.';
        return;
      }
      const stCount = cfg.stages.length;
      const nodes = cfg.stages.flatMap(s => s.nodes || []);
      const models = Array.from(new Set(nodes.map(n => `${n.model || 'default'}${n.service_tier && n.service_tier !== 'STANDARD' ? ' [' + n.service_tier + ']' : ''}`)));
      el.textContent = `${cfg.title || 'Quick Swarm'} • ${stCount}S / ${nodes.length}A • ${models.join(', ')}`;
    }

    function editCustomSwarmFromCompareModal() {
      const rad = document.querySelector('input[name="cmp_regen_swarm_type"][value="custom_swarm"]');
      if (rad) rad.checked = true;
      const cfgToEdit = _compareCustomSwarmConfig || activeConsoleCustomSwarmConfig || null;
      _compareAwaitingQuickSwarm = true;
      document.getElementById('modal-compare-regenerate')?.classList.add('hidden');
      if (typeof openQuickSwarmModal === 'function') {
        openQuickSwarmModal(cfgToEdit);
      }
    }

    function resumeCompareModalAfterQuickSwarm(appliedCfg) {
      if (!_compareAwaitingQuickSwarm) return false;
      _compareAwaitingQuickSwarm = false;
      if (appliedCfg && Array.isArray(appliedCfg.stages) && appliedCfg.stages.length) {
        _compareCustomSwarmConfig = JSON.parse(JSON.stringify(appliedCfg));
      }
      renderCompareCustomSwarmSummary();
      switchCompareRegenTab('swarm');
      const rad = document.querySelector('input[name="cmp_regen_swarm_type"][value="custom_swarm"]');
      if (rad) rad.checked = true;
      document.getElementById('modal-compare-regenerate')?.classList.remove('hidden');
      return true;
    }

    function openCompareRegenerateModal(msgId) {
      if (isCurrentChatJobRunning()) { notifyActiveChatJobExists(); return; }
      _compareAwaitingQuickSwarm = false;
      document.getElementById('modal-compare-regen-msg-id').value = msgId;
      syncThinkingOptions('modal-compare-regen-model', 'modal-compare-regen-thinking');

      const msg = (currentConsoleSessionData?.messages || []).find(m => m.id === msgId);
      const prevCmp = msg?.compare_data || msg?.compare_result;
      if (prevCmp?.custom_swarm_config && Array.isArray(prevCmp.custom_swarm_config.stages)) {
        _compareCustomSwarmConfig = JSON.parse(JSON.stringify(prevCmp.custom_swarm_config));
      } else if (!_compareCustomSwarmConfig && activeConsoleCustomSwarmConfig && Array.isArray(activeConsoleCustomSwarmConfig.stages)) {
        _compareCustomSwarmConfig = JSON.parse(JSON.stringify(activeConsoleCustomSwarmConfig));
      }
      renderCompareCustomSwarmSummary();

      if (prevCmp?.execution_mode && prevCmp.execution_mode !== 'standard') {
        switchCompareRegenTab('swarm');
        const rad = document.querySelector(`input[name="cmp_regen_swarm_type"][value="${prevCmp.execution_mode}"]`);
        if (rad) rad.checked = true;
      } else {
        switchCompareRegenTab('single');
      }
      renderModalMcpServersList('modal-cmp-regen-mcp-list');
      document.getElementById('modal-compare-regenerate').classList.remove('hidden');
    }
    function closeCompareRegenerateModal() {
      _compareAwaitingQuickSwarm = false;
      document.getElementById('modal-compare-regenerate').classList.add('hidden');
    }
    async function submitCompareRegenerate() {
      if (isCurrentChatJobRunning()) { notifyActiveChatJobExists(); return; }
      const msgId = (document.getElementById('modal-compare-regen-msg-id')?.value || '').trim();
      const targetSid = currentConsoleSessionId;
      if (!targetSid || !msgId) {
        if (typeof showV2Toast === 'function') showV2Toast('Missing target session or message ID for comparison.', 'error');
        else alert('Error: Missing target session or message ID for comparison.');
        return;
      }
      const isSwarm = !document.getElementById('cmp-regen-pane-swarm')?.classList.contains('hidden');

      let m = document.getElementById('modal-compare-regen-model').value;
      let t = document.getElementById('modal-compare-regen-thinking').value;
      let executionMode = null;
      let customSwarmCfg = null;

      if (isSwarm) {
        const checked = document.querySelector('input[name="cmp_regen_swarm_type"]:checked');
        executionMode = checked ? checked.value : 'custom_swarm';
        m = 'swarm-' + executionMode;
        t = document.getElementById('modal-cmp-regen-swarm-thinking')?.value || 'HIGH';
        if (executionMode === 'custom_swarm') {
          customSwarmCfg = _compareCustomSwarmConfig || activeConsoleCustomSwarmConfig || null;
          if (!customSwarmCfg || !Array.isArray(customSwarmCfg.stages) || !customSwarmCfg.stages.length) {
            if (typeof showV2Toast === 'function') showV2Toast('Configure a Quick Swarm pipeline first.', 'info');
            editCustomSwarmFromCompareModal();
            return;
          }
        }
      }

      let cmpSdkOpts = null;
      if (!isSwarm) {
        cmpSdkOpts = collectConsoleSdkOptions();
        const cmpMcp = getModalSelectedMcpServers('modal-cmp-regen-mcp-list');
        if (cmpMcp.length) cmpSdkOpts.mcp_servers = cmpMcp;
        else delete cmpSdkOpts.mcp_servers;
      }

      closeCompareRegenerateModal();
      document.getElementById('console-loading-indicator')?.classList.remove('hidden');
      startConsoleLivePolling(targetSid, { mode: executionMode || 'standard', customSwarmConfig: customSwarmCfg });
      let keptAsyncRunning = false;
      try {
        const payload = {
          session_id: targetSid,
          message_id: msgId,
          compare_model: m,
          compare_thinking_level: t,
          execution_mode: executionMode,
          custom_swarm_config: customSwarmCfg,
          sdk_options: cmpSdkOpts,
        };
        const r = await fetch('/api/console/message/compare_regenerate', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(payload) });
        if (r.ok) {
          const d = await r.json();
          if (d && d.error) {
            if (typeof showV2Toast === 'function') showV2Toast('Comparison failed: ' + d.error, 'error');
            else alert('Error: ' + d.error);
            return;
          }
          if (isSwarm && !(d && d.async_running && d.swarm_session_id)) {
            if (typeof showV2Toast === 'function') showV2Toast('Comparison Swarm failed to start (missing async job state).', 'error');
            else alert('Error: Comparison Swarm failed to start (missing async job state).');
            return;
          }
          if (d.async_running && d.swarm_session_id) {
            keptAsyncRunning = true;
            activeAsyncSwarmTargets.set(targetSid, { swSessionId: d.swarm_session_id, lastProbeAt: 0 });
          }
          if (currentConsoleSessionId === targetSid) {
            currentConsoleSessionData = d;
            window._userCollapsedMessages?.delete(msgId);
            window._expandedMessages?.add(msgId);
            renderConsoleChat();
          }
          loadConsoleSessions(false);
        }
        else { const err = await r.json().catch(() => ({ error: r.statusText })); alert('Error: ' + (err.error || r.statusText)); }
      } finally {
        if (!keptAsyncRunning) {
          stopConsoleLivePolling(targetSid);
        }
      }
    }

    function updateSystemPromptModalCounter() {
      const ta = document.getElementById('modal-system-prompt-textarea');
      const cntEl = document.getElementById('modal-system-prompt-counter');
      if (!ta || !cntEl) return;
      const customTxt = (ta.value || '').trim();
      const customTok = customTxt ? Math.ceil((customTxt.length + 30) / 3.8) : 0;
      const baseTok = latestContextBreakdown?.categories?.system?.base_tokens
        || window._latestServerTokenEstimate?.base_system_tokens
        || 3175;
      const totTok = baseTok + customTok;
      cntEl.innerText = tr(
        `Alap: ~${baseTok.toLocaleString()} tok + Egyedi: ~${customTok.toLocaleString()} tok = ~${totTok.toLocaleString()} tok`,
        `Base: ~${baseTok.toLocaleString()} tok + Custom: ~${customTok.toLocaleString()} tok = ~${totTok.toLocaleString()} tok`
      );
    }

    let _cachedSystemRules = [];
    const _selectedRuleIds = new Set();

    async function loadSystemPromptRules(forceRefresh = false) {
      const listEl = document.getElementById('modal-rules-list');
      const cntEl = document.getElementById('modal-rules-count');
      if (!listEl) return;
      if (!_cachedSystemRules.length || forceRefresh) {
        listEl.innerHTML = '<span class="text-[11px] txt-muted">Loading rules...</span>';
        try {
          const r = await fetch('/api/rules');
          const d = await r.json();
          _cachedSystemRules = Array.isArray(d?.rules) ? d.rules : [];
        } catch (e) {
          listEl.innerHTML = `<span class="text-[11px] text-rose-400">Failed to load rules: ${escapeHtml(String(e))}</span>`;
          return;
        }
      }
      if (cntEl) cntEl.innerText = `(${_cachedSystemRules.length})`;
      renderSystemPromptRules();
    }

    function renderSystemPromptRules() {
      const listEl = document.getElementById('modal-rules-list');
      const actEl = document.getElementById('modal-rules-actions');
      const infoEl = document.getElementById('modal-rules-selected-info');
      if (!listEl) return;
      if (!_cachedSystemRules.length) {
        listEl.innerHTML = '<span class="text-[11px] txt-muted">No rules found in Antigravity or local Rules folder.</span>';
        if (actEl) actEl.classList.add('hidden');
        return;
      }
      listEl.innerHTML = _cachedSystemRules.map(rule => {
        const rid = String(rule.id || '');
        const isSel = _selectedRuleIds.has(rid);
        const isAntigravity = rule.source === 'antigravity';
        const badge = isAntigravity
          ? '<span class="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-400 text-[9px] font-bold">AGY</span>'
          : '<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-400 text-[9px] font-bold">LOCAL</span>';
        const delBtn = !isAntigravity
          ? `<button type="button" onclick="event.stopPropagation(); deleteLocalRule('${escapeHtml(rid)}')" class="ml-1 text-[10px] txt-muted hover:text-rose-400 cursor-pointer" title="Delete local rule"><i class="fa-solid fa-trash"></i></button>`
          : '';
        const cls = isSel
          ? 'border-indigo-500 bg-indigo-500/20 text-indigo-300'
          : 'brd-soft bg-muted txt-sec hover:txt-main';
        const tok = Number(rule.approx_tokens || 0);
        return `<div onclick="toggleRuleSelection('${escapeHtml(rid)}')" class="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-xl border text-[11px] cursor-pointer transition-all ${cls}" title="${escapeHtml(rule.description || rule.file_path || '')}">
          <i class="fa-solid ${isSel ? 'fa-square-check text-indigo-400' : 'fa-square text-slate-500'} text-[11px]"></i>
          <span class="font-medium max-w-[200px] truncate">${escapeHtml(rule.name || rid)}</span>
          ${badge}
          <span class="text-[9px] font-mono opacity-75">~${tok}t</span>
          ${delBtn}
        </div>`;
      }).join('');
      if (actEl && infoEl) {
        if (_selectedRuleIds.size > 0) {
          let totTok = 0;
          _cachedSystemRules.forEach(r => { if (_selectedRuleIds.has(String(r.id || ''))) totTok += Number(r.approx_tokens || 0); });
          infoEl.innerText = `${_selectedRuleIds.size} selected (~${totTok.toLocaleString()} tok)`;
          actEl.classList.remove('hidden');
        } else {
          actEl.classList.add('hidden');
        }
      }
    }

    function toggleRuleSelection(ruleId) {
      if (_selectedRuleIds.has(ruleId)) _selectedRuleIds.delete(ruleId);
      else _selectedRuleIds.add(ruleId);
      renderSystemPromptRules();
    }

    function clearSelectedRules() {
      _selectedRuleIds.clear();
      renderSystemPromptRules();
    }

    function applySelectedRulesToPrompt(mode = 'replace') {
      const ta = document.getElementById('modal-system-prompt-textarea');
      if (!ta || _selectedRuleIds.size === 0) return;
      const blocks = [];
      _cachedSystemRules.forEach(r => {
        if (_selectedRuleIds.has(String(r.id || '')) && r.content) {
          blocks.push(String(r.content).trim());
        }
      });
      if (!blocks.length) return;
      const joined = blocks.join('\n\n---\n\n');
      if (mode === 'append' && ta.value.trim()) {
        ta.value = `${ta.value.trim()}\n\n---\n\n${joined}`;
      } else {
        ta.value = joined;
      }
      updateSystemPromptModalCounter();
      if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
    }

    function toggleSaveRuleInline(forceState) {
      const box = document.getElementById('modal-rule-save-box');
      const inp = document.getElementById('modal-rule-save-name');
      if (!box) return;
      const show = (typeof forceState === 'boolean') ? forceState : box.classList.contains('hidden');
      box.classList.toggle('hidden', !show);
      if (show && inp) { inp.value = ''; inp.focus(); }
    }

    async function saveCurrentPromptAsRule() {
      const ta = document.getElementById('modal-system-prompt-textarea');
      const inp = document.getElementById('modal-rule-save-name');
      const content = (ta?.value || '').trim();
      const name = (inp?.value || '').trim();
      if (!name || !content) {
        alert('Please enter a rule name and ensure the system prompt textarea is not empty.');
        return;
      }
      const r = await fetch('/api/rules/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name, content })
      });
      const d = await r.json();
      if (d?.success) {
        toggleSaveRuleInline(false);
        await loadSystemPromptRules(true);
      } else {
        alert('Failed to save rule: ' + (d?.error || 'Unknown error'));
      }
    }

    async function deleteLocalRule(ruleId) {
      const r = await fetch('/api/rules/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ id: ruleId })
      });
      const d = await r.json();
      if (d?.success) {
        _selectedRuleIds.delete(ruleId);
        await loadSystemPromptRules(true);
      }
    }

    function openSystemPromptModal() {
      document.getElementById('modal-system-prompt-textarea').value = currentConsoleSessionData?.custom_system_prompt || '';
      document.getElementById('modal-system-prompt').classList.remove('hidden');
      updateSystemPromptModalCounter();
      loadSystemPromptRules(false);
    }
    function closeSystemPromptModal() {
      document.getElementById('modal-system-prompt').classList.add('hidden');
      if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
    }
    async function saveSystemPrompt() {
      const sp = document.getElementById('modal-system-prompt-textarea').value;
      const r = await fetch('/api/console/session/system_prompt', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ session_id: currentConsoleSessionId, system_prompt: sp }) });
      if (r.ok) currentConsoleSessionData = await r.json();
      closeSystemPromptModal();
      if (typeof loadContextBreakdown === 'function') await loadContextBreakdown(false);
      if (typeof refreshLiveTokenEstimateFromServer === 'function') refreshLiveTokenEstimateFromServer();
      if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
    }
    async function clearSystemPrompt() { document.getElementById('modal-system-prompt-textarea').value = ''; await saveSystemPrompt(); }

    let fbCurrentDir = null, fbParentDir = null, fbAiStudioMode = false, chatRefTab = 'console';

    function isImagePath(p) {
      return /\.(png|jpe?g|webp|gif|bmp)$/i.test(String(p || ''));
    }

    function getAttachmentPreviewUrl(p) {
      return `/api/console/attachment?path=${encodeURIComponent(String(p || ''))}`;
    }

    function openImageLightbox(url, title) {
      const m = document.getElementById('modal-image-lightbox');
      const img = document.getElementById('image-lightbox-img');
      const lbl = document.getElementById('image-lightbox-title');
      if (!m || !img) return;
      img.src = url;
      if (lbl) lbl.innerText = title || '';
      m.classList.remove('hidden');
    }

    function closeImageLightbox() {
      const m = document.getElementById('modal-image-lightbox');
      const img = document.getElementById('image-lightbox-img');
      if (m) m.classList.add('hidden');
      if (img) img.src = '';
    }

    document.addEventListener('keydown', e => {
      if (e.key === 'Escape') {
        const fpModal = document.getElementById('v2-file-preview-modal');
        if (fpModal && !fpModal.classList.contains('hidden')) { closeContextFilePreviewModal(); return; }
        const csModal = document.getElementById('modal-compact-single-message');
        if (csModal && !csModal.classList.contains('hidden')) { closeSingleMessageCompactModal(); return; }
        const lb = document.getElementById('modal-image-lightbox');
        if (lb && !lb.classList.contains('hidden')) { closeImageLightbox(); return; }
        const cbModal = document.getElementById('v2-context-breakdown-modal');
        if (cbModal && !cbModal.classList.contains('hidden')) toggleContextBreakdownDrawer();
      }
    });

    function formatShortTokens(n) {
      const v = Number(n || 0);
      if (v >= 1000) return (v / 1000).toFixed(1) + 'k';
      return String(v);
    }

    function renderStagedAttachments(skipServerFetch = false) {
      const box = document.getElementById('console-staged-container');
      const chips = document.getElementById('console-staged-chips');
      const badgeBtn = document.getElementById('console-staged-toggle-btn');
      const badgeLabel = document.getElementById('console-staged-badge-label');
      if (!box || !chips) return;
      const totalCount = stagedAttachments.length + stagedReferencedSessions.length + uploadingStagedCount;
      if (totalCount <= 0) {
        _stagedAttachmentsOpen = false;
        box.classList.add('hidden');
        chips.innerHTML = '';
        if (badgeBtn) badgeBtn.classList.add('hidden');
        if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
        if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
        return;
      }
      if (badgeBtn && badgeLabel) {
        badgeBtn.classList.remove('hidden');
        const attWord = totalCount === 1 ? 'file' : 'files';
        badgeLabel.innerText = uploadingStagedCount > 0 ? `Uploading (${uploadingStagedCount})...` : `${totalCount} ${attWord}`;
      }
      box.classList.toggle('hidden', !_stagedAttachmentsOpen);
      const uploadingChip = uploadingStagedCount > 0
        ? `<span class="px-2.5 py-1 rounded-full bg-indigo-500/15 border border-indigo-500/30 text-indigo-500 text-[11px] font-mono flex items-center gap-1.5"><i class="fa-solid fa-spinner fa-spin"></i> ${tr('Feltöltés','Uploading')} (${uploadingStagedCount})...</span>`
        : '';
      const cache = window._stagedFileTokenCache || {};
      let needsServerFetch = stagedReferencedSessions.length > 0;
      chips.innerHTML = [
        ...stagedAttachments.map(p => {
          const fname = p.split(/[\\/]/).pop();
          const escP = escapeHtml(JSON.stringify(p));
          const info = cache[p] || cache[String(p).toLowerCase()];
          if (!info) needsServerFetch = true;
          const tokBadge = info
            ? (info.skipped_too_large
                ? `<span class="text-amber-500" title="${tr('Meghaladja a 2.5 MB korlátot','Exceeds 2.5 MB limit')}">(&gt;2.5MB)</span>`
                : `<span class="txt-muted">~${formatShortTokens(info.approx_tokens)} tok</span>`)
            : '';
          if (isImagePath(p)) {
            const url = getAttachmentPreviewUrl(p);
            return `<div class="pl-1.5 pr-2.5 py-1 rounded-2xl bg-muted border brd-soft text-[11px] font-mono flex items-center gap-2 shadow-xs"><img src="${url}" alt="${escapeHtml(fname)}" onclick="openImageLightbox(${escapeHtml(JSON.stringify(url))}, ${escapeHtml(JSON.stringify(fname))})" class="w-9 h-9 rounded-xl object-cover border brd-soft cursor-zoom-in bg-black/20" title="${tr('Kattints a nagyításhoz','Click to enlarge')}" /><span class="max-w-[140px] truncate txt-main" title="${escapeHtml(fname)}">${escapeHtml(fname)}</span>${tokBadge}<button type="button" onclick="stagedAttachments=stagedAttachments.filter(x=>x!==${escP}); renderStagedAttachments();" class="text-rose-500 hover:text-rose-400 cursor-pointer" title="${tr('Kép eltávolítása','Remove image')}"><i class="fa-solid fa-xmark"></i></button></div>`;
          }
          return `<span class="px-2.5 py-1 rounded-full bg-muted border brd-soft text-[11px] font-mono flex items-center gap-1.5">📄 ${escapeHtml(fname)} ${tokBadge}<button type="button" onclick="stagedAttachments=stagedAttachments.filter(x=>x!==${escP}); renderStagedAttachments();" class="text-rose-500 cursor-pointer" title="${tr('Csatolt fájl eltávolítása','Remove attached file')}"><i class="fa-solid fa-xmark"></i></button></span>`;
        }),
        ...stagedReferencedSessions.map(id => `<span class="px-2.5 py-1 rounded-full bg-indigo-500/10 border border-indigo-500/30 text-indigo-500 text-[11px] font-mono flex items-center gap-1.5">🔗 ${escapeHtml(id.slice(0,18))}<button type="button" onclick="stagedReferencedSessions=stagedReferencedSessions.filter(x=>x!==${escapeHtml(JSON.stringify(id))}); renderStagedAttachments();" class="text-rose-500 cursor-pointer" title="${tr('Hivatkozott csevegés eltávolítása','Remove referenced chat')}"><i class="fa-solid fa-xmark"></i></button></span>`),
        uploadingChip
      ].join('');
      if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
      if (!skipServerFetch && needsServerFetch && typeof refreshLiveTokenEstimateFromServer === 'function') {
        refreshLiveTokenEstimateFromServer();
      }
    }

    const _BINARY_ARTIFACT_EXTS = new Set([
      'pdf','doc','docx','xls','xlsx','ppt','pptx','zip','rar','7z','tar','gz',
      'exe','dll','bin','png','jpg','jpeg','gif','webp','bmp','ico','svgz',
      'mp3','mp4','wav','avi','mov','mkv','woff','woff2','ttf','eot'
    ]);

    function _getArtifactLangFromFilename(name) {
      const ext = String(name || '').split('.').pop().toLowerCase();
      const map = {
        ps1: 'powershell', psm1: 'powershell', psd1: 'powershell',
        yaml: 'yaml', yml: 'yaml', json: 'json', md: 'markdown',
        py: 'python', js: 'javascript', jsx: 'jsx', ts: 'typescript', tsx: 'tsx',
        html: 'html', htm: 'html', css: 'css', sql: 'sql', xml: 'xml',
        sh: 'bash', bat: 'bat', cmd: 'bat', ini: 'ini', cfg: 'ini', toml: 'toml',
        csv: 'csv', tsv: 'tsv', fx: 'powerfx', txt: 'text', log: 'text', env: 'text'
      };
      return map[ext] || 'text';
    }

    function _isAllowedArtifactTextFile(file, content) {
      const name = String(file?.name || '');
      const ext = name.includes('.') ? name.split('.').pop().toLowerCase() : '';
      if (ext && _BINARY_ARTIFACT_EXTS.has(ext)) return false;
      if (typeof content === 'string' && content.indexOf('\u0000') !== -1) return false;
      return true;
    }

    function buildArtifactMarkdownBlock(art) {
      if (!art || !art.content) return '';
      const name = String(art.name || 'artifact.txt').trim();
      const lang = String(art.lang || _getArtifactLangFromFilename(name) || 'text').trim();
      const body = String(art.content).replace(/\r\n/g, '\n').replace(/\n+$/g, '');
      const runs = body.match(/`{3,}/g) || [];
      const maxRun = runs.reduce((m, r) => Math.max(m, r.length), 2);
      const fence = '`'.repeat(Math.max(3, maxRun + 1));
      return `[ARTIFACT] File: \`${name}\`\n${fence}${lang}\n${body}\n${fence}`;
    }

    function toggleStagedArtifacts(forceState) {
      const box = document.getElementById('console-staged-artifacts-container');
      const chevron = document.getElementById('console-staged-artifacts-badge-chevron');
      if (!box) return;
      _stagedArtifactsOpen = (forceState !== undefined) ? !!forceState : !_stagedArtifactsOpen;
      box.classList.toggle('hidden', !_stagedArtifactsOpen);
      if (chevron) {
        chevron.className = _stagedArtifactsOpen ? 'fa-solid fa-chevron-down text-[9px]' : 'fa-solid fa-chevron-up text-[9px]';
      }
    }

    function renderStagedArtifacts() {
      const box = document.getElementById('console-staged-artifacts-container');
      const chips = document.getElementById('console-staged-artifacts-chips');
      const badgeBtn = document.getElementById('console-staged-artifacts-toggle-btn');
      const badgeLabel = document.getElementById('console-staged-artifacts-badge-label');
      if (!box || !chips) return;
      const count = (stagedArtifacts || []).length;
      if (count <= 0) {
        _stagedArtifactsOpen = false;
        box.classList.add('hidden');
        chips.innerHTML = '';
        if (badgeBtn) badgeBtn.classList.add('hidden');
        if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
        return;
      }
      if (badgeBtn && badgeLabel) {
        badgeBtn.classList.remove('hidden');
        badgeLabel.innerText = count === 1 ? '1 artifact' : `${count} artifacts`;
      }
      box.classList.toggle('hidden', !_stagedArtifactsOpen);
      chips.innerHTML = stagedArtifacts.map(art => {
        const escId = escapeHtml(JSON.stringify(art.id));
        const kb = Math.max(0.1, (art.size_bytes || 0) / 1024).toFixed(1);
        return `<span class="px-2.5 py-1 rounded-full bg-amber-500/10 border border-amber-500/30 text-[11px] font-mono flex items-center gap-1.5">
          <i class="fa-solid fa-code text-amber-500 text-[10px]"></i>
          <span class="max-w-[180px] truncate txt-main font-semibold" title="${escapeHtml(art.name)}">${escapeHtml(art.name)}</span>
          <span class="txt-muted">~${formatShortTokens(art.approx_tokens)} tok • ${kb} KB</span>
          <button type="button" onclick="previewStagedArtifact(${escId})" class="text-indigo-500 hover:text-indigo-400 cursor-pointer" title="${tr('Tartalom előnézete','Preview content')}"><i class="fa-solid fa-eye text-[10px]"></i></button>
          <button type="button" onclick="insertStagedArtifactIntoTextarea(${escId})" class="text-amber-600 dark:text-amber-400 hover:opacity-80 cursor-pointer" title="${tr('Beillesztés közvetlenül a szövegbe','Insert directly into text')}"><i class="fa-solid fa-arrow-turn-down text-[10px]"></i></button>
          <button type="button" onclick="removeStagedArtifact(${escId})" class="text-rose-500 hover:text-rose-400 cursor-pointer" title="${tr('Eltávolítás','Remove')}"><i class="fa-solid fa-xmark"></i></button>
        </span>`;
      }).join('');
      if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
    }

    function removeStagedArtifact(artId) {
      stagedArtifacts = (stagedArtifacts || []).filter(a => a.id !== artId);
      renderStagedArtifacts();
    }

    function insertStagedArtifactIntoTextarea(artId) {
      const idx = (stagedArtifacts || []).findIndex(a => a.id === artId);
      if (idx === -1) return;
      const art = stagedArtifacts[idx];
      const block = buildArtifactMarkdownBlock(art);
      const inp = document.getElementById('console-input-textarea');
      if (inp && block) {
        const cur = inp.value.trimEnd();
        inp.value = cur ? `${cur}\n\n${block}\n` : `${block}\n`;
        if (typeof autoResizeTextarea === 'function') autoResizeTextarea(inp);
        if (typeof onConsoleInputTyping === 'function') onConsoleInputTyping();
      }
      stagedArtifacts.splice(idx, 1);
      renderStagedArtifacts();
    }

    function insertAllStagedArtifactsIntoTextarea() {
      if (!stagedArtifacts || !stagedArtifacts.length) return;
      const blocks = stagedArtifacts.map(buildArtifactMarkdownBlock).filter(Boolean).join('\n\n');
      const inp = document.getElementById('console-input-textarea');
      if (inp && blocks) {
        const cur = inp.value.trimEnd();
        inp.value = cur ? `${cur}\n\n${blocks}\n` : `${blocks}\n`;
        if (typeof autoResizeTextarea === 'function') autoResizeTextarea(inp);
        if (typeof onConsoleInputTyping === 'function') onConsoleInputTyping();
      }
      stagedArtifacts = [];
      _stagedArtifactsOpen = false;
      renderStagedArtifacts();
    }

    function previewStagedArtifact(artId) {
      const art = (stagedArtifacts || []).find(a => a.id === artId);
      if (!art) return;
      const modal = document.getElementById('v2-file-preview-modal');
      const titleEl = document.getElementById('v2-fp-title');
      const metaEl = document.getElementById('v2-fp-meta');
      const bodyEl = document.getElementById('v2-fp-body');
      const copyBtn = document.getElementById('v2-fp-copy-btn');
      const dlBtn = document.getElementById('v2-fp-download-btn');
      const jumpBtn = document.getElementById('v2-fp-jump-btn');
      if (!modal || !bodyEl) return;
      if (titleEl) titleEl.innerText = art.name;
      if (metaEl) metaEl.innerText = `Artifact (${art.lang}) • ~${art.approx_tokens} tok • ${(art.size_bytes / 1024).toFixed(1)} KB`;
      if (jumpBtn) jumpBtn.classList.add('hidden');
      if (dlBtn) dlBtn.classList.add('hidden');
      if (copyBtn) {
        copyBtn.onclick = () => {
          navigator.clipboard?.writeText(art.content || '');
          if (typeof showToast === 'function') showToast(tr('Tartalom másolva!','Content copied!'), 'success');
        };
      }
      bodyEl.innerHTML = `<pre class="text-xs font-mono whitespace-pre-wrap break-words txt-main p-2">${escapeHtml(art.content || '')}</pre>`;
      modal.classList.remove('hidden');
    }

    async function handleArtifactFileInput(ev) {
      const files = Array.from(ev?.target?.files || []);
      if (ev?.target) ev.target.value = '';
      if (!files.length) return;
      let added = 0;
      let skipped = [];
      for (const f of files) {
        try {
          const content = await f.text();
          if (!_isAllowedArtifactTextFile(f, content)) {
            skipped.push(f.name);
            continue;
          }
          const cleanName = String(f.name || 'artifact.txt').trim();
          const lang = _getArtifactLangFromFilename(cleanName);
          const approxTok = Math.max(1, Math.ceil((content.length + cleanName.length + 40) / 3.8));
          const existingIdx = stagedArtifacts.findIndex(a => a.name.toLowerCase() === cleanName.toLowerCase());
          const item = {
            id: `art_stage_${Date.now()}_${Math.random().toString(16).slice(2, 7)}`,
            name: cleanName,
            lang,
            content,
            size_bytes: f.size || content.length,
            approx_tokens: approxTok
          };
          if (existingIdx >= 0) stagedArtifacts[existingIdx] = item;
          else stagedArtifacts.push(item);
          added++;
        } catch (err) {
          skipped.push(f.name);
        }
      }
      if (added > 0) {
        _stagedArtifactsOpen = true;
        renderStagedArtifacts();
      }
      if (skipped.length && typeof showToast === 'function') {
        showToast(tr(`Kihagyva (nem szöveges fájl): ${skipped.join(', ')}`, `Skipped non-text files: ${skipped.join(', ')}`), 'warning');
      }
    }

    async function handleInlineEditArtifactInput(msgId, ev) {
      const files = Array.from(ev?.target?.files || []);
      if (ev?.target) ev.target.value = '';
      if (!files.length) return;
      const ta = document.getElementById('inline-edit-ta-' + msgId);
      if (!ta) return;
      const blocks = [];
      const skipped = [];
      for (const f of files) {
        try {
          const content = await f.text();
          if (!_isAllowedArtifactTextFile(f, content)) {
            skipped.push(f.name);
            continue;
          }
          const cleanName = String(f.name || 'artifact.txt').trim();
          blocks.push(buildArtifactMarkdownBlock({
            name: cleanName,
            lang: _getArtifactLangFromFilename(cleanName),
            content
          }));
        } catch (err) {
          skipped.push(f.name);
        }
      }
      if (blocks.length) {
        const cur = ta.value.trimEnd();
        ta.value = cur ? `${cur}\n\n${blocks.join('\n\n')}\n` : `${blocks.join('\n\n')}\n`;
        ta.style.height = Math.min(Math.max(ta.scrollHeight + 12, 110), 420) + 'px';
      }
      if (skipped.length && typeof showToast === 'function') {
        showToast(tr(`Kihagyva (nem szöveges fájl): ${skipped.join(', ')}`, `Skipped non-text files: ${skipped.join(', ')}`), 'warning');
      }
    }

    function normalizeClipboardImageFile(file) {
      if (!file) return null;
      const mime = String(file.type || 'image/png').toLowerCase();
      const extMap = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/jpg': 'jpg', 'image/webp': 'webp', 'image/gif': 'gif', 'image/bmp': 'bmp' };
      const ext = extMap[mime] || 'png';
      const rawName = String(file.name || '').trim();
      const isGeneric = !rawName || /^(image|blob)(\.[a-z0-9]+)?$/i.test(rawName);
      if (!isGeneric) return file;
      const now = new Date();
      const pad = n => String(n).padStart(2, '0');
      const stamp = `${now.getFullYear()}${pad(now.getMonth()+1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
      const rnd = Math.random().toString(16).slice(2, 6);
      const uniqueName = `clipboard_${stamp}_${rnd}.${ext}`;
      try {
        return new File([file], uniqueName, { type: mime || 'image/png' });
      } catch (_) {
        file._customName = uniqueName;
        return file;
      }
    }

    function extractClipboardImageFiles(clipboardData) {
      if (!clipboardData) return [];
      const collected = [];
      const seen = new Set();
      const pushImg = (f) => {
        if (!f) return;
        const mime = String(f.type || '').toLowerCase();
        if (!mime.startsWith('image/') && !isImagePath(f.name)) return;
        const key = `${f.size}_${f.type}_${f.name}`;
        if (seen.has(key)) return;
        seen.add(key);
        const norm = normalizeClipboardImageFile(f);
        if (norm) collected.push(norm);
      };
      if (clipboardData.items) {
        Array.from(clipboardData.items).forEach(item => {
          if (item.kind === 'file' && String(item.type || '').toLowerCase().startsWith('image/')) {
            pushImg(item.getAsFile());
          }
        });
      }
      if (!collected.length && clipboardData.files) {
        Array.from(clipboardData.files).forEach(pushImg);
      }
      return collected;
    }

    async function convertImageDataUrlToPngBase64(dataUrl) {
      return new Promise((resolve, reject) => {
        const img = new Image();
        img.onload = () => {
          const canvas = document.createElement('canvas');
          canvas.width = img.naturalWidth || img.width;
          canvas.height = img.naturalHeight || img.height;
          const ctx = canvas.getContext('2d');
          ctx.drawImage(img, 0, 0);
          const pngUrl = canvas.toDataURL('image/png');
          resolve(pngUrl.split(',')[1]);
        };
        img.onerror = reject;
        img.src = dataUrl;
      });
    }

    async function fileToUploadPayload(file) {
      const dataUrl = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = e => resolve(e.target.result);
        reader.onerror = reject;
        reader.readAsDataURL(file);
      });
      let fname = file._customName || file.name || `clipboard_${Date.now()}.png`;
      let mime = String(file.type || '').toLowerCase();
      let b64 = String(dataUrl).split(',')[1] || '';
      const geminiSupportedMimes = new Set(['image/png', 'image/jpeg', 'image/jpg', 'image/webp', 'image/gif']);
      if (mime.startsWith('image/') && !geminiSupportedMimes.has(mime)) {
        try {
          b64 = await convertImageDataUrlToPngBase64(dataUrl);
          mime = 'image/png';
          fname = fname.replace(/\.[^.]+$/, '') + '.png';
        } catch (_) {}
      }
      return {
        filename: fname,
        data_base64: b64,
        mime_type: mime,
        unique: Boolean(file._customName || /^(clipboard_|image\.)/i.test(fname))
      };
    }

    function uploadFilesToConsole(files, opts = {}) {
      const list = Array.from(files || []);
      if (!list.length) return;
      list.forEach(file => {
        uploadingStagedCount++;
        renderStagedAttachments();
        const p = (async () => {
          try {
            const uploadBody = await fileToUploadPayload(file);
            if (opts.unique) uploadBody.unique = true;
            const r = await fetch('/api/console/upload', {
              method: 'POST',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify(uploadBody)
            });
            const d = await r.json().catch(() => ({}));
            if (r.ok && d.path) {
              window._stagedFileTokenCache = window._stagedFileTokenCache || {};
              window._stagedFileTokenCache[d.path] = {
                approx_tokens: Number(d.approx_tokens || 0),
                chars: Number(d.chars || 0),
                is_image: !!d.is_image,
                skipped_too_large: !!d.skipped_too_large
              };
              window._stagedFileTokenCache[String(d.path).toLowerCase()] = window._stagedFileTokenCache[d.path];
              if (!stagedAttachments.includes(d.path)) stagedAttachments.push(d.path);
              if (opts.fromClipboard) {
                showV2Toast(tr(`🖼️ Kép csatolva a vágólapról: ${d.name || 'clipboard.png'}`, `🖼️ Image attached from clipboard: ${d.name || 'clipboard.png'}`));
              }
            } else {
              showV2Toast(tr(`⚠️ Feltöltési hiba: ${d.error || r.statusText}`, `⚠️ Upload error: ${d.error || r.statusText}`));
            }
          } catch (err) {
            showV2Toast(tr(`⚠️ Feltöltési hiba: ${err.message}`, `⚠️ Upload error: ${err.message}`));
          } finally {
            uploadingStagedCount = Math.max(0, uploadingStagedCount - 1);
            pendingAttachmentUploads.delete(p);
            renderStagedAttachments();
          }
        })();
        pendingAttachmentUploads.add(p);
      });
    }

    function handleNativeFileInput(ev) {
      const files = ev.target?.files;
      if (!files) return;
      uploadFilesToConsole(files);
      if (ev.target) ev.target.value = '';
    }

    function initDragAndDrop() {
      ['console-messages-container', 'console-input-textarea'].forEach(id => {
        const el = document.getElementById(id);
        if (!el || el.dataset.dnd) return;
        el.dataset.dnd = '1';
        el.addEventListener('dragover', e => { e.preventDefault(); el.classList.add('ring-2', 'ring-indigo-500'); });
        el.addEventListener('dragleave', e => { e.preventDefault(); el.classList.remove('ring-2', 'ring-indigo-500'); });
        el.addEventListener('drop', e => { e.preventDefault(); el.classList.remove('ring-2', 'ring-indigo-500'); if (e.dataTransfer?.files?.length) uploadFilesToConsole(e.dataTransfer.files); });
      });
    }

    function initClipboardImagePaste() {
      const viewEl = document.getElementById('v2-view-console');
      if (!viewEl || viewEl.dataset.pasteBound) return;
      viewEl.dataset.pasteBound = '1';
      viewEl.addEventListener('paste', e => {
        const target = e.target;
        if (target && target.id && target.id.startsWith('inline-edit-ta-')) return;
        if (target && (target.tagName === 'INPUT' || (target.tagName === 'TEXTAREA' && target.id !== 'console-input-textarea'))) return;
        const imgs = extractClipboardImageFiles(e.clipboardData);
        if (!imgs.length) return;
        if (!e.clipboardData?.getData('text/plain')) e.preventDefault();
        uploadFilesToConsole(imgs, { unique: true, fromClipboard: true });
      });
    }

    function openFileBrowser() { fbAiStudioMode = false; document.getElementById('modal-file-browser').classList.remove('hidden'); switchBrowserTab('gdrive'); }
    function openAiStudioImportBrowser() { fbAiStudioMode = true; document.getElementById('modal-file-browser').classList.remove('hidden'); switchBrowserTab('aistudio'); }
    function openVertexStudioImportBrowser() { fbAiStudioMode = true; document.getElementById('modal-file-browser').classList.remove('hidden'); switchBrowserTab('vertexstudio'); }
    function closeFileBrowser() { document.getElementById('modal-file-browser').classList.add('hidden'); }

    function openAddNotesModal() {
      const now = new Date();
      const pad = n => String(n).padStart(2, '0');
      const defaultName = `note_${now.getFullYear()}${pad(now.getMonth()+1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}.txt`;
      const fnInput = document.getElementById('modal-add-notes-filename');
      const ta = document.getElementById('modal-add-notes-textarea');
      if (fnInput) fnInput.value = defaultName;
      if (ta) ta.value = '';
      updateAddNotesModalCounter();
      document.getElementById('modal-add-notes')?.classList.remove('hidden');
      setTimeout(() => ta?.focus(), 50);
    }

    function closeAddNotesModal() {
      document.getElementById('modal-add-notes')?.classList.add('hidden');
    }

    function updateAddNotesModalCounter() {
      const ta = document.getElementById('modal-add-notes-textarea');
      const counter = document.getElementById('modal-add-notes-counter');
      if (!counter) return;
      const chars = ta ? ta.value.length : 0;
      const tokens = Math.round(chars / 3.8);
      counter.innerText = `${chars.toLocaleString()} chars • ~${tokens.toLocaleString()} tokens`;
    }

    async function submitAddNote() {
      const fnInput = document.getElementById('modal-add-notes-filename');
      const ta = document.getElementById('modal-add-notes-textarea');
      const btn = document.getElementById('modal-add-notes-submit-btn');
      const rawText = ta ? ta.value : '';
      if (!rawText.trim()) {
        showV2Toast('⚠️ Please enter or paste some content before attaching.');
        ta?.focus();
        return;
      }
      let filename = (fnInput ? fnInput.value.trim() : '') || 'note.txt';
      if (!filename.includes('.')) filename += '.txt';

      if (btn) btn.disabled = true;
      try {
        const resp = await fetch('/api/console/upload', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            filename: filename,
            text: rawText,
            unique: true
          })
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data.path) {
          window._stagedFileTokenCache = window._stagedFileTokenCache || {};
          window._stagedFileTokenCache[data.path] = {
            approx_tokens: Number(data.approx_tokens || 0),
            chars: Number(data.chars || 0),
            is_image: false,
            skipped_too_large: false
          };
          window._stagedFileTokenCache[String(data.path).toLowerCase()] = window._stagedFileTokenCache[data.path];
          if (!stagedAttachments.includes(data.path)) {
            stagedAttachments.push(data.path);
          }
          closeAddNotesModal();
          renderStagedAttachments();
          if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
          showV2Toast(`✓ Attached note: ${data.name || filename} (~${Number(data.approx_tokens || 0).toLocaleString()} tokens)`);
        } else {
          showV2Toast(`⚠️ Error attaching note: ${data.error || resp.statusText}`);
        }
      } catch (err) {
        showV2Toast(`⚠️ Error: ${err.message}`);
      } finally {
        if (btn) btn.disabled = false;
      }
    }

    window.openAddNotesModal = openAddNotesModal;
    window.closeAddNotesModal = closeAddNotesModal;
    window.updateAddNotesModalCounter = updateAddNotesModalCounter;
    window.submitAddNote = submitAddNote;

    function switchBrowserTab(tab) {
      document.getElementById('fb-aistudio-toolbar')?.classList.toggle('hidden', tab !== 'aistudio');
      document.getElementById('fb-vertexstudio-toolbar')?.classList.toggle('hidden', tab !== 'vertexstudio');
      document.getElementById('fb-gdrive-toolbar')?.classList.toggle('hidden', tab !== 'gdrive');
      document.getElementById('fb-local-toolbar')?.classList.toggle('hidden', tab !== 'local');
      ['aistudio', 'vertexstudio', 'gdrive', 'local'].forEach(k => {
        const b = document.getElementById('fb-tab-' + k);
        if (b) b.className = k === tab
          ? 'px-3 py-1 rounded-full text-xs font-semibold bg-indigo-600 text-white cursor-pointer'
          : 'px-3 py-1 rounded-full text-xs font-semibold bg-muted txt-sec cursor-pointer';
      });
      if (tab === 'aistudio') loadAiStudioAutoList();
      else if (tab === 'vertexstudio') loadVertexStudioPromptsList();
      else if (tab === 'gdrive') loadGDriveRoot();
      else loadLocalDirectory(fbCurrentDir || 'C:\\Workspace');
    }

    async function loadAiStudioAutoList() {
      const box = document.getElementById('fb-items-list');
      if (box) box.innerHTML = `<div class="txt-muted italic text-center py-6"><i class="fa-solid fa-spinner fa-spin mr-1.5"></i>${tr('AI Studio chatek automatikus keresése a Google Drive-on...','Scanning Google Drive for AI Studio chats...')}</div>`;
      try {
        const r = await fetch('/api/console/aistudio/list?max=120');
        const d = await r.json();
        const chats = d.chats || [];
        window._aiStudioChats = chats;
        if (!box) return;
        box.innerHTML = chats.length ? chats.map((c, idx) => `
          <div class="island-soft p-3 flex items-center justify-between gap-3">
            <div class="min-w-0">
              <div class="font-bold txt-main truncate">🤖 ${escapeHtml(c.name)}</div>
              <div class="text-[10px] font-mono txt-muted truncate">${escapeHtml(c.folder || 'Drive')} • ${c.size_kb || 0} KB • ${escapeHtml((c.modified||'').slice(0,16).replace('T',' '))}</div>
            </div>
            <button type="button" onclick="importAiStudioByIndex(${idx}, this)" class="px-3 py-1.5 rounded-full bg-indigo-600 hover:bg-indigo-500 text-white text-[11px] font-semibold flex-shrink-0 cursor-pointer" title="${tr('Google AI Studio csevegés importálása','Import Google AI Studio chat')}">${tr('Importálás','Import')}</button>
          </div>`).join('') : `<div class="txt-muted italic text-center py-6">${d.error ? '<span class="text-rose-500 font-semibold">' + escapeHtml(d.error) + '</span>' : tr('Nem található AI Studio chat a Drive-on.','No AI Studio chats found on Drive.')}</div>`;
      } catch(e) {
        if (box) box.innerHTML = `<div class="text-rose-500 p-4">${tr('Hiba a Drive lekérdezésekor: ','Drive query error: ')}${escapeHtml(e.message)}</div>`;
      }
    }

    function importAiStudioByIndex(idx, btn) {
      const c = (window._aiStudioChats || [])[idx];
      if (!c) return;
      importAiStudioEntry(c.path || '', c.id || '', c.name || '', btn);
    }

    async function loadLocalDirectory(dir) {
      const r = await fetch(`/api/console/files_browse?folder=${encodeURIComponent(dir)}`);
      const d = await r.json();
      fbCurrentDir = d.current_dir; fbParentDir = d.parent_dir;
      window._localDirItems = d.items || [];
      document.getElementById('fb-current-path').innerText = d.current_dir || '';
      document.getElementById('fb-items-list').innerHTML = (d.items || []).map((it, idx) => it.is_dir
        ? `<div onclick="loadLocalDirByIndex(${idx})" class="island-soft p-2.5 flex justify-between cursor-pointer hover:bg-muted"><span>📁 ${escapeHtml(it.name)}</span><i class="fa-solid fa-chevron-right txt-muted"></i></div>`
        : `<div class="island-soft p-2.5 flex justify-between items-center gap-2"><span class="truncate font-mono">📄 ${escapeHtml(it.name)}</span>${fbAiStudioMode ? `<button onclick="importLocalAiStudioByIndex(${idx}, this)" class="px-2.5 py-1 rounded-full bg-indigo-600 text-white text-[11px] cursor-pointer" title="${tr('Helyi AI Studio csevegés importálása','Import local AI Studio chat')}">${tr('Importálás','Import')}</button>` : `<button onclick="attachLocalFileByIndex(${idx})" class="px-2.5 py-1 rounded-full bg-teal-600 text-white text-[11px] cursor-pointer" title="${tr('Fájl csatolása az üzenethez','Attach file to message')}">${tr('Csatolás','Attach')}</button>`}</div>`).join('');
    }

    function loadLocalDirByIndex(idx) {
      const it = (window._localDirItems || [])[idx];
      if (it && it.path) loadLocalDirectory(it.path);
    }

    function importLocalAiStudioByIndex(idx, btn) {
      const it = (window._localDirItems || [])[idx];
      if (it) importAiStudioEntry(it.path || '', '', it.name || '', btn);
    }

    function attachLocalFileByIndex(idx) {
      const it = (window._localDirItems || [])[idx];
      if (it && it.path && !stagedAttachments.includes(it.path)) {
        stagedAttachments.push(it.path);
        renderStagedAttachments();
      }
    }
    function navigateLocalUp() { if (fbParentDir) loadLocalDirectory(fbParentDir); }

    async function loadGDriveRoot() {
      const box = document.getElementById('fb-items-list');
      if (box) box.innerHTML = `<div class="txt-muted italic text-center py-6"><i class="fa-solid fa-spinner fa-spin mr-1"></i>${tr('Drive gyökér betöltése...','Loading Drive root...')}</div>`;
      const r = await fetch('/api/console/gdrive/ls?max=120');
      const d = await r.json();
      _renderGDriveItems(d.items || [...(d.folders || []), ...(d.files || [])]);
    }
    async function loadGDriveRecent() {
      const r = await fetch('/api/console/gdrive/recent?limit=40');
      const d = await r.json();
      _renderGDriveItems(d.items || d.files || d.results || []);
    }
    async function loadGDriveFolder(fid) {
      const r = await fetch(`/api/console/gdrive/ls?folder_id=${encodeURIComponent(fid)}&max=120`);
      const d = await r.json();
      _renderGDriveItems(d.items || [...(d.folders || []), ...(d.files || [])]);
    }
    async function searchGDriveFiles() {
      const q = document.getElementById('gdrive-search-input')?.value || '';
      if (!q.trim()) return loadGDriveRoot();
      const r = await fetch(`/api/console/gdrive/search?q=${encodeURIComponent(q.trim())}&max=50`);
      const d = await r.json();
      _renderGDriveItems(d.items || d.results || d.files || []);
    }

    function _renderGDriveItems(files) {
      window._gdriveItems = files || [];
      document.getElementById('fb-items-list').innerHTML = (files || []).length ? files.map((f, idx) => {
        if (f.is_folder || (f.mime_type||'').includes('folder')) {
          return `<div onclick="loadGDriveFolderByIndex(${idx})" class="island-soft p-2.5 flex justify-between cursor-pointer hover:bg-muted"><span>📁 ${escapeHtml(f.name)}</span><i class="fa-solid fa-chevron-right txt-muted"></i></div>`;
        }
        const isAiPrompt = (f.mime_type || '').includes('makersuite.prompt') || (f.name || '').endsWith('.prompt');
        const actionBtn = isAiPrompt
          ? `<button onclick="importGDriveAiStudioByIndex(${idx}, this)" class="px-2.5 py-1 rounded-full bg-indigo-600 text-white text-[11px] cursor-pointer" title="${tr('Google Drive AI Studio csevegés importálása','Import Google Drive AI Studio chat')}">${tr('Import (AI Studio)','Import (AI Studio)')}</button>`
          : `<button onclick="attachGDriveFileByIndex(${idx}, this)" class="px-2.5 py-1 rounded-full bg-amber-500 text-white text-[11px] cursor-pointer" title="${tr('Google Drive fájl csatolása az üzenethez','Attach Google Drive file to message')}">${tr('Csatolás','Attach')}</button>`;
        return `<div class="island-soft p-2.5 flex justify-between items-center gap-2"><span class="truncate">${isAiPrompt?'🤖':'☁️'} ${escapeHtml(f.name)} <span class="text-[10px] font-mono txt-muted">${f.size_kb?f.size_kb+' KB':''}</span></span>${actionBtn}</div>`;
      }).join('') : `<div class="txt-muted italic text-center py-6">${tr('Nincs találat.','No files found.')}</div>`;
    }

    function loadGDriveFolderByIndex(idx) {
      const f = (window._gdriveItems || [])[idx];
      if (f && f.id) loadGDriveFolder(f.id);
    }

    function importGDriveAiStudioByIndex(idx, btn) {
      const f = (window._gdriveItems || [])[idx];
      if (f) importAiStudioEntry('', f.id, f.name, btn);
    }

    function attachGDriveFileByIndex(idx, btn) {
      const f = (window._gdriveItems || [])[idx];
      if (f && f.id) attachGDriveFile(f.id, f.name, f.mime_type || '', btn);
    }

    async function attachGDriveFile(fid, fn, mt, btn) {
      if (btn) { btn.innerText = tr('Letöltés...','Downloading...'); btn.disabled = true; }
      const r = await fetch('/api/console/gdrive/download', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ file_id: fid, name: fn, mime_type: mt }) });
      if (r.ok) {
        const d = await r.json();
        if (d.path) {
          window._stagedFileTokenCache = window._stagedFileTokenCache || {};
          if (d.approx_tokens !== undefined) {
            window._stagedFileTokenCache[d.path] = {
              approx_tokens: Number(d.approx_tokens || 0),
              chars: Number(d.chars || 0),
              is_image: !!d.is_image,
              skipped_too_large: !!d.skipped_too_large
            };
            window._stagedFileTokenCache[String(d.path).toLowerCase()] = window._stagedFileTokenCache[d.path];
          }
          if (!stagedAttachments.includes(d.path)) { stagedAttachments.push(d.path); renderStagedAttachments(); }
        }
        if (btn) btn.innerText = tr('Csatolva ✓','Attached ✓');
      }
    }

    async function importAiStudioEntry(fp, gdriveId, gdriveName, btn) {
      const useSys = !!document.getElementById('aistudio-import-use-sys')?.checked;
      const maxTurnsVal = parseInt(document.getElementById('aistudio-import-max-turns')?.value || '0', 10);
      const autoCompact = !!document.getElementById('aistudio-import-auto-compact')?.checked;
      if (btn) { btn.disabled = true; btn.innerText = tr('Importálás...','Importing...'); }
      try {
        const payload = {
          file_path: fp || '',
          gdrive_file_id: gdriveId || '',
          gdrive_name: gdriveName || '',
          use_system_prompt: useSys,
          max_turns: maxTurnsVal > 0 ? maxTurnsVal : null,
          auto_compact: autoCompact
        };
        const r = await fetch('/api/console/aistudio/import', {
          method:'POST', headers:{'Content-Type':'application/json'},
          body:JSON.stringify(payload)
        });
        const ns = await r.json();
        if (ns.error) { alert(tr('Importálási hiba: ','Import error: ') + ns.error); if (btn) { btn.disabled = false; btn.innerText = tr('Importálás','Import'); } return; }
        closeFileBrowser();
        currentConsoleSessionId = ns.session_id;
        currentConsoleSessionData = ns;
        await loadConsoleSessions(false);
        renderConsoleChat();
        if (typeof loadContextBreakdown === 'function') loadContextBreakdown(true);
        showV2Toast(tr(`✓ AI Studio importálva (${(ns.messages||[]).length} üzenet)!`, `✓ AI Studio imported (${(ns.messages||[]).length} messages)!`));
      } catch(e) {
        alert(tr('Hiba: ','Error: ') + e.message);
        if (btn) { btn.disabled = false; btn.innerText = tr('Importálás','Import'); }
      }
    }

    function openCompactModal() {
      if (!currentConsoleSessionId) return;
      const m = document.getElementById('modal-compact-settings');
      if (m) m.classList.remove('hidden');
      const restoreBtn = document.getElementById('compact-restore-btn');
      if (restoreBtn) {
        const hasRestore = !!(currentConsoleSessionData?.is_compacted || currentConsoleSessionData?.has_precompact_backup || (currentConsoleSessionData?.messages || []).some(msg => msg.is_compact_summary));
        restoreBtn.classList.toggle('hidden', !hasRestore);
      }
      toggleCompactInputs();
    }

    function closeCompactModal() {
      const m = document.getElementById('modal-compact-settings');
      if (m) m.classList.add('hidden');
    }

    function toggleCompactInputs() {
      const isKeepLast = document.getElementById('compact-mode-keep-last')?.checked;
      const inpKeep = document.getElementById('compact-preserve-n');
      const inpFirst = document.getElementById('compact-first-n');
      if (inpKeep) inpKeep.disabled = !isKeepLast;
      if (inpFirst) inpFirst.disabled = isKeepLast;
    }

    async function compactCurrentSession() {
      openCompactModal();
    }

    async function executeCompactSession() {
      if (!currentConsoleSessionId) return;
      const isFirstN = document.getElementById('compact-mode-first-n')?.checked;
      const preserveN = parseInt(document.getElementById('compact-preserve-n')?.value || '2', 10);
      const firstN = parseInt(document.getElementById('compact-first-n')?.value || '10', 10);
      const preserveUserMsgs = document.getElementById('compact-preserve-user-msgs')?.checked !== false;
      const preserveArtifacts = document.getElementById('compact-preserve-artifacts')?.checked !== false;
      const preserveAtts = document.getElementById('compact-preserve-attachments')?.checked !== false;
      const dedupAtts = document.getElementById('compact-dedup-attachments')?.checked !== false;
      const model = document.getElementById('compact-model-select')?.value || 'gemini-3.8-flash';

      const submitBtn = document.getElementById('compact-submit-btn');
      const submitIcon = document.getElementById('compact-submit-icon');
      if (submitBtn) submitBtn.disabled = true;
      if (submitIcon) submitIcon.className = 'fa-solid fa-spinner fa-spin';

      try {
        const payload = {
          session_id: currentConsoleSessionId,
          model: model,
          compact_mode: isFirstN ? 'first_n' : 'keep_last',
          compact_first_n: firstN,
          preserve_last_n: preserveN,
          preserve_user_messages: preserveUserMsgs,
          preserve_artifacts: preserveArtifacts,
          preserve_attachments: preserveAtts,
          dedup_attachments: dedupAtts
        };

        const r = await fetch('/api/console/session/compact', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload)
        });
        const d = await r.json();
        if (!d.success) {
          alert(tr('Hiba a tömörítés során: ', 'Error during compaction: ') + (d.error || 'Ismeretlen hiba'));
          return;
        }
        closeCompactModal();
        currentConsoleSessionData = d.session;
        await loadConsoleSessions(false);
        renderConsoleChat();
        if (typeof loadContextBreakdown === 'function') loadContextBreakdown(true);
        const attMsg = d.preserved_attachments && d.preserved_attachments.length > 0
          ? tr(` • Megőrzött fájlok: ${d.preserved_attachments.length} db`, ` • Preserved files: ${d.preserved_attachments.length}`)
          : '';
        showV2Toast(tr(
          `✓ Sikeres tömörítés! ${Number(d.pre_tokens).toLocaleString()} tok ➔ ${Number(d.post_tokens).toLocaleString()} tok (-${d.reduction_pct}%)${attMsg}`,
          `✓ Compaction successful! ${Number(d.pre_tokens).toLocaleString()} tok ➔ ${Number(d.post_tokens).toLocaleString()} tok (-${d.reduction_pct}%)${attMsg}`
        ));
      } catch (e) {
        alert(tr('Hálózati hiba a tömörítés közben: ', 'Network error during compaction: ') + e.message);
      } finally {
        if (submitBtn) submitBtn.disabled = false;
        if (submitIcon) submitIcon.className = 'fa-solid fa-compress';
      }
    }

    async function restoreSessionCompact() {
      if (!currentConsoleSessionId) return;
      if (!confirm('Restore this entire chat from its latest PreCompact backup? Current compacted summary will be replaced with the original messages.')) return;
      try {
        const r = await fetch('/api/console/session/restore_compact', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: currentConsoleSessionId })
        });
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const d = await r.json();
        if (!d.success) {
          alert('Restore failed: ' + (d.error || 'Unknown error'));
          return;
        }
        closeCompactModal();
        currentConsoleSessionData = d.session;
        await loadConsoleSessions(false);
        renderConsoleChat(false);
        if (typeof loadContextBreakdown === 'function') loadContextBreakdown(true);
        showV2Toast(`✓ Session restored from PreCompact backup (${Number(d.restored_tokens || 0).toLocaleString()} tok)`);
      } catch (e) {
        alert('Restore failed: ' + e.message);
      }
    }

    async function pruneDeduplicateFiles() {
      if (!currentConsoleSessionId) return;
      const conf = confirm(tr(
        'Biztosan törölni szeretnéd a redundáns korábbi fájlduplikátumokat a csevegésből?\n\nMinden fájlból kizárólag a legfrissebb (legkésőbbi fordulóban csatolt) verzió marad meg, a régebbi üzenetekből a duplikált csatolmányok törlődnek, értékes tokeneket megtakarítva.',
        'Are you sure you want to clean redundant older file duplicates from the chat?\n\nOnly the freshest version of each file will be kept, removing older duplicate attachments to save tokens.'
      ));
      if (!conf) return;
      try {
        const r = await fetch('/api/console/session/context_prune', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ session_id: currentConsoleSessionId, action: 'deduplicate_attachments' })
        });
        const d = await r.json();
        if (d.success) {
          showV2Toast(d.message || tr('Duplikátumok sikeresen tisztítva!', 'Duplicates cleaned successfully!'));
          if (d.session) currentConsoleSessionData = d.session;
          if (d.breakdown) {
            latestContextBreakdown = d.breakdown;
            renderContextBreakdown(d.breakdown);
            const lbl = document.getElementById('v2-ctx-window-label');
            const totK = d.breakdown.total_tokens_est >= 1000 ? (d.breakdown.total_tokens_est / 1000).toFixed(1) + 'k' : d.breakdown.total_tokens_est;
            const limM = (d.breakdown.context_window_limit / 1000000).toFixed(1) + 'M';
            if (lbl) lbl.innerText = `${totK} / ${limM} tok (${d.breakdown.usage_percent}%)`;
          }
          renderConsoleChat(false);
          await Promise.all([
            loadConsoleSessions(false),
            loadContextBreakdown(true)
          ]);
          if (typeof updateLiveTokenEstimator === 'function') updateLiveTokenEstimator();
      if (typeof syncConsoleScopeForSession === 'function') syncConsoleScopeForSession(false);
        } else {
          alert(d.error || tr('Hiba a tisztítás során.', 'Error while cleaning duplicates.'));
        }
      } catch (e) {
        alert(tr('Hálózati hiba: ', 'Network error: ') + e.message);
      }
    }

    async function openChatReferenceModal() { document.getElementById('modal-chat-ref').classList.remove('hidden'); switchChatRefTab('console'); }
    function closeChatReferenceModal() { document.getElementById('modal-chat-ref').classList.add('hidden'); }
    async function switchChatRefTab(tab) {
      chatRefTab = tab;
      document.getElementById('ref-tab-console').className = tab === 'console' ? 'px-3 py-1 rounded-full text-xs font-semibold bg-indigo-600 text-white cursor-pointer' : 'px-3 py-1 rounded-full text-xs font-semibold bg-muted txt-sec cursor-pointer';
      document.getElementById('ref-tab-antigravity').className = tab === 'antigravity' ? 'px-3 py-1 rounded-full text-xs font-semibold bg-indigo-600 text-white cursor-pointer' : 'px-3 py-1 rounded-full text-xs font-semibold bg-muted txt-sec cursor-pointer';
      const el = document.getElementById('chat-ref-list');
      if (tab === 'console') {
        el.innerHTML = consoleSessions.filter(s => s.session_id !== currentConsoleSessionId).map(s => `<div class="island-soft p-2.5 flex justify-between items-center"><span class="truncate font-semibold">${escapeHtml(s.title||tr('Csevegés','Chat'))}</span><button onclick="if(!stagedReferencedSessions.includes('${escapeHtml(s.session_id)}')) stagedReferencedSessions.push('${escapeHtml(s.session_id)}'); renderStagedAttachments(); closeChatReferenceModal();" class="px-3 py-1 rounded-full bg-indigo-600 text-white text-[11px] cursor-pointer" title="${tr('Konzol beszélgetés hivatkozása kontextusként','Reference console chat as context')}">${tr('Hivatkozás','Reference')}</button></div>`).join('') || `<div class="txt-muted italic">${tr('Nincs másik csevegés.','No other chats.')}</div>`;
      } else {
        const r = await fetch('/api/console/antigravity/list'); const list = await r.json();
        el.innerHTML = list.map(a => `<div class="island-soft p-2.5 flex justify-between items-center gap-2"><span class="truncate">${escapeHtml(a.title || a.conv_id)} (${a.turns_count || a.turns || a.user_messages || 1} ${tr('ford.','turns')})</span><button onclick="if(!stagedReferencedSessions.includes('antigravity:${escapeHtml(a.conv_id)}')) stagedReferencedSessions.push('antigravity:${escapeHtml(a.conv_id)}'); renderStagedAttachments(); closeChatReferenceModal();" class="px-3 py-1 rounded-full bg-indigo-600 text-white text-[11px] cursor-pointer" title="${tr('Antigravity szál hivatkozása kontextusként','Reference Antigravity thread as context')}">${tr('Hivatkozás','Reference')}</button></div>`).join('') || `<div class="txt-muted italic">${tr('Nincs Antigravity szál.','No Antigravity threads.')}</div>`;
      }
    }

    async function openAntigravityImportModal() {
      document.getElementById('modal-antigravity-import').classList.remove('hidden');
      const r = await fetch('/api/console/antigravity/list'); const list = await r.json();
      document.getElementById('antigravity-import-list').innerHTML = list.map(a => `<div class="island-soft p-2.5 flex justify-between items-center gap-2"><span class="truncate font-medium">${escapeHtml(a.title || a.conv_id)} (${a.turns_count || a.turns || a.user_messages || 1} ${tr('ford.','turns')})</span><button onclick="importAntigravitySession('${escapeHtml(a.conv_id)}')" class="px-3 py-1 rounded-full bg-indigo-600 text-white text-[11px] cursor-pointer" title="${tr('Antigravity beszélgetés teljes importálása konzol csevegésként','Import Antigravity session as console chat')}">${tr('Importálás','Import')}</button></div>`).join('') || `<div class="txt-muted italic">${tr('Nincs elérhető szál.','No threads available.')}</div>`;
    }
    function closeAntigravityImportModal() { document.getElementById('modal-antigravity-import').classList.add('hidden'); }
    async function importAntigravitySession(cid) {
      const r = await fetch('/api/console/antigravity/import', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ conv_id: cid }) });
      if (r.ok) { const ns = await r.json(); closeAntigravityImportModal(); currentConsoleSessionId = ns.session_id; currentConsoleSessionData = ns; await loadConsoleSessions(false); renderConsoleChat(); }
    }

    // ==================== VERTEX AI STUDIO SAVED PROMPTS IMPORT & SYNC ====================
    async function loadVertexStudioPromptsList() {
      const box = document.getElementById('fb-items-list');
      const statusEl = document.getElementById('vs-import-status');
      const proj = (document.getElementById('vs-import-project')?.value || '').trim();
      const loc = (document.getElementById('vs-import-location')?.value || 'us-central1').trim();
      const saPath = (document.getElementById('vs-import-sa-path')?.value || '').trim();
      if (box) box.innerHTML = `<div class="txt-muted italic text-center py-6"><i class="fa-solid fa-spinner fa-spin mr-1.5"></i>${tr('Vertex AI Studio mentett promptok lekérdezése...','Fetching Vertex AI Studio Saved Prompts...')}</div>`;
      if (statusEl) statusEl.innerText = '';
      try {
        const qs = new URLSearchParams();
        if (proj) qs.set('project_id', proj);
        if (loc) qs.set('location', loc);
        if (saPath) qs.set('service_account_path', saPath);
        const r = await fetch('/api/console/vertexstudio/list?' + qs.toString());
        const d = await r.json();
        if (!d.success) {
          if (box) box.innerHTML = `<div class="text-rose-500 font-semibold text-center py-6">${escapeHtml(d.error || 'Failed to list prompts')}</div>`;
          return;
        }
        const prompts = d.prompts || [];
        window._vertexStudioPrompts = prompts;
        if (statusEl) statusEl.innerText = `Project: ${d.project_id} | Location: ${d.location} | SA: ${d.service_account} (${prompts.length} prompts)`;
        if (box) {
          box.innerHTML = prompts.length ? prompts.map((p, idx) => `
            <div class="island-soft p-3 flex items-center justify-between gap-3">
              <div class="min-w-0">
                <div class="font-bold txt-main truncate">☁️ ${escapeHtml(p.display_name || p.dataset_id)}</div>
                <div class="text-[10px] font-mono txt-muted truncate">ID: ${escapeHtml(p.dataset_id)} • ${escapeHtml(p.model || 'gemini')} • ${p.turns_count || 0} turns • ${escapeHtml((p.update_time||'').slice(0,16).replace('T',' '))}</div>
              </div>
              <button type="button" onclick="importVertexStudioByIndex(${idx}, this)" class="px-3 py-1.5 rounded-full bg-sky-600 hover:bg-sky-500 text-white text-[11px] font-semibold flex-shrink-0 cursor-pointer">${tr('Importálás','Import')}</button>
            </div>`).join('') : `<div class="txt-muted italic text-center py-6">${tr('Nem található mentett Vertex prompt ebben a projektben.','No Saved Prompts found in this project/location.')}</div>`;
        }
      } catch (e) {
        if (box) box.innerHTML = `<div class="text-rose-500 font-semibold text-center py-6">${escapeHtml(e.message)}</div>`;
      }
    }

    async function importVertexStudioByIndex(idx, btn) {
      const p = (window._vertexStudioPrompts || [])[idx];
      if (!p) return;
      await _executeVertexStudioImport(p.console_url || p.dataset_id, p.project_id, p.location, btn);
    }

    async function importVertexStudioFromUrl(btn) {
      const urlVal = (document.getElementById('vs-import-url')?.value || '').trim();
      if (!urlVal) {
        alert(tr('Illessz be egy Vertex Studio URL-t vagy Prompt ID-t!','Please paste a Vertex Studio URL or Prompt ID!'));
        return;
      }
      const proj = (document.getElementById('vs-import-project')?.value || '').trim();
      const loc = (document.getElementById('vs-import-location')?.value || 'us-central1').trim();
      await _executeVertexStudioImport(urlVal, proj, loc, btn);
    }

    async function _executeVertexStudioImport(urlOrId, projectId, location, btn) {
      const orig = btn ? btn.innerHTML : '';
      if (btn) { btn.disabled = true; btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin mr-1"></i>...'; }
      try {
        const useSys = document.getElementById('vs-import-use-sys')?.checked ?? true;
        const maxTurns = Number(document.getElementById('vs-import-max-turns')?.value || 0);
        const autoCompact = document.getElementById('vs-import-auto-compact')?.checked ?? false;
        const saPath = (document.getElementById('vs-import-sa-path')?.value || '').trim();
        const r = await fetch('/api/console/vertexstudio/import', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            url_or_id: urlOrId,
            project_id: projectId || '',
            location: location || 'us-central1',
            service_account_path: saPath || '',
            use_system_prompt: useSys,
            max_turns: maxTurns > 0 ? maxTurns : null,
            auto_compact: autoCompact
          })
        });
        const d = await r.json();
        if (d.success && d.session) {
          closeFileBrowser();
          currentConsoleSessionId = d.session.session_id;
          currentConsoleSessionData = d.session;
          await loadConsoleSessions(false);
          renderConsoleChat();
          showV2Toast(tr(`☁️ Vertex Studio importálva: ${d.session.title}`, `☁️ Imported Vertex Studio: ${d.session.title}`));
        } else {
          alert(tr('Importálási hiba: ','Import error: ') + (d.error || 'unknown'));
        }
      } catch (e) {
        alert(tr('Hálózati hiba: ','Network error: ') + e.message);
      } finally {
        if (btn) { btn.disabled = false; btn.innerHTML = orig; }
      }
    }

    async function syncVertexStudioToCloud(btn) {
      if (!currentConsoleSessionId) return;
      if (!confirm(tr('Felülírjuk a Google Cloud Vertex AI Studio Saved Prompt tartalmát a helyi módosításokkal? (Előtte automatikus biztonsági mentés készül a Backups/VertexStudio mappába).', 'Overwrite Google Cloud Vertex AI Studio Saved Prompt with local edits? (A backup will be saved in Backups/VertexStudio first).'))) return;
      const orig = btn ? btn.innerHTML : '';
      if (btn) { btn.disabled = true; btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1"></i>${tr('Szinkronizálás...','Syncing...')}`; }
      try {
        const r = await fetch('/api/console/vertexstudio/sync', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ session_id: currentConsoleSessionId, update_system_prompt: true })
        });
        const d = await r.json();
        if (d.success) {
          if (d.session) {
            currentConsoleSessionData = d.session;
            if (typeof renderConsoleChat === 'function') renderConsoleChat(false);
          }
          showV2Toast(tr(`☁️ Vertex Studio felülírva! (${d.new_turns ?? d.messages_uploaded} kör | ID: ${d.dataset_id})`, `☁️ Vertex Studio synced! (${d.new_turns ?? d.messages_uploaded} turns | ID: ${d.dataset_id})`));
        } else {
          alert(tr('Vertex Studio szinkron hiba: ','Vertex Studio sync error: ') + (d.error || 'unknown'));
        }
      } catch (e) {
        alert(tr('Hálózati hiba: ','Network error: ') + e.message);
      } finally {
        if (btn) { btn.disabled = false; btn.innerHTML = orig; }
      }
    }

    async function publishSessionToVertexStudio(btn) {
      if (!currentConsoleSessionId) return;
      const defaultTitle = (currentConsoleSessionData && currentConsoleSessionData.title) ? currentConsoleSessionData.title : 'PythonVertex Chat';
      const existingDs = currentConsoleSessionData?.published_vertex_dataset?.dataset_id || currentConsoleSessionData?.imported_vertex_dataset?.dataset_id;
      const promptMsg = existingDs
        ? `Sync / overwrite existing Vertex AI Studio Saved Prompt (ID: ${existingDs})?\n\nSaved Prompt name:`
        : 'Upload this chat to Google Cloud Vertex AI Studio Library?\n\nSaved Prompt name:';
      const chosenTitle = prompt(promptMsg, defaultTitle);
      if (chosenTitle === null) return;
      const orig = btn ? btn.innerHTML : '';
      if (btn) { btn.disabled = true; btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1"></i>${existingDs ? 'Syncing...' : 'Uploading...'}`; }
      try {
        const r = await fetch('/api/console/vertexstudio/publish', {
          method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            session_id: currentConsoleSessionId,
            title: chosenTitle.trim() || defaultTitle,
            location: 'us-central1'
          })
        });
        const d = await r.json();
        if (d.success) {
          if (d.session) {
            currentConsoleSessionData = d.session;
            if (typeof renderConsoleChat === 'function') renderConsoleChat(false);
          }
          const verb = d.updated ? 'Updated / Synced' : 'Uploaded';
          showV2Toast(`☁️ ${verb} in Cloud Library! (${d.messages_uploaded} turns | ID: ${d.dataset_id})`);
          if (d.console_url && confirm(`${verb} "${d.display_name}" (${d.messages_uploaded} turns) in Vertex AI Studio Library!\n\nOpen in Google Cloud Console now?`)) {
            window.open(d.console_url, '_blank', 'noopener');
          }
        } else {
          alert('Cloud Library upload error: ' + (d.error || 'unknown'));
        }
      } catch (e) {
        alert('Network error during Cloud Library upload: ' + e.message);
      } finally {
        if (btn) { btn.disabled = false; btn.innerHTML = orig; }
      }
    }

    // ==================== CREDENTIALS, API KEYS & PHYSICAL CONFIG PATHS MODAL ====================
    async function openCredentialsConfigModal() {
      const modal = document.getElementById('modal-credentials-config');
      if (!modal) return;
      modal.classList.remove('hidden');
      const statusEl = document.getElementById('cred-save-status');
      if (statusEl) statusEl.innerText = tr('Betöltés...','Loading...');
      try {
        const r = await fetch('/api/admin/credentials_config');
        const d = await r.json();
        if (!d.success) {
          if (statusEl) statusEl.innerText = d.error || 'Error';
          return;
        }
        const pf = d.physical_files || {};
        const pathsBox = document.getElementById('cred-physical-paths-list');
        if (pathsBox) {
          const rows = [
            { label: 'gcp_config.json', path: pf.gcp_config_json, ok: pf.gcp_config_exists },
            { label: 'Service Account JSON', path: pf.service_account_json, ok: pf.service_account_exists },
            { label: 'ai_studio_quota.json', path: pf.aistudio_quota_json, ok: pf.aistudio_quota_exists },
          ];
          pathsBox.innerHTML = rows.map(row => `
            <div class="flex items-center justify-between gap-2 bg-muted/50 px-2 py-1 rounded">
              <span class="truncate"><span class="${row.ok ? 'text-emerald-500' : 'text-rose-500'}">●</span> <strong>${escapeHtml(row.label)}:</strong> ${escapeHtml(row.path || '')}</span>
              <button type="button" onclick="copyPhysicalPath('${escapeHtml(String(row.path||'').replace(/\\/g, '\\\\'))}')" class="px-2 py-0.5 rounded bg-muted border brd-soft text-[10px] hover:txt-main flex-shrink-0 cursor-pointer">Copy</button>
            </div>`).join('');
        }
        const cfg = d.config || {};
        const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v ?? ''; };
        setVal('cred-auth-mode', cfg.auth_mode || 'vertex');
        const freeEl = document.getElementById('cred-prefer-free-tier');
        if (freeEl) freeEl.checked = !!cfg.prefer_free_tier;
        setVal('cred-project-id', cfg.project_id || '');
        setVal('cred-location', cfg.location || 'global');
        setVal('cred-gemini-api-key', cfg.gemini_api_key || '');
        setVal('cred-vs-project', cfg.default_vertex_studio_project || cfg.project_id || '');
        setVal('cred-vs-location', cfg.default_vertex_studio_location || 'us-central1');
        setVal('cred-sa-path', cfg.service_account_path || '');
        setVal('cred-sa-json-paste', '');

        const saInfo = d.service_account_info || {};
        const badgeEl = document.getElementById('cred-sa-email-badge');
        if (badgeEl) badgeEl.innerText = saInfo.client_email ? `${saInfo.client_email} (${saInfo.project_id || ''})` : tr('Nincs betöltve','Not loaded');

        const dl = document.getElementById('cred-sa-files-datalist');
        if (dl) {
          dl.innerHTML = (d.available_sa_files || []).map(p => `<option value="${escapeHtml(p)}"></option>`).join('');
        }
        if (statusEl) statusEl.innerText = '';
      } catch (e) {
        if (statusEl) statusEl.innerText = e.message;
      }
    }

    function closeCredentialsConfigModal() {
      document.getElementById('modal-credentials-config')?.classList.add('hidden');
    }

    function toggleCredKeyVisibility() {
      const inp = document.getElementById('cred-gemini-api-key');
      const icon = document.getElementById('cred-key-eye-icon');
      if (!inp) return;
      const isPwd = inp.type === 'password';
      inp.type = isPwd ? 'text' : 'password';
      if (icon) icon.className = isPwd ? 'fa-regular fa-eye-slash' : 'fa-regular fa-eye';
    }

    async function copyPhysicalPath(p) {
      try {
        await navigator.clipboard.writeText(p);
        showV2Toast('📋 Copied: ' + p);
      } catch (e) {}
    }

    async function saveCredentialsConfig(btn) {
      const orig = btn ? btn.innerHTML : '';
      const statusEl = document.getElementById('cred-save-status');
      if (btn) { btn.disabled = true; btn.innerHTML = '<i class="fa-solid fa-spinner fa-spin mr-1"></i>Saving...'; }
      if (statusEl) statusEl.innerText = '';
      try {
        const body = {
          auth_mode: document.getElementById('cred-auth-mode')?.value || 'vertex',
          prefer_free_tier: !!document.getElementById('cred-prefer-free-tier')?.checked,
          project_id: (document.getElementById('cred-project-id')?.value || '').trim(),
          location: (document.getElementById('cred-location')?.value || 'global').trim(),
          gemini_api_key: (document.getElementById('cred-gemini-api-key')?.value || '').trim(),
          default_vertex_studio_project: (document.getElementById('cred-vs-project')?.value || '').trim(),
          default_vertex_studio_location: (document.getElementById('cred-vs-location')?.value || 'us-central1').trim(),
          service_account_path: (document.getElementById('cred-sa-path')?.value || '').trim(),
          service_account_json: (document.getElementById('cred-sa-json-paste')?.value || '').trim(),
        };
        const r = await fetch('/api/admin/credentials_config', {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)
        });
        const d = await r.json();
        if (d.success) {
          showV2Toast(tr('✓ API kulcsok és GCP konfiguráció mentve!', '✓ API keys & GCP config saved and applied!'));
          if (typeof updateEngineSwitcherUI === 'function') updateEngineSwitcherUI(body.auth_mode, d.active_engine, !!body.gemini_api_key);
          closeCredentialsConfigModal();
        } else {
          if (statusEl) statusEl.innerText = 'Error: ' + (d.error || 'Failed');
          alert(d.error || 'Failed to save credentials');
        }
      } catch (e) {
        if (statusEl) statusEl.innerText = e.message;
        alert(e.message);
      } finally {
        if (btn) { btn.disabled = false; btn.innerHTML = orig; }
      }
    }

    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const credM = document.getElementById('modal-credentials-config');
        if (credM && !credM.classList.contains('hidden')) closeCredentialsConfigModal();
      }
    });

    window.openVertexStudioImportBrowser = openVertexStudioImportBrowser;
    window.loadVertexStudioPromptsList = loadVertexStudioPromptsList;
    window.importVertexStudioFromUrl = importVertexStudioFromUrl;
    window.importVertexStudioByIndex = importVertexStudioByIndex;
    window.syncVertexStudioToCloud = syncVertexStudioToCloud;
    window.publishSessionToVertexStudio = publishSessionToVertexStudio;
    window.openCredentialsConfigModal = openCredentialsConfigModal;
    window.closeCredentialsConfigModal = closeCredentialsConfigModal;
    window.toggleCredKeyVisibility = toggleCredKeyVisibility;
    window.copyPhysicalPath = copyPhysicalPath;
    window.saveCredentialsConfig = saveCredentialsConfig;

