    // ========================================================
    // KONZOL ÉLŐ MULTI-AGENT / SWARM VIZUALIZÁLÓ (V2)
    // ========================================================
    let consoleLiveFastPollTimer = null;
    const abortedConsoleSessions = new Set();

    function startConsoleLivePolling(sid = currentConsoleSessionId, opts = {}) {
      if (sid) {
        abortedConsoleSessions.delete(sid);
        activeConsoleSends.set(sid, {
          startedAt: opts.startedAt || (Date.now() / 1000),
          abortController: opts.abortController || null,
          inflightPrompt: opts.inflightPrompt || '',
          mode: opts.mode || currentConsoleMode,
          customSwarmConfig: opts.customSwarmConfig || null
        });
      }
      renderConsoleLiveActivity();
      if (!consoleLiveFastPollTimer) {
        consoleLiveFastPollTimer = setInterval(() => { if (!v2IsPolling) updateDashboard(); }, 750);
      }
    }

    function stopConsoleLivePolling(sid = null) {
      if (sid) activeConsoleSends.delete(sid);
      else activeConsoleSends.clear();
      if (activeConsoleSends.size === 0 && activeAsyncSwarmTargets.size === 0 && consoleLiveFastPollTimer) {
        clearInterval(consoleLiveFastPollTimer);
        consoleLiveFastPollTimer = null;
      }
      renderConsoleLiveActivity();
      updateDashboard();
    }

    function _shortAgentName(name, id) {
      const m = { 'director':'Director', 'worker-1':'Architect', 'worker-2':'Backend Eng', 'worker-3':'QA / UI Eng', 'architect':'Auditor', 'feedback-fixer':'Feedback Fixer', 'aggregator':'Aggregator', 'proposer-r1':'Proposer R1', 'devil-r1':'Auditor R1', 'proposer-r2':'Proposer R2', 'devil-r2':'Auditor R2', 'judge':'Judge', 'solver-a':'Solver A', 'solver-b':'Solver B', 'verifier':'Verifier+Search', 'cross-auditor':'Cross-Audit', 'synthesizer':'Contract', 'planner':'Planner', 'generator':'Generator', 'sandbox-loop':'Sandbox 2x', 'erp-auditor':'ERP Audit', 'gui-auditor':'GUI 150% DPI', 'auditor':'Auditor', 'refiner':'Refiner', 'syntax_auditor':'Syntax', 'workflow_auditor':'Workflow', 'arbiter':'Arbiter', 'validator':'Validator', 'optimizer':'Optimizer', 'signoff':'Signoff', 'ast-indexer':'AST Indexer', 'mcp-grounding':'AST + MS MCP', 'perf-mcp-auditor':'Perf + MCP', 'logic-ux-auditor':'Logic + MCP', 'mcp-falsifier':'MCP Falsifier', 'audit-synthesizer':'Master Report' };
      return (id && m[id]) ? m[id] : (name || 'Agent').split('(')[0].trim().slice(0, 18);
    }

    function _v2NodeCard(n, nowSec) {
      const st = n.status || 'WAITING', isRun = st === 'RUNNING', isDone = st === 'COMPLETED', isFail = st === 'FAILED';
      let cls = 'brd-soft bg-muted/60 txt-muted', icon = '<i class="fa-regular fa-clock text-[10px]"></i>', tHtml = `<span>${tr('Várakozik','Waiting')}</span>`;
      if (isRun) {
        cls = 'border-indigo-500 bg-indigo-500/10 txt-main agent-node-running';
        icon = '<span class="w-2 h-2 rounded-full bg-indigo-500 animate-ping"></span>';
        const sec = n.started_at ? Math.max(0, Math.round(nowSec - n.started_at)) + 's' : tr('Fut...','Running...');
        tHtml = `<span class="v2-node-timer text-indigo-500 font-bold" ${n.started_at ? `data-started="${n.started_at}"` : ''}>${sec}</span>`;
      } else if (isDone) {
        cls = 'border-teal-500/40 bg-teal-500/10 txt-main';
        icon = '<i class="fa-solid fa-circle-check text-[10px] text-teal-500"></i>';
        tHtml = `<span class="text-teal-600">${n.elapsed_sec ? n.elapsed_sec + 's' : tr('Kész','Done')}</span>`;
      } else if (isFail) {
        cls = 'border-rose-500/40 bg-rose-500/10 text-rose-500';
        icon = '<i class="fa-solid fa-triangle-exclamation text-[10px]"></i>';
        tHtml = `<span>${tr('Hiba','Failed')}</span>`;
      }
      const cStr = Number(n.cost_usd || 0) > 0 ? `<span class="text-amber-500 font-semibold">$${Number(n.cost_usd).toFixed(3)}</span>` : '';
      const tCnt = Array.isArray(n.tool_events) && n.tool_events.length ? `<span class="text-indigo-500">🔧${n.tool_events.length}</span>` : '';
      return `<div class="px-2.5 py-1.5 rounded-xl border ${cls} min-w-[108px] max-w-[165px] text-[10px]"><div class="flex items-center justify-between gap-1 font-bold"><span class="truncate">${escapeHtml(_shortAgentName(n.name, n.id))}</span>${icon}</div><div class="flex justify-between items-center gap-1 mt-1 font-mono text-[9px] txt-muted"><span>${escapeHtml((n.model||'').replace('gemini-4-',''))}</span><span class="flex items-center gap-1">${tCnt}${cStr}${tHtml}</span></div></div>`;
    }

    function _v2Conn(prevDone, nextRun) {
      return `<div class="flex items-center px-0.5 flex-shrink-0"><div class="agent-flow-line ${nextRun ? 'active' : (prevDone ? 'done' : '')} w-4"></div><i class="fa-solid fa-caret-right text-[9px] ${nextRun ? 'text-indigo-500 animate-pulse' : (prevDone ? 'text-teal-500' : 'txt-muted')} -ml-0.5"></i></div>`;
    }

    function renderConsoleLiveActivity() {
      const widget = document.getElementById('console-live-swarm-widget');
      const loadTxt = document.getElementById('console-loading-text');
      const loadBox = document.getElementById('console-loading-indicator');
      if (!widget) return;

      const nowSec = Date.now() / 1000;
      const curSid = currentConsoleSessionId;
      const sendState = curSid ? activeConsoleSends.get(curSid) : null;
      const isCurSend = !!sendState;
      const activeMode = sendState?.mode || currentConsoleMode;
      const activeSwarms = (latestSessionsData || []).filter(s => !!s.active);
      const trackedSwId = curSid ? (activeAsyncSwarmTargets.get(curSid)?.swSessionId || (currentConsoleSessionData?.session_id === curSid ? currentConsoleSessionData?.swarm_session_id : null)) : null;
      let activeSwarm = curSid ? (activeSwarms.find(s => (trackedSwId && s.session_id === trackedSwId) || (s.conversation_id && s.conversation_id === curSid) || (s.session_id && s.session_id.includes(curSid))) || null) : null;
      if (!activeSwarm && isCurSend && activeMode !== 'standard' && activeSwarms.length) {
        activeSwarm = activeSwarms.find(s => (!s.conversation_id || s.conversation_id === curSid) && (s.mode === activeMode || (activeMode === 'custom_swarm' && s.mode === 'custom_builder') || (s.session_id && s.session_id.startsWith(activeMode + '_')))) || null;
      }
      const isSingleConsoleMode = (m) => (m === 'standard' || m === 'grill_me' || m === 'plan');
      const activeDirectList = Object.values(latestDirectData?.active_calls || {}).filter(c => c && c.status === 'RUNNING');
      let activeDirect = curSid ? (activeDirectList.find(c => c.conversation_id === curSid) || null) : null;
      if (!activeDirect && isCurSend && isSingleConsoleMode(activeMode) && activeDirectList.length) {
        activeDirect = activeDirectList.find(c => !c.conversation_id || c.conversation_id === 'unknown' || c.conversation_id === curSid) || null;
      }

      const isAborted = curSid && abortedConsoleSessions.has(curSid);
      if ((!activeSwarm && !activeDirect && !isCurSend) || (isAborted && !isCurSend)) {
        widget.classList.add('hidden');
        if (loadBox) loadBox.classList.add('hidden');
        const pIsland = document.getElementById('console-pause-island');
        if (pIsland) { pIsland.classList.add('hidden'); pIsland.innerHTML = ''; }
        document.getElementById('console-ai-suggestions')?.classList.add('hidden');
        if (loadTxt) loadTxt.innerText = tr('Vertex AI modell gondolkodik és válaszol...','Vertex AI model is thinking and responding...');
        return;
      }

      widget.classList.remove('hidden');
      if (loadBox) loadBox.classList.remove('hidden');
      const isPauseForThisChat = activeSwarm && (
        !currentConsoleSessionId ||
        (trackedSwId && activeSwarm.session_id === trackedSwId) ||
        (activeSwarm.conversation_id && activeSwarm.conversation_id === currentConsoleSessionId) ||
        (activeSwarm.session_id && activeSwarm.session_id.includes(currentConsoleSessionId))
      );
      if (isPauseForThisChat && typeof renderPauseGateInto === 'function') renderPauseGateInto('console-pause-island', activeSwarm, true);
      else {
        const pIsland = document.getElementById('console-pause-island');
        if (pIsland) { pIsland.classList.add('hidden'); pIsland.innerHTML = ''; }
      }
      if (activeSwarm && typeof renderClarificationChipsInto === 'function') renderClarificationChipsInto('console-ai-suggestions', activeSwarm);
      else document.getElementById('console-ai-suggestions')?.classList.add('hidden');

      if (activeSwarm || (isCurSend && !isSingleConsoleMode(activeMode))) {
        const mode = activeSwarm?.mode || activeMode;
        const isCustom = mode === 'custom_swarm' || mode === 'custom_builder' || activeSwarm?.session_id?.startsWith('custom_swarm_');
        const isAutoOrch = !isCustom && (mode === 'auto_orchestrator' || activeSwarm?.session_id?.startsWith('auto_orchestrator_'));
        const isPaAudit = !isCustom && (mode === 'pa_yaml_audit' || activeSwarm?.session_id?.startsWith('pa_yaml_audit_'));
        const isEns = !isCustom && (mode === 'ensemble_audit' || activeSwarm?.session_id?.startsWith('ensemble_audit_'));
        const isDeb = !isCustom && (mode === 'debate' || mode === 'debate_v2' || activeSwarm?.session_id?.startsWith('debate_'));
        const isRef = !isCustom && (mode === 'refine' || activeSwarm?.session_id?.startsWith('refine_'));
        const isCodV2 = !isCustom && (mode === 'coding_v2' || mode === 'patch_v2' || activeSwarm?.session_id?.startsWith('coding_v2_'));
        const isCod = !isCustom && (isCodV2 || mode === 'coding' || mode === 'patch' || mode === 'code_patch' || activeSwarm?.session_id?.startsWith('coding_') || activeSwarm?.session_id?.startsWith('patch_'));
        let customDefNodes = null;
        if (isCustom) {
          const cfgStages = sendState?.customSwarmConfig?.stages || activeConsoleCustomSwarmConfig?.stages;
          if (Array.isArray(cfgStages) && cfgStages.length) {
            customDefNodes = [];
            cfgStages.forEach((st, sIdx) => {
              const stNodes = Array.isArray(st.nodes) ? st.nodes : [];
              stNodes.forEach((sn, nIdx) => {
                customDefNodes.push({
                  id: `node_${sIdx + 1}_${nIdx + 1}`,
                  name: sn.name || sn.role || `Agent ${nIdx + 1}`,
                  model: sn.model || 'gemini-4-neon',
                  stage_index: sIdx + 1,
                  stage_name: st.name || `Stage ${sIdx + 1}`,
                  execution: st.execution || 'sequential',
                  status: sIdx === 0 ? 'RUNNING' : 'WAITING',
                  started_at: sIdx === 0 ? nowSec : undefined
                });
              });
            });
          }
          if (!customDefNodes || !customDefNodes.length) {
            customDefNodes = [{ id: 'custom_init', name: 'Custom Swarm', model: 'gemini-4-neon', stage_index: 1, stage_name: 'Stage 1', execution: 'sequential', status: 'RUNNING', started_at: nowSec }];
          }
        }
        const defNodes = isCustom
          ? customDefNodes
          : (isAutoOrch
          ? [{id:'director-0',name:'Director (Team Plan)',model:(document.getElementById('console-orch-model-select')?.value || 'gemini-4-neon'),stage_index:1,stage_name:'Wave 0: Director Planning',execution:'sequential',status:'RUNNING',started_at:nowSec}]
          : (isPaAudit
          ? [{id:'ast-indexer',name:'Neutral AST Indexer',model:'local-ast',status:'RUNNING',started_at:nowSec},{id:'perf-mcp-auditor',name:'Perf & Compiler (+Live MCP)',model:'gemini-4-neon',status:'WAITING'},{id:'logic-ux-auditor',name:'Logic & UX (+Live MCP)',model:'gemini-4-carbon',status:'WAITING'},{id:'mcp-falsifier',name:'Adversarial MCP Falsifier',model:'gemini-4-carbon',status:'WAITING'},{id:'audit-synthesizer',name:'Master Audit & Verified Fixes',model:'gemini-4-carbon',status:'WAITING'}]
          : (isEns
          ? [{id:'solver-a',name:'Solver A (Neon XHIGH)',model:'gemini-4-neon',status:'RUNNING',started_at:nowSec},{id:'solver-b',name:'Solver B (Carbon HIGH)',model:'gemini-4-carbon',status:'RUNNING',started_at:nowSec},{id:'verifier',name:'Fact & SDK Verifier',model:'gemini-4-neon',status:'WAITING'},{id:'cross-auditor',name:'Cross-Auditor',model:'gemini-4-carbon',status:'WAITING'},{id:'synthesizer',name:'Master Contract',model:'gemini-4-carbon',status:'WAITING'}]
          : (isDeb
          ? [{id:'proposer-r1',name:'Proposer (Round 1)',model:'gemini-4-neon',status:'RUNNING',started_at:nowSec},{id:'devil-r1',name:'Critical Auditor (Round 1)',model:'gemini-4-neon',status:'WAITING'},{id:'proposer-r2',name:'Proposer (Round 2)',model:'gemini-4-neon',status:'WAITING'},{id:'devil-r2',name:'Critical Auditor (Round 2)',model:'gemini-4-neon',status:'WAITING'},{id:'judge',name:'Grounded Judge',model:'gemini-4-neon',status:'WAITING'}]
          : (isRef ? [{id:'generator',name:'Code Generator',model:'gemini-4-neon',status:'RUNNING',started_at:nowSec},{id:'validator',name:'Code Validator',model:'gemini-4-neon',status:'WAITING'},{id:'optimizer',name:'Code Optimizer',model:'gemini-4-neon',status:'WAITING'},{id:'signoff',name:'Lead Signoff',model:'gemini-4-carbon',status:'WAITING'}]
          : (isCodV2 ? [{id:'generator',name:'Code Generator',model:'gemini-4-neon',status:'RUNNING',started_at:nowSec},{id:'sandbox-loop',name:'Sandbox 2x + Fixer',model:'gemini-4-neon',status:'WAITING'},{id:'erp-auditor',name:'ERP & Perf Auditor',model:'gemini-4-carbon',status:'WAITING'},{id:'gui-auditor',name:'150% DPI GUI Auditor',model:'gemini-4-carbon',status:'WAITING'}]
          : (isCod ? [{id:'planner',name:'Plan & Clarify',model:'gemini-4-neon',status:'RUNNING',started_at:nowSec},{id:'generator',name:'Single-Writer Implementer',model:'gemini-4-neon',status:'WAITING'},{id:'auditor',name:'Spec & Logic Auditor',model:'gemini-4-neon',status:'WAITING'},{id:'refiner',name:'Surgical Fixer',model:'gemini-4-neon',status:'WAITING'}]
          : [{id:'director',name:'Director',model:'gemini-4-carbon',status:'RUNNING',started_at:nowSec},{id:'worker-1',name:'Architect',model:'gemini-4-neon',status:'WAITING'},{id:'worker-2',name:'Backend Eng',model:'gemini-4-neon',status:'WAITING'},{id:'worker-3',name:'QA / UI Eng',model:'gemini-4-neon',status:'WAITING'},{id:'architect',name:'Auditor',model:'gemini-4-neon',status:'WAITING'},{id:'aggregator',name:'Aggregator',model:'gemini-4-carbon',status:'WAITING'}])))))));
        window._lastKnownSwarmNodes = window._lastKnownSwarmNodes || {};
        if (activeSwarm?.nodes?.length && curSid) {
          window._lastKnownSwarmNodes[curSid] = activeSwarm.nodes;
        }
        const nodes = activeSwarm?.nodes?.length ? activeSwarm.nodes : (curSid && window._lastKnownSwarmNodes[curSid]?.length ? window._lastKnownSwarmNodes[curSid] : defNodes);
        const phase = activeSwarm?.paused
          ? (activeSwarm?.pause_reason || 'Paused — awaiting plan approval')
          : (activeSwarm?.current_phase_name || tr('Ügynökök inicializálása...','Initializing agents...'));
        let tStart = sendState?.startedAt || nowSec;
        if (activeSwarm?.start_time) { const p = activeSwarm.start_time.split(/[- :]/); if (p.length >= 6) tStart = new Date(p[0], p[1]-1, p[2], p[3], p[4], p[5]).getTime()/1000; }

        let pipeHtml = '';
        if (isPaAudit && nodes.length >= 5 && nodes[0]?.id === 'ast-indexer') {
          const par = [nodes[1], nodes[2]], pRun = par.some(x => x.status==='RUNNING'), pDone = par.every(x => x.status==='COMPLETED');
          pipeHtml = `<div class="flex items-center gap-1 overflow-x-auto custom-scroll py-1">${_v2NodeCard(nodes[0], nowSec)}${_v2Conn(nodes[0].status==='COMPLETED', pRun)}<div class="flex flex-col px-2 py-1 rounded-xl border border-dashed ${pRun?'border-teal-500 bg-teal-500/5':'brd-soft'} flex-shrink-0"><span class="text-[9px] font-mono font-bold ${pRun?'text-teal-500':'txt-muted'} mb-1">${pRun?'🔀 2× Parallel + Live MCP':'Dual Discoverers + MCP'}</span><div class="flex gap-1.5">${par.map(x=>_v2NodeCard(x,nowSec)).join('')}</div></div>${_v2Conn(pDone, nodes[3].status==='RUNNING')}${_v2NodeCard(nodes[3], nowSec)}${_v2Conn(nodes[3].status==='COMPLETED', nodes[4].status==='RUNNING')}${_v2NodeCard(nodes[4], nowSec)}</div>`;
        } else if (isPaAudit && nodes.length >= 4 && nodes[0]?.id === 'mcp-grounding') {
          const par = [nodes[1], nodes[2]], pRun = par.some(x => x.status==='RUNNING'), pDone = par.every(x => x.status==='COMPLETED');
          pipeHtml = `<div class="flex items-center gap-1 overflow-x-auto custom-scroll py-1">${_v2NodeCard(nodes[0], nowSec)}${_v2Conn(nodes[0].status==='COMPLETED', pRun)}<div class="flex flex-col px-2 py-1 rounded-xl border border-dashed ${pRun?'border-teal-500 bg-teal-500/5':'brd-soft'} flex-shrink-0"><span class="text-[9px] font-mono font-bold ${pRun?'text-teal-500':'txt-muted'} mb-1">${pRun?'🔀 2× Parallel Audit':'Dual Auditors'}</span><div class="flex gap-1.5">${par.map(x=>_v2NodeCard(x,nowSec)).join('')}</div></div>${_v2Conn(pDone, nodes[3].status==='RUNNING')}${_v2NodeCard(nodes[3], nowSec)}</div>`;
        } else if (isEns && nodes.length >= 5 && nodes[0]?.id === 'solver-a') {
          const p = [nodes[0], nodes[1]], tail = nodes.slice(2), pRun = p.some(x => x.status==='RUNNING'), pDone = p.every(x => x.status==='COMPLETED');
          pipeHtml = `<div class="flex items-center gap-1 overflow-x-auto custom-scroll py-1"><div class="flex flex-col px-2 py-1 rounded-xl border border-dashed ${pRun?'border-indigo-500 bg-indigo-500/5':'brd-soft'} flex-shrink-0"><span class="text-[9px] font-mono font-bold ${pRun?'text-indigo-500':'txt-muted'} mb-1">${pRun?tr('🔀 2× Párhuzamos','🔀 2× Parallel'):tr('Független Tervezők','Independent Solvers')}</span><div class="flex gap-1.5">${p.map(x=>_v2NodeCard(x,nowSec)).join('')}</div></div>${tail.map((tn,i)=>_v2Conn(i===0?pDone:tail[i-1].status==='COMPLETED', tn.status==='RUNNING')+_v2NodeCard(tn,nowSec)).join('')}</div>`;
        } else if (!isDeb && !isRef && !isCod && nodes.length >= 6 && nodes[1]?.id === 'worker-1') {
          const w = [nodes[1], nodes[2], nodes[3]], tail = nodes.slice(4), wRun = w.some(x => x.status==='RUNNING'), wDone = w.every(x => x.status==='COMPLETED');
          pipeHtml = `<div class="flex items-center gap-1 overflow-x-auto custom-scroll py-1">${_v2NodeCard(nodes[0], nowSec)}${_v2Conn(nodes[0].status==='COMPLETED', wRun)}<div class="flex flex-col px-2 py-1 rounded-xl border border-dashed ${wRun?'border-indigo-500 bg-indigo-500/5':'brd-soft'} flex-shrink-0"><span class="text-[9px] font-mono font-bold ${wRun?'text-indigo-500':'txt-muted'} mb-1">${wRun?tr('🔀 3× Párhuzamosan','🔀 3× Parallel'):tr('3× Szakértő','3× Specialists')}</span><div class="flex gap-1.5">${w.map(x=>_v2NodeCard(x,nowSec)).join('')}</div></div>${tail.map((tn,i)=>_v2Conn(i===0?wDone:tail[i-1].status==='COMPLETED', tn.status==='RUNNING')+_v2NodeCard(tn,nowSec)).join('')}</div>`;
        } else if (isCod && nodes.length >= 4 && nodes[1]?.id === 'syntax_auditor') {
          const w = [nodes[1], nodes[2]], wRun = w.some(x => x.status==='RUNNING'), wDone = w.every(x => x.status==='COMPLETED');
          pipeHtml = `<div class="flex items-center gap-1 overflow-x-auto custom-scroll py-1">${_v2NodeCard(nodes[0], nowSec)}${_v2Conn(nodes[0].status==='COMPLETED', wRun)}<div class="flex flex-col px-2 py-1 rounded-xl border border-dashed ${wRun?'border-indigo-500 bg-indigo-500/5':'brd-soft'} flex-shrink-0"><span class="text-[9px] font-mono font-bold ${wRun?'text-indigo-500':'txt-muted'} mb-1">${wRun?tr('🔀 Párhuzamos Kettős Audit','🔀 Parallel Dual Audit'):tr('Kettős Audit','Dual Audit')}</span><div class="flex gap-1.5">${w.map(x=>_v2NodeCard(x,nowSec)).join('')}</div></div>${_v2Conn(wDone, nodes[3].status==='RUNNING')}${_v2NodeCard(nodes[3], nowSec)}</div>`;
        } else if (isCustom || nodes.some(n => n.stage_index != null)) {
          const stages = [];
          const stageMap = new Map();
          nodes.forEach((n, idx) => {
            const sk = n.stage_index != null ? String(n.stage_index) : ('s_' + idx);
            if (!stageMap.has(sk)) {
              const entry = { key: sk, name: n.stage_name || ('Stage ' + sk), execution: n.execution || 'sequential', items: [] };
              stageMap.set(sk, entry);
              stages.push(entry);
            }
            stageMap.get(sk).items.push(n);
          });
          pipeHtml = `<div class="flex items-center gap-1 overflow-x-auto custom-scroll py-1">` + stages.map((st, si) => {
            const prevDone = si > 0 && stages[si - 1].items.every(x => x.status === 'COMPLETED');
            const curRun = st.items.some(x => x.status === 'RUNNING');
            const conn = si === 0 ? '' : _v2Conn(prevDone, curRun);
            if (st.items.length > 1 || st.execution === 'parallel') {
              const lbl = st.items.length > 1 ? `🔀 ${st.items.length}× Parallel` : st.name;
              return `${conn}<div class="flex flex-col px-2 py-1 rounded-xl border border-dashed ${curRun ? 'border-indigo-500 bg-indigo-500/5' : 'brd-soft'} flex-shrink-0"><span class="text-[9px] font-mono font-bold ${curRun ? 'text-indigo-500' : 'txt-muted'} mb-1">${escapeHtml(lbl)}</span><div class="flex gap-1.5">${st.items.map(x => _v2NodeCard(x, nowSec)).join('')}</div></div>`;
            }
            return `${conn}${_v2NodeCard(st.items[0], nowSec)}`;
          }).join('') + `</div>`;
        } else {
          pipeHtml = `<div class="flex items-center gap-1 overflow-x-auto custom-scroll py-1">${nodes.map((n,i)=>(i===0?'':_v2Conn(nodes[i-1].status==='COMPLETED',n.status==='RUNNING'))+_v2NodeCard(n,nowSec)).join('')}</div>`;
        }

        const runNodes = nodes.filter(n => n.status === 'RUNNING');
        const ticker = runNodes.map(rn => {
          const rawSn = (rn.live_thought || '').trim();
          if (!rawSn) return '';
          const sn = rawSn.slice(-520);
          return `<div class="text-[10px] font-mono txt-sec whitespace-pre-wrap leading-relaxed bg-muted/40 rounded-lg px-2.5 py-1.5 border brd-soft max-h-28 overflow-y-auto custom-scroll"><strong class="text-indigo-500">[${escapeHtml(_shortAgentName(rn.name, rn.id))}]</strong>\n${escapeHtml(sn)}</div>`;
        }).filter(Boolean).join('');

        if (loadTxt) {
          loadTxt.innerText = activeSwarm?.paused
            ? 'Paused — review and approve the brigade plan above'
            : (runNodes.length ? `${tr('Dolgozik:','Running:')} ${runNodes.map(r=>_shortAgentName(r.name,r.id)).join(', ')}` : phase);
        }
        const modeBadgeLbl = isCustom
          ? '🧩 Custom Swarm'
          : (isAutoOrch
          ? '🧠 Auto Orchestrator'
          : (isPaAudit
          ? '🛡️ PA YAML Audit'
          : (isEns
          ? '🧬 Ensemble Audit'
          : (isDeb
          ? (mode === 'debate_v2' ? tr('🏛️ Vita V2','🏛️ Debate V2') : tr('⚖️ Vita','⚖️ Debate'))
          : (isRef ? '🔧 Refiner' : (isCodV2 ? '🛠️ Coding V2' : (isCod ? '💻 Coding' : '🐝 Swarm')))))));
        const toolEvs = Array.isArray(activeSwarm?.tool_events) ? activeSwarm.tool_events : [];
        const liveToolFeed = toolEvs.length ? `<div class="mt-1.5 pt-1.5 border-t brd-soft space-y-1">
          <div class="flex items-center justify-between text-[10px] font-mono">
            <span class="font-bold txt-main">🔧 ${tr('Élő fájl-lekérdezések & tool hívások','Live File Reads & Tool Calls')} (${toolEvs.length})</span>
            <button type="button" onclick="switchV2View('swarm'); setTimeout(()=>switchV2SwarmSub('tools'), 80);" class="text-indigo-500 hover:underline cursor-pointer font-semibold">${tr('Teljes Tool Feed ↗','Full Tool Feed ↗')}</button>
          </div>
          <div class="max-h-32 overflow-y-auto custom-scroll space-y-1">
            ${toolEvs.slice(-5).reverse().map(ev => {
              const fb = ev.file_path ? String(ev.file_path).split(/[\\/]/).pop() : '';
              const lr = ev.start_line != null ? ` L${ev.start_line}-${ev.end_line ?? ''}` : '';
              const pt = ev.pattern ? ` "${String(ev.pattern).slice(0, 28)}"` : '';
              const tc = ev.turn_cost_usd ? `+$${Number(ev.turn_cost_usd).toFixed(4)}` : '';
              const th = ev.turn_thought ? ` — ${String(ev.turn_thought).replace(/\s+/g, ' ').slice(0, 120)}` : '';
              return `<div class="text-[10px] font-mono bg-muted/40 rounded-lg px-2 py-1 border brd-soft flex items-start justify-between gap-2"><div class="min-w-0 truncate"><span class="text-indigo-500 font-bold">[${escapeHtml(ev.agent_id || ev.agent || 'agent')}]</span> <span class="text-teal-600 font-semibold">${escapeHtml(ev.tool || '')}</span> <span class="txt-main">${escapeHtml(fb + lr + pt)}</span><span class="txt-muted">${escapeHtml(th)}</span></div>${tc ? `<span class="text-amber-500 font-semibold flex-shrink-0">${tc}</span>` : ''}</div>`;
            }).join('')}
          </div>
        </div>` : '';
        const liveCostBadge = Number(activeSwarm?.total_cost_usd || 0) > 0
          ? `<span class="px-2 py-0.5 rounded-full bg-amber-500/10 border border-amber-500/30 text-amber-500 font-bold">💰 $${Number(activeSwarm.total_cost_usd).toFixed(4)}</span>`
          : '';
        widget.innerHTML = `<div class="flex flex-wrap items-center justify-between gap-2 mb-1.5"><div class="flex items-center gap-2 min-w-0"><span class="px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-indigo-500/15 text-indigo-500">${modeBadgeLbl}</span><span class="text-xs font-semibold txt-main truncate">${escapeHtml(phase)}</span></div><div class="flex items-center gap-2 text-[10px] font-mono">${liveCostBadge}<span id="v2-live-total-timer" data-started="${tStart}" class="px-2 py-0.5 rounded-full bg-muted border brd-soft font-bold txt-main">${Math.max(0,Math.round(nowSec-tStart))}s</span><button type="button" onclick="switchV2View('swarm')" class="px-2 py-0.5 rounded-full bg-indigo-500/10 text-indigo-500 font-semibold cursor-pointer" title="${tr('Ugrás a Swarm stúdió nézetbe a futás megtekintéséhez','Switch to Swarm Studio view')}">${tr('Swarm stúdió ↗','Swarm Studio ↗')}</button></div></div>${pipeHtml}${ticker?`<div class="mt-1.5 pt-1.5 border-t brd-soft space-y-0.5">${ticker}</div>`:''}${liveToolFeed}`;
        return;
      }

      const dModel = activeDirect?.model || document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      const dStart = activeDirect?.start_timestamp || sendState?.startedAt || nowSec;
      const snip = (activeDirect?.live_thought || '').replace(/\s+/g, ' ').trim().slice(-180);
      const chatDirectCalls = curSid ? activeDirectList.filter(c => c.conversation_id === curSid) : (activeDirect ? [activeDirect] : []);
      if (activeDirect && !chatDirectCalls.some(c => c.call_id === activeDirect.call_id)) chatDirectCalls.push(activeDirect);
      window._activeConsoleDirectCallId = activeDirect?.call_id || (chatDirectCalls.length ? chatDirectCalls[chatDirectCalls.length - 1].call_id : null);
      if (loadTxt) loadTxt.innerText = isEn() ? `Vertex AI (${dModel}) is thinking and responding...` : `Vertex AI (${dModel}) gondolkodik és válaszol...`;
      if (chatDirectCalls.length > 0) {
        widget.innerHTML = `<div class="space-y-1.5">` + chatDirectCalls.map(c => {
          const cm = c.model || dModel;
          const cs = c.start_timestamp || nowSec;
          const cSnip = (c.live_thought || '').replace(/\s+/g, ' ').trim().slice(-160);
          return `<div class="flex items-center justify-between gap-2 text-xs">
            <div class="flex items-center gap-2 min-w-0">
              <span class="px-2.5 py-0.5 rounded-full bg-indigo-500/15 text-indigo-500 font-mono font-bold flex-shrink-0">${escapeHtml(cm)}</span>
              <span class="text-[10px] font-mono txt-muted flex-shrink-0">${escapeHtml(c.call_id || '')}</span>
              <span class="txt-sec font-mono truncate">${escapeHtml(cSnip || 'Streaming internal reasoning...')}</span>
            </div>
            <div class="flex items-center gap-1.5 flex-shrink-0">
              <span class="v2-node-timer px-2 py-0.5 rounded-full bg-muted border brd-soft font-mono font-bold" data-started="${cs}">${Math.max(0,Math.round(nowSec-cs))}s</span>
              <button type="button" onclick="forceKillCurrentConsoleCall('${escapeHtml(c.call_id || '')}')" class="px-2.5 py-0.5 rounded-full bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-500 text-[10px] font-semibold cursor-pointer flex items-center gap-1" title="Stop this call (${escapeHtml(c.call_id || '')})">
                <i class="fa-solid fa-stop text-[9px]"></i> Stop
              </button>
            </div>
          </div>`;
        }).join('') + `</div>`;
      } else {
        widget.innerHTML = `<div class="flex items-center justify-between gap-2 text-xs"><div class="flex items-center gap-2 min-w-0"><span class="px-2.5 py-0.5 rounded-full bg-indigo-500/15 text-indigo-500 font-mono font-bold">${escapeHtml(dModel)}</span><span class="txt-sec font-mono truncate">${escapeHtml(snip || 'Streaming internal reasoning...')}</span></div><span id="v2-live-total-timer" data-started="${dStart}" class="px-2 py-0.5 rounded-full bg-muted border brd-soft font-mono font-bold">${Math.max(0,Math.round(nowSec-dStart))}s</span></div>`;
      }
    }

    setInterval(() => {
      const tt = document.getElementById('v2-live-total-timer');
      if (tt?.dataset.started) tt.innerText = Math.max(0, Math.round(Date.now()/1000 - parseFloat(tt.dataset.started))) + 's';
      document.querySelectorAll('.v2-node-timer[data-started]').forEach(el => {
        el.innerText = Math.max(0, Math.round(Date.now()/1000 - parseFloat(el.dataset.started))) + 's';
      });
    }, 1000);

    function showV2Toast(msg) {
      let t = document.getElementById('v2-toast');
      if (!t) {
        t = document.createElement('div');
        t.id = 'v2-toast';
        t.className = 'fixed bottom-5 right-5 z-50 px-4 py-2.5 rounded-2xl bg-slate-900 text-white text-xs font-semibold shadow-xl border border-indigo-500/40 transition-all';
        document.body.appendChild(t);
      }
      t.innerText = msg;
      t.classList.remove('hidden');
      clearTimeout(window._v2ToastTm);
      window._v2ToastTm = setTimeout(() => t.classList.add('hidden'), 3200);
    }
    window.showToast = function(msg) { showV2Toast(msg); };

    async function restartServiceFromUi(force = false) {
      const btn = document.getElementById('v2-restart-btn');
      const icon = document.getElementById('v2-restart-icon');
      const badge = document.getElementById('v2-status-badge');
      if (btn && btn.dataset.restarting === '1' && !force) return;

      const setRestartUi = (active) => {
        if (btn) {
          btn.disabled = active;
          btn.dataset.restarting = active ? '1' : '0';
          btn.classList.toggle('opacity-60', active);
          btn.classList.toggle('cursor-wait', active);
        }
        if (icon) icon.classList.toggle('animate-spin', active);
        if (badge && active) {
          badge.className = 'hidden md:flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[11px] font-semibold bg-amber-500/15 text-amber-600 border border-amber-500/30';
          badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-amber-500 animate-ping"></span><span>${tr('ÚJRAINDÍTÁS...','RESTARTING...')}</span>`;
        }
      };

      try {
        setRestartUi(true);
        const resp = await fetch('/api/admin/restart', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ check_active: true, force: !!force })
        });
        const data = await resp.json().catch(() => ({}));

        if (data.blocked) {
          setRestartUi(false);
          const swCount = data.active_swarms || 0;
          const dirCount = data.active_direct || 0;
          const ok = confirm(tr(
            `⚠️ Jelenleg aktív háttérfeladat fut (Swarm: ${swCount}, Közvetlen hívás: ${dirCount})!\n\nAz újraindítás megszakítja a folyamatban lévő hívásokat. Biztosan újraindítod a szervizt?`,
            `⚠️ Active background tasks are currently running (Swarm: ${swCount}, Direct calls: ${dirCount})!\n\nRestarting will interrupt active calls. Restart the service anyway?`
          ));
          if (ok) {
            return await restartServiceFromUi(true);
          }
          if (typeof pollAll === 'function') pollAll();
          return;
        }

        const prevBootId = data.previous_boot_id || '';
        showV2Toast(tr('🔄 Háttérszerviz újraindítása folyamatban (~3 mp)...', '🔄 Restarting background service (~3s)...'));

        const startedAt = Date.now();
        await new Promise(r => setTimeout(r, 1400));

        let backOnline = false;
        while (Date.now() - startedAt < 25000) {
          try {
            const probe = await fetch(`/api/state?_ts=${Date.now()}`, { cache: 'no-store' });
            if (probe.ok) {
              const st = await probe.json().catch(() => null);
              if (st && (!prevBootId || (st.server_boot_id && st.server_boot_id !== prevBootId))) {
                backOnline = true;
                break;
              }
            }
          } catch (_) {}
          await new Promise(r => setTimeout(r, 600));
        }

        setRestartUi(false);
        if (backOnline) {
          showV2Toast(tr('✅ Háttérszerviz sikeresen újraindítva!', '✅ Background service restarted!'));
          if (typeof pollAll === 'function') await pollAll();
        } else {
          showV2Toast(tr('⚠️ Az újraindítás tovább tart a vártnál, frissítsd az oldalt pár másodperc múlva.', '⚠️ Restart is taking longer than expected, refresh in a few seconds.'));
        }
      } catch (e) {
        setRestartUi(false);
        showV2Toast(tr('Újraindítási hiba: ', 'Restart error: ') + e.message);
      }
    }

    async function clearAllConsoleSessions() {
      if (!confirm(tr('Biztosan törlöd az ÖSSZES mentett konzol csevegést, hogy tiszta lappal indulj?\n\n(SZIGORÚ GARANCIA: Az Antigravity és Google AI Studio élő fájljaihoz és a Google Drive-hoz a rendszer nem nyúl, és a Config/Backups mappába automatikus zip mentés készül!)', 'Delete ALL saved console chats to start with a clean slate?\n\n(STRICT GUARANTEE: Live Antigravity and AI Studio files are untouched, and an automatic zip backup is created in Config/Backups!)'))) return;
      try {
        const r = await fetch('/api/console/sessions/clear_all', { method: 'POST', headers: {'Content-Type':'application/json'}, body: '{}' });
        const d = await r.json();
        if (d.success) {
          currentConsoleSessionId = null;
          currentConsoleSessionData = null;
          await loadConsoleSessions(false);
          renderConsoleChat();
          showV2Toast(d.message || tr('Minden csevegés törölve, tiszta lap létrehozva.', 'All chats deleted, clean slate created.'));
        } else {
          showV2Toast(d.error || tr('Hiba történt a törléskor', 'Failed to clear chats'));
        }
      } catch (e) {
        showV2Toast(tr('Hálózati hiba: ', 'Network error: ') + e.message);
      }
    }

    const _pauseGateFp = {};
    const _REVIEW_PLAN_MODELS = ['gemini-4-neon', 'gemini-4-carbon', 'gemini-4-argon', 'gemini-4-hydrogen', 'gemini-3.1-pro-preview'];
    const _REVIEW_PLAN_THINKING = ['HIGH', 'MEDIUM', 'LOW'];

    function renderPauseGateInto(containerId, s) {
      const box = document.getElementById(containerId);
      if (!box) return;
      if (!s || !s.paused) {
        box.classList.add('hidden');
        box.innerHTML = '';
        delete _pauseGateFp[containerId];
        return;
      }
      box.classList.remove('hidden');
      const rpd = s.review_plan_data;
      const fp = rpd
        ? `${s.session_id}_rpd_${rpd.wave_idx}_${(rpd.agents || []).length}`
        : `${s.session_id}_${s.paused}_${(s.pause_questions || []).length}_${s.pause_reason || ''}`;
      const inpId = `${containerId}-reply-input`;
      const existingInp = document.getElementById(inpId);

      if (_pauseGateFp[containerId] === fp && existingInp) {
        return;
      }
      _pauseGateFp[containerId] = fp;

      if (rpd && Array.isArray(rpd.agents)) {
        window._activeReviewPlanData = window._activeReviewPlanData || {};
        window._activeReviewPlanData[containerId] = rpd;

        const cardsHtml = rpd.agents.map((ag, idx) => {
          const modelOpts = _REVIEW_PLAN_MODELS.map(m =>
            `<option value="${escapeHtml(m)}" ${ag.model === m ? 'selected' : ''}>${escapeHtml(m)}</option>`
          ).join('');
          const thOpts = _REVIEW_PLAN_THINKING.map(t =>
            `<option value="${escapeHtml(t)}" ${(ag.thinking_level || 'HIGH').toUpperCase() === t ? 'selected' : ''}>${escapeHtml(t)}</option>`
          ).join('');
          return `
            <div class="rounded-xl border brd-soft bg-island/90 p-3 flex flex-col gap-2 shadow-xs" data-plan-card="${idx}">
              <div class="flex items-center justify-between gap-2">
                <label class="flex items-center gap-2 min-w-0 cursor-pointer">
                  <input type="checkbox" id="${containerId}-ag-en-${idx}" ${ag.enabled !== false ? 'checked' : ''} class="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500 cursor-pointer" />
                  <span class="text-xs font-bold txt-main truncate" title="${escapeHtml(ag.role || '')}">${escapeHtml(ag.role || ('Agent ' + (idx + 1)))}</span>
                </label>
                <div class="flex items-center gap-1 flex-shrink-0">
                  <span class="px-1.5 py-0.5 rounded bg-muted font-mono text-[9px] txt-muted">${escapeHtml(ag.id || '')}</span>
                  ${ag.use_local_tools ? '<span class="px-1.5 py-0.5 rounded bg-indigo-500/10 text-indigo-500 font-mono text-[9px] font-semibold">Tools</span>' : ''}
                </div>
              </div>
              <div class="grid grid-cols-2 gap-1.5">
                <select id="${containerId}-ag-mod-${idx}" class="rounded-lg border brd-soft bg-muted/60 px-2 py-1 text-[10px] font-mono txt-main cursor-pointer">
                  ${modelOpts}
                </select>
                <select id="${containerId}-ag-th-${idx}" class="rounded-lg border brd-soft bg-muted/60 px-2 py-1 text-[10px] font-mono txt-main cursor-pointer">
                  ${thOpts}
                </select>
              </div>
              <textarea id="${containerId}-ag-brief-${idx}" rows="3" class="w-full rounded-lg border brd-soft bg-muted/40 px-2.5 py-1.5 text-[11px] txt-sec leading-relaxed resize-y custom-scroll">${escapeHtml(ag.brief || '')}</textarea>
            </div>`;
        }).join('');

        const mcpGapsHtml = (rpd.external_mcp_gaps && rpd.external_mcp_gaps.length)
          ? `<div class="flex flex-wrap items-center gap-1.5 text-[10px]"><span class="font-semibold text-amber-600">External MCP gaps:</span>${rpd.external_mcp_gaps.map(g => `<span class="px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-600 font-mono">${escapeHtml(g)}</span>`).join('')}</div>`
          : '';

        box.innerHTML = `
          <div class="flex flex-wrap items-center justify-between gap-2 pb-2 border-b brd-soft">
            <div class="flex items-center gap-2 min-w-0">
              <span class="px-2.5 py-0.5 rounded-full bg-amber-500/15 text-amber-600 text-[10px] font-bold flex items-center gap-1 flex-shrink-0"><i class="fa-solid fa-users-gear"></i> Wave ${rpd.wave_idx || 1} Brigade Plan</span>
              <span class="text-xs font-bold txt-main truncate">${escapeHtml(rpd.wave_title || 'Execution Plan')}</span>
            </div>
            <span class="text-[10px] font-mono txt-muted flex-shrink-0">Indefinite wait • Editable</span>
          </div>
          ${(rpd.analysis_summary || rpd.cache_strategy) ? `
            <div class="grid grid-cols-1 md:grid-cols-2 gap-2 text-[11px]">
              ${rpd.analysis_summary ? `<div class="rounded-lg bg-muted/50 px-2.5 py-1.5 border brd-soft"><span class="font-semibold txt-main">Analysis:</span> <span class="txt-sec">${escapeHtml(rpd.analysis_summary)}</span></div>` : ''}
              ${rpd.cache_strategy ? `<div class="rounded-lg bg-muted/50 px-2.5 py-1.5 border brd-soft"><span class="font-semibold txt-main">Cache strategy:</span> <span class="txt-sec">${escapeHtml(rpd.cache_strategy)}</span></div>` : ''}
            </div>` : ''}
          ${mcpGapsHtml}
          <div class="grid grid-cols-1 md:grid-cols-2 gap-2.5 max-h-[340px] overflow-y-auto custom-scroll pr-1">
            ${cardsHtml}
          </div>
          <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 pt-2 border-t brd-soft">
            <input id="${inpId}" type="text" onkeydown="if(event.key==='Enter') submitReviewPlanDashboard('${escapeHtml(s.session_id)}','${containerId}',false)" placeholder="Optional extra instructions for this wave..." class="flex-1 min-w-[200px] rounded-xl border brd-soft bg-island px-3 py-2 text-xs txt-main" />
            <div class="flex items-center gap-2 self-end sm:self-auto flex-shrink-0">
              <button type="button" onclick="submitReviewPlanDashboard('${escapeHtml(s.session_id)}','${containerId}',false)" class="px-4 py-2 rounded-full bg-teal-600 hover:bg-teal-500 text-white text-xs font-bold cursor-pointer transition-all shadow-md flex items-center gap-1.5"><i class="fa-solid fa-rocket"></i> Approve & Launch Wave</button>
              <button type="button" onclick="submitReviewPlanDashboard('${escapeHtml(s.session_id)}','${containerId}',true)" class="px-3.5 py-2 rounded-full bg-rose-500/15 hover:bg-rose-500/25 text-rose-500 text-xs font-semibold cursor-pointer transition-all">Abort</button>
            </div>
          </div>`;
        return;
      }

      const qs = (s.pause_questions || []).map(q => `<li class="text-xs txt-main whitespace-pre-wrap leading-relaxed py-1">• ${escapeHtml(q)}</li>`).join('');
      const mf = (s.missing_files || []).map(f => `<span class="px-2 py-0.5 rounded-full bg-rose-500/15 text-rose-500 font-mono text-[10px]">⚠️ ${escapeHtml(f)}</span>`).join('');
      const currentVal = existingInp ? existingInp.value : '';
      box.innerHTML = `
        <div class="flex flex-wrap items-center justify-between gap-2">
          <div class="text-xs font-bold text-amber-600 flex items-center gap-1.5"><i class="fa-solid fa-pause-circle"></i> <span>${tr('SZÜNETELTETVE:','PAUSED:')} ${escapeHtml(s.pause_reason || tr('Pontosítás szükséges','Clarification needed'))}</span></div>
          <span class="text-[10px] font-mono txt-muted">${tr('Végtelenített várakozás (nincs timeout)','Indefinite wait (no timeout)')}</span>
        </div>
        ${qs ? `<ul class="space-y-0.5 pl-1 max-h-60 overflow-y-auto">${qs}</ul>` : ''}
        ${mf ? `<div class="flex flex-wrap gap-1">${mf}</div>` : ''}
        <div class="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 pt-1">
          <textarea id="${inpId}" rows="3" onkeydown="if(event.key==='Enter' && (event.ctrlKey || event.metaKey)) submitPauseResume('${escapeHtml(s.session_id)}','${inpId}',false)" placeholder="${tr('Írd be a választ vagy jóváhagyást a folytatáshoz (Ctrl+Enter a küldéshez)...','Enter your reply or approval to resume (Ctrl+Enter to send)...')}" class="pause-reply-textarea flex-1 min-w-[200px] rounded-xl px-3.5 py-2.5 text-xs font-medium leading-relaxed resize-y custom-scroll shadow-inner">${escapeHtml(currentVal)}</textarea>
          <div class="flex items-center gap-2 self-end sm:self-auto flex-shrink-0">
            <button type="button" onclick="submitPauseResume('${escapeHtml(s.session_id)}','${inpId}',false)" class="px-4 py-2 rounded-full bg-teal-600 hover:bg-teal-500 text-white text-xs font-bold cursor-pointer transition-all shadow-md flex items-center gap-1.5" title="${tr('Jóváhagyás és folytatás a megadott válasszal','Approve and continue with given reply')}"><i class="fa-solid fa-play"></i> ${tr('Folytatás','Resume')}</button>
            <button type="button" onclick="submitPauseResume('${escapeHtml(s.session_id)}','${inpId}',true)" class="px-3.5 py-2 rounded-full bg-rose-500/15 hover:bg-rose-500/25 text-rose-500 text-xs font-semibold cursor-pointer transition-all" title="${tr('Megszakítás','Abort')}">${tr('Megszakítás','Abort')}</button>
          </div>
        </div>`;
    }

    async function submitReviewPlanDashboard(swSid, containerId, abort) {
      const rpd = (window._activeReviewPlanData || {})[containerId];
      const inp = document.getElementById(`${containerId}-reply-input`);
      const steer = inp ? inp.value.trim() : '';
      let reply = steer;
      if (!abort && rpd && Array.isArray(rpd.agents)) {
        const editedAgents = rpd.agents.map((ag, idx) => ({
          id: ag.id,
          role: ag.role,
          use_local_tools: ag.use_local_tools,
          enabled: document.getElementById(`${containerId}-ag-en-${idx}`)?.checked !== false,
          model: document.getElementById(`${containerId}-ag-mod-${idx}`)?.value || ag.model,
          thinking_level: document.getElementById(`${containerId}-ag-th-${idx}`)?.value || ag.thinking_level,
          brief: document.getElementById(`${containerId}-ag-brief-${idx}`)?.value ?? ag.brief,
        }));
        reply = '__PLAN_OVERRIDES__:' + JSON.stringify({ agents: editedAgents, steer });
      }
      delete _pauseGateFp['v2-swarm-pause-island'];
      delete _pauseGateFp['console-pause-island'];
      await fetch('/api/swarm/resume', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ session_id: swSid, reply, extra_files: stagedAttachments || [], abort }) });
      if (inp) inp.value = '';
      showV2Toast(abort ? 'Swarm aborted' : 'Wave approved & launched!');
      updateDashboard();
    }

    async function submitPauseResume(swSid, inputId, abort) {
      const inp = document.getElementById(inputId);
      const reply = inp ? inp.value.trim() : '';
      delete _pauseGateFp['v2-swarm-pause-island'];
      delete _pauseGateFp['console-pause-island'];
      await fetch('/api/swarm/resume', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ session_id: swSid, reply, extra_files: stagedAttachments || [], abort }) });
      if (inp) inp.value = '';
      showV2Toast(abort ? tr('Swarm megszakítva','Swarm aborted') : tr('✓ Swarm folytatva!','✓ Swarm resumed!'));
      updateDashboard();
    }

    function renderClarificationChipsInto(containerId, s) {
      const box = document.getElementById(containerId);
      if (!box) return;
      const sugs = (s && s.active && !s.paused && s.suggested_clarifications) ? s.suggested_clarifications : [];
      if (!sugs.length) { box.classList.add('hidden'); return; }
      box.classList.remove('hidden');
      box.innerHTML = `<span class="text-[11px] font-semibold text-indigo-500 flex items-center gap-1"><i class="fa-solid fa-wand-magic-sparkles"></i> ${tr('Gyors pontosítás:','Quick clarification:')}</span>` +
        sugs.map(sg => `<button type="button" onclick="sendSwarmClarification(${escapeHtml(JSON.stringify(s.session_id))}, ${escapeHtml(JSON.stringify(sg))}, this)" class="px-2.5 py-1 rounded-full bg-island border border-indigo-500/30 hover:bg-indigo-500/15 text-[11px] txt-main cursor-pointer transition-all" title="${tr('Pontosító válasz küldése a Swarm ágensnek','Send clarification to Swarm agent')}">+ ${escapeHtml(sg)}</button>`).join('');
    }

    async function sendSwarmClarification(swSid, text, btn) {
      const r = await fetch('/api/swarm/steer', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ session_id: swSid, text }) });
      if (r.ok && btn) { btn.classList.add('bg-teal-500/20','border-teal-500'); btn.innerText = '✓ ' + text; btn.disabled = true; showV2Toast(tr('✓ Pontosítás hozzáadva a futó Swarmhoz!','✓ Clarification added to running Swarm!')); }
    }

    async function pinMessageToKnowledge(msgId, btn) {
      const ans = window._rawAnswers[msgId] || '';
      if (!ans || !currentConsoleSessionId) return;
      const topic = prompt(tr('Tudástár bejegyzés címe:','Knowledge entry title:'), (currentConsoleSessionData?.title || tr('Megállapítás','Finding')).slice(0, 40));
      if (!topic) return;
      const r = await fetch('/api/console/knowledge/pin', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ session_id: currentConsoleSessionId, topic, content: ans }) });
      if (r.ok) { if (btn) btn.classList.add('text-teal-500'); showV2Toast(tr('📌 Rögzítve a session tudástárába!','📌 Pinned to session knowledge!')); }
    }

    async function runAstCheckOnMessage(msgId) {
      const ans = window._rawAnswers[msgId] || '';
      if (!ans) return;
      const r = await fetch('/api/console/ast_check', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ text: ans }) });
      const d = await r.json();
      const body = document.getElementById('modal-ast-body');
      if (body) {
        body.innerHTML = d.passed
          ? `<div class="p-3 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-600 font-bold">${tr(`✅ Determinisztikus AST ellenőrzés SIKERES (${d.checked_blocks || 0} blokk ellenőrizve, 0 hiba).`, `✅ Deterministic AST validation PASSED (${d.checked_blocks || 0} blocks checked, 0 errors).`)}</div>`
          : `<div class="p-3 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-500 font-bold">${tr(`⚠️ ${(d.errors||[]).length} determinisztikus hiba található:`, `⚠️ ${(d.errors||[]).length} deterministic errors found:`)}</div>` + (d.errors||[]).map(e => `<div class="island-soft p-2 text-rose-500">• ${escapeHtml(e)}</div>`).join('');
      }
      document.getElementById('modal-ast-result')?.classList.remove('hidden');
    }

    function toggleCompareDiff(msgId, diffDivId) {
      const el = document.getElementById(diffDivId);
      const msg = (currentConsoleSessionData?.messages || []).find(m => m.id === msgId);
      const cmp = msg?.compare_data || msg?.compare_result;
      if (!el || !msg || !cmp) return;
      if (!el.classList.contains('hidden')) { el.classList.add('hidden'); return; }
      el.innerHTML = renderSimpleDiffHtml(msg.answer_text || '', cmp.answer_text || '');
      el.classList.remove('hidden');
    }

    async function triggerRagReindex() {
      showV2Toast(tr('⏳ Szemantikus RAG indexelés...','⏳ Semantic RAG indexing...'));
      const r = await fetch('/api/rag/index', { method:'POST', headers:{'Content-Type':'application/json'}, body: '{}' });
      const d = await r.json();
      if (d.status === 'OK') showV2Toast(tr(`✓ RAG kész: ${d.summary?.indexed_files_count || 0} fájl, ${d.summary?.total_chunks || 0} chunk!`, `✓ RAG ready: ${d.summary?.indexed_files_count || 0} files, ${d.summary?.total_chunks || 0} chunks!`));
      else showV2Toast(tr('⚠️ RAG hiba: ','⚠️ RAG error: ') + (d.error || tr('ismeretlen','unknown')));
    }

    function _lookupCapabilityPricing(modelName) {
      const caps = window._modelCapabilities;
      if (!caps || typeof caps !== 'object') return null;
      const raw = String(modelName || '').trim().toLowerCase();
      if (!raw) return null;
      if (caps[raw]?.pricing) return caps[raw].pricing;
      for (const [k, v] of Object.entries(caps)) {
        if (v?.pricing && (k.toLowerCase() === raw || raw.includes(k.toLowerCase()))) {
          return v.pricing;
        }
      }
      return null;
    }

    function getPromptRatePerMillion(modelName) {
      const capPricing = _lookupCapabilityPricing(modelName);
      if (capPricing && capPricing.prompt !== undefined) {
        const val = parseFloat(capPricing.prompt);
        if (!Number.isNaN(val)) return val;
      }
      const m = String(modelName || 'gemini-4-neon').toLowerCase();
      if (m.includes('neon')) return 3.00;
      if (m.includes('carbon')) return 4.00;
      if (m.includes('argon')) return 4.00;
      if (m.includes('hydrogen')) return 1.50;
      if (m.includes('3.1-pro')) return 2.00;
      if (m.includes('3.1-flash-lite')) return 0.25;
      if (m.includes('3.5-flash-lite')) return 0.30;
      if (m.includes('2.5-pro')) return 1.25;
      if (m.includes('3.8-flash') || m.includes('3.7-flash') || m.includes('3.6-flash') || m.includes('3.5-flash')) return 0.75;
      if (m.includes('2.5-flash')) return 0.30;
      if (m.includes('decision')) return 0.10;
      if (m.includes('embedding-2')) return 0.20;
      return 0.50;
    }

    function getCachedRatePerMillion(modelName) {
      const capPricing = _lookupCapabilityPricing(modelName);
      if (capPricing && capPricing.cached !== undefined) {
        const val = parseFloat(capPricing.cached);
        if (!Number.isNaN(val)) return val;
      }
      const m = String(modelName || 'gemini-4-neon').toLowerCase();
      if (m.includes('neon')) return 0.15;
      if (m.includes('carbon')) return 0.20;
      if (m.includes('argon')) return 0.20;
      if (m.includes('hydrogen')) return 0.075;
      if (m.includes('3.8-flash') || m.includes('3.7-flash') || m.includes('3.6-flash') || m.includes('3.5-flash')) return 0.075;
      if (m.includes('3.5-flash-lite')) return 0.03;
      if (m.includes('3.1-flash-lite')) return 0.025;
      if (m.includes('3.1-pro')) return 0.20;
      if (m.includes('2.5-pro')) return 0.125;
      if (m.includes('2.5-flash')) return 0.03;
      return getPromptRatePerMillion(modelName) * 0.25;
    }

    function refreshLiveTokenEstimateFromServer() {
      clearTimeout(_tokenEstimateTimer);
      _tokenEstimateTimer = setTimeout(async () => {
        try {
          const inp = document.getElementById('console-input-textarea');
          const spModal = document.getElementById('modal-system-prompt');
          const spTa = document.getElementById('modal-system-prompt-textarea');
          const sysOverride = (spModal && !spModal.classList.contains('hidden') && spTa)
            ? spTa.value
            : (currentConsoleSessionData?.custom_system_prompt ?? null);
          const body = {
            session_id: currentConsoleSessionId || '',
            prompt: inp ? (inp.value || '') : '',
            attachments: stagedAttachments || [],
            referenced_sessions: stagedReferencedSessions || [],
            model: document.getElementById('console-model-select')?.value || 'gemini-4-neon'
          };
          if (sysOverride !== null) body.system_prompt = sysOverride;
          const r = await fetch('/api/console/estimate_tokens', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body)
          });
          if (!r.ok) return;
          const d = await r.json();
          if (d.error) return;
          window._latestServerTokenEstimate = d;
          window._stagedFileTokenCache = window._stagedFileTokenCache || {};
          let updatedCache = false;
          (d.staged_files_details || []).forEach(info => {
            if (info && info.path) {
              const entry = {
                approx_tokens: Number(info.approx_tokens || 0),
                chars: Number(info.chars || 0),
                is_image: !!info.is_image,
                skipped_too_large: !!info.skipped_too_large
              };
              const prev = window._stagedFileTokenCache[info.path];
              if (!prev || prev.approx_tokens !== entry.approx_tokens) updatedCache = true;
              window._stagedFileTokenCache[info.path] = entry;
              window._stagedFileTokenCache[String(info.path).toLowerCase()] = entry;
            }
          });
          if (updatedCache && (stagedAttachments || []).length > 0) {
            renderStagedAttachments(true);
          } else {
            updateLiveTokenEstimator();
          }
        } catch (_) {}
      }, 120);
    }

    function updateLiveTokenEstimator() {
      const inp = document.getElementById('console-input-textarea');
      const estEl = document.getElementById('console-live-token-est');
      if (!inp || !estEl) return;

      const artifactsTok = (typeof stagedArtifacts !== 'undefined' && Array.isArray(stagedArtifacts))
        ? stagedArtifacts.reduce((acc, a) => acc + Number(a?.approx_tokens || 0), 0)
        : 0;
      const promptTok = Math.ceil((inp.value || '').length / 3.8) + artifactsTok;

      // Staged csatolt fájlok (képek + szöveg/JSON/PDF/DOCX/XLSX)
      const cache = window._stagedFileTokenCache || {};
      const activeSessionFiles = new Set(
        ((latestContextBreakdown && latestContextBreakdown.files_breakdown) || [])
          .filter(f => !f.excluded && f.path)
          .map(f => String(f.path).toLowerCase())
      );

      // Context Scope állapot ellenőrzése
      const scopeSysEl = document.getElementById('console-scope-sys-toggle');
      const includeSysPrompt = !scopeSysEl || scopeSysEl.checked;
      const scopeActive = (typeof consoleScopeState !== 'undefined' && consoleScopeState && consoleScopeState.sessionId === currentConsoleSessionId);
      const customMsgScope = scopeActive && consoleScopeState.messagesMode === 'custom';
      const customFileScope = scopeActive && consoleScopeState.filesMode === 'custom';
      const customScopeAny = !includeSysPrompt || customMsgScope || customFileScope;
      const selFileKeys = customFileScope
        ? new Set(Array.from(consoleScopeState.selectedFiles || []).map(p => typeof _normScopePath === 'function' ? _normScopePath(p) : String(p || '').trim().toLowerCase()))
        : null;

      let stagedFilesTok = 0;
      let newStagedFilesTok = 0;
      (stagedAttachments || []).forEach(p => {
        const pKey = typeof _normScopePath === 'function' ? _normScopePath(p) : String(p || '').trim().toLowerCase();
        if (customFileScope && selFileKeys && !selFileKeys.has(pKey)) return;
        const info = cache[p] || cache[String(p).toLowerCase()];
        const fTok = info ? Number(info.approx_tokens || 0) : (isImagePath(p) ? 258 : 0);
        stagedFilesTok += fTok;
        if (!activeSessionFiles.has(String(p).toLowerCase())) {
          newStagedFilesTok += fTok;
        }
      });

      // Hivatkozott csevegések
      const refTok = (stagedReferencedSessions || []).length > 0
        ? Number(window._latestServerTokenEstimate?.referenced_tokens || 0)
        : 0;

      // System prompt (alap Enterprise Invariants + egyedi system prompt)
      const spModal = document.getElementById('modal-system-prompt');
      const spTa = document.getElementById('modal-system-prompt-textarea');
      const customSysText = (spModal && !spModal.classList.contains('hidden') && spTa)
        ? (spTa.value || '').trim()
        : String(currentConsoleSessionData?.custom_system_prompt || '').trim();
      const baseSysTok = Number(
        latestContextBreakdown?.categories?.system?.base_tokens
        || window._latestServerTokenEstimate?.base_system_tokens
        || 3175
      );
      const customSysTok = (includeSysPrompt && customSysText) ? Math.ceil((customSysText.length + 30) / 3.8) : 0;
      const sysTok = baseSysTok + customSysTok;

      // Meglévő beszélgetési előzmény + korábbi aktív fájlok/skillek/tudástár
      let historyMsgTok = 0;
      let sessionFilesTok = 0;
      let extraCtxTok = 0;
      const hasMsgs = (currentConsoleSessionData?.messages || []).length > 0;
      const hasBreakdown = (latestContextBreakdown && latestContextBreakdown.session_id === currentConsoleSessionId && latestContextBreakdown.categories);

      if (hasMsgs || (typeof getConsoleScopeCandidates === 'function' && getConsoleScopeCandidates().files.length > 0)) {
        if (hasBreakdown) {
          const cats = latestContextBreakdown.categories;
          extraCtxTok = Number(cats.skills?.tokens || 0) + Number(cats.knowledge?.tokens || 0);

          if (customMsgScope) {
            if ((consoleScopeState.selectedMessageIds?.size || 0) > 0) {
              const bdMsgs = Array.isArray(latestContextBreakdown.messages_breakdown) ? latestContextBreakdown.messages_breakdown : [];
              const bdById = new Map(bdMsgs.map(bm => [String(bm.id || ''), Number(bm.approx_tokens || 0)]));
              (currentConsoleSessionData?.messages || []).forEach((m, idx) => {
                const mid = String(m.id || `idx_${idx}`);
                if (!consoleScopeState.selectedMessageIds.has(mid)) return;
                if (bdById.has(mid)) {
                  historyMsgTok += bdById.get(mid);
                } else {
                  const txt = String(m.text || m.answer_text || m.content || '');
                  historyMsgTok += Math.ceil(txt.length / 3.8);
                }
              });
            }
          } else {
            historyMsgTok = Number(cats.messages?.tokens || 0);
          }

          if (customFileScope && selFileKeys) {
            const stagedKeySet = new Set((stagedAttachments || []).map(p => typeof _normScopePath === 'function' ? _normScopePath(p) : String(p || '').trim().toLowerCase()));
            const countedKeys = new Set();
            (latestContextBreakdown.files_breakdown || []).forEach(fb => {
              const fKey = typeof _normScopePath === 'function' ? _normScopePath(fb.path) : String(fb.path || '').trim().toLowerCase();
              if (!fKey || stagedKeySet.has(fKey) || countedKeys.has(fKey)) return;
              if (selFileKeys.has(fKey)) {
                countedKeys.add(fKey);
                sessionFilesTok += Number(fb.approx_tokens || 0);
              }
            });
            if (typeof getConsoleScopeCandidates === 'function') {
              getConsoleScopeCandidates().files.forEach(cf => {
                if (cf.isStaged || stagedKeySet.has(cf.key) || countedKeys.has(cf.key)) return;
                if (selFileKeys.has(cf.key)) {
                  countedKeys.add(cf.key);
                  sessionFilesTok += Number(cf.approxTokens || 0);
                }
              });
            }
          } else {
            sessionFilesTok = Number(cats.files?.tokens || 0);
          }
        } else if (window._latestServerTokenEstimate && window._latestServerTokenEstimate.session_id === currentConsoleSessionId) {
          if (customMsgScope) {
            if ((consoleScopeState.selectedMessageIds?.size || 0) > 0) {
              (currentConsoleSessionData?.messages || []).forEach((m, idx) => {
                const mid = String(m.id || `idx_${idx}`);
                if (!consoleScopeState.selectedMessageIds.has(mid)) return;
                const txt = String(m.text || m.answer_text || m.content || '');
                historyMsgTok += Math.ceil(txt.length / 3.8);
              });
            }
          } else {
            historyMsgTok = Number(window._latestServerTokenEstimate.session_history_tokens || 0);
          }
        }
      }

      const historyTok = historyMsgTok + sessionFilesTok + extraCtxTok;
      const totalTok = promptTok + newStagedFilesTok + refTok + sysTok + historyTok;
      const m = document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      const ratePerM = getPromptRatePerMillion(m);
      const cachedRatePerM = getCachedRatePerMillion(m);

      // Reális implicit Context Caching becslés: ha az utolsó modellválasz <= 5 percen belül volt,
      // tartalmazott cached tokeneket, és ugyanazzal a modellel folytatjuk, a változatlan prefix továbbra is cache-elt lehet.
      let estCachedTok = 0;
      let cacheStatusNote = '';
      const sessionMsgs = currentConsoleSessionData?.messages || [];
      let lastModelMsg = null;
      for (let idx = sessionMsgs.length - 1; idx >= 0; idx--) {
        if (sessionMsgs[idx] && sessionMsgs[idx].role === 'model') {
          lastModelMsg = sessionMsgs[idx];
          break;
        }
      }
      if (!customScopeAny && lastModelMsg && lastModelMsg.tokens && Number(lastModelMsg.tokens.cached || 0) > 0) {
        const prevCached = Number(lastModelMsg.tokens.cached || 0);
        const tsRaw = String(lastModelMsg.timestamp || '').replace(' ', 'T');
        const tsMs = tsRaw ? Date.parse(tsRaw) : NaN;
        const ageSec = Number.isFinite(tsMs) ? Math.max(0, (Date.now() - tsMs) / 1000) : Infinity;
        const prevModel = String(lastModelMsg.model || '').toLowerCase();
        const curModel = String(m || '').toLowerCase();
        const sameModel = !prevModel || prevModel === curModel || prevModel.includes(curModel) || curModel.includes(prevModel);
        if (sameModel && ageSec <= 300) {
          estCachedTok = Math.min(prevCached, sysTok + historyTok);
          cacheStatusNote = tr(`Aktív implicit cache (~${Math.round(ageSec)}s, ${estCachedTok.toLocaleString()} tok @ $${cachedRatePerM}/1M)`, `Active implicit cache (~${Math.round(ageSec)}s, ${estCachedTok.toLocaleString()} tok @ $${cachedRatePerM}/1M)`);
        } else if (sameModel && ageSec > 300 && ageSec < Infinity) {
          cacheStatusNote = tr(`Előző cache valószínűleg lejárt (${Math.round(ageSec / 60)}p > 5p TTL)`, `Previous cache likely expired (${Math.round(ageSec / 60)}m > 5m TTL)`);
        }
      }

      const fullCost = (totalTok / 1_000_000) * ratePerM;
      const uncachedTok = Math.max(0, totalTok - estCachedTok);
      const cost = (uncachedTok / 1_000_000) * ratePerM + (estCachedTok / 1_000_000) * cachedRatePerM;

      const totalFilesTok = newStagedFilesTok + sessionFilesTok;
      const parts = [];
      if (promptTok > 0) parts.push(`Prompt: ${formatShortTokens(promptTok)}`);
      if (totalFilesTok > 0) parts.push(`${tr('Fájl','Files')}: ${formatShortTokens(totalFilesTok)}`);
      if (refTok > 0) parts.push(`${tr('Hiv','Ref')}: ${formatShortTokens(refTok)}`);
      if (sysTok > 0) parts.push(`Sys: ${formatShortTokens(sysTok)}`);
      if (historyTok - sessionFilesTok > 0) parts.push(`${tr('Előzmény','History')}: ${formatShortTokens(historyTok - sessionFilesTok)}`);
      if (estCachedTok > 0) parts.push(`⚡ Cache: ${formatShortTokens(estCachedTok)}`);

      const detailStr = parts.length ? ` <span class="opacity-75">(${parts.join(' • ')})</span>` : '';
      const cacheCostStr = estCachedTok > 0 ? ` <span class="text-emerald-500 font-semibold">(~$${fullCost.toFixed(4)} ${tr('helyett','vs')})</span>` : '';
      estEl.innerHTML = `~${totalTok.toLocaleString()} token • $${cost.toFixed(4)}${cacheCostStr}${detailStr}`;
      estEl.title = tr(
        `Becsült bemeneti tokenek és várható költség ($${ratePerM.toFixed(2)}/1M input${estCachedTok > 0 ? `, cached: $${cachedRatePerM}/1M` : ''})\n• Prompt: ${promptTok.toLocaleString()} tok\n• Csatolt fájlok: ${totalFilesTok.toLocaleString()} tok\n• Hivatkozott chatek: ${refTok.toLocaleString()} tok\n• System prompt: ${sysTok.toLocaleString()} tok (alap: ${baseSysTok.toLocaleString()} + egyedi: ${customSysTok.toLocaleString()})\n• Előzmény/kontextus: ${(historyTok - sessionFilesTok).toLocaleString()} tok${cacheStatusNote ? '\n• ' + cacheStatusNote : ''}`,
        `Estimated input tokens and expected cost ($${ratePerM.toFixed(2)}/1M input${estCachedTok > 0 ? `, cached: $${cachedRatePerM}/1M` : ''})\n• Prompt: ${promptTok.toLocaleString()} tok\n• Attached files: ${totalFilesTok.toLocaleString()} tok\n• Referenced chats: ${refTok.toLocaleString()} tok\n• System prompt: ${sysTok.toLocaleString()} tok (base: ${baseSysTok.toLocaleString()} + custom: ${customSysTok.toLocaleString()})\n• History/context: ${(historyTok - sessionFilesTok).toLocaleString()} tok${cacheStatusNote ? '\n• ' + cacheStatusNote : ''}`
      );
    }

    let voiceRecognition = null;
    function toggleVoiceInput() {
      const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
      const btn = document.getElementById('console-mic-btn');
      if (!SR) { showV2Toast(tr('⚠️ A böngésző nem támogatja a Web Speech API-t.','⚠️ Browser does not support Web Speech API.')); return; }
      if (voiceRecognition) { voiceRecognition.stop(); voiceRecognition = null; btn?.classList.remove('bg-rose-500/20','text-rose-500'); return; }
      voiceRecognition = new SR();
      voiceRecognition.lang = 'en-US';
      voiceRecognition.continuous = true;
      voiceRecognition.interimResults = false;
      voiceRecognition.onresult = (ev) => {
        const ta = document.getElementById('console-input-textarea');
        if (!ta) return;
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          if (ev.results[i].isFinal) ta.value += (ta.value ? ' ' : '') + ev.results[i][0].transcript.trim();
        }
        autoResizeTextarea(ta); onConsoleInputTyping();
      };
      voiceRecognition.onerror = () => { voiceRecognition = null; btn?.classList.remove('bg-rose-500/20','text-rose-500'); };
      voiceRecognition.onend = () => { voiceRecognition = null; btn?.classList.remove('bg-rose-500/20','text-rose-500'); };
      voiceRecognition.start();
      btn?.classList.add('bg-rose-500/20','text-rose-500');
      showV2Toast(tr('🎤 Diktálás aktív (' + voiceRecognition.lang + ')', '🎤 Voice dictation active (' + voiceRecognition.lang + ')'));
    }

    // ========================================================
    // SPOTLIGHT COMMAND PALETTE (CTRL+K) & HU/EN I18N
    // ========================================================
    function openCommandPalette() {
      const m = document.getElementById('modal-command-palette');
      const inp = document.getElementById('cmd-palette-input');
      if (!m) return;
      m.classList.remove('hidden');
      if (inp) { inp.value = ''; inp.focus(); }
      renderCommandPaletteItems('');
    }
    function closeCommandPalette() { document.getElementById('modal-command-palette')?.classList.add('hidden'); }

    let currentLang = 'en';
    const isEn = () => true;
    const tr = (hu, en) => en;

    function renderCommandPaletteItems(q) {
      const box = document.getElementById('cmd-palette-list');
      if (!box) return;
      const ql = (q || '').toLowerCase();
      const cmds = [
        { icon:'fa-plus text-indigo-500', title:tr('Új chat indítása','Start new chat'), sub:tr('Konzol','Console'), fn: () => { switchV2View('console'); createNewConsoleSession(); } },
        { icon:'fa-comments text-indigo-500', title:tr('Nézet: Konzol','View: Console'), sub:tr('Navigáció','Navigation'), fn: () => switchV2View('console') },
        { icon:'fa-diagram-project text-teal-500', title:tr('Nézet: Swarm stúdió','View: Swarm Studio'), sub:tr('Navigáció','Navigation'), fn: () => switchV2View('swarm') },
        { icon:'fa-bolt text-amber-500', title:tr('Nézet: Közvetlen hívások','View: Direct Calls'), sub:tr('Navigáció','Navigation'), fn: () => switchV2View('direct') },
        { icon:'fa-database text-purple-500', title:tr('Nézet: Memória és fájlok','View: Memory & Files'), sub:tr('Navigáció','Navigation'), fn: () => switchV2View('cache') },
        { icon:'fa-chart-pie text-teal-500', title:tr('Nézet: Analitika','View: Analytics'), sub:tr('Navigáció','Navigation'), fn: () => switchV2View('analytics') },
        { icon:'fa-moon text-indigo-500', title:tr('Téma váltása (Világos / Sötét)','Toggle theme (Light / Dark)'), sub:'UI', fn: () => toggleV2Theme() },
        { icon:'fa-language text-teal-500', title:tr('Nyelv váltása (HU / EN)','Switch language (HU / EN)'), sub:'UI', fn: () => toggleV2Lang() },
        { icon:'fa-layer-group text-teal-500', title:tr('Szemantikus RAG indexelés indítása','Run semantic RAG indexing'), sub:'RAG', fn: () => triggerRagReindex() }
      ];
      (consoleSessions || []).slice(0, 12).forEach(cs => {
        cmds.push({ icon:'fa-message txt-muted', title: cs.title || cs.session_id, sub:'Chat', fn: () => { switchV2View('console'); selectConsoleSession(cs.session_id); } });
      });
      (latestSessionsData || []).slice(0, 8).forEach(sw => {
        cmds.push({ icon:'fa-hive text-indigo-500', title: (sw.goal || sw.session_id).slice(0, 55), sub:'Swarm', fn: () => { selectedSessionId = sw.session_id; switchV2View('swarm'); } });
      });
      const filtered = ql ? cmds.filter(c => (c.title + ' ' + c.sub).toLowerCase().includes(ql)) : cmds.slice(0, 14);
      window._cmdPaletteFns = filtered.map(c => c.fn);
      box.innerHTML = filtered.map((c, idx) => `
        <button type="button" onclick="window._cmdPaletteFns[${idx}](); closeCommandPalette();" class="w-full px-3 py-2 rounded-xl hover:bg-muted flex items-center justify-between gap-2 text-left cursor-pointer" title="${tr('Parancs futtatása','Execute command')}">
          <span class="flex items-center gap-2.5 truncate"><i class="fa-solid ${c.icon}"></i><span class="font-medium txt-main truncate">${escapeHtml(c.title)}</span></span>
          <span class="px-2 py-0.5 rounded-full bg-muted text-[10px] font-mono txt-muted flex-shrink-0">${escapeHtml(c.sub)}</span>
        </button>`).join('') || `<div class="p-4 text-center txt-muted italic">${tr('Nincs találat.','No results found.')}</div>`;
    }

    document.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openCommandPalette(); }
    });

    const V2_I18N = {
      en: {
        brand_sub: 'Vertex AI • Multi-agent swarm studio',
        nav_console: 'Console', nav_swarm: 'Swarm Studio', nav_direct: 'Calls', nav_cache: 'Memory & Files', nav_analytics: 'Analytics',
        bill_title: 'GCP $300 credit monitor', bill_spend_lbl: 'Total spend', bill_expiry_lbl: 'Expires', bill_details_link: 'Detailed model statistics →',
        sidebar_chats: 'Chats', btn_new_chat: 'New chat', ph_search: 'Search...', new_chat_title: 'New conversation', lbl_recently: 'Recently',
        btn_timeline: 'Timeline', btn_export: 'Export', exp_txt: 'Text (.txt)', exp_gdoc: 'Copy to Docs',
        cb_title: 'Context window & token breakdown', lbl_loading: 'Loading...', btn_del_oldest: 'Delete oldest X', btn_keep_6: 'Keep last 6',
        tl_title: 'Timeline & bookmarks', tl_bm_only: 'Bookmarks only',
        loading_text: 'Vertex AI model is thinking and responding...', btn_stop: 'Stop',
        steer_hint: 'Typing mid-flight (previous work is preserved):', btn_steer_append: 'Append (non-destructive)', btn_queue: 'Queue next',
        attached_lbl: 'Attached:', active_lbl: 'Active:', options_island: 'Options',
        mode_lbl: 'Mode:', model_lbl: 'Model:', compare_lbl: 'Compare',
        chk_checkpoints: 'Checkpoints (pause after plan)', chk_rag: 'Semantic RAG',
        ph_composer: 'Write a message to Vertex AI or choose a Swarm mode... (Shift+Enter: new line)',
        btn_attach: 'Attach', att_local: 'Upload local file', att_drive: 'Google Drive / workspace', att_ref: 'Reference a chat', btn_send: 'Send',
        btn_close_run: 'Close run', sw_goal_lbl: 'Current Swarm goal', sw_select_hint: 'Select a Swarm run...', sw_ctx_lbl: 'Attached context:', btn_details: 'Details',
        sw_nodes_hdr: 'Agent nodes', sw_nodes_hint: 'Click a card to inspect its output and seen context',
        tab_output: 'Output', tab_seen_ctx: 'Seen context', btn_copy: 'Copy',
        sub_blueprint: 'Final blueprint', sub_thoughts: 'Thoughts', sub_telemetry: 'Telemetry', sub_diff: 'Diff view',
        df_all: 'All', df_running: 'Running', btn_kill_all: 'Stop all running', df_select_hint: 'Select a call from the list on the left...',
        cache_title: 'Context cache & knowledge base', cache_sub: 'Source files seen by Vertex AI models and saved web research notes', cache_scope_all: '🌍 Aggregated (entire workspace)',
        cache_mem_hdr: 'Session memory', cache_win_hdr: '2M token context window', cache_files_hdr: 'Seen source files', cache_know_hdr: 'Session knowledge & links',
        an_title: 'GCP $300 credit summary', an_sub: 'Shared balance across all chat, Swarm, and Cline calls', an_bal_lbl: 'Balance:', an_spend_lbl: 'Spend:', an_calls_lbl: 'Calls:', an_exp_lbl: 'Expires:',
        fb_title: 'File & Drive Browser', fb_local: '💻 Local disk', aistudio_sys_imp: 'Apply AI Studio system prompt on import', btn_refresh_drive: 'Refresh Drive scan',
        ph_drive_search: 'Search Google Drive...', btn_search: 'Search', btn_recent: 'Recent', btn_drive_root: 'Drive root', btn_up: '↑ Up',
        ref_title: 'Reference previous chat', ref_tab_console: 'Console chats', ref_tab_antigrav: 'Antigravity threads',
        sys_modal_title: 'Custom system prompt', ph_sys_prompt: 'Enter custom system instructions for this conversation...', btn_delete: 'Delete', btn_save: 'Save',
        cmp_regen_title: 'Comparative regeneration', btn_cancel: 'Cancel', btn_run: 'Run', ag_imp_title: 'Import Antigravity chat',
        ctx_insp_title: 'Call context & payload', ph_cmd: 'Search commands, chats, Swarm runs, or models...', ast_modal_title: 'Deterministic AST validation',
        tt_cmd_palette: 'Command palette & quick search (Ctrl+K)', tt_billing_pill: 'GCP $300 credit breakdown', tt_lang_btn: 'Switch language (HU / EN)',
        tt_theme_btn: 'Light / dark theme', tt_sound_btn: 'Test notification sound', tt_aistudio_imp: 'Import Google AI Studio chat from Drive',
        tt_antigrav_imp: 'Import Antigravity conversation', tt_sidebar: 'Sidebar', tt_rename: 'Rename', tt_ctx_btn: 'Current chat context window usage & token breakdown',
        tt_thoughts_btn: 'Show or hide AI reasoning thoughts', tt_drive_btn: 'Browse Google Drive and local workspace files', tt_timeline_btn: 'Response history, timeline & bookmarks',
        tt_export_btn: 'Export conversation', tt_del_oldest: 'Delete oldest X messages from this conversation', tt_keep_6: 'Keep the last 6 messages and delete older ones',
        tt_recalc: 'Recalculate', tt_expand_ta: 'Expand / collapse input box', tt_live_est: 'Estimated input tokens and expected cost', tt_mic: 'Voice dictation (Web Speech API)',
        tt_exp_docx: 'Formatted Microsoft Word download', tt_exp_pdf: 'Native A4 PDF document download', tt_exp_md: 'Clean Markdown file download', tt_exp_txt: 'Plain text file download', tt_exp_gdoc: 'Copy formatted text for Google Docs',
        tt_sub_diff: 'Compare code diff between previous and refined version', tt_aistudio_sys_imp: 'Automatically activate the AI Studio chat system prompt on import',
        tt_steer_append: 'Append immediately without aborting', tt_opt_pill: 'Current model, thinking level, and execution mode', tt_websearch: 'Toggle live Google Search grounding',
        tt_options_btn: 'Expand Swarm modes, model selector, thinking level, system prompt, and compare mode',
        tt_mode_std: 'Standard single-model conversation', tt_mode_bp: '4-phase MoA Blueprint swarm: Director, 3× engineers, Auditor, and Aggregator',
        tt_mode_deb: '2-round dialectic verification debate: Proposer vs Critical Auditor and Judge', tt_mode_ref: 'Code & syntax refiner: Generator, AST Gate + Validator, Optimizer, and Lead Signoff',
        tt_model_sel: 'Select primary Vertex AI model', tt_think_sel: 'Internal reasoning depth (thinking)', tt_sys_btn: 'Set custom system prompt for this conversation',
        tt_cmp_toggle: 'Compare two different models side by side', tt_cmp_model: 'Secondary comparison model', tt_cmp_think: 'Secondary model thinking level',
        tt_chk_cp: 'Indefinite pause after Director plan for approval and clarification', tt_chk_rag: 'Semantic vector RAG (sends only relevant chunks for >28 KB files)',
        tt_rag_idx: 'Index workspace knowledge files into vector store (gemini-embedding-2 + SQLite FTS5)', tt_cb_limit: 'Cost limit (USD): pauses run for approval when exceeded',
        chk_autoinject: 'Auto-inject (skills & files)',
        tt_chk_autoinject: 'Auto-inject skills and recognized files (Default: OFF)',
        btn_reload: 'Reload',
        tt_reload_btn: 'Reload imported chat from freshest source (overwrites local edits)',
        tt_nav_console: 'Open Console chat view',
        tt_nav_swarm: 'Open Multi-agent Swarm Studio and planner view',
        tt_nav_direct: 'Direct Vertex AI API calls and telemetry',
        tt_nav_cache: 'Context cache, memories, and attached files',
        tt_nav_analytics: 'GCP credit balance and detailed model analytics',
        tt_bill_details: 'Detailed model statistics and spend summary',
        tt_clear_all_chats: 'Clean slate: delete all console chats (does not touch live Antigravity or AI Studio files!)',
        tt_new_chat: 'Start new conversation',
        tt_close: 'Close',
        tt_stop: 'Stop generation',
        tt_queue: 'Queue message',
        tt_attach_btn: 'Attach files, Drive documents, and chat references',
        tt_att_local: 'Choose local file from computer',
        tt_att_drive: 'Browse Google Drive or workspace',
        tt_att_ref: 'Reference previous chat or Antigravity thread',
        tt_send_btn: 'Send message (Enter)',
        tt_force_complete: 'Force complete Swarm run immediately',
        tt_swarm_details: 'Toggle attached context and file details',
        tt_insp_tab_out: 'Generated response of selected agent',
        tt_insp_tab_ctx: 'Prompt and source files seen by agent',
        tt_copy_insp: 'Copy inspector text to clipboard',
        tt_sub_bp: 'Aggregated final solution and blueprint',
        tt_sub_thoughts: 'Agents internal reasoning and thoughts',
        tt_sub_telem: 'Execution times, token stats, and costs',
        tt_copy_bp: 'Copy final blueprint to clipboard',
        tt_df_all: 'Show all direct calls',
        tt_df_running: 'Filter to currently running calls only',
        tt_df_carbon: 'Filter to Carbon calls',
        tt_df_argon: 'Filter to Argon calls',
        tt_df_neon: 'Filter to Neon calls',
        tt_df_hydrogen: 'Filter to Hydrogen calls',
        tt_kill_all: 'Stop all actively running background calls',
        tt_fb_aistudio: 'List Google AI Studio saved chats',
        tt_fb_gdrive: 'Browse Google Drive cloud files',
        tt_fb_local: 'Local workspace files',
        tt_refresh_drive: 'Refresh file list and Drive index',
        tt_search: 'Start search',
        tt_recent: 'Show recently modified files',
        tt_drive_root: 'Go to Drive root folder',
        tt_up: 'Go up to parent folder',
        tt_ref_tab_console: 'Browse console chats for referencing',
        tt_ref_tab_antigrav: 'Browse Antigravity threads for referencing',
        tt_sys_clear: 'Clear custom system prompt (reset to default)',
        tt_sys_save: 'Save custom system prompt for this conversation',
        tt_cancel: 'Cancel',
        tt_run_cmp: 'Start comparative regeneration',
        meta_title: 'Chat agent',
        meta_sub_model: 'Gemini 3.5 Flash Lite • Live reflection & thought analysis',
        meta_q_thinking: 'What is it thinking?',
        meta_q_why_long: 'Why is it taking long?',
        meta_q_plan: 'What plan is it following?',
        meta_q_error: 'Any errors or dilemmas?',
        meta_q_summary: 'Summarize decisions so far',
        meta_empty_feed: 'Click one of the quick prompts above, or ask your own question about the active reasoning or chat!',
        meta_ph_ask: 'Ask about the current thoughts or conversation...',
        meta_btn_send: 'Ask',
        tt_meta_btn: 'Analyze live thoughts with Gemini 3.5 Flash Lite',
        tt_chat_agent_btn: 'Chat agent • Live process & thought inspector (Gemini 3.5 Flash Lite)',
        calls_unit: 'calls'
      }
    };

    function applyV2Lang() {
      currentLang = 'en';
      document.documentElement.lang = 'en';
      const dict = V2_I18N.en;
      document.querySelectorAll('[data-i18n]').forEach(el => {
        const k = el.getAttribute('data-i18n');
        if (dict[k]) el.innerText = dict[k];
      });
      document.querySelectorAll('[data-i18n-placeholder]').forEach(el => {
        const k = el.getAttribute('data-i18n-placeholder');
        if (dict[k]) el.setAttribute('placeholder', dict[k]);
      });
      document.querySelectorAll('[data-i18n-title]').forEach(el => {
        const k = el.getAttribute('data-i18n-title');
        if (dict[k]) el.setAttribute('title', dict[k]);
      });
      const thLbl = document.getElementById('console-global-thoughts-label');
      if (thLbl) thLbl.innerText = globalThoughtsVisible ? 'Thoughts: On' : 'Thoughts: Off';
      if (typeof syncWebSearchUI === 'function') syncWebSearchUI();
      if (typeof renderConsoleSessionsList === 'function') renderConsoleSessionsList();
      if (typeof renderConsoleChat === 'function') renderConsoleChat(false);
      if (typeof renderV2Swarm === 'function') renderV2Swarm();
      if (typeof renderV2Direct === 'function') renderV2Direct();
      if (typeof renderV2Cache === 'function') renderV2Cache();
      if (typeof renderContextBreakdown === 'function' && typeof latestContextBreakdown !== 'undefined' && latestContextBreakdown) renderContextBreakdown(latestContextBreakdown);
      if (typeof updateDashboard === 'function') updateDashboard();
    }

    applyV2Lang();
    initV2Theme();
    switchV2View(currentV2View);
    adaptivePollTick();
