    // ========================================================
    // UNIFIED SWARM CONFIGURATOR (MAIN SWARM BUILDER + QUICK CUSTOM SWARM)
    // ========================================================
    let sbInitialized = false;
    let sbOpen = false;
    let sbModels = [];
    let sbModelCaps = {};
    let sbMcpServers = [];
    let sbTemplates = [];
    let sbSkillsCatalog = [];
    let sbStages = [];
    let qsStages = [];
    let sbEstTimer = null;
    let sbDragStageIdx = null;
    let sbDragNodeRef = null; // { ctxKey, stageIdx, nodeIdx }
    const sbAdvancedOpenIds = new Set();

    function _sbUid(prefix) {
      return prefix + '_' + Math.random().toString(36).slice(2, 8);
    }

    function _fallbackModelCaps(modelId) {
      const m = String(modelId || '').toLowerCase();
      if (m.startsWith('gemma-')) {
        return {
          id: modelId, family: 'gemma-4', supported_thinking_levels: [], default_thinking_level: 'NONE',
          default_output_tokens: 8192, max_output_tokens: 8192, supports_long_decode: false,
          sampling_policy: 'configurable', supports_sampling: true, default_temperature: 0.2,
          supports_search_grounding: false, supports_url_context: false, supports_code_execution: false,
          supports_media_resolution: false, supports_service_tier: false, supports_structured_output: true,
        };
      }
      if (m.includes('gemini-4') || m.includes('neon') || m.includes('carbon') || m.includes('argon') || m.includes('hydrogen')) {
        const isNeonOrH = m.includes('neon') || m.includes('hydrogen');
        return {
          id: modelId, family: 'gemini-4',
          supported_thinking_levels: isNeonOrH ? ['LOW', 'MEDIUM', 'HIGH', 'XHIGH'] : ['LOW', 'MEDIUM', 'HIGH'],
          default_thinking_level: isNeonOrH ? 'HIGH' : 'MEDIUM',
          default_output_tokens: 65536, max_output_tokens: 1048576, supports_long_decode: true,
          sampling_policy: 'deprecated_omit', supports_sampling: false, default_temperature: null,
          supports_search_grounding: true, supports_url_context: true, supports_code_execution: true,
          supports_media_resolution: true, supports_service_tier: true, supports_structured_output: true,
        };
      }
      if (m.includes('2.5')) {
        return {
          id: modelId, family: 'gemini-2.5', supported_thinking_levels: ['MINIMAL', 'LOW', 'MEDIUM', 'HIGH'],
          default_thinking_level: 'HIGH', default_output_tokens: 65536, max_output_tokens: 65536,
          supports_long_decode: false, sampling_policy: 'configurable', supports_sampling: true, default_temperature: 0.2,
          supports_search_grounding: true, supports_url_context: false, supports_code_execution: true,
          supports_media_resolution: true, supports_service_tier: false, supports_structured_output: true,
        };
      }
      if (m.includes('3.1-pro') || m.includes('3.1-flash-lite') || m.includes('3.5-flash') && !m.includes('3.5-flash-lite')) {
        const isLite = m.includes('flash-lite');
        return {
          id: modelId, family: 'gemini-3',
          supported_thinking_levels: isLite ? ['MINIMAL', 'LOW', 'MEDIUM', 'HIGH'] : ['LOW', 'MEDIUM', 'HIGH'],
          default_thinking_level: isLite ? 'MINIMAL' : 'HIGH',
          default_output_tokens: 65536, max_output_tokens: 65536, supports_long_decode: false,
          sampling_policy: 'default_recommended', supports_sampling: true, default_temperature: 1.0,
          supports_search_grounding: true, supports_url_context: true, supports_code_execution: true,
          supports_media_resolution: true, supports_service_tier: true, supports_structured_output: true,
        };
      }
      const hasMinimal = m.includes('3.6') || m.includes('3.5-flash-lite');
      return {
        id: modelId, family: 'gemini-3',
        supported_thinking_levels: hasMinimal ? ['MINIMAL', 'LOW', 'MEDIUM', 'HIGH'] : ['LOW', 'MEDIUM', 'HIGH'],
        default_thinking_level: m.includes('flash-lite') ? 'MINIMAL' : 'MEDIUM',
        default_output_tokens: 65536, max_output_tokens: 65536, supports_long_decode: false,
        sampling_policy: 'deprecated_omit', supports_sampling: false, default_temperature: null,
        supports_search_grounding: true, supports_url_context: true, supports_code_execution: true,
        supports_media_resolution: true, supports_service_tier: true, supports_structured_output: true,
      };
    }

    function getModelCapabilities(modelId) {
      if (modelId && sbModelCaps[modelId]) return sbModelCaps[modelId];
      const m = sbModels.find(x => x.id === modelId);
      if (m && Array.isArray(m.supported_thinking_levels)) return m;
      return _fallbackModelCaps(modelId);
    }
    window.getModelCapabilities = getModelCapabilities;

    function _sbDefaultModel() {
      if (!sbModels.length) return 'gemini-3.8-flash';
      const preferred = ['gemini-3.8-flash', 'gemini-4-hydrogen', 'gemini-4-neon', 'gemini-3.5-flash-lite'];
      for (const p of preferred) {
        if (sbModels.some(m => m.id === p)) return p;
      }
      return sbModels[0].id;
    }

    function _applySdkDefaultsToNode(nd, modelId, forceReset = false) {
      const m = modelId || nd.model || _sbDefaultModel();
      nd.model = m;
      const cap = getModelCapabilities(m);
      const levels = Array.isArray(cap.supported_thinking_levels) ? cap.supported_thinking_levels : [];

      if (!levels.length) {
        nd.thinking_level = 'NONE';
      } else if (forceReset || !nd.thinking_level || nd.thinking_level === 'NONE' || !levels.includes(nd.thinking_level)) {
        nd.thinking_level = cap.default_thinking_level || levels[levels.length - 1];
      }

      if (forceReset || !nd.max_output_tokens || nd.max_output_tokens > cap.max_output_tokens) {
        nd.max_output_tokens = cap.default_output_tokens || 65536;
      }

      if (!cap.supports_search_grounding) nd.enable_search = false;
      if (!cap.supports_url_context) nd.enable_url_context = false;
      if (!cap.supports_code_execution) nd.enable_code_execution = false;

      if (!cap.supports_sampling) {
        nd.temperature = null;
        nd.top_p = null;
        nd.top_k = null;
        nd.presence_penalty = null;
        nd.frequency_penalty = null;
      } else if (forceReset || nd.temperature === undefined || nd.temperature === null) {
        nd.temperature = cap.default_temperature !== undefined && cap.default_temperature !== null ? cap.default_temperature : 1.0;
        if (cap.family === 'gemini-2.5' && nd.enable_search && nd.temperature <= 0.2) {
          nd.temperature = 1.0;
        }
      }

      if (forceReset || !nd.media_resolution) nd.media_resolution = 'MEDIA_RESOLUTION_UNSPECIFIED';
      if (forceReset || !nd.response_mime_type) nd.response_mime_type = 'text/plain';
      if (forceReset || !nd.service_tier) nd.service_tier = 'STANDARD';
      if (forceReset || nd.automatic_continuation === undefined) {
        nd.automatic_continuation = (cap.supports_long_decode && nd.max_output_tokens > 65536) ? true : null;
      }
      if (forceReset || nd.include_thoughts === undefined) nd.include_thoughts = true;
      if (forceReset) {
        nd.top_p = null;
        nd.top_k = null;
        nd.seed = null;
        nd.presence_penalty = null;
        nd.frequency_penalty = null;
        nd.stop_sequences = '';
      }
      return nd;
    }

    function _sbCreateDefaultNode(name = 'Agent', instruction = '', mcpServers = [], overrides = {}) {
      const instr = instruction || 'Analyze the goal and attached context and deliver a structured, verified response.';
      const model = overrides.model || _sbDefaultModel();
      const nd = {
        id: _sbUid('node'),
        name,
        model,
        thinking_level: overrides.thinking_level || '',
        goal: instr,
        instruction: instr,
        skill_id: overrides.skill_id || '',
        skill_name: overrides.skill_name || '',
        skill_prompt: overrides.skill_prompt || '',
        enable_search: Boolean(overrides.enable_search),
        enable_url_context: Boolean(overrides.enable_url_context),
        enable_code_execution: Boolean(overrides.enable_code_execution),
        mcp_servers: Array.isArray(mcpServers) ? [...mcpServers] : [],
        input_mode: overrides.input_mode || 'previous_stage',
        max_output_tokens: overrides.max_output_tokens || null,
        temperature: overrides.temperature !== undefined ? overrides.temperature : null,
        top_p: overrides.top_p ?? null,
        top_k: overrides.top_k ?? null,
        seed: overrides.seed ?? null,
        presence_penalty: overrides.presence_penalty ?? null,
        frequency_penalty: overrides.frequency_penalty ?? null,
        stop_sequences: overrides.stop_sequences || '',
        media_resolution: overrides.media_resolution || 'MEDIA_RESOLUTION_UNSPECIFIED',
        response_mime_type: overrides.response_mime_type || 'text/plain',
        service_tier: overrides.service_tier || 'STANDARD',
        automatic_continuation: overrides.automatic_continuation !== undefined ? overrides.automatic_continuation : undefined,
        include_thoughts: overrides.include_thoughts !== undefined ? Boolean(overrides.include_thoughts) : true,
      };
      return _applySdkDefaultsToNode(nd, model, !overrides.thinking_level && !overrides.max_output_tokens);
    }

    function _scNormalizeStageList(rawStages) {
      return (Array.isArray(rawStages) ? rawStages : []).map((st, sIdx) => {
        const nodes = (Array.isArray(st.nodes) ? st.nodes : []).map((nd, nIdx) => {
          const copyNd = JSON.parse(JSON.stringify(nd || {}));
          copyNd.id = copyNd.id || _sbUid('node');
          copyNd.name = copyNd.name || `Agent ${sIdx + 1}.${nIdx + 1}`;
          copyNd.goal = copyNd.goal || copyNd.instruction || '';
          copyNd.instruction = copyNd.goal;
          copyNd.mcp_servers = Array.isArray(copyNd.mcp_servers) ? copyNd.mcp_servers : [];
          copyNd.enable_search = Boolean(copyNd.enable_search);
          copyNd.enable_url_context = Boolean(copyNd.enable_url_context);
          copyNd.enable_code_execution = Boolean(copyNd.enable_code_execution);
          copyNd.input_mode = copyNd.input_mode || (sIdx === 0 ? 'goal_only' : 'previous_stage');
          if (Array.isArray(copyNd.stop_sequences)) copyNd.stop_sequences = copyNd.stop_sequences.join(', ');
          return _applySdkDefaultsToNode(copyNd, copyNd.model || _sbDefaultModel(), false);
        });
        return {
          id: st.id || _sbUid('stage'),
          name: st.name || `Stage ${sIdx + 1}`,
          execution: (st.execution === 'parallel' && nodes.length > 1) ? 'parallel' : 'sequential',
          nodes,
        };
      }).filter(st => st.nodes.length > 0);
    }

    function _scCtx(ctxKey) {
      if (ctxKey === 'quick') {
        return {
          key: 'quick',
          stages: qsStages,
          containerId: 'qs-agents-container',
          onChanged: () => {
            renderQuickSwarmAgents();
          },
          allowMultiStage: true,
          allowDrag: false,
        };
      }
      return {
        key: 'builder',
        stages: sbStages,
        containerId: 'sb-stages-container',
        onChanged: () => {
          renderSwarmBuilderStages();
          scheduleSwarmCacheEstimate();
        },
        allowMultiStage: true,
        allowDrag: true,
      };
    }

    function _sbEnsureInitialStages() {
      if (sbStages.length) return;
      const m = _sbDefaultModel();
      sbStages = [
        {
          id: _sbUid('stage'),
          name: 'Stage 1: Architect',
          execution: 'sequential',
          nodes: [
            _sbCreateDefaultNode('Architect', 'Analyze the goal and attached context files. Propose a concrete architecture and execution plan.', [], { model: m, input_mode: 'goal_only' }),
          ],
        },
        {
          id: _sbUid('stage'),
          name: 'Stage 2: Implementer',
          execution: 'sequential',
          nodes: [
            _sbCreateDefaultNode('Implementer', 'Implement the proposed solution cleanly based on Stage 1.', [], { model: m, input_mode: 'previous_stage' }),
          ],
        },
        {
          id: _sbUid('stage'),
          name: 'Stage 3: Auditor',
          execution: 'sequential',
          nodes: [
            _sbCreateDefaultNode('Auditor', 'Audit all previous outputs for bugs, edge cases, and regressions, and synthesize the final deliverable.', [], { model: m, input_mode: 'all_previous' }),
          ],
        },
      ];
    }

    async function initSwarmBuilder(force = false) {
      if (sbInitialized && !force) {
        renderSwarmBuilderStages();
        scheduleSwarmCacheEstimate();
        return;
      }
      sbInitialized = true;
      await Promise.all([
        refreshBuilderModels(),
        refreshBuilderMcpServers(false),
        loadSwarmBuilderTemplates(),
      ]);
      _sbEnsureInitialStages();
      renderSwarmBuilderStages();
      runSwarmCacheEstimate();
    }

    async function refreshBuilderModels() {
      try {
        const [modelsRes, capsRes] = await Promise.all([
          fetch('/v1/models', { cache: 'no-store' }),
          fetch('/api/models/capabilities', { cache: 'no-store' }).catch(() => null),
        ]);
        if (modelsRes.ok) {
          const data = await modelsRes.json();
          if (Array.isArray(data.data) && data.data.length) {
            sbModels = data.data;
          }
        }
        if (capsRes && capsRes.ok) {
          const capsData = await capsRes.json();
          if (capsData && typeof capsData.capabilities === 'object') {
            sbModelCaps = capsData.capabilities;
            window._modelCapabilities = sbModelCaps;
          }
        }
      } catch (e) {
        console.warn('Builder model catalog fetch error:', e);
      }
      const eng = latestStateData?.billing?.active_engine || 'vertex';
      const engText = eng === 'studio' ? 'STUDIO FREE' : 'VERTEX AI';
      const engCls = eng === 'studio'
        ? 'px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/15 text-emerald-400 font-bold'
        : 'px-2 py-0.5 rounded-full text-[10px] font-mono bg-indigo-500/10 text-indigo-500 font-bold';
      ['sb-active-engine-badge', 'qs-active-engine-badge'].forEach(bid => {
        const el = document.getElementById(bid);
        if (el) {
          el.innerText = engText;
          el.className = engCls;
        }
      });
      if (sbStages.length) {
        renderSwarmBuilderStages();
        scheduleSwarmCacheEstimate();
      }
      if (!document.getElementById('v2-quick-swarm-modal')?.classList.contains('hidden')) {
        renderQuickSwarmAgents();
      }
    }
    window.refreshBuilderModels = refreshBuilderModels;

    async function refreshBuilderMcpServers(probeLive = false) {
      const btn = document.getElementById('sb-mcp-refresh-btn');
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
          sbMcpServers = Array.isArray(data.servers) ? data.servers : [];
          renderBuilderMcpServersList();
          if (sbStages.length) {
            renderSwarmBuilderStages();
            scheduleSwarmCacheEstimate();
          }
          if (!document.getElementById('v2-quick-swarm-modal')?.classList.contains('hidden')) {
            renderQuickSwarmAgents();
          }
          if (probeLive && typeof showV2Toast === 'function') {
            showV2Toast(`Refreshed ${sbMcpServers.length} MCP server(s) on this machine.`, 'info');
          }
        }
      } catch (e) {
        console.warn('MCP server discovery error:', e);
      } finally {
        if (btn && probeLive) {
          btn.disabled = false;
          btn.innerHTML = '<i class="fa-solid fa-rotate mr-1"></i> Refresh Tools';
        }
      }
    }

    async function probeSingleMcpServer(serverId) {
      try {
        if (typeof showV2Toast === 'function') {
          showV2Toast(`Probing MCP tools for ${serverId}...`, 'info');
        }
        const res = await fetch('/api/mcp/refresh', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ server_id: serverId }),
        });
        if (res.ok) {
          const data = await res.json();
          if (Array.isArray(data.servers)) sbMcpServers = data.servers;
          renderBuilderMcpServersList();
          renderSwarmBuilderStages();
          scheduleSwarmCacheEstimate();
          if (!document.getElementById('v2-quick-swarm-modal')?.classList.contains('hidden')) {
            renderQuickSwarmAgents();
          }
          if (typeof showV2Toast === 'function') {
            if (data.success) {
              showV2Toast(`${serverId}: ${data.tool_count || 0} tools discovered.`, 'info');
            } else {
              showV2Toast(`${serverId} probe failed: ${data.error || 'Unknown error'}`, 'error');
            }
          }
        }
      } catch (e) {
        if (typeof showV2Toast === 'function') showV2Toast(`MCP probe error: ${e.message}`, 'error');
      }
    }

    function renderBuilderMcpServersList() {
      const box = document.getElementById('sb-mcp-servers-list');
      if (!box) return;
      if (!sbMcpServers.length) {
        box.innerHTML = '<div class="txt-muted italic text-[11px]">No MCP servers detected on this machine.</div>';
        return;
      }
      box.innerHTML = sbMcpServers.map(srv => {
        const isHttp = srv.transport === 'streamable_http' || srv.transport === 'sse';
        const trLabel = srv.transport === 'sse' ? 'SSE' : (isHttp ? 'HTTP' : 'STDIO');
        const trBadge = isHttp
          ? `<span class="px-1.5 py-0.2 rounded bg-teal-500/15 text-teal-500 font-mono text-[9px]">${trLabel}</span>`
          : '<span class="px-1.5 py-0.2 rounded bg-indigo-500/15 text-indigo-500 font-mono text-[9px]">STDIO</span>';
        const customBadge = srv.is_custom
          ? '<span class="px-1.5 py-0.2 rounded bg-emerald-500/15 text-emerald-500 font-mono text-[9px]">CUSTOM</span>'
          : '';
        const selfWarn = srv.self_bridge
          ? '<span class="px-1.5 py-0.2 rounded bg-amber-500/15 text-amber-500 font-mono text-[9px]" title="Self-bridge">SELF</span>'
          : '';
        const tools = Array.isArray(srv.tools) ? srv.tools : [];
        const toolNames = tools.slice(0, 10).map(t => escapeHtml(t.name)).join(', ') + (tools.length > 10 ? ` (+${tools.length - 10} more)` : '');
        const errHint = srv.probe_error ? `<div class="text-[10px] text-rose-400 truncate" title="${escapeHtml(srv.probe_error)}">⚠ ${escapeHtml(srv.probe_error)}</div>` : '';
        return `
          <details class="rounded-xl border brd-soft bg-muted/40 px-2.5 py-1.5">
            <summary class="cursor-pointer flex items-center justify-between gap-1.5 select-none">
              <div class="flex items-center gap-1.5 min-w-0">
                <span class="font-bold txt-main truncate">${escapeHtml(srv.id)}</span>
                ${trBadge}${customBadge}${selfWarn}
              </div>
              <div class="flex items-center gap-1.5 flex-shrink-0">
                <span class="text-[10px] font-mono txt-muted">${tools.length} tools</span>
                <button type="button" onclick="event.preventDefault(); event.stopPropagation(); probeSingleMcpServer(${escapeHtml(JSON.stringify(srv.id))})" class="px-1.5 py-0.5 rounded bg-muted border brd-soft text-[9px] txt-sec hover:txt-main cursor-pointer" title="Probe tools from this MCP server">Probe</button>
              </div>
            </summary>
            <div class="mt-1.5 pt-1.5 border-t brd-soft text-[10px] txt-sec space-y-1">
              <div>${escapeHtml(srv.description || '')}</div>
              <div class="font-mono txt-muted">Sources: ${escapeHtml((srv.sources || []).join(', '))}</div>
              ${tools.length ? `<div class="font-mono text-teal-500 break-words">Tools: ${toolNames}</div>` : '<div class="italic txt-muted">Tools not probed yet — click Probe.</div>'}
              ${errHint}
            </div>
          </details>
        `;
      }).join('');
    }

    // -----------------------------------------------------------------------
    // Custom MCP servers manager modal (DPAPI secrets + CRUD + JSON import)
    // -----------------------------------------------------------------------
    let _mcpMgrEditingId = '';

    async function openCustomMcpManagerModal() {
      const modal = document.getElementById('v2-mcp-manager-modal');
      if (!modal) return;
      modal.classList.remove('hidden');
      await refreshBuilderMcpServers(false);
      mcpMgrRenderList();
      mcpMgrNewServer();
    }

    function closeCustomMcpManagerModal() {
      document.getElementById('v2-mcp-manager-modal')?.classList.add('hidden');
    }

    function mcpMgrToggleImport() {
      document.getElementById('mcp-mgr-import-box')?.classList.toggle('hidden');
    }

    function mcpMgrSyncFields() {
      const tr = document.getElementById('mcp-mgr-transport')?.value || 'streamable_http';
      const isHttp = tr === 'streamable_http' || tr === 'sse';
      document.getElementById('mcp-mgr-http-fields')?.classList.toggle('hidden', !isHttp);
      document.getElementById('mcp-mgr-stdio-fields')?.classList.toggle('hidden', isHttp);
      const authMode = document.getElementById('mcp-mgr-auth-mode')?.value || 'none';
      document.getElementById('mcp-mgr-apikey-hdr-wrap')?.classList.toggle('hidden', authMode !== 'api_key_header');
      document.getElementById('mcp-mgr-secret-wrap')?.classList.toggle('hidden', !(authMode === 'bearer' || authMode === 'api_key_header'));
      document.getElementById('mcp-mgr-custom-hdrs-wrap')?.classList.toggle('hidden', authMode !== 'custom_headers');
    }

    function mcpMgrRenderList() {
      const listEl = document.getElementById('mcp-mgr-list');
      if (!listEl) return;
      if (!sbMcpServers.length) {
        listEl.innerHTML = '<div class="text-[11px] txt-muted italic p-2">No MCP servers configured.</div>';
        return;
      }
      listEl.innerHTML = sbMcpServers.map(srv => {
        const sel = _mcpMgrEditingId === srv.id ? 'border-teal-500/60 bg-teal-500/10' : 'brd-soft bg-muted/40';
        const tr = srv.transport === 'sse' ? 'SSE' : (srv.transport === 'stdio' ? 'STDIO' : 'HTTP');
        const srcTag = srv.is_custom ? '<span class="text-[9px] text-emerald-500 font-mono">custom</span>' : `<span class="text-[9px] txt-muted font-mono">${escapeHtml((srv.sources || [])[0] || '')}</span>`;
        const authMode = srv.auth_summary?.mode || 'none';
        const authTag = authMode !== 'none' ? `<span class="text-[9px] text-amber-500 font-mono">${escapeHtml(authMode)}</span>` : '';
        return `
          <button type="button" onclick="mcpMgrSelectServer(${escapeHtml(JSON.stringify(srv.id))})" class="w-full text-left rounded-xl border ${sel} px-3 py-2 hover:bg-muted/70 cursor-pointer space-y-0.5">
            <div class="flex items-center justify-between gap-2">
              <span class="text-xs font-bold txt-main truncate">${escapeHtml(srv.name || srv.id)}</span>
              <span class="text-[9px] font-mono txt-muted flex-shrink-0">${tr} · ${srv.tool_count || 0}</span>
            </div>
            <div class="flex items-center gap-2">${srcTag}${authTag}${srv.enabled === false ? '<span class="text-[9px] text-rose-400 font-mono">disabled</span>' : ''}</div>
          </button>
        `;
      }).join('');
    }

    function mcpMgrNewServer() {
      _mcpMgrEditingId = '';
      document.getElementById('mcp-mgr-form-title').textContent = 'Add custom server';
      document.getElementById('mcp-mgr-id').value = '';
      document.getElementById('mcp-mgr-id').disabled = false;
      document.getElementById('mcp-mgr-name').value = '';
      document.getElementById('mcp-mgr-desc').value = '';
      document.getElementById('mcp-mgr-transport').value = 'streamable_http';
      document.getElementById('mcp-mgr-perm').value = 'global';
      document.getElementById('mcp-mgr-timeout').value = '25';
      document.getElementById('mcp-mgr-enabled').checked = true;
      document.getElementById('mcp-mgr-url').value = '';
      document.getElementById('mcp-mgr-auth-mode').value = 'none';
      document.getElementById('mcp-mgr-auth-header-name').value = 'X-API-Key';
      document.getElementById('mcp-mgr-auth-secret').value = '';
      document.getElementById('mcp-mgr-secret-hint').textContent = '';
      document.getElementById('mcp-mgr-custom-hdrs').value = '';
      document.getElementById('mcp-mgr-cmd').value = '';
      document.getElementById('mcp-mgr-args').value = '';
      document.getElementById('mcp-mgr-secret-env').value = '';
      document.getElementById('mcp-mgr-allowlist').value = '';
      document.getElementById('mcp-mgr-denylist').value = '';
      document.getElementById('mcp-mgr-delete-btn')?.classList.add('hidden');
      document.getElementById('mcp-mgr-status').textContent = '';
      mcpMgrSyncFields();
      mcpMgrRenderList();
    }

    function mcpMgrSelectServer(serverId) {
      const srv = sbMcpServers.find(s => s.id === serverId);
      if (!srv) return;
      _mcpMgrEditingId = srv.id;
      document.getElementById('mcp-mgr-form-title').textContent = srv.is_custom ? `Edit custom server: ${srv.id}` : `View server: ${srv.id} (read-only source)`;
      document.getElementById('mcp-mgr-id').value = srv.id || '';
      document.getElementById('mcp-mgr-id').disabled = !srv.is_custom ? false : true;
      document.getElementById('mcp-mgr-name').value = srv.name || srv.id || '';
      document.getElementById('mcp-mgr-desc').value = srv.description || '';
      document.getElementById('mcp-mgr-transport').value = srv.transport || 'streamable_http';
      document.getElementById('mcp-mgr-perm').value = srv.permission_mode || 'global';
      document.getElementById('mcp-mgr-timeout').value = String(srv.timeout_sec || 25);
      document.getElementById('mcp-mgr-enabled').checked = srv.enabled !== false;
      document.getElementById('mcp-mgr-url').value = srv.url || '';
      const asum = srv.auth_summary || {};
      document.getElementById('mcp-mgr-auth-mode').value = asum.mode || 'none';
      document.getElementById('mcp-mgr-auth-header-name').value = asum.header_name || 'X-API-Key';
      document.getElementById('mcp-mgr-auth-secret').value = '';
      const hint = asum.mode === 'bearer' && asum.has_bearer ? `stored (${asum.bearer_hint})` : (asum.mode === 'api_key_header' && asum.has_api_key ? `stored (${asum.api_key_hint})` : '');
      document.getElementById('mcp-mgr-secret-hint').textContent = hint;
      document.getElementById('mcp-mgr-custom-hdrs').value = '';
      document.getElementById('mcp-mgr-cmd').value = srv.command || '';
      document.getElementById('mcp-mgr-args').value = (srv.args || []).join('\n');
      document.getElementById('mcp-mgr-secret-env').value = '';
      document.getElementById('mcp-mgr-allowlist').value = (srv.tool_allowlist || []).join(', ');
      document.getElementById('mcp-mgr-denylist').value = (srv.tool_denylist || []).join(', ');
      document.getElementById('mcp-mgr-delete-btn')?.classList.toggle('hidden', !srv.is_custom);
      document.getElementById('mcp-mgr-status').textContent = srv.probe_error ? `Last error: ${srv.probe_error}` : `${srv.tool_count || 0} tool(s) cached`;
      mcpMgrSyncFields();
      mcpMgrRenderList();
    }

    async function mcpMgrSaveCurrent() {
      const statusEl = document.getElementById('mcp-mgr-status');
      const sid = document.getElementById('mcp-mgr-id').value.trim();
      const tr = document.getElementById('mcp-mgr-transport').value;
      const authMode = document.getElementById('mcp-mgr-auth-mode').value;
      const secretVal = document.getElementById('mcp-mgr-auth-secret').value.trim();
      const authPayload = { mode: authMode, header_name: document.getElementById('mcp-mgr-auth-header-name').value.trim() || 'X-API-Key' };
      if (authMode === 'bearer' && secretVal) authPayload.bearer_token = secretVal;
      if (authMode === 'api_key_header' && secretVal) authPayload.api_key = secretVal;
      if (authMode === 'custom_headers') {
        const rawHdr = document.getElementById('mcp-mgr-custom-hdrs').value.trim();
        if (rawHdr) {
          try { authPayload.secret_headers = JSON.parse(rawHdr); } catch (e) { statusEl.textContent = `Invalid headers JSON: ${e.message}`; return; }
        }
      }
      let secretEnv = {};
      const rawEnv = document.getElementById('mcp-mgr-secret-env').value.trim();
      if (rawEnv) {
        try { secretEnv = JSON.parse(rawEnv); } catch (e) { statusEl.textContent = `Invalid secret env JSON: ${e.message}`; return; }
      }
      const splitList = (v) => v.split(',').map(s => s.trim()).filter(Boolean);
      const body = {
        id: sid,
        name: document.getElementById('mcp-mgr-name').value.trim() || sid,
        description: document.getElementById('mcp-mgr-desc').value.trim(),
        transport: tr,
        permission_mode: document.getElementById('mcp-mgr-perm').value,
        timeout_sec: Number(document.getElementById('mcp-mgr-timeout').value) || 25,
        enabled: Boolean(document.getElementById('mcp-mgr-enabled').checked),
        url: document.getElementById('mcp-mgr-url').value.trim(),
        command: document.getElementById('mcp-mgr-cmd').value.trim(),
        args: document.getElementById('mcp-mgr-args').value.split('\n').map(s => s.trim()).filter(Boolean),
        auth: authPayload,
        secret_env: secretEnv,
        tool_allowlist: splitList(document.getElementById('mcp-mgr-allowlist').value),
        tool_denylist: splitList(document.getElementById('mcp-mgr-denylist').value),
      };
      statusEl.textContent = 'Saving...';
      try {
        const res = await fetch('/api/mcp/servers', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        const data = await res.json();
        if (Array.isArray(data.servers)) sbMcpServers = data.servers;
        if (!res.ok || !data.success) {
          statusEl.textContent = `Error: ${data.error || res.status}`;
          return;
        }
        statusEl.textContent = 'Saved (secrets encrypted with DPAPI).';
        renderBuilderMcpServersList();
        if (typeof refreshConsoleMcpServers === 'function') refreshConsoleMcpServers(false);
        mcpMgrSelectServer(sid);
      } catch (e) {
        statusEl.textContent = `Error: ${e.message}`;
      }
    }

    async function mcpMgrDeleteCurrent() {
      if (!_mcpMgrEditingId) return;
      if (!window.confirm(`Delete custom MCP server "${_mcpMgrEditingId}" and its stored secrets?`)) return;
      const statusEl = document.getElementById('mcp-mgr-status');
      try {
        const res = await fetch('/api/mcp/servers/delete', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ server_id: _mcpMgrEditingId }) });
        const data = await res.json();
        if (Array.isArray(data.servers)) sbMcpServers = data.servers;
        if (!res.ok || !data.success) { statusEl.textContent = `Error: ${data.error || res.status}`; return; }
        renderBuilderMcpServersList();
        if (typeof refreshConsoleMcpServers === 'function') refreshConsoleMcpServers(false);
        mcpMgrNewServer();
        statusEl.textContent = 'Deleted.';
      } catch (e) {
        statusEl.textContent = `Error: ${e.message}`;
      }
    }

    async function mcpMgrTestCurrent() {
      const sid = document.getElementById('mcp-mgr-id').value.trim() || _mcpMgrEditingId;
      const statusEl = document.getElementById('mcp-mgr-status');
      if (!sid) { statusEl.textContent = 'Save the server first before testing.'; return; }
      statusEl.textContent = `Testing ${sid}...`;
      try {
        const res = await fetch('/api/mcp/test', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ server_id: sid }) });
        const data = await res.json();
        if (Array.isArray(data.servers)) sbMcpServers = data.servers;
        renderBuilderMcpServersList();
        mcpMgrRenderList();
        statusEl.textContent = data.success ? `Connected (${data.tool_count || 0} tools, ${data.elapsed_ms || 0} ms)` : `Failed: ${data.error || res.status}`;
      } catch (e) {
        statusEl.textContent = `Test error: ${e.message}`;
      }
    }

    async function mcpMgrRunImport() {
      const raw = document.getElementById('mcp-mgr-import-json').value.trim();
      const statusEl = document.getElementById('mcp-mgr-status');
      let parsed;
      try { parsed = JSON.parse(raw); } catch (e) { statusEl.textContent = `Invalid JSON: ${e.message}`; return; }
      try {
        const res = await fetch('/api/mcp/import', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(parsed) });
        const data = await res.json();
        if (Array.isArray(data.servers)) sbMcpServers = data.servers;
        renderBuilderMcpServersList();
        mcpMgrRenderList();
        if (data.imported?.length) {
          document.getElementById('mcp-mgr-import-box')?.classList.add('hidden');
          statusEl.textContent = `Imported: ${data.imported.join(', ')}`;
        } else {
          statusEl.textContent = `Import error: ${JSON.stringify(data.errors || data.error)}`;
        }
      } catch (e) {
        statusEl.textContent = `Import failed: ${e.message}`;
      }
    }

    const BUILTIN_SWARM_TEMPLATE_IDS = new Set([
      'tpl-3-model-cached-chain',
      'tpl-parallel-dual-judge',
      'tpl-mcp-learn-grounded',
      'tpl-coding-v2',
      'tpl-debate-v2',
      'tpl-ensemble-audit',
      'tpl-pa-yaml-audit',
    ]);

    function _renderTemplateSelectOptions(selEl, placeholderText) {
      if (!selEl) return;
      const builtin = sbTemplates.filter(t => BUILTIN_SWARM_TEMPLATE_IDS.has(t.id));
      const saved = sbTemplates.filter(t => !BUILTIN_SWARM_TEMPLATE_IDS.has(t.id));
      let html = `<option value="">${escapeHtml(placeholderText)}</option>`;
      if (builtin.length) {
        html += '<optgroup label="Built-in Templates">' +
          builtin.map(t => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}</option>`).join('') +
          '</optgroup>';
      }
      if (saved.length) {
        html += '<optgroup label="Saved Templates">' +
          saved.map(t => `<option value="${escapeHtml(t.id)}">${escapeHtml(t.name)}</option>`).join('') +
          '</optgroup>';
      }
      selEl.innerHTML = html;
    }

    async function loadSwarmBuilderTemplates() {
      try {
        const res = await fetch('/api/swarm/builder/templates', { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();
        sbTemplates = Array.isArray(data.templates) ? data.templates : [];
        _renderTemplateSelectOptions(document.getElementById('sb-template-select'), 'Load saved template...');
        _renderTemplateSelectOptions(document.getElementById('qs-template-select'), 'Load template (incl. built-in)...');
      } catch (e) {}
    }

    function loadSwarmBuilderTemplate(tplId) {
      if (!tplId) return;
      const tpl = sbTemplates.find(t => t.id === tplId);
      if (!tpl) return;
      sbStages = _scNormalizeStageList(tpl.stages || []);
      const titleEl = document.getElementById('sb-workflow-title');
      if (titleEl && tpl.name) titleEl.value = tpl.name;
      if (sbModels.length) {
        const avail = new Set(sbModels.map(m => m.id));
        const fallback = _sbDefaultModel();
        sbStages.forEach(st => (st.nodes || []).forEach(nd => {
          if (!avail.has(nd.model)) _applySdkDefaultsToNode(nd, fallback, true);
        }));
      }
      renderSwarmBuilderStages();
      runSwarmCacheEstimate();
      if (typeof showV2Toast === 'function') showV2Toast(`Loaded template: ${tpl.name}`, 'info');
    }

    async function openSwarmBuilderWithPreset(tplId) {
      await toggleSwarmBuilderPanel(true);
      await initSwarmBuilder();
      loadSwarmBuilderTemplate(tplId);
    }

    async function saveCurrentSwarmTemplate() {
      const title = (document.getElementById('sb-workflow-title')?.value || '').trim();
      const name = prompt('Template name:', title || 'My Custom Swarm');
      if (!name || !name.trim()) return;
      try {
        const res = await fetch('/api/swarm/builder/templates', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: name.trim(),
            description: 'Saved from Custom Swarm Builder',
            stages: _serializeStagesForRun(sbStages),
          }),
        });
        const d = await res.json();
        if (d.success) {
          await loadSwarmBuilderTemplates();
          if (typeof loadConsoleSwarmTemplates === 'function') loadConsoleSwarmTemplates();
          if (typeof showV2Toast === 'function') showV2Toast(`Saved template "${name.trim()}".`, 'info');
        } else {
          alert('Save failed: ' + (d.error || 'Unknown error'));
        }
      } catch (e) {
        alert('Template save error: ' + e.message);
      }
    }

    async function toggleSwarmBuilderPanel(forceState) {
      const panel = document.getElementById('v2-swarm-builder-island');
      const chev = document.getElementById('v2-swarm-builder-chevron');
      if (!panel) return;
      sbOpen = (forceState !== undefined) ? !!forceState : panel.classList.contains('hidden');
      panel.classList.toggle('hidden', !sbOpen);
      if (chev) chev.className = sbOpen ? 'fa-solid fa-chevron-up text-[10px]' : 'fa-solid fa-chevron-down text-[10px]';
      if (sbOpen) {
        await initSwarmBuilder();
      }
    }

    // ---- Shared Stage & Node Mutation Helpers ----
    function scAddStage(ctxKey) {
      const ctx = _scCtx(ctxKey);
      const num = ctx.stages.length + 1;
      ctx.stages.push({
        id: _sbUid('stage'),
        name: `Stage ${num}`,
        execution: 'sequential',
        nodes: [_sbCreateDefaultNode(`Agent ${num}.1`, 'Build on the previous stage outputs and refine the deliverable.')],
      });
      ctx.onChanged();
    }

    function scRemoveStage(ctxKey, stageIdx) {
      const ctx = _scCtx(ctxKey);
      if (ctx.stages.length <= 1) {
        if (typeof showV2Toast === 'function') showV2Toast('Pipeline must have at least one stage.', 'info');
        return;
      }
      ctx.stages.splice(stageIdx, 1);
      ctx.onChanged();
    }

    function scMoveStage(ctxKey, stageIdx, delta) {
      const ctx = _scCtx(ctxKey);
      const target = stageIdx + delta;
      if (target < 0 || target >= ctx.stages.length) return;
      const [item] = ctx.stages.splice(stageIdx, 1);
      ctx.stages.splice(target, 0, item);
      ctx.onChanged();
    }

    function scToggleStageExecution(ctxKey, stageIdx) {
      const ctx = _scCtx(ctxKey);
      const st = ctx.stages[stageIdx];
      if (!st) return;
      st.execution = st.execution === 'parallel' ? 'sequential' : 'parallel';
      ctx.onChanged();
    }

    function scAddParallelNode(ctxKey, stageIdx) {
      const ctx = _scCtx(ctxKey);
      const st = ctx.stages[stageIdx];
      if (!st) return;
      const idx = st.nodes.length + 1;
      st.nodes.push(_sbCreateDefaultNode(`Agent ${stageIdx + 1}.${idx}`));
      if (st.nodes.length > 1) st.execution = 'parallel';
      ctx.onChanged();
    }

    function scRemoveNode(ctxKey, stageIdx, nodeIdx) {
      const ctx = _scCtx(ctxKey);
      const st = ctx.stages[stageIdx];
      if (!st) return;
      if (st.nodes.length <= 1) {
        scRemoveStage(ctxKey, stageIdx);
        return;
      }
      st.nodes.splice(nodeIdx, 1);
      if (st.nodes.length === 1) st.execution = 'sequential';
      ctx.onChanged();
    }

    function scMoveNode(ctxKey, stageIdx, nodeIdx, delta) {
      const ctx = _scCtx(ctxKey);
      const st = ctx.stages[stageIdx];
      if (!st) return;
      const target = nodeIdx + delta;
      if (target < 0 || target >= st.nodes.length) return;
      const [item] = st.nodes.splice(nodeIdx, 1);
      st.nodes.splice(target, 0, item);
      ctx.onChanged();
    }

    function scUpdateNodeField(ctxKey, stageIdx, nodeIdx, field, value, rerender = false) {
      const ctx = _scCtx(ctxKey);
      const nd = ctx.stages[stageIdx]?.nodes?.[nodeIdx];
      if (!nd) return;
      if (field === 'model') {
        _applySdkDefaultsToNode(nd, value, true);
        rerender = true;
      } else if (field === 'enable_search') {
        nd.enable_search = Boolean(value);
        const cap = getModelCapabilities(nd.model);
        if (cap.family === 'gemini-2.5' && nd.enable_search && (nd.temperature === null || nd.temperature <= 0.2)) {
          nd.temperature = 1.0;
        }
        rerender = true;
      } else if (field === 'max_output_tokens_preset') {
        if (value === 'custom') {
          nd._custom_max_tok_ui = true;
          rerender = true;
        } else {
          nd._custom_max_tok_ui = false;
          const cap = getModelCapabilities(nd.model);
          nd.max_output_tokens = Math.max(1, Math.min(parseInt(value, 10) || cap.default_output_tokens, cap.max_output_tokens));
          if (cap.supports_long_decode) {
            nd.automatic_continuation = nd.max_output_tokens > 65536 ? true : null;
          }
          rerender = true;
        }
      } else if (field === 'automatic_continuation') {
        nd.automatic_continuation = value === 'auto' ? null : (value === 'true');
      } else {
        nd[field] = value;
      }

      if (rerender) {
        ctx.onChanged();
      } else if (ctxKey === 'builder') {
        scheduleSwarmCacheEstimate();
      }
    }

    function scResetNodeToSdkDefaults(ctxKey, stageIdx, nodeIdx) {
      const ctx = _scCtx(ctxKey);
      const nd = ctx.stages[stageIdx]?.nodes?.[nodeIdx];
      if (!nd) return;
      _applySdkDefaultsToNode(nd, nd.model, true);
      nd._custom_max_tok_ui = false;
      ctx.onChanged();
      if (typeof showV2Toast === 'function') {
        showV2Toast(`Reset ${nd.name} to official SDK & vendor best-practice defaults.`, 'info');
      }
    }

    function scToggleNodeMcp(ctxKey, stageIdx, nodeIdx, serverId) {
      const ctx = _scCtx(ctxKey);
      const nd = ctx.stages[stageIdx]?.nodes?.[nodeIdx];
      if (!nd) return;
      const list = Array.isArray(nd.mcp_servers) ? nd.mcp_servers : [];
      nd.mcp_servers = list.includes(serverId) ? list.filter(x => x !== serverId) : [...list, serverId];
      ctx.onChanged();
    }

    function scApplySkillToNode(ctxKey, stageIdx, nodeIdx, skillId) {
      const ctx = _scCtx(ctxKey);
      const nd = ctx.stages[stageIdx]?.nodes?.[nodeIdx];
      if (!nd) return;
      if (!skillId) {
        nd.skill_id = '';
        nd.skill_name = '';
        return;
      }
      const sk = sbSkillsCatalog.find(s => s.id === skillId);
      if (!sk) return;
      nd.skill_id = sk.id;
      nd.skill_name = sk.name;
      nd.skill_prompt = sk.content || '';
      ctx.onChanged();
    }

    async function scSaveNodeSkill(ctxKey, stageIdx, nodeIdx) {
      const ctx = _scCtx(ctxKey);
      const nd = ctx.stages[stageIdx]?.nodes?.[nodeIdx];
      if (!nd) return;
      const content = (nd.skill_prompt || '').trim();
      if (!content) {
        if (typeof showV2Toast === 'function') showV2Toast('Paste or write skill instructions first.', 'error');
        return;
      }
      const name = prompt('Save skill as:', nd.skill_name || nd.name || 'Custom Agent Skill');
      if (!name || !name.trim()) return;
      const res = await fetch('/api/skills/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: name.trim(), description: `Saved from ${nd.name}`, content }),
      });
      const d = await res.json();
      if (d.success && d.skill) {
        nd.skill_id = d.skill.id;
        nd.skill_name = d.skill.name;
        await loadSkillsCatalog(false);
        ctx.onChanged();
        if (typeof showV2Toast === 'function') showV2Toast(`Saved skill "${d.skill.name}" to Skills/.`);
      }
    }

    function scToggleAdvancedOpen(nodeId, isOpen) {
      if (!nodeId) return;
      if (isOpen) sbAdvancedOpenIds.add(nodeId);
      else sbAdvancedOpenIds.delete(nodeId);
    }

    // Legacy global wrappers for Swarm Builder HTML compatibility
    function addSwarmBuilderStage() { scAddStage('builder'); }
    function removeSwarmBuilderStage(stageIdx) { scRemoveStage('builder', stageIdx); }
    function moveSwarmBuilderStage(stageIdx, delta) { scMoveStage('builder', stageIdx, delta); }
    function toggleStageExecutionMode(stageIdx) { scToggleStageExecution('builder', stageIdx); }
    function addParallelNodeToStage(stageIdx) { scAddParallelNode('builder', stageIdx); }
    function removeNodeFromStage(stageIdx, nodeIdx) { scRemoveNode('builder', stageIdx, nodeIdx); }
    function updateBuilderNodeField(stageIdx, nodeIdx, field, value) { scUpdateNodeField('builder', stageIdx, nodeIdx, field, value); }
    function toggleBuilderNodeMcp(stageIdx, nodeIdx, serverId) { scToggleNodeMcp('builder', stageIdx, nodeIdx, serverId); }

    function onSbStageDragStart(ev, stageIdx) {
      sbDragStageIdx = stageIdx;
      sbDragNodeRef = null;
      ev.dataTransfer.effectAllowed = 'move';
      ev.dataTransfer.setData('text/plain', 'stage:' + stageIdx);
    }

    function onSbNodeDragStart(ev, ctxKey, stageIdx, nodeIdx) {
      ev.stopPropagation();
      sbDragNodeRef = { ctxKey, stageIdx, nodeIdx };
      sbDragStageIdx = null;
      ev.dataTransfer.effectAllowed = 'move';
      ev.dataTransfer.setData('text/plain', `node:${ctxKey}:${stageIdx}:${nodeIdx}`);
    }

    function onSbDropOnStage(ev, ctxKey, targetStageIdx) {
      ev.preventDefault();
      const ctx = _scCtx(ctxKey);
      if (sbDragStageIdx !== null && sbDragStageIdx !== targetStageIdx) {
        const [moved] = ctx.stages.splice(sbDragStageIdx, 1);
        ctx.stages.splice(targetStageIdx, 0, moved);
        sbDragStageIdx = null;
        ctx.onChanged();
        return;
      }
      if (sbDragNodeRef !== null && sbDragNodeRef.ctxKey === ctxKey) {
        const { stageIdx: srcS, nodeIdx: srcN } = sbDragNodeRef;
        sbDragNodeRef = null;
        const srcStage = ctx.stages[srcS];
        const dstStage = ctx.stages[targetStageIdx];
        if (!srcStage || !dstStage) return;
        const [movedNode] = srcStage.nodes.splice(srcN, 1);
        dstStage.nodes.push(movedNode);
        if (dstStage.nodes.length > 1) dstStage.execution = 'parallel';
        if (srcStage.nodes.length === 0) ctx.stages.splice(srcS, 1);
        else if (srcStage.nodes.length === 1) srcStage.execution = 'sequential';
        ctx.onChanged();
      }
    }

    function onSbDropOnNode(ev, ctxKey, targetStageIdx, targetNodeIdx) {
      ev.preventDefault();
      ev.stopPropagation();
      if (sbDragNodeRef === null || sbDragNodeRef.ctxKey !== ctxKey) return;
      const ctx = _scCtx(ctxKey);
      const { stageIdx: srcS, nodeIdx: srcN } = sbDragNodeRef;
      sbDragNodeRef = null;
      if (srcS === targetStageIdx && srcN === targetNodeIdx) return;
      const srcStage = ctx.stages[srcS];
      const dstStage = ctx.stages[targetStageIdx];
      if (!srcStage || !dstStage) return;
      const [movedNode] = srcStage.nodes.splice(srcN, 1);
      dstStage.nodes.splice(targetNodeIdx, 0, movedNode);
      if (dstStage.nodes.length > 1) dstStage.execution = 'parallel';
      if (srcStage.nodes.length === 0) ctx.stages.splice(srcS, 1);
      else if (srcStage.nodes.length === 1) srcStage.execution = 'sequential';
      ctx.onChanged();
    }

    function renderConfiguratorStages(ctxKey) {
      const ctx = _scCtx(ctxKey);
      const box = document.getElementById(ctx.containerId);
      if (!box) return;
      const stages = ctx.stages;
      const modelOpts = sbModels.length
        ? sbModels
        : [
            { id: 'gemini-3.8-flash', display_name: 'gemini-3.8-flash' },
            { id: 'gemini-4-hydrogen', display_name: 'gemini-4-hydrogen' },
            { id: 'gemini-4-neon', display_name: 'gemini-4-neon' },
            { id: 'gemini-4-carbon', display_name: 'gemini-4-carbon' },
            { id: 'gemini-4-argon', display_name: 'gemini-4-argon' },
          ];
      const mcpSelectable = sbMcpServers.filter(s => s.enabled !== false && !s.self_bridge);
      const activeEng = latestStateData?.billing?.active_engine || 'vertex';

      box.innerHTML = stages.map((st, sIdx) => {
        const isParallel = st.execution === 'parallel' && st.nodes.length > 1;
        const execBadge = st.nodes.length > 1
          ? `<button type="button" onclick="scToggleStageExecution('${ctxKey}', ${sIdx})" class="px-2.5 py-0.5 rounded-full text-[10px] font-bold cursor-pointer ${isParallel ? 'bg-teal-500/15 text-teal-500 border border-teal-500/30' : 'bg-indigo-500/15 text-indigo-500 border border-indigo-500/30'}" title="Toggle Parallel vs Sequential execution within this stage">${isParallel ? '🔀 Parallel (' + st.nodes.length + ' concurrent)' : '➡️ Sequential (' + st.nodes.length + ' steps)'}</button>`
          : '<span class="px-2.5 py-0.5 rounded-full text-[10px] font-mono bg-muted txt-muted border brd-soft">➡️ Sequential Step</span>';

        const gridCols = st.nodes.length === 1 ? 'grid-cols-1' : (st.nodes.length === 2 ? 'grid-cols-1 md:grid-cols-2' : 'grid-cols-1 md:grid-cols-3');
        const nodesHtml = st.nodes.map((nd, nIdx) => {
          const availIds = new Set(modelOpts.map(m => m.id));
          const effectiveModel = availIds.has(nd.model) ? nd.model : modelOpts[0].id;
          if (effectiveModel !== nd.model) {
            _applySdkDefaultsToNode(nd, effectiveModel, true);
          } else {
            _applySdkDefaultsToNode(nd, effectiveModel, false);
          }

          const cap = getModelCapabilities(effectiveModel);
          const supportedLevels = Array.isArray(cap.supported_thinking_levels) ? cap.supported_thinking_levels : [];
          const isGemma = !supportedLevels.length;

          const modelSelectHtml = modelOpts.map(m =>
            `<option value="${escapeHtml(m.id)}" ${m.id === effectiveModel ? 'selected' : ''}>${escapeHtml(m.display_name || m.id)}</option>`
          ).join('');

          const thinkOpts = isGemma
            ? '<option value="NONE" selected>Thinking: N/A (Gemma)</option>'
            : supportedLevels.map(lvl => {
                const defTag = lvl === cap.default_thinking_level ? ' (Default)' : '';
                return `<option value="${lvl}" ${nd.thinking_level === lvl ? 'selected' : ''}>Thinking: ${lvl}${defTag}</option>`;
              }).join('');

          // Max Output Tokens presets filtered by model max
          const presetVals = [32768, 65536, 131072, 262144, 524288, 1048576].filter(v => v <= (cap.max_output_tokens || 65536));
          if (!presetVals.includes(cap.default_output_tokens) && cap.default_output_tokens) {
            presetVals.unshift(cap.default_output_tokens);
          }
          const curMaxTok = parseInt(nd.max_output_tokens || cap.default_output_tokens || 65536, 10);
          const isPresetTok = !nd._custom_max_tok_ui && presetVals.includes(curMaxTok);
          const maxTokOptsHtml = presetVals.map(v => {
            const lbl = v === cap.default_output_tokens ? `${v.toLocaleString()} (SDK Default)` : (v > 65536 ? `${v.toLocaleString()} (Long Decode)` : v.toLocaleString());
            return `<option value="${v}" ${isPresetTok && curMaxTok === v ? 'selected' : ''}>Max Out: ${lbl}</option>`;
          }).join('') + `<option value="custom" ${!isPresetTok ? 'selected' : ''}>Max Out: Custom...</option>`;

          // Google Search + Built-in Tools availability
          const searchDisabled = !cap.supports_search_grounding;
          const searchTooltip = searchDisabled
            ? 'Google Search grounding is not supported on this model.'
            : (activeEng === 'studio'
              ? 'Enable Google Search grounding (Note: requires Paid Tier on AI Studio; combines with MCP on Gemini 3/4).'
              : 'Enable Google Search grounding (combines with MCP tools on Gemini 3/4).');
          const urlDisabled = !cap.supports_url_context;
          const codeDisabled = !cap.supports_code_execution;

          // Sampling policy (strict_sdk_relevant_only)
          let samplingHtml = '';
          if (cap.supports_sampling) {
            const tempVal = nd.temperature !== null && nd.temperature !== undefined ? nd.temperature : (cap.default_temperature ?? 1.0);
            const tempHint = cap.sampling_policy === 'default_recommended'
              ? 'Vendor recommends 1.0'
              : (cap.family === 'gemini-2.5' && nd.enable_search ? '1.0 required w/ Search' : '0.0-2.0 (0.2 coding)');
            samplingHtml = `
              <div class="flex flex-wrap items-center gap-2 rounded-xl bg-muted/60 border brd-soft px-2.5 py-1.5 text-[10px]">
                <span class="font-semibold txt-sec">Temperature:</span>
                <input type="number" min="0" max="2" step="0.1" value="${escapeHtml(String(tempVal))}" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'temperature', this.value === '' ? null : parseFloat(this.value))" class="w-16 rounded-lg bg-island border brd-soft px-2 py-0.5 font-mono font-bold txt-main focus:outline-none">
                <span class="txt-muted">(${escapeHtml(tempHint)})</span>
              </div>
            `;
          } else {
            samplingHtml = `
              <div class="rounded-xl bg-slate-500/10 border brd-soft px-2.5 py-1 text-[10px] txt-muted flex items-center gap-1.5" title="Per official Google Gemini 4 &amp; 3.6+ SDK documentation, sampling parameters (temperature, top_p, top_k) are deprecated and omitted from API calls.">
                <i class="fa-solid fa-shield-halved text-indigo-400"></i>
                <span>SDK Policy: Temperature / Top-P / Top-K deprecated on ${escapeHtml(effectiveModel)} (omitted; tune Thinking Level)</span>
              </div>
            `;
          }

          const advOpen = sbAdvancedOpenIds.has(nd.id);
          const autoContVal = nd.automatic_continuation === null || nd.automatic_continuation === undefined ? 'auto' : (nd.automatic_continuation ? 'true' : 'false');
          const stopsStr = Array.isArray(nd.stop_sequences) ? nd.stop_sequences.join(', ') : (nd.stop_sequences || '');

          const mcpPills = mcpSelectable.map(srv => {
            const active = (nd.mcp_servers || []).includes(srv.id);
            const tCount = srv.tool_count || (srv.tools || []).length || 0;
            return `<button type="button" onclick="scToggleNodeMcp('${ctxKey}', ${sIdx}, ${nIdx}, ${escapeHtml(JSON.stringify(srv.id))})" class="px-2 py-0.5 rounded-full text-[10px] font-mono border cursor-pointer transition-all ${active ? 'bg-teal-600 text-white border-teal-500 font-bold' : 'bg-muted brd-soft txt-sec hover:txt-main'}" title="${escapeHtml(srv.description || srv.id)} (${tCount} tools)">${active ? '✓ ' : '+ '}${escapeHtml(srv.id)}${tCount ? ' (' + tCount + ')' : ''}</button>`;
          }).join('');

          const dragAttrs = ctx.allowDrag
            ? `draggable="true" ondragstart="onSbNodeDragStart(event, '${ctxKey}', ${sIdx}, ${nIdx})" ondragover="event.preventDefault()" ondrop="onSbDropOnNode(event, '${ctxKey}', ${sIdx}, ${nIdx})"`
            : '';

          return `
            <div ${dragAttrs} class="rounded-2xl border brd-soft bg-island p-3 space-y-2.5 shadow-xs">
              <div class="flex items-center justify-between gap-2">
                <div class="flex items-center gap-1.5 flex-1 min-w-0">
                  ${ctx.allowDrag ? '<span class="cursor-grab txt-muted text-xs" title="Drag node to reorder or move across stages"><i class="fa-solid fa-grip-vertical"></i></span>' : ''}
                  <input type="text" value="${escapeHtml(nd.name)}" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'name', this.value)" placeholder="Agent Role Name" class="flex-1 min-w-0 bg-muted border brd-soft rounded-lg px-2 py-1 text-xs font-bold txt-main focus:outline-none">
                </div>
                <div class="flex items-center gap-1 flex-shrink-0">
                  <button type="button" onclick="scMoveNode('${ctxKey}', ${sIdx}, ${nIdx}, -1)" ${nIdx === 0 ? 'disabled' : ''} class="w-6 h-6 rounded-full bg-muted border brd-soft txt-sec text-[10px] cursor-pointer disabled:opacity-35" title="Move agent earlier"><i class="fa-solid fa-chevron-left"></i></button>
                  <button type="button" onclick="scMoveNode('${ctxKey}', ${sIdx}, ${nIdx}, 1)" ${nIdx === st.nodes.length - 1 ? 'disabled' : ''} class="w-6 h-6 rounded-full bg-muted border brd-soft txt-sec text-[10px] cursor-pointer disabled:opacity-35" title="Move agent later"><i class="fa-solid fa-chevron-right"></i></button>
                  <button type="button" onclick="scRemoveNode('${ctxKey}', ${sIdx}, ${nIdx})" class="w-6 h-6 rounded-full bg-muted txt-muted hover:text-rose-500 flex items-center justify-center cursor-pointer text-[10px]" title="Remove agent node"><i class="fa-solid fa-xmark"></i></button>
                </div>
              </div>

              <!-- Model, Thinking & Max Output Tokens -->
              <div class="grid grid-cols-1 sm:grid-cols-3 gap-1.5">
                <select onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'model', this.value)" class="rounded-xl bg-muted border brd-soft px-2.5 py-1 text-xs txt-main font-mono">${modelSelectHtml}</select>
                <select onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'thinking_level', this.value)" ${isGemma ? 'disabled' : ''} class="rounded-xl bg-muted border brd-soft px-2.5 py-1 text-xs txt-main font-mono">${thinkOpts}</select>
                <div>
                  <select onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'max_output_tokens_preset', this.value)" class="w-full rounded-xl bg-muted border brd-soft px-2.5 py-1 text-xs txt-main font-mono" title="Maximum combined thinking + output tokens">${maxTokOptsHtml}</select>
                  ${!isPresetTok ? `<input type="number" min="1" max="${cap.max_output_tokens || 65536}" value="${curMaxTok}" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'max_output_tokens', Math.max(1, Math.min(${cap.max_output_tokens || 65536}, parseInt(this.value || '${cap.default_output_tokens || 65536}', 10))))" class="mt-1 w-full rounded-lg bg-muted border brd-soft px-2 py-0.5 text-[11px] font-mono txt-main" placeholder="Custom max tokens">` : ''}
                </div>
              </div>

              <!-- Sampling (Relevant Models Only) -->
              ${samplingHtml}

              <!-- Input Mode + Per-Agent Google Search & Built-in Tools -->
              <div class="flex flex-wrap items-center justify-between gap-1.5 text-[11px]">
                <select onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'input_mode', this.value)" class="rounded-full bg-muted border brd-soft px-2.5 py-0.5 text-[10px] txt-sec" title="Which upstream outputs this node sees">
                  <option value="goal_only" ${nd.input_mode === 'goal_only' ? 'selected' : ''}>Input: Goal &amp; Files only</option>
                  <option value="previous_stage" ${nd.input_mode === 'previous_stage' ? 'selected' : ''}>Input: Previous Stage</option>
                  <option value="all_previous" ${nd.input_mode === 'all_previous' ? 'selected' : ''}>Input: All Prior Stages</option>
                </select>
                <div class="flex flex-wrap items-center gap-1">
                  <label class="flex items-center gap-1 px-2.5 py-0.5 rounded-full border text-[10px] cursor-pointer ${searchDisabled ? 'opacity-45 cursor-not-allowed bg-muted brd-soft txt-muted' : (nd.enable_search ? 'bg-teal-500/15 border-teal-500/40 text-teal-500 font-bold' : 'bg-muted brd-soft txt-sec')}" title="${escapeHtml(searchTooltip)}">
                    <input type="checkbox" ${nd.enable_search ? 'checked' : ''} ${searchDisabled ? 'disabled' : ''} onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'enable_search', this.checked)">
                    <span>🌐 Google Search</span>
                  </label>
                  <label class="flex items-center gap-1 px-2 py-0.5 rounded-full border text-[10px] cursor-pointer ${urlDisabled ? 'opacity-45 cursor-not-allowed bg-muted brd-soft txt-muted' : (nd.enable_url_context ? 'bg-indigo-500/15 border-indigo-500/40 text-indigo-400 font-bold' : 'bg-muted brd-soft txt-sec')}" title="${urlDisabled ? 'URL Context not supported on this model' : 'Enable URL Context tool to read referenced web URLs'}">
                    <input type="checkbox" ${nd.enable_url_context ? 'checked' : ''} ${urlDisabled ? 'disabled' : ''} onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'enable_url_context', this.checked, true)">
                    <span>🔗 URL Context</span>
                  </label>
                  <label class="flex items-center gap-1 px-2 py-0.5 rounded-full border text-[10px] cursor-pointer ${codeDisabled ? 'opacity-45 cursor-not-allowed bg-muted brd-soft txt-muted' : (nd.enable_code_execution ? 'bg-amber-500/15 border-amber-500/40 text-amber-400 font-bold' : 'bg-muted brd-soft txt-sec')}" title="${codeDisabled ? 'Code Execution not supported on this model' : 'Enable built-in Python Code Execution sandbox'}">
                    <input type="checkbox" ${nd.enable_code_execution ? 'checked' : ''} ${codeDisabled ? 'disabled' : ''} onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'enable_code_execution', this.checked, true)">
                    <span>🐍 Code Exec</span>
                  </label>
                </div>
              </div>

              <!-- Goal -->
              <div>
                <div class="text-[10px] font-semibold txt-muted mb-0.5">Goal (Task for this agent):</div>
                <textarea rows="2" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'goal', this.value); scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'instruction', this.value);" placeholder="What is this agent's goal in this step?" class="w-full rounded-xl bg-muted border brd-soft px-2.5 py-1.5 text-xs txt-main focus:outline-none resize-y custom-scroll">${escapeHtml(nd.goal || nd.instruction || '')}</textarea>
              </div>

              <!-- Skill / System Prompt -->
              <div class="pt-1 border-t brd-soft space-y-1">
                <div class="flex flex-wrap items-center justify-between gap-1">
                  <span class="text-[10px] font-semibold txt-muted">Agent Skill / System Prompt:</span>
                  <div class="flex items-center gap-1">
                    <select onchange="scApplySkillToNode('${ctxKey}', ${sIdx}, ${nIdx}, this.value)" class="rounded-full bg-muted border brd-soft px-2 py-0.5 text-[10px] txt-main max-w-[160px]" title="Load a saved skill from Skills/ folder">
                      <option value="">Load saved skill...</option>
                      ${sbSkillsCatalog.map(sk => `<option value="${escapeHtml(sk.id)}" ${nd.skill_id === sk.id ? 'selected' : ''}>${escapeHtml(sk.name)}</option>`).join('')}
                    </select>
                    <button type="button" onclick="scSaveNodeSkill('${ctxKey}', ${sIdx}, ${nIdx})" class="px-2 py-0.5 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-emerald-500 hover:bg-emerald-500/25 text-[10px] font-semibold cursor-pointer" title="Save this skill text to Skills/ for future reuse">Save Skill</button>
                  </div>
                </div>
                <textarea rows="2" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'skill_prompt', this.value)" placeholder="Paste or load a reusable skill / system prompt for this agent (optional)..." class="w-full rounded-xl bg-muted border brd-soft px-2.5 py-1.5 text-[11px] font-mono txt-main focus:outline-none resize-y custom-scroll">${escapeHtml(nd.skill_prompt || '')}</textarea>
              </div>

              <!-- MCP Servers -->
              <div class="pt-1 border-t brd-soft space-y-1">
                <div class="text-[10px] font-semibold txt-muted">Attach MCP Servers:</div>
                <div class="flex flex-wrap gap-1">${mcpPills || '<span class="text-[10px] txt-muted italic">No MCP servers found</span>'}</div>
              </div>

              <!-- Collapsible Advanced SDK Options -->
              <details ${advOpen ? 'open' : ''} ontoggle="scToggleAdvancedOpen(${escapeHtml(JSON.stringify(nd.id))}, this.open)" class="pt-1 border-t brd-soft">
                <summary class="cursor-pointer flex items-center justify-between text-[10px] font-semibold txt-sec hover:txt-main select-none py-0.5">
                  <span><i class="fa-solid fa-sliders text-indigo-400 mr-1"></i> Advanced SDK Options</span>
                  <span class="font-mono text-[9px] txt-muted">${escapeHtml(nd.service_tier || 'STANDARD')} • ${escapeHtml((nd.response_mime_type || 'text/plain') === 'application/json' ? 'JSON' : 'Text')}</span>
                </summary>
                <div class="mt-2 p-2.5 rounded-xl bg-muted/40 border brd-soft space-y-2 text-[10px]">
                  <div class="grid grid-cols-1 sm:grid-cols-3 gap-2">
                    <div>
                      <label class="block txt-muted mb-0.5">Media Resolution</label>
                      <select ${!cap.supports_media_resolution ? 'disabled' : ''} onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'media_resolution', this.value)" class="w-full rounded-lg bg-island border brd-soft px-2 py-1 font-mono txt-main disabled:opacity-45">
                        <option value="MEDIA_RESOLUTION_UNSPECIFIED" ${nd.media_resolution === 'MEDIA_RESOLUTION_UNSPECIFIED' ? 'selected' : ''}>Auto (Default)</option>
                        <option value="MEDIA_RESOLUTION_LOW" ${nd.media_resolution === 'MEDIA_RESOLUTION_LOW' ? 'selected' : ''}>LOW</option>
                        <option value="MEDIA_RESOLUTION_MEDIUM" ${nd.media_resolution === 'MEDIA_RESOLUTION_MEDIUM' ? 'selected' : ''}>MEDIUM (PDF optimal)</option>
                        <option value="MEDIA_RESOLUTION_HIGH" ${nd.media_resolution === 'MEDIA_RESOLUTION_HIGH' ? 'selected' : ''}>HIGH (Image optimal)</option>
                      </select>
                    </div>
                    <div>
                      <label class="block txt-muted mb-0.5">Output Format</label>
                      <select onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'response_mime_type', this.value, true)" class="w-full rounded-lg bg-island border brd-soft px-2 py-1 font-mono txt-main">
                        <option value="text/plain" ${(nd.response_mime_type || 'text/plain') === 'text/plain' ? 'selected' : ''}>Text / Markdown</option>
                        <option value="application/json" ${nd.response_mime_type === 'application/json' ? 'selected' : ''}>Structured JSON</option>
                      </select>
                    </div>
                    <div>
                      <label class="block txt-muted mb-0.5">Service Tier</label>
                      <select ${!cap.supports_service_tier ? 'disabled' : ''} onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'service_tier', this.value, true)" class="w-full rounded-lg bg-island border brd-soft px-2 py-1 font-mono txt-main disabled:opacity-45">
                        <option value="STANDARD" ${(nd.service_tier || 'STANDARD') === 'STANDARD' ? 'selected' : ''}>STANDARD</option>
                        <option value="FLEX" ${nd.service_tier === 'FLEX' ? 'selected' : ''}>FLEX (50% cost)</option>
                        <option value="PRIORITY" ${nd.service_tier === 'PRIORITY' ? 'selected' : ''}>PRIORITY</option>
                      </select>
                    </div>
                  </div>
                  <div class="grid grid-cols-1 sm:grid-cols-2 gap-2">
                    <div>
                      <label class="block txt-muted mb-0.5">Long Decode Auto-Continuation</label>
                      <select ${!cap.supports_long_decode ? 'disabled' : ''} onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'automatic_continuation', this.value)" class="w-full rounded-lg bg-island border brd-soft px-2 py-1 font-mono txt-main disabled:opacity-45">
                        <option value="auto" ${autoContVal === 'auto' ? 'selected' : ''}>Auto (&gt;64K tokens)</option>
                        <option value="true" ${autoContVal === 'true' ? 'selected' : ''}>Force Enabled</option>
                        <option value="false" ${autoContVal === 'false' ? 'selected' : ''}>Force Disabled (1 hop)</option>
                      </select>
                    </div>
                    <div class="flex items-end pb-1">
                      <label class="flex items-center gap-1.5 cursor-pointer txt-sec">
                        <input type="checkbox" ${nd.include_thoughts !== false ? 'checked' : ''} ${isGemma ? 'disabled' : ''} onchange="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'include_thoughts', this.checked)">
                        <span>Include Thought Summaries</span>
                      </label>
                    </div>
                  </div>
                  ${cap.supports_sampling ? `
                  <div class="grid grid-cols-2 sm:grid-cols-4 gap-2 pt-1 border-t brd-soft">
                    <div>
                      <label class="block txt-muted mb-0.5">Top-P</label>
                      <input type="number" min="0" max="1" step="0.05" value="${nd.top_p ?? ''}" placeholder="0.95" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'top_p', this.value === '' ? null : parseFloat(this.value))" class="w-full rounded-lg bg-island border brd-soft px-2 py-0.5 font-mono txt-main">
                    </div>
                    <div>
                      <label class="block txt-muted mb-0.5">Top-K</label>
                      <input type="number" min="1" step="1" value="${nd.top_k ?? ''}" placeholder="40" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'top_k', this.value === '' ? null : parseInt(this.value, 10))" class="w-full rounded-lg bg-island border brd-soft px-2 py-0.5 font-mono txt-main">
                    </div>
                    <div>
                      <label class="block txt-muted mb-0.5">Presence Penalty</label>
                      <input type="number" min="-2" max="2" step="0.1" value="${nd.presence_penalty ?? ''}" placeholder="0.0" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'presence_penalty', this.value === '' ? null : parseFloat(this.value))" class="w-full rounded-lg bg-island border brd-soft px-2 py-0.5 font-mono txt-main">
                    </div>
                    <div>
                      <label class="block txt-muted mb-0.5">Frequency Penalty</label>
                      <input type="number" min="-2" max="2" step="0.1" value="${nd.frequency_penalty ?? ''}" placeholder="0.0" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'frequency_penalty', this.value === '' ? null : parseFloat(this.value))" class="w-full rounded-lg bg-island border brd-soft px-2 py-0.5 font-mono txt-main">
                    </div>
                  </div>` : ''}
                  <div class="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1 border-t brd-soft items-end">
                    <div>
                      <label class="block txt-muted mb-0.5">Seed</label>
                      <input type="number" step="1" value="${nd.seed ?? ''}" placeholder="Optional int" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'seed', this.value === '' ? null : parseInt(this.value, 10))" class="w-full rounded-lg bg-island border brd-soft px-2 py-0.5 font-mono txt-main">
                    </div>
                    <div>
                      <label class="block txt-muted mb-0.5">Stop Sequences</label>
                      <input type="text" value="${escapeHtml(stopsStr)}" placeholder="Comma-separated" oninput="scUpdateNodeField('${ctxKey}', ${sIdx}, ${nIdx}, 'stop_sequences', this.value)" class="w-full rounded-lg bg-island border brd-soft px-2 py-0.5 font-mono txt-main">
                    </div>
                    <div class="flex justify-end">
                      <button type="button" onclick="scResetNodeToSdkDefaults('${ctxKey}', ${sIdx}, ${nIdx})" class="px-2.5 py-1 rounded-lg bg-muted border brd-soft font-semibold txt-sec hover:txt-main cursor-pointer">
                        <i class="fa-solid fa-rotate-left mr-1"></i> Reset SDK Defaults
                      </button>
                    </div>
                  </div>
                </div>
              </details>
            </div>
          `;
        }).join('');

        const stageDragAttrs = ctx.allowDrag
          ? `draggable="true" ondragstart="onSbStageDragStart(event, ${sIdx})" ondragover="event.preventDefault()" ondrop="onSbDropOnStage(event, '${ctxKey}', ${sIdx})"`
          : '';

        return `
          <div ${stageDragAttrs} class="island-soft p-3.5 space-y-3 border brd-soft">
            <div class="flex flex-wrap items-center justify-between gap-2">
              <div class="flex items-center gap-2 min-w-0">
                ${ctx.allowDrag ? '<span class="cursor-grab txt-muted text-xs" title="Drag stage to reorder"><i class="fa-solid fa-grip-lines"></i></span>' : ''}
                <span class="w-5 h-5 rounded-full bg-indigo-600 text-white text-[10px] font-bold flex items-center justify-center">${sIdx + 1}</span>
                <input type="text" value="${escapeHtml(st.name)}" oninput="${ctxKey === 'quick' ? 'qsStages' : 'sbStages'}[${sIdx}].name = this.value" class="bg-transparent border-b border-transparent focus:border-indigo-500 text-xs font-bold txt-main focus:outline-none px-1 py-0.5">
                ${execBadge}
              </div>
              <div class="flex items-center gap-1.5">
                <button type="button" onclick="scAddParallelNode('${ctxKey}', ${sIdx})" class="px-2.5 py-1 rounded-full bg-teal-500/15 border border-teal-500/30 text-teal-500 hover:bg-teal-500/25 text-[10px] font-bold cursor-pointer" title="Add another model node to run concurrently in this stage">
                  <i class="fa-solid fa-code-branch mr-1"></i> + Parallel Node
                </button>
                <button type="button" onclick="scMoveStage('${ctxKey}', ${sIdx}, -1)" ${sIdx === 0 ? 'disabled' : ''} class="w-6 h-6 rounded-full bg-muted border brd-soft txt-sec text-[10px] cursor-pointer disabled:opacity-40" title="Move stage up"><i class="fa-solid fa-arrow-up"></i></button>
                <button type="button" onclick="scMoveStage('${ctxKey}', ${sIdx}, 1)" ${sIdx === stages.length - 1 ? 'disabled' : ''} class="w-6 h-6 rounded-full bg-muted border brd-soft txt-sec text-[10px] cursor-pointer disabled:opacity-40" title="Move stage down"><i class="fa-solid fa-arrow-down"></i></button>
                <button type="button" onclick="scRemoveStage('${ctxKey}', ${sIdx})" class="w-6 h-6 rounded-full bg-rose-500/10 text-rose-500 text-[10px] cursor-pointer" title="Remove stage"><i class="fa-solid fa-trash"></i></button>
              </div>
            </div>
            <div class="grid ${gridCols} gap-2.5">${nodesHtml}</div>
          </div>
        `;
      }).join('');
    }

    function renderSwarmBuilderStages() {
      renderConfiguratorStages('builder');
    }

    function _collectBuilderPayload() {
      const filesRaw = (document.getElementById('sb-context-files-input')?.value || '').trim();
      const contextFiles = filesRaw ? filesRaw.split(',').map(x => x.trim()).filter(Boolean) : [];
      return {
        title: (document.getElementById('sb-workflow-title')?.value || 'Custom Swarm Pipeline').trim(),
        user_goal: (document.getElementById('sb-workflow-goal')?.value || '').trim(),
        context_files: contextFiles,
        enable_checkpoints: !!document.getElementById('sb-checkpoints-toggle')?.checked,
        circuit_breaker_usd: parseFloat(document.getElementById('sb-circuit-breaker')?.value || '0') || 0,
        stages: _serializeStagesForRun(sbStages),
      };
    }

    function scheduleSwarmCacheEstimate() {
      clearTimeout(sbEstTimer);
      sbEstTimer = setTimeout(() => { runSwarmCacheEstimate(); }, 220);
    }

    async function runSwarmCacheEstimate() {
      const sumBox = document.getElementById('sb-cache-estimate-summary');
      const stepsBox = document.getElementById('sb-cache-estimate-steps');
      const badge = document.getElementById('sb-est-badge');
      if (!sumBox || !stepsBox) return;

      try {
        const res = await fetch('/api/swarm/builder/estimate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(_collectBuilderPayload()),
        });
        if (!res.ok) return;
        const data = await res.json();
        if (!data.success) return;

        const s = data.summary || {};
        const pfx = data.prefix_breakdown || {};
        const isStudio = data.engine === 'studio';

        if (badge) {
          badge.innerText = `${Number(s.overall_cache_hit_pct || 0).toFixed(1)}% cache`;
          badge.className = s.overall_cache_hit_pct > 0
            ? 'px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/15 text-emerald-500 font-bold'
            : 'px-2 py-0.5 rounded-full text-[10px] font-mono bg-amber-500/15 text-amber-500 font-bold';
        }

        const costVal = isStudio
          ? '$0.0000 (Studio Free)'
          : `$${Number(s.est_cached_cost_usd || 0).toFixed(4)}`;
        const uncachedVal = isStudio
          ? `Ref Vertex: $${Number(s.ref_vertex_cached_usd || 0).toFixed(4)}`
          : `$${Number(s.est_uncached_cost_usd || 0).toFixed(4)}`;
        const saveVal = isStudio
          ? `Ref Saved: $${Number(s.ref_vertex_savings_usd || 0).toFixed(4)}`
          : `$${Number(s.est_savings_usd || 0).toFixed(4)} (${Number(s.est_savings_pct || 0).toFixed(1)}%)`;

        sumBox.innerHTML = `
          <div class="rounded-xl bg-muted p-2.5"><div class="text-[10px] txt-muted">Static Prefix</div><div class="font-mono font-bold txt-main">${Number(pfx.shared_static_tokens || 0).toLocaleString()} tok</div></div>
          <div class="rounded-xl bg-muted p-2.5"><div class="text-[10px] txt-muted">Total Est. Prompt</div><div class="font-mono font-bold txt-main">${Number(s.total_est_input_tokens || 0).toLocaleString()} tok</div></div>
          <div class="rounded-xl bg-muted p-2.5"><div class="text-[10px] txt-muted">Est. Cached Tokens</div><div class="font-mono font-bold text-emerald-500">${Number(s.total_est_cached_tokens || 0).toLocaleString()} (${Number(s.overall_cache_hit_pct || 0).toFixed(1)}%)</div></div>
          <div class="rounded-xl bg-muted p-2.5"><div class="text-[10px] txt-muted">${isStudio ? 'Billed Cost' : 'Est. Cached Cost'}</div><div class="font-mono font-bold text-indigo-500">${costVal}</div><div class="text-[9px] font-mono txt-muted">vs ${uncachedVal}</div></div>
          <div class="rounded-xl bg-muted p-2.5"><div class="text-[10px] txt-muted">Cache Savings</div><div class="font-mono font-bold text-emerald-500">${saveVal}</div></div>
        `;

        const steps = Array.isArray(data.steps) ? data.steps : [];
        if (!steps.length) {
          stepsBox.innerHTML = '<div class="text-xs txt-muted italic">Add stages to see per-step caching projection.</div>';
          return;
        }
        stepsBox.innerHTML = `
          <table class="w-full text-left text-[11px]">
            <thead>
              <tr class="border-b brd-soft txt-muted uppercase text-[10px]">
                <th class="py-1.5 pr-2">Step</th>
                <th class="py-1.5 pr-2">Model &amp; Config</th>
                <th class="py-1.5 pr-2 text-right">Est. Prompt</th>
                <th class="py-1.5 pr-2 text-right">Est. Cached</th>
                <th class="py-1.5 pr-2 text-right">Est. Cost</th>
                <th class="py-1.5">Cache Status &amp; Reason</th>
              </tr>
            </thead>
            <tbody class="divide-y divide-slate-800/30">
              ${steps.map(st => {
                const statusBadge = st.cache_status === 'HIT'
                  ? `<span class="px-1.5 py-0.5 rounded bg-emerald-500/15 text-emerald-500 font-bold">HIT ${st.est_cache_hit_pct}%</span>`
                  : (st.cache_status === 'UNSUPPORTED'
                    ? '<span class="px-1.5 py-0.5 rounded bg-slate-500/15 text-slate-400 font-bold">N/A</span>'
                    : (st.cache_status === 'BELOW_FLOOR'
                      ? '<span class="px-1.5 py-0.5 rounded bg-amber-500/15 text-amber-500 font-bold">FLOOR</span>'
                      : '<span class="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-400 font-bold">COLD</span>'));
                const toolsParts = [];
                if (st.mcp_servers && st.mcp_servers.length) toolsParts.push(`MCP: ${st.mcp_servers.join(', ')}`);
                if (st.enable_search) toolsParts.push('Search');
                if (st.enable_url_context) toolsParts.push('URL');
                if (st.enable_code_execution) toolsParts.push('Code');
                const toolsLabel = toolsParts.length ? toolsParts.join(' + ') : 'No tools';
                const maxTokLbl = st.max_output_tokens ? `${Math.round(st.max_output_tokens / 1024)}K` : '64K';
                const costText = isStudio
                  ? '$0.0000'
                  : `$${Number(st.est_cached_cost_usd || 0).toFixed(4)}`;
                return `
                  <tr>
                    <td class="py-1.5 pr-2 font-semibold txt-main">S${st.stage_index}: ${escapeHtml(st.node_name)}</td>
                    <td class="py-1.5 pr-2 font-mono txt-sec">${escapeHtml(st.model)} • ${escapeHtml(st.thinking_level)} • ${maxTokLbl} • ${escapeHtml(toolsLabel)}</td>
                    <td class="py-1.5 pr-2 text-right font-mono txt-main">${Number(st.est_input_tokens || 0).toLocaleString()}</td>
                    <td class="py-1.5 pr-2 text-right font-mono ${st.est_cached_tokens > 0 ? 'text-emerald-500 font-bold' : 'txt-muted'}">${Number(st.est_cached_tokens || 0).toLocaleString()}</td>
                    <td class="py-1.5 pr-2 text-right font-mono txt-main">${costText}</td>
                    <td class="py-1.5">${statusBadge} <span class="txt-muted ml-1">${escapeHtml(st.cache_reason || '')}</span></td>
                  </tr>
                `;
              }).join('')}
            </tbody>
          </table>
        `;
      } catch (e) {
        console.warn('Cache estimate failed:', e);
      }
    }

    async function runCustomSwarmFromBuilder() {
      const payload = _collectBuilderPayload();
      if (!payload.user_goal) {
        alert('Please enter a Task / Prompt Goal before running the Swarm.');
        document.getElementById('sb-workflow-goal')?.focus();
        return;
      }
      const btn = document.getElementById('sb-run-btn');
      const statusEl = document.getElementById('sb-run-status');
      if (btn) btn.disabled = true;
      if (statusEl) statusEl.innerText = 'Launching Custom Swarm pipeline...';

      try {
        const res = await fetch('/api/swarm/builder/run', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });
        const data = await res.json();
        if (res.ok && data.success) {
          selectedSessionId = data.session_id;
          if (statusEl) statusEl.innerText = `Launched ${data.session_id}. Live progress streaming below.`;
          if (typeof showV2Toast === 'function') {
            showV2Toast(`Custom Swarm started (${data.session_id})`, 'info');
          }
          await updateDashboard();
          renderV2Swarm();
          refreshCacheLog('swarm');
        } else {
          if (statusEl) statusEl.innerText = 'Launch failed: ' + (data.error || 'Unknown error');
          alert('Failed to start Custom Swarm: ' + (data.error || 'Unknown error'));
        }
      } catch (e) {
        if (statusEl) statusEl.innerText = 'Error: ' + e.message;
        alert('Request error: ' + e.message);
      } finally {
        if (btn) btn.disabled = false;
      }
    }

    // ========================================================
    // 512 KB CIRCULAR VS CODE-STYLE CACHE LOG VIEWER
    // ========================================================
    async function refreshCacheLog(target = 'swarm') {
      const isDirect = target === 'direct';
      const filterEl = document.getElementById(isDirect ? 'v2-direct-cachelog-proc-filter' : 'v2-cachelog-proc-filter');
      const sizeBadge = document.getElementById(isDirect ? 'v2-direct-cachelog-size-badge' : 'v2-cachelog-size-badge');
      const sumEl = document.getElementById(isDirect ? 'v2-direct-cachelog-summary' : 'v2-cachelog-summary');
      const linesEl = document.getElementById(isDirect ? 'v2-direct-cachelog-lines' : 'v2-cachelog-lines');
      if (!linesEl) return;

      let procParam = filterEl ? filterEl.value : 'all';
      if (procParam === 'current') {
        procParam = selectedSessionId || 'all';
      }

      try {
        const url = `/api/cache_log?process_id=${encodeURIComponent(procParam === 'all' ? '' : procParam)}&limit=300`;
        const res = await fetch(url, { cache: 'no-store' });
        if (!res.ok) return;
        const data = await res.json();

        if (sizeBadge) {
          sizeBadge.innerText = `${Number(data.file_size_kb || 0).toFixed(1)} KB / ${Number(data.max_size_kb || 512).toFixed(0)} KB (${Number(data.usage_pct || 0).toFixed(1)}%)`;
        }

        if (filterEl && Array.isArray(data.processes)) {
          const prevVal = filterEl.value;
          const baseOpts = isDirect
            ? ['<option value="all">All Processes</option>']
            : ['<option value="current">Current Swarm Process</option>', '<option value="all">All Processes</option>'];
          const procOpts = data.processes.map(p =>
            `<option value="${escapeHtml(p.process_id)}">${escapeHtml(p.process_id)} (${p.calls})</option>`
          );
          filterEl.innerHTML = baseOpts.concat(procOpts).join('');
          if ([...filterEl.options].some(o => o.value === prevVal)) {
            filterEl.value = prevVal;
          }
        }

        const s = data.summary || {};
        if (sumEl) {
          sumEl.innerHTML = `
            <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">Calls</div><div class="font-mono font-bold txt-main">${Number(s.calls || 0).toLocaleString()}</div></div>
            <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">Total Prompt</div><div class="font-mono font-bold txt-main">${Number(s.prompt_tokens || 0).toLocaleString()}</div></div>
            <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">Cached Hit Rate</div><div class="font-mono font-bold text-emerald-500">${Number(s.cached_tokens || 0).toLocaleString()} (${Number(s.cache_hit_pct || 0).toFixed(1)}%)</div></div>
            <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">Billed Cost</div><div class="font-mono font-bold text-indigo-500">$${Number(s.actual_cost_usd || 0).toFixed(6)}</div><div class="text-[9px] font-mono txt-muted">Uncached: $${Number(s.uncached_cost_usd || 0).toFixed(6)}</div></div>
            <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">Cache Savings</div><div class="font-mono font-bold text-emerald-500">$${Number(s.savings_usd || 0).toFixed(6)}</div></div>
          `;
        }

        const entries = Array.isArray(data.entries) ? data.entries : [];
        if (!entries.length) {
          linesEl.innerHTML = '<div class="text-slate-400 italic">No caching log entries recorded for this filter yet.</div>';
          return;
        }
        linesEl.innerHTML = entries.slice().reverse().map(e => {
          const hitColor = e.cached_tokens > 0 ? 'text-emerald-400' : 'text-amber-300';
          const stepTag = e.step_name ? `<span class="px-1.5 py-0.2 rounded bg-indigo-500/20 text-indigo-300">${escapeHtml(e.step_name)}</span>` : '';
          const costTag = e.engine === 'studio'
            ? '<span class="px-1.5 py-0.2 rounded bg-emerald-500/20 text-emerald-300">STUDIO $0</span>'
            : `<span class="px-1.5 py-0.2 rounded bg-slate-800 text-slate-300">$${Number(e.cost_usd || 0).toFixed(6)}</span>`;
          const savedTag = e.saved_usd > 0
            ? `<span class="px-1.5 py-0.2 rounded bg-emerald-500/20 text-emerald-300">-$${Number(e.saved_usd).toFixed(6)}</span>`
            : '';
          return `
            <div class="flex flex-wrap items-center justify-between gap-2 py-0.5 border-b border-slate-800/60">
              <span class="${hitColor} break-all">${escapeHtml(e.display_line)}</span>
              <span class="flex items-center gap-1 text-[10px] flex-shrink-0">${stepTag}${costTag}${savedTag}</span>
            </div>
          `;
        }).join('');
      } catch (e) {
        console.warn('Cache log fetch error:', e);
      }
    }
    window.refreshCacheLog = refreshCacheLog;

    async function clearCacheLogUi() {
      if (!confirm('Clear the 512 KB cache usage log?')) return;
      await fetch('/api/cache_log/clear', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' });
      refreshCacheLog('swarm');
      refreshCacheLog('direct');
    }

    // ========================================================
    // SKILLS MANAGER (C:\Workspace\PythonVertex\Skills\)
    // ========================================================
    let activeSelectedSkillId = '';

    async function loadSkillsCatalog(renderView = false) {
      try {
        const res = await fetch('/api/skills');
        const data = await res.json();
        sbSkillsCatalog = Array.isArray(data.skills) ? data.skills : [];
      } catch (e) {
        sbSkillsCatalog = [];
      }
      if (renderView || currentV2View === 'skills') {
        renderSkillsList();
      }
      if (sbOpen) {
        renderSwarmBuilderStages();
      }
      if (!document.getElementById('v2-quick-swarm-modal')?.classList.contains('hidden')) {
        renderQuickSwarmAgents();
      }
      return sbSkillsCatalog;
    }

    function renderSkillsList() {
      const box = document.getElementById('skills-list-container');
      if (!box) return;
      const q = (document.getElementById('skills-search-input')?.value || '').trim().toLowerCase();
      const filtered = sbSkillsCatalog.filter(s =>
        !q || (s.name || '').toLowerCase().includes(q) || (s.id || '').toLowerCase().includes(q) || (s.description || '').toLowerCase().includes(q)
      );
      if (!filtered.length) {
        box.innerHTML = '<div class="p-3 text-center txt-muted italic">No skills found. Click "+ New Skill" or drop a .md file into Skills/.</div>';
        return;
      }
      box.innerHTML = filtered.map(s => {
        const active = s.id === activeSelectedSkillId;
        return `<button type="button" onclick="selectSkillForEdit(${escapeHtml(JSON.stringify(s.id))})" class="w-full text-left p-2.5 rounded-xl border transition-all cursor-pointer ${active ? 'bg-indigo-600/15 border-indigo-500/40' : 'bg-muted/40 brd-soft hover:bg-muted'}">
          <div class="font-bold txt-main flex items-center justify-between gap-2">
            <span class="truncate">${escapeHtml(s.name)}</span>
            <span class="text-[9px] font-mono px-1.5 py-0.5 rounded-full bg-muted txt-muted">${escapeHtml(s.format === 'flat_file' ? '.md' : 'SKILL.md')}</span>
          </div>
          ${s.description ? `<div class="text-[10px] txt-muted truncate mt-0.5">${escapeHtml(s.description)}</div>` : ''}
        </button>`;
      }).join('');
    }

    function selectSkillForEdit(skillId) {
      const sk = sbSkillsCatalog.find(s => s.id === skillId);
      if (!sk) return;
      activeSelectedSkillId = sk.id;
      document.getElementById('skill-editor-id').value = sk.id;
      document.getElementById('skill-editor-name').value = sk.name || '';
      document.getElementById('skill-editor-desc').value = sk.description || '';
      document.getElementById('skill-editor-content').value = sk.content || '';
      document.getElementById('skill-editor-heading').textContent = `Editing: ${sk.name}`;
      document.getElementById('skill-editor-filepath').textContent = sk.file_path || '';
      document.getElementById('skill-delete-btn')?.classList.remove('hidden');
      renderSkillsList();
    }

    function createNewSkillDraft() {
      activeSelectedSkillId = '';
      document.getElementById('skill-editor-id').value = '';
      document.getElementById('skill-editor-name').value = '';
      document.getElementById('skill-editor-desc').value = '';
      document.getElementById('skill-editor-content').value = '';
      document.getElementById('skill-editor-heading').textContent = 'Create New Skill';
      document.getElementById('skill-editor-filepath').textContent = 'Will be saved to Skills/<slug>/SKILL.md';
      document.getElementById('skill-delete-btn')?.classList.add('hidden');
      renderSkillsList();
    }

    async function saveActiveSkill() {
      const id = document.getElementById('skill-editor-id')?.value || '';
      const name = (document.getElementById('skill-editor-name')?.value || '').trim();
      const description = (document.getElementById('skill-editor-desc')?.value || '').trim();
      const content = (document.getElementById('skill-editor-content')?.value || '').trim();
      if (!name) {
        if (typeof showV2Toast === 'function') showV2Toast('Skill name is required.', 'error');
        return;
      }
      try {
        const res = await fetch('/api/skills/save', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id, name, description, content }),
        });
        const d = await res.json();
        if (d.success && d.skill) {
          await loadSkillsCatalog(true);
          selectSkillForEdit(d.skill.id);
          if (typeof showV2Toast === 'function') showV2Toast(`Saved skill "${d.skill.name}".`);
        } else {
          if (typeof showV2Toast === 'function') showV2Toast('Failed to save skill: ' + (d.error || 'Unknown error'), 'error');
        }
      } catch (e) {
        if (typeof showV2Toast === 'function') showV2Toast('Skill save error: ' + e.message, 'error');
      }
    }

    async function deleteActiveSkill() {
      const id = document.getElementById('skill-editor-id')?.value || '';
      if (!id || !confirm(`Delete skill "${id}"?`)) return;
      try {
        const res = await fetch('/api/skills/delete', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id }),
        });
        const d = await res.json();
        if (d.success) {
          createNewSkillDraft();
          await loadSkillsCatalog(true);
          if (typeof showV2Toast === 'function') showV2Toast(`Deleted skill "${id}".`);
        }
      } catch (e) {}
    }

    function applySkillToBuilderNode(sIdx, nIdx, skillId) {
      scApplySkillToNode('builder', sIdx, nIdx, skillId);
    }

    async function saveBuilderNodeSkill(sIdx, nIdx) {
      return scSaveNodeSkill('builder', sIdx, nIdx);
    }

    // ========================================================
    // QUICK CUSTOM SWARM MODAL (UNIFIED WITH SWARM CONFIGURATOR)
    // ========================================================
    function _ensureQuickSwarmDefaults() {
      if (qsStages.length) return;
      const m = _sbDefaultModel();
      qsStages = [
        {
          id: _sbUid('qs_stage_1'),
          name: 'Step 1: Architect / Analyst',
          execution: 'sequential',
          nodes: [
            _sbCreateDefaultNode(
              'Architect / Analyst',
              'Analyze the user prompt and chat context, identify edge cases, and draft a structured plan.',
              [],
              { model: m, input_mode: 'goal_only' }
            ),
          ],
        },
        {
          id: _sbUid('qs_stage_2'),
          name: 'Step 2: Reviewer / Synthesizer',
          execution: 'sequential',
          nodes: [
            _sbCreateDefaultNode(
              'Reviewer / Synthesizer',
              'Critically review the previous output, fix gaps, and deliver the final polished answer.',
              [],
              { model: m, input_mode: 'all_previous' }
            ),
          ],
        },
      ];
    }

    function _inferQuickFlowFromStages(stages) {
      if (!Array.isArray(stages) || !stages.length) return 'sequential';
      if (stages.length === 2 && stages[0].execution === 'parallel' && stages[0].nodes.length >= 1 && stages[1].nodes.length === 1) {
        return 'parallel_then_synth';
      }
      if (stages.every(st => st.execution === 'sequential' && st.nodes.length === 1)) {
        return 'sequential';
      }
      return 'multi_stage';
    }

    function _reshapeQuickStagesForFlow(flow) {
      const flatNodes = [];
      qsStages.forEach(st => (st.nodes || []).forEach(nd => flatNodes.push(nd)));
      if (!flatNodes.length) {
        _ensureQuickSwarmDefaults();
        return;
      }
      if (flow === 'parallel_then_synth') {
        if (flatNodes.length < 2) {
          flatNodes.push(_sbCreateDefaultNode('Synthesizer', 'Synthesize upstream worker outputs into the final deliverable.', [], { input_mode: 'previous_stage' }));
        }
        const workers = flatNodes.slice(0, -1).map(nd => ({ ...nd, input_mode: 'goal_only' }));
        const synth = { ...flatNodes[flatNodes.length - 1], input_mode: 'previous_stage' };
        qsStages = [
          { id: _sbUid('qs_stage'), name: 'Stage 1: Parallel Workers', execution: 'parallel', nodes: workers },
          { id: _sbUid('qs_stage'), name: 'Stage 2: Synthesizer', execution: 'sequential', nodes: [synth] },
        ];
      } else if (flow === 'sequential') {
        qsStages = flatNodes.map((nd, i) => ({
          id: _sbUid('qs_stage'),
          name: `Step ${i + 1}: ${nd.name || 'Agent'}`,
          execution: 'sequential',
          nodes: [{ ...nd, input_mode: i === 0 ? 'goal_only' : 'all_previous' }],
        }));
      }
    }

    function onQuickSwarmFlowChange(flow) {
      if (flow !== 'multi_stage') {
        _reshapeQuickStagesForFlow(flow);
      }
      renderQuickSwarmAgents();
    }

    async function openQuickSwarmModal(overrideCfg = null) {
      await Promise.all([
        loadSkillsCatalog(false),
        sbModels.length ? Promise.resolve() : initSwarmBuilder(),
        sbMcpServers.length ? Promise.resolve() : refreshBuilderMcpServers(false),
        loadSwarmBuilderTemplates(),
      ]);

      // Sync from explicit overrideCfg (e.g. Compare/Regenerate modal) or activeConsoleCustomSwarmConfig
      const seedCfg = (overrideCfg && Array.isArray(overrideCfg.stages) && overrideCfg.stages.length)
        ? overrideCfg
        : ((typeof activeConsoleCustomSwarmConfig === 'object' && activeConsoleCustomSwarmConfig && Array.isArray(activeConsoleCustomSwarmConfig.stages) && activeConsoleCustomSwarmConfig.stages.length)
          ? activeConsoleCustomSwarmConfig
          : null);

      if (seedCfg) {
        qsStages = _scNormalizeStageList(seedCfg.stages);
        const titleInp = document.getElementById('qs-pipeline-title');
        if (titleInp) {
          titleInp.value = seedCfg.title || (typeof activeConsoleCustomSwarmLabel === 'string' ? activeConsoleCustomSwarmLabel : '') || '';
        }
      } else {
        _ensureQuickSwarmDefaults();
        const titleInp = document.getElementById('qs-pipeline-title');
        if (titleInp && !titleInp.value) titleInp.value = 'Custom Chat Swarm';
      }

      const tplSel = document.getElementById('qs-template-select');
      if (tplSel) tplSel.value = '';

      const applyLbl = document.getElementById('qs-apply-btn-label');
      if (applyLbl) {
        if (typeof _compareAwaitingQuickSwarm !== 'undefined' && _compareAwaitingQuickSwarm) {
          applyLbl.textContent = 'Apply for Comparison';
        } else if (typeof _regenAwaitingQuickSwarm !== 'undefined' && _regenAwaitingQuickSwarm) {
          applyLbl.textContent = 'Apply for Regeneration';
        } else {
          applyLbl.textContent = 'Apply to Chat';
        }
      }

      const flowSel = document.getElementById('qs-execution-flow');
      if (flowSel) {
        flowSel.value = _inferQuickFlowFromStages(qsStages);
      }

      const eng = latestStateData?.billing?.active_engine || 'vertex';
      const qBadge = document.getElementById('qs-active-engine-badge');
      if (qBadge) {
        qBadge.innerText = eng === 'studio' ? 'STUDIO FREE' : 'VERTEX AI';
        qBadge.className = eng === 'studio'
          ? 'px-2 py-0.5 rounded-full text-[10px] font-mono bg-emerald-500/15 text-emerald-400 font-bold'
          : 'px-2 py-0.5 rounded-full text-[10px] font-mono bg-indigo-500/10 text-indigo-500 font-bold';
      }

      document.getElementById('v2-quick-swarm-modal')?.classList.remove('hidden');
      renderQuickSwarmAgents();
    }

    function loadQuickSwarmTemplate(tplId) {
      if (!tplId) return;
      const tpl = sbTemplates.find(t => t.id === tplId);
      if (!tpl) return;
      qsStages = _scNormalizeStageList(tpl.stages || []);
      const titleInp = document.getElementById('qs-pipeline-title');
      if (titleInp && tpl.name) titleInp.value = tpl.name;
      if (sbModels.length) {
        const avail = new Set(sbModels.map(m => m.id));
        const fallback = _sbDefaultModel();
        qsStages.forEach(st => (st.nodes || []).forEach(nd => {
          if (!avail.has(nd.model)) _applySdkDefaultsToNode(nd, fallback, true);
        }));
      }
      const flowSel = document.getElementById('qs-execution-flow');
      if (flowSel) {
        flowSel.value = _inferQuickFlowFromStages(qsStages);
      }
      renderQuickSwarmAgents();
      if (typeof showV2Toast === 'function') showV2Toast(`Loaded template: ${tpl.name} (editable for this round)`, 'info');
    }

    function closeQuickSwarmModal() {
      document.getElementById('v2-quick-swarm-modal')?.classList.add('hidden');
      if (typeof resumeRegenerateModalAfterQuickSwarm === 'function') {
        resumeRegenerateModalAfterQuickSwarm(null);
      }
      if (typeof resumeCompareModalAfterQuickSwarm === 'function') {
        resumeCompareModalAfterQuickSwarm(null);
      }
    }

    function addQuickSwarmAgent() {
      const flow = document.getElementById('qs-execution-flow')?.value || 'sequential';
      if (flow === 'parallel_then_synth' && qsStages.length >= 2) {
        const wStage = qsStages[0];
        wStage.nodes.push(_sbCreateDefaultNode(`Worker ${wStage.nodes.length + 1}`, 'Analyze the task independently.', [], { input_mode: 'goal_only' }));
        wStage.execution = 'parallel';
        renderQuickSwarmAgents();
        return;
      }
      scAddStage('quick');
    }

    function renderQuickSwarmAgents() {
      const lbl = document.getElementById('qs-summary-label');
      const flow = document.getElementById('qs-execution-flow')?.value || _inferQuickFlowFromStages(qsStages);
      const totalNodes = qsStages.reduce((acc, s) => acc + (s.nodes || []).length, 0);
      const flowLabel = flow === 'parallel_then_synth' ? 'Parallel -> Synthesizer' : (flow === 'multi_stage' ? 'Multi-Stage' : 'Sequential');
      if (lbl) lbl.textContent = `${qsStages.length} stage${qsStages.length > 1 ? 's' : ''} • ${totalNodes} agent${totalNodes > 1 ? 's' : ''} • ${flowLabel}`;
      renderConfiguratorStages('quick');
    }

    async function saveQuickSwarmAsTemplate() {
      const titleInp = (document.getElementById('qs-pipeline-title')?.value || '').trim();
      const name = prompt('Save template as:', titleInp || 'My Custom Chat Swarm');
      if (!name || !name.trim()) return;
      try {
        const res = await fetch('/api/swarm/builder/templates', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            name: name.trim(),
            description: 'Saved from Custom Swarm Configurator',
            stages: qsStages,
          }),
        });
        const d = await res.json();
        if (d.success) {
          await loadSwarmBuilderTemplates();
          if (typeof loadConsoleSwarmTemplates === 'function') loadConsoleSwarmTemplates();
          if (typeof showV2Toast === 'function') showV2Toast(`Saved template "${name.trim()}".`, 'info');
        } else {
          alert('Save failed: ' + (d.error || 'Unknown error'));
        }
      } catch (e) {
        alert('Template save error: ' + e.message);
      }
    }

    function _serializeStagesForRun(stagesList) {
      return (stagesList || []).map(st => ({
        ...st,
        nodes: (st.nodes || []).map(nd => {
          const clean = { ...nd };
          delete clean._custom_max_tok_ui;
          if (typeof clean.stop_sequences === 'string') {
            clean.stop_sequences = clean.stop_sequences.split(',').map(s => s.trim()).filter(Boolean);
          }
          return clean;
        }),
      }));
    }

    function applyQuickSwarmToChat() {
      const flow = document.getElementById('qs-execution-flow')?.value || 'sequential';
      if (flow !== 'multi_stage') {
        _reshapeQuickStagesForFlow(flow);
      }
      const stages = _serializeStagesForRun(qsStages);
      const totalNodes = stages.reduce((acc, s) => acc + (s.nodes || []).length, 0);
      const customTitle = (document.getElementById('qs-pipeline-title')?.value || '').trim();
      const label = customTitle || `Custom (${totalNodes} agents)`;
      const appliedCfg = { title: label, stages };
      if (typeof _compareAwaitingQuickSwarm !== 'undefined' && _compareAwaitingQuickSwarm) {
        document.getElementById('v2-quick-swarm-modal')?.classList.add('hidden');
        if (typeof resumeCompareModalAfterQuickSwarm === 'function' && resumeCompareModalAfterQuickSwarm(appliedCfg)) {
          if (typeof showV2Toast === 'function') showV2Toast(`Updated ${label} for comparison.`);
          return;
        }
      }
      selectConsoleMode('custom_swarm', appliedCfg, label);
      document.getElementById('v2-quick-swarm-modal')?.classList.add('hidden');
      if (typeof resumeRegenerateModalAfterQuickSwarm === 'function' && resumeRegenerateModalAfterQuickSwarm(appliedCfg)) {
        if (typeof showV2Toast === 'function') showV2Toast(`Updated ${label} for regeneration.`);
        return;
      }
      if (typeof showV2Toast === 'function') showV2Toast(`Applied ${label} to chat. Send your prompt to run it!`);
    }

    // ========================================================
    // PER-CHAT CACHE LOG MODAL (CONSOLE TOOLS -> CACHE LOG)
    // ========================================================
    function openChatCacheLogModal() {
      document.getElementById('v2-chat-cache-log-modal')?.classList.remove('hidden');
      loadChatCacheLogModal();
    }

    function closeChatCacheLogModal() {
      document.getElementById('v2-chat-cache-log-modal')?.classList.add('hidden');
    }

    async function loadChatCacheLogModal() {
      const sumBar = document.getElementById('ccl-summary-bar');
      const body = document.getElementById('ccl-body');
      const sub = document.getElementById('ccl-subtitle');
      const sid = typeof currentConsoleSessionId !== 'undefined' ? currentConsoleSessionId : '';
      if (sub) sub.textContent = sid ? `Session: ${sid}` : 'No active chat session selected.';
      if (!sid) {
        if (sumBar) sumBar.innerHTML = '';
        if (body) body.innerHTML = '<div class="p-4 text-center txt-muted">Open or start a chat first to inspect its per-turn cache usage.</div>';
        return;
      }
      if (body) body.innerHTML = '<div class="p-4 text-center txt-muted">Loading cache telemetry...</div>';
      try {
        const res = await fetch(`/api/cache_log?session_id=${encodeURIComponent(sid)}&limit=200`);
        const d = await res.json();
        const turns = Array.isArray(d.session_turns) ? d.session_turns : [];
        const entries = Array.isArray(d.entries) ? d.entries : [];

        const totPrompt = turns.reduce((a, t) => a + (t.prompt_tokens || 0), 0);
        const totCached = turns.reduce((a, t) => a + (t.cached_tokens || 0), 0);
        const totCost = turns.reduce((a, t) => a + (t.cost_usd || 0), 0);
        const hitPct = totPrompt > 0 ? ((totCached / totPrompt) * 100).toFixed(1) : '0.0';

        if (sumBar) {
          sumBar.innerHTML = `
            <span>Turns: <strong class="txt-main">${turns.length}</strong></span>
            <span>Prompt: <strong class="txt-main">${totPrompt.toLocaleString()}</strong></span>
            <span>Cached: <strong class="text-emerald-500">${totCached.toLocaleString()}</strong></span>
            <span>Hit Rate: <strong class="text-emerald-500">${hitPct}%</strong></span>
            <span>Total Cost: <strong class="text-amber-500">$${totCost.toFixed(4)}</strong></span>
          `;
        }

        let html = '';
        if (turns.length) {
          html += `<div class="space-y-2">
            <div class="text-[11px] font-bold uppercase tracking-wider txt-muted">Per-Turn Cache Breakdown</div>
            <div class="overflow-x-auto">
              <table class="w-full text-left text-xs">
                <thead>
                  <tr class="border-b brd-soft txt-muted text-[10px] uppercase">
                    <th class="py-1.5 pr-2">Turn</th>
                    <th class="py-1.5 pr-2">Model / Mode</th>
                    <th class="py-1.5 pr-2 text-right">Prompt</th>
                    <th class="py-1.5 pr-2 text-right">Cached</th>
                    <th class="py-1.5 pr-2 text-right">Hit %</th>
                    <th class="py-1.5 pr-2 text-right">Output</th>
                    <th class="py-1.5 text-right">Cost</th>
                  </tr>
                </thead>
                <tbody class="divide-y divide-slate-800/30 font-mono">
                  ${turns.map(t => `<tr>
                    <td class="py-1.5 pr-2 font-bold txt-main">#${t.turn}</td>
                    <td class="py-1.5 pr-2"><div class="txt-main">${escapeHtml(t.model)}</div><div class="text-[10px] txt-muted truncate max-w-[220px]">${escapeHtml(t.user_preview || t.execution_mode)}</div></td>
                    <td class="py-1.5 pr-2 text-right txt-main">${(t.prompt_tokens || 0).toLocaleString()}</td>
                    <td class="py-1.5 pr-2 text-right text-emerald-500 font-bold">${(t.cached_tokens || 0).toLocaleString()}</td>
                    <td class="py-1.5 pr-2 text-right"><span class="px-1.5 py-0.5 rounded-full text-[10px] ${(t.cache_hit_pct || 0) > 0 ? 'bg-emerald-500/15 text-emerald-500' : 'bg-muted txt-muted'}">${t.cache_hit_pct || 0}%</span></td>
                    <td class="py-1.5 pr-2 text-right txt-sec">${(t.completion_tokens || 0).toLocaleString()}</td>
                    <td class="py-1.5 text-right text-amber-500">$${Number(t.cost_usd || 0).toFixed(4)}</td>
                  </tr>`).join('')}
                </tbody>
              </table>
            </div>
          </div>`;
        } else {
          html += '<div class="p-4 text-center txt-muted">No completed AI turns in this chat yet.</div>';
        }

        if (entries.length) {
          html += `<div class="pt-3 border-t brd-soft space-y-1.5">
            <div class="text-[11px] font-bold uppercase tracking-wider txt-muted">Raw 512 KB Cache Log Entries (${entries.length})</div>
            <pre class="p-3 rounded-xl bg-slate-950 text-emerald-300 font-mono text-[10px] overflow-x-auto max-h-56 custom-scroll">${escapeHtml(entries.map(e => e.raw || '').join('\n'))}</pre>
          </div>`;
        }
        if (body) body.innerHTML = html;
      } catch (e) {
        if (body) body.innerHTML = `<div class="p-4 text-rose-400">Error loading cache log: ${escapeHtml(e.message)}</div>`;
      }
    }

    // Load skills catalog on startup so dropdowns are ready
    setTimeout(() => { loadSkillsCatalog(false); }, 400);
