    // ========================================================
    // POLLING ENGINE, BILLING & SWARM STÚDIÓ (+ KONTEXTUS)
    // ========================================================
    function renderV2VsCodeUsage(vu) {
      if (!vu) return;
      const costStr = '$' + Number(vu.total_cost_usd || 0).toFixed(4);
      const todayCostStr = '$' + Number(vu.today_cost_usd || 0).toFixed(4);
      const callsNum = Number(vu.total_calls || 0);
      const tokStr = Number(vu.total_tokens || 0).toLocaleString();
      const cacheStr = Number(vu.total_cache_read_tokens || 0).toLocaleString();

      const pillSum = document.getElementById('v2-bill-vscode-summary');
      if (pillSum) pillSum.innerText = vu.available ? `${costStr} • ${callsNum} calls` : 'Not available';

      const setTxt = (id, val) => { const el = document.getElementById(id); if (el) el.innerText = val; };
      setTxt('v2-vscode-cost', costStr);
      setTxt('v2-vscode-today-cost', todayCostStr);
      setTxt('v2-vscode-tokens', tokStr);
      setTxt('v2-vscode-cached', cacheStr);
      setTxt('v2-vscode-calls', callsNum.toLocaleString());

      const grid = document.getElementById('v2-vscode-models-grid');
      if (grid) {
        const models = vu.model_stats || {};
        const keys = Object.keys(models);
        if (!vu.available || keys.length === 0) {
          grid.innerHTML = `<div class="island-soft p-3 text-xs txt-muted">${vu.available ? 'No VS Code Copilot SDK calls recorded yet.' : 'Local Copilot SDK session store not found.'}</div>`;
        } else {
          grid.innerHTML = keys.map(m => {
            const st = models[m] || {};
            return `
              <div class="island-soft p-3.5 space-y-1.5">
                <div class="flex items-center justify-between gap-2">
                  <span class="text-xs font-bold text-sky-500 font-mono truncate">${escapeHtml(m)}</span>
                  <span class="px-2 py-0.5 rounded-full text-[10px] bg-sky-500/10 text-sky-500 font-mono">${Number(st.calls || 0)} calls</span>
                </div>
                <div class="text-lg font-extrabold font-mono txt-main">$${Number(st.cost_usd || 0).toFixed(4)}</div>
                <div class="text-[11px] txt-muted font-mono">
                  In: ${Number(st.input_tokens || 0).toLocaleString()} • Cache: ${Number(st.cache_read_tokens || 0).toLocaleString()} • Out: ${Number(st.output_tokens || 0).toLocaleString()}
                </div>
              </div>
            `;
          }).join('');
        }
      }

      const tbody = document.getElementById('v2-vscode-sessions-body');
      if (tbody) {
        const sess = vu.recent_sessions || [];
        if (sess.length === 0) {
          tbody.innerHTML = '<tr><td colspan="7" class="py-3 text-center txt-muted">No VS Code sessions recorded yet.</td></tr>';
        } else {
          tbody.innerHTML = sess.map(s => {
            const title = s.summary ? escapeHtml(s.summary) : escapeHtml(s.session_id || '-');
            const cwdShort = s.cwd ? escapeHtml(String(s.cwd).split(/[\\/]/).slice(-2).join('/')) : '-';
            const mods = Array.isArray(s.models) ? escapeHtml(s.models.join(', ')) : '-';
            const lastAt = s.last_at ? escapeHtml(String(s.last_at).replace('T', ' ').slice(0, 19)) : '-';
            return `
              <tr class="hover:bg-slate-800/20">
                <td class="py-2 pr-3 font-sans txt-main max-w-[260px] truncate" title="${title}">${title}</td>
                <td class="py-2 pr-3 txt-muted max-w-[140px] truncate" title="${escapeHtml(s.cwd || '')}">${cwdShort}</td>
                <td class="py-2 pr-3 text-sky-500">${mods}</td>
                <td class="py-2 pr-3 text-right txt-main">${Number(s.calls || 0)}</td>
                <td class="py-2 pr-3 text-right txt-main">${Number(s.total_tokens || 0).toLocaleString()}</td>
                <td class="py-2 pr-3 text-right text-amber-500 font-semibold">$${Number(s.cost_usd || 0).toFixed(4)}</td>
                <td class="py-2 text-right txt-muted">${lastAt}</td>
              </tr>
            `;
          }).join('');
        }
      }
    }

    function renderV2EngineState(billingData) {
      if (!billingData) return;
      const activeEngine = billingData.active_engine || 'vertex';
      const authMode = billingData.auth_mode || 'auto';

      const btn = document.getElementById('v2-engine-switcher-btn');
      const icon = document.getElementById('v2-engine-icon');
      const label = document.getElementById('v2-engine-label');

      if (!btn || !icon || !label) return;

      if (activeEngine === 'studio') {
        btn.className = 'px-3 py-1.5 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-xs font-semibold text-emerald-400 hover:opacity-90 flex items-center gap-1.5 transition-all cursor-pointer shadow-sm';
        icon.className = 'fa-solid fa-bolt text-[11px] text-emerald-400';
        label.innerText = 'Studio Free';
        btn.title = `Active Engine: Google AI Studio (Free Tier, 0 USD). Auth mode: ${authMode}. Click to switch to Vertex AI (GCP $300)`;
      } else {
        btn.className = 'px-3 py-1.5 rounded-full bg-indigo-500/10 border border-indigo-500/20 text-xs font-semibold text-indigo-400 hover:opacity-90 flex items-center gap-1.5 transition-all cursor-pointer shadow-sm';
        icon.className = 'fa-solid fa-cloud text-[11px] text-indigo-400';
        label.innerText = 'Vertex AI';
        btn.title = `Active Engine: Vertex AI (Paid GCP $300). Auth mode: ${authMode}. Click to switch to Google AI Studio (Free Tier)`;
      }
    }

    function renderV2StudioQuota(quotaData) {
      if (!quotaData) return;
      const callsToday = document.getElementById('v2-studio-calls-today');
      if (callsToday) callsToday.innerText = `${Number(quotaData.total_calls_today || 0).toLocaleString()} calls`;

      const resetLabel = document.getElementById('v2-studio-reset-pt');
      if (resetLabel) resetLabel.innerText = `Reset: ${quotaData.next_reset_pt || '00:00 PT'}`;

      const rateLimitStatus = document.getElementById('v2-studio-rate-limit-status');
      if (rateLimitStatus) {
        if (quotaData.rate_limit_exceeded) {
          const model = quotaData.last_rate_limit_model || 'a Studio model';
          const time = quotaData.last_rate_limit_at_pt ? ` at ${quotaData.last_rate_limit_at_pt}` : '';
          rateLimitStatus.innerText = `Rate-limit response observed for ${model}${time}. Check the project limits in AI Studio.`;
          rateLimitStatus.classList.remove('hidden');
        } else {
          rateLimitStatus.innerText = '';
          rateLimitStatus.classList.add('hidden');
        }
      }
    }

    window.toggleEngineMode = async function() {
      const btn = document.getElementById('v2-engine-switcher-btn');
      if (btn) btn.style.opacity = '0.5';
      try {
        const curEngine = latestStateData?.billing?.active_engine || 'vertex';
        const targetMode = curEngine === 'vertex' ? 'studio' : 'vertex';
        const res = await fetch('/api/admin/engine_mode', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ mode: targetMode })
        });
        const d = await res.json();
        if (d && d.success) {
          if (typeof showV2Toast === 'function') {
            showV2Toast(`AI Engine switched to ${d.active_engine.toUpperCase()} (${d.auth_mode})`, 'info');
          }
          await updateDashboard();
          if (typeof window.refreshConsoleModelOptions === 'function') {
            await window.refreshConsoleModelOptions();
          }
          if (typeof window.refreshBuilderModels === 'function') {
            await window.refreshBuilderModels();
          }
        } else {
          alert('Could not switch engine: ' + (d?.error || 'Unknown error'));
        }
      } catch (err) {
        alert('Engine switch request failed: ' + err.message);
      } finally {
        if (btn) btn.style.opacity = '1';
      }
    };

    async function updateDashboard() {
      try {
        const res = await fetch('/api/state');
        if (!res.ok) return false;
        const data = await res.json();
        latestStateData = data;
        latestCacheData = data.context_cache || null;
        latestDirectData = data.direct_activity || null;
        latestSessionsData = data.sessions || [];

        if (data.billing) {
          const b = data.billing;
          renderV2EngineState(b);
          if (b.studio_quota) {
            renderV2StudioQuota(b.studio_quota);
          }
          const bal = '$' + Number(b.current_balance_usd).toFixed(2);
          const pct = Number(b.percent_remaining).toFixed(1) + '%';
          const sp = '$' + Number(b.total_spend_usd).toFixed(4) + ' USD';
          ['v2-pill-balance', 'v2-an-balance'].forEach(id => { const el = document.getElementById(id); if (el) el.innerText = bal; });
          const pb = document.getElementById('v2-bill-balance'); if (pb) pb.innerText = bal + ' USD';
          ['v2-pill-percent', 'v2-bill-percent'].forEach(id => { const el = document.getElementById(id); if (el) el.innerText = pct; });
          const bar = document.getElementById('v2-bill-bar'); if (bar) bar.style.width = b.percent_remaining + '%';
          ['v2-bill-spend', 'v2-an-spend'].forEach(id => { const el = document.getElementById(id); if (el) el.innerText = sp; });
          ['v2-bill-expiry', 'v2-an-expiry'].forEach(id => { const el = document.getElementById(id); if (el) el.innerText = b.expiration_date; });
          const bd = document.getElementById('v2-bill-days'); if (bd) bd.innerText = `~${b.days_left} ${tr('nap van hátra','days left')}`;
          ['v2-bill-calls', 'v2-an-calls'].forEach(id => { const el = document.getElementById(id); if (el) el.innerText = (b.total_calls || 0) + (isEn() ? ' calls' : ' hívás'); });

          const ms = b.model_stats || {};
          [['carbon', 'v2-st-carbon'], ['argon', 'v2-st-argon'], ['neon', 'v2-st-neon'], ['hydrogen', 'v2-st-hydrogen']].forEach(([m, pre]) => {
            const st = ms['gemini-4-' + m] || { cost_usd: 0, total_tokens: 0, calls: 0 };
            const cEl = document.getElementById(pre + '-cost'); if (cEl) cEl.innerText = '$' + Number(st.cost_usd || 0).toFixed(4);
            const tEl = document.getElementById(pre + '-tokens'); if (tEl) tEl.innerText = Number(st.total_tokens || 0).toLocaleString();
            const kEl = document.getElementById(pre + '-calls'); if (kEl) kEl.innerText = st.calls || 0;
          });

          if (b.vscode_usage) {
            renderV2VsCodeUsage(b.vscode_usage);
          }
        }

        knownSessions = {};
        let activeSwarmCount = 0;
        latestSessionsData.forEach(s => { knownSessions[s.session_id] = s; if (s.active) activeSwarmCount++; });
        const scNav = document.getElementById('v2-nav-swarm-count'); if (scNav) scNav.innerText = activeSwarmCount;
        if (!selectedSessionId || !knownSessions[selectedSessionId]) {
          const fa = latestSessionsData.find(s => s.active);
          selectedSessionId = fa ? fa.session_id : (latestSessionsData[0]?.session_id || null);
        }

        const dd = latestDirectData || { active_calls: {}, active_call: null, recent_calls: [] };
        let activeDirectList = dd.active_calls && Object.keys(dd.active_calls).length ? Object.values(dd.active_calls) : (dd.active_call ? [dd.active_call] : []);
        knownDirectCalls = {};
        activeDirectList.forEach(c => { if (c && c.call_id) { c.status = 'RUNNING'; knownDirectCalls[c.call_id] = c; } });
        (dd.recent_calls || []).forEach(c => { if (c && c.call_id && !knownDirectCalls[c.call_id]) knownDirectCalls[c.call_id] = c; });
        const dcNav = document.getElementById('v2-nav-direct-count'); if (dcNav) dcNav.innerText = Object.keys(knownDirectCalls).length;

        const isAnyRunning = activeSwarmCount > 0 || activeDirectList.length > 0;
        const badge = document.getElementById('v2-status-badge');
        if (badge) {
          if (activeSwarmCount > 0) {
            badge.className = 'hidden md:flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[11px] font-semibold bg-indigo-500/15 text-indigo-500 border border-indigo-500/30';
            badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-indigo-500 animate-ping"></span><span>${tr('SWARM FUT','SWARM RUNNING')}</span>`;
          } else if (activeDirectList.length > 0) {
            badge.className = 'hidden md:flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[11px] font-semibold bg-amber-500/15 text-amber-600 border border-amber-500/30';
            badge.innerHTML = `<span class="w-2 h-2 rounded-full bg-amber-500 animate-ping"></span><span>${tr('AKTÍV HÍVÁS','ACTIVE CALL')}</span>`;
          } else {
            badge.className = 'hidden md:flex items-center gap-1.5 px-3 py-1.5 rounded-full text-[11px] font-semibold bg-emerald-500/10 text-emerald-600 border border-emerald-500/25';
            badge.innerHTML = '<span class="w-2 h-2 rounded-full bg-emerald-500"></span><span>READY</span>';
            if (previousRunningState) playChime();
          }
        }
        previousRunningState = isAnyRunning;

        if (typeof renderConsoleLiveActivity === 'function') renderConsoleLiveActivity();
        if (typeof refreshMetaCopilotLiveUI === 'function') refreshMetaCopilotLiveUI(activeDirectList, activeSwarmCount);
        if (activeAsyncSwarmTargets.size > 0 && !window._checkingAsyncSwarmTarget) {
          for (const [tgtSid, tgt] of activeAsyncSwarmTargets.entries()) {
            const swObj = knownSessions[tgt.swSessionId];
            const shouldVerify = (swObj && !swObj.active) || (!swObj && (Date.now() - (tgt.lastProbeAt || 0) > 3000));
            if (!shouldVerify) continue;
            tgt.lastProbeAt = Date.now();
            window._checkingAsyncSwarmTarget = true;
            fetch(`/api/console/session?id=${encodeURIComponent(tgtSid)}&_ts=${Date.now()}`, { cache: 'no-store' })
              .then(r => (r.ok ? r.json() : null))
              .then(d => {
                if (!d) return;
                if (!d.async_running) {
                  activeAsyncSwarmTargets.delete(tgtSid);
                  stopConsoleLivePolling(tgtSid);
                  if (currentConsoleSessionId === tgtSid) {
                    currentConsoleSessionData = d;
                    document.getElementById('console-steering-bar')?.classList.add('hidden');
                    renderConsoleChat();
                    if (typeof renderTimelineDrawer === 'function') renderTimelineDrawer();
                    if (typeof renderConsoleLiveActivity === 'function') renderConsoleLiveActivity();
                    if (typeof loadContextBreakdown === 'function') loadContextBreakdown(false);
                  }
                  loadConsoleSessions(false);
                }
              })
              .catch(() => {})
              .finally(() => { window._checkingAsyncSwarmTarget = false; });
            break;
          }
        }
        if (currentV2View === 'swarm') renderV2Swarm();
        else if (currentV2View === 'direct') renderV2Direct();
        else if (currentV2View === 'cache') renderV2Cache();
        return isAnyRunning;
      } catch (e) {
        console.error('V2 poll error:', e);
        return false;
      }
    }

    async function adaptivePollTick() {
      if (v2IsPolling) return;
      v2IsPolling = true;
      let running = false;
      try { running = await updateDashboard(); } finally {
        v2IsPolling = false;
        clearTimeout(v2PollTimer);
        v2PollTimer = setTimeout(adaptivePollTick, document.hidden ? 9000 : (running ? 1400 : 3500));
      }
    }

    let lastV2BpText = '';
    let lastV2CtxFp = '';
    let lastV2InspectorText = '';
    let v2SwarmTabsExpanded = false;
    let v2SwarmGoalExpanded = false;
    let lastV2GoalSessionId = null;

    function toggleV2SwarmTabs() {
      v2SwarmTabsExpanded = !v2SwarmTabsExpanded;
      renderV2Swarm();
    }

    function toggleV2SwarmGoal() {
      v2SwarmGoalExpanded = !v2SwarmGoalExpanded;
      renderV2Swarm();
    }

    function renderV2Swarm() {
      const tabsEl = document.getElementById('v2-swarm-tabs');
      const countEl = document.getElementById('v2-swarm-count-badge');
      const tabsToggleBtn = document.getElementById('v2-swarm-tabs-toggle-btn');
      const tabsToggleLbl = document.getElementById('v2-swarm-tabs-toggle-lbl');
      const tabsToggleIcon = document.getElementById('v2-swarm-tabs-toggle-icon');
      const delAllBtn = document.getElementById('v2-swarm-delete-all-btn');
      const sessions = latestSessionsData || [];
      if (countEl) countEl.innerText = `${sessions.filter(s => s.active).length} ${tr('aktív','active')} / ${sessions.length} ${tr('összes','total')}`;
      if (delAllBtn) delAllBtn.classList.toggle('hidden', sessions.length === 0);
      if (tabsEl) {
        tabsEl.innerHTML = sessions.length ? sessions.map(s => {
          const sel = s.session_id === selectedSessionId;
          const sg = (s.goal || 'Swarm').slice(0, 32) + ((s.goal && s.goal.length > 32) ? '...' : '');
          const hasFailed = (s.nodes || []).some(n => n.status === 'FAILED') || (s.current_phase_name || '').includes('Megszakítva') || (s.current_phase_name || '').includes('Hiba');
          const dotColor = s.active ? 'bg-amber-400 animate-ping' : (hasFailed ? 'bg-rose-500' : 'bg-emerald-400');
          const errTag = hasFailed ? `<span class="text-[9px] px-1.5 py-0.2 rounded bg-rose-500/20 text-rose-400 font-bold ml-1">${tr('HIBA','ERR')}</span>` : '';
          return `<div class="inline-flex items-center rounded-full border brd-soft ${sel ? 'bg-indigo-600 text-white border-indigo-600' : 'bg-muted txt-sec'} text-xs"><button onclick="selectedSessionId='${escapeHtml(s.session_id)}'; renderV2Swarm();" class="px-3 py-1 flex items-center gap-1.5 cursor-pointer" title="${tr('Swarm munkamenet megnyitása','Open Swarm session')}"><span class="w-1.5 h-1.5 rounded-full ${dotColor}"></span><span class="truncate max-w-[200px]">${escapeHtml(sg)}</span>${errTag}</button><button onclick="deleteV2SwarmSession('${escapeHtml(s.session_id)}', event)" class="px-2 py-1 opacity-70 hover:opacity-100 cursor-pointer" title="${tr('Swarm munkamenet törlése','Delete Swarm session')}"><i class="fa-solid fa-xmark text-[10px]"></i></button></div>`;
        }).join('') : `<span class="text-xs txt-muted">${tr('Nincs rögzített Swarm futás.','No Swarm runs recorded.')}</span>`;

        if (v2SwarmTabsExpanded) {
          tabsEl.classList.remove('max-h-[32px]', 'overflow-hidden');
        } else {
          tabsEl.classList.add('max-h-[32px]', 'overflow-hidden');
        }
        if (tabsToggleBtn) {
          const hasOverflow = tabsEl.scrollHeight > 36;
          tabsToggleBtn.classList.toggle('hidden', !hasOverflow && !v2SwarmTabsExpanded);
          if (tabsToggleLbl) tabsToggleLbl.innerText = v2SwarmTabsExpanded ? tr('Összecsukás','Collapse') : tr(`Kinyitás (${sessions.length})`,`Expand (${sessions.length})`);
          if (tabsToggleIcon) tabsToggleIcon.className = v2SwarmTabsExpanded ? 'fa-solid fa-chevron-up text-[10px]' : 'fa-solid fa-chevron-down text-[10px]';
        }
      }

      const s = selectedSessionId ? knownSessions[selectedSessionId] : null;
      if (!s) return;

      if (lastV2GoalSessionId !== s.session_id) {
        lastV2GoalSessionId = s.session_id;
        v2SwarmGoalExpanded = false;
      }
      const gEl = document.getElementById('v2-swarm-goal');
      const gToggleBtn = document.getElementById('v2-swarm-goal-toggle-btn');
      const gToggleLbl = document.getElementById('v2-swarm-goal-toggle-lbl');
      const gToggleIcon = document.getElementById('v2-swarm-goal-toggle-icon');
      if (gEl) {
        gEl.innerText = s.goal || tr('Nincs megadva cél.','No goal specified.');
        if (v2SwarmGoalExpanded) {
          gEl.classList.remove('line-clamp-3');
        } else {
          gEl.classList.add('line-clamp-3');
        }
        if (gToggleBtn) {
          const goalOverflow = gEl.scrollHeight > gEl.clientHeight + 2;
          gToggleBtn.classList.toggle('hidden', !goalOverflow && !v2SwarmGoalExpanded);
          if (gToggleLbl) gToggleLbl.innerText = v2SwarmGoalExpanded ? tr('Kevesebb mutatása','Show less') : tr('Teljes cél mutatása','Show full goal');
          if (gToggleIcon) gToggleIcon.className = v2SwarmGoalExpanded ? 'fa-solid fa-chevron-up text-[10px]' : 'fa-solid fa-chevron-down text-[10px]';
        }
      }
      const phEl = document.getElementById('v2-swarm-phase'); if (phEl) phEl.innerText = s.current_phase_name || (s.active ? tr('Feldolgozás...','Processing...') : tr('Befejeződött','Completed'));
      const nList = Array.isArray(s.nodes) ? s.nodes : [];
      let pct = 100;
      if (s.active) {
        if (nList.length > 0) {
          const doneCnt = nList.filter(n => n.status === 'COMPLETED').length;
          const runCnt = nList.filter(n => n.status === 'RUNNING').length;
          pct = Math.min(95, Math.max(10, Math.round(((doneCnt + runCnt * 0.4) / nList.length) * 100)));
        } else {
          pct = s.current_phase === 1 ? 25 : s.current_phase === 2 ? 50 : s.current_phase === 3 ? 75 : 90;
        }
      }
      const pcEl = document.getElementById('v2-swarm-percent'); if (pcEl) pcEl.innerText = pct + '%';
      const bEl = document.getElementById('v2-swarm-bar'); if (bEl) bEl.style.width = pct + '%';
      const elEl = document.getElementById('v2-swarm-elapsed'); if (elEl) elEl.innerText = (s.elapsed_sec || 0) + 's';
      const fcBtn = document.getElementById('v2-force-complete-btn'); if (fcBtn) fcBtn.classList.toggle('hidden', !s.active);

      const diagEl = document.getElementById('v2-swarm-diag-island');
      if (diagEl) {
        const failedNodes = (s.nodes || []).filter(n => n.status === 'FAILED');
        const isInterrupted = (s.current_phase_name || '').includes('Megszak') || (s.current_phase_name || '').includes('Hiba') || failedNodes.length > 0;
        if (isInterrupted) {
          diagEl.classList.remove('hidden');
          const fnNames = failedNodes.map(n => `${n.name || n.id} (${n.model || 'Gemini'})`).join(', ') || tr('Ismeretlen komponens','Unknown component');
          const errMsg = s.last_error || (failedNodes[0] ? failedNodes[0].error : null) || s.current_phase_name || tr('A Swarm futása félbeszakadt.','Swarm execution was interrupted.');
          diagEl.innerHTML = `
            <div class="flex flex-wrap items-center justify-between gap-2 border-b border-rose-500/25 pb-2.5">
              <div class="flex items-center gap-2">
                <span class="w-2.5 h-2.5 rounded-full bg-rose-500 animate-pulse"></span>
                <span class="font-bold text-rose-500 text-sm">⚠️ ${tr('Swarm Végrehajtás Megszakadt / Hibára Futott','Swarm Execution Interrupted / Failed')}</span>
              </div>
              <div class="flex items-center gap-2">
                <button type="button" onclick="copyV2SwarmErrorDetails('${escapeHtml(s.session_id)}', this)" class="px-3 py-1 rounded-full bg-muted border brd-soft txt-sec hover:txt-main text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition-all">
                  <i class="fa-solid fa-copy text-[11px]"></i> ${tr('Hiba másolása','Copy error')}
                </button>
                ${s.conversation_id && s.conversation_id !== 'unknown' ? `
                <button type="button" onclick="switchV2View('console'); selectConsoleSession('${escapeHtml(s.conversation_id)}');" class="px-3 py-1 rounded-full bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold flex items-center gap-1.5 cursor-pointer transition-all shadow-xs">
                  <i class="fa-solid fa-comments text-[11px]"></i> ${tr('Csevegés megnyitása & Újragenerálás','Open Chat & Regenerate')}
                </button>` : ''}
              </div>
            </div>
            <div class="space-y-1.5 text-xs">
              <div class="flex items-center gap-2 font-mono text-[11px] txt-sec">
                <span class="font-bold text-rose-500">${tr('Érintett komponens(ek):','Affected component(s):')}</span>
                <span>${escapeHtml(fnNames)}</span>
              </div>
              <div class="txt-main font-semibold leading-relaxed">${escapeHtml(errMsg)}</div>
              ${s.start_time ? `<div class="text-[11px] txt-muted font-mono">${tr('Indítás időpontja:','Started at:')} ${escapeHtml(s.start_time)} • ${tr('Utolsó állapot:','Last status:')} ${escapeHtml(s.current_phase_name || '')}</div>` : ''}
            </div>`;
        } else {
          diagEl.classList.add('hidden');
          diagEl.innerHTML = '';
        }
      }

      renderV2SwarmContext(s);
      renderV2SwarmBody(s);
    }

    function renderV2SwarmContext(s) {
      const rc = s.run_context || {};
      const files = rc.grounding_files || s.grounding_files || [];
      const links = rc.saved_links || [];
      const topics = rc.knowledge_topics || [];
      const turns = rc.chat_turns_preview || [];
      const turnsCount = rc.chat_turns_count || turns.length || 0;
      const skills = rc.detected_skills || [];
      const fp = `${currentLang}_${s.session_id}_${files.length}_${turnsCount}_${links.length}_${topics.length}_${skills.length}`;
      if (fp === lastV2CtxFp) return;
      lastV2CtxFp = fp;

      const pillsEl = document.getElementById('v2-swarm-ctx-pills');
      const detEl = document.getElementById('v2-swarm-ctx-details');
      if (pillsEl) {
        const searchOn = rc.dynamic_search !== undefined ? rc.dynamic_search : null;
        pillsEl.innerHTML = [
          `<button type="button" onclick="focusV2SwarmCtx('files')" class="px-2.5 py-0.5 rounded-full bg-teal-500/15 hover:bg-teal-500/25 border border-teal-500/30 text-teal-600 font-mono cursor-pointer transition-all" title="${tr('Kattints a látott fájlok megnyitásához','Click to view seen files')}">📁 ${files.length} ${tr('fájl','files')}</button>`,
          `<button type="button" onclick="focusV2SwarmCtx('chat')" class="px-2.5 py-0.5 rounded-full bg-indigo-500/15 hover:bg-indigo-500/25 border border-indigo-500/30 text-indigo-500 font-mono cursor-pointer transition-all" title="${tr('Kattints a chat előzmények megnyitásához','Click to view chat history')}">💬 ${turnsCount} ${tr('chat előzmény','chat turns')}</button>`,
          `<button type="button" onclick="focusV2SwarmCtx('links')" class="px-2.5 py-0.5 rounded-full bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-600 font-mono cursor-pointer transition-all" title="${tr('Kattints a mentett linkek és tudástár megnyitásához','Click to view saved links & knowledge')}">🔗 ${links.length} ${tr('link','links')} • 📚 ${topics.length} ${tr('tudástár','knowledge')}</button>`,
          skills.length ? `<button type="button" onclick="focusV2SwarmCtx('files')" class="px-2.5 py-0.5 rounded-full bg-purple-500/15 hover:bg-purple-500/25 border border-purple-500/30 text-purple-500 font-mono cursor-pointer transition-all" title="${tr('Kattints a felismert skillek megnyitásához','Click to view detected skills')}">🛠️ ${skills.length} skill</button>` : '',
          searchOn !== null ? `<span class="px-2.5 py-0.5 rounded-full ${searchOn ? 'bg-emerald-500/15 text-emerald-600 border-emerald-500/30' : 'bg-muted txt-muted brd-soft'} border font-mono" title="${tr('Google Search Grounding állapota ehhez a futáshoz','Google Search Grounding status for this run')}">🌐 Search: ${searchOn ? tr('BE','ON') : tr('KI','OFF')}</span>` : '',
          rc.auto_inject !== undefined ? `<span class="px-2.5 py-0.5 rounded-full ${rc.auto_inject ? 'bg-indigo-500/15 text-indigo-500 border border-indigo-500/30' : 'bg-muted text-sec border brd-soft'} font-mono" title="${tr(rc.auto_inject ? 'Skillek és felismert fájlok automatikus injektálása: BE' : 'Skillek és felismert fájlok automatikus injektálása: KI (tiszta prompt)', rc.auto_inject ? 'Auto-injection of skills & files: ON' : 'Auto-injection of skills & files: OFF (clean prompt)')}">💉 ${tr('Auto-injekt: ','Auto-inject: ')}${rc.auto_inject ? tr('BE','ON') : tr('KI','OFF')}</span>` : ''
        ].join('');
      }
      if (detEl) {
        const chatHtml = turns.length ? turns.slice(-10).map(t => `<details class="island-soft p-2.5 space-y-1"><summary class="cursor-pointer flex justify-between text-[10px] font-mono select-none"><span class="font-bold ${t.role==='user'?'text-teal-600':'text-indigo-500'}">${t.role==='user'?tr('👤 Felhasználó','👤 User'):'🤖 AI'} #${t.turn}</span><span class="txt-muted">${(t.chars||0).toLocaleString()} ${tr('kar.','chars')} ▾</span></summary><div class="text-[11px] txt-sec whitespace-pre-wrap pt-1.5 border-t brd-soft max-h-44 overflow-y-auto custom-scroll">${escapeHtml(t.preview||'')}</div></details>`).join('') : `<div class="txt-muted italic">${s.conversation_id && s.conversation_id !== 'unknown' ? tr('Konverzáció ID: ','Conversation ID: ') + escapeHtml(s.conversation_id) : tr('Nincs átadott chat előzmény.','No chat history passed.')}</div>`;
        window._swarmCtxFiles = files || [];
        const filesHtml = files.length ? files.map((f, idx) => `<div onclick="openV2FilePreviewByIndex(${idx})" class="island-soft p-2 flex justify-between items-center gap-2 cursor-pointer hover:border-teal-500/50 transition-all" title="${tr('Kattints a fájl megnyitásához: ','Click to preview file: ')}${escapeHtml(f.path||'')}"><span class="truncate font-mono txt-main">📄 ${escapeHtml(f.name)}</span><span class="text-[10px] font-mono text-teal-600 flex-shrink-0">${f.size_kb||0} KB ↗</span></div>`).join('') : `<div class="txt-muted italic">${tr('Nincs csatolt fájl.','No attached files.')}</div>`;
        const skillsHtml = skills.length ? `<div class="pt-2 border-t brd-soft flex flex-wrap gap-1">${skills.map(sk => `<span class="px-2 py-0.5 rounded-full bg-purple-500/10 text-purple-500 text-[10px] font-mono" title="${tr('Kategória: ','Category: ')}${escapeHtml(sk.category||'')}">🛠️ ${escapeHtml(sk.name)}</span>`).join('')}</div>` : '';
        const linksHtml = [...topics.map(tp => `<div class="island-soft p-2"><div class="font-semibold text-amber-600 truncate">📚 ${escapeHtml(tp.topic)}</div>${tp.url?`<a href="${escapeHtml(tp.url)}" target="_blank" class="text-[10px] font-mono text-indigo-500 hover:underline break-all">${escapeHtml(tp.url)}</a>`:''}</div>`), ...links.map(l => `<a href="${escapeHtml(l.url)}" target="_blank" class="island-soft p-2 flex justify-between items-center gap-2 hover:border-amber-500/50 transition-all"><span class="font-mono text-indigo-500 hover:underline truncate">🔗 ${escapeHtml(l.url)}</span><span class="text-[9px] txt-muted flex-shrink-0">${escapeHtml(l.source||'')} ↗</span></a>`)].join('') || `<div class="txt-muted italic">${tr('Nincsenek mentett linkek.','No saved links.')}</div>`;
        detEl.innerHTML = `<div id="v2-ctx-col-chat" class="space-y-2 max-h-64 overflow-y-auto custom-scroll rounded-xl p-1 transition-all"><div class="font-bold text-indigo-500">💬 ${tr('Chat előzmények','Chat history')} (${turnsCount})</div>${chatHtml}</div><div id="v2-ctx-col-files" class="space-y-2 max-h-64 overflow-y-auto custom-scroll rounded-xl p-1 transition-all"><div class="font-bold text-teal-600">📁 ${tr('Fájlok és skillek','Files & skills')} (${files.length})</div>${filesHtml}${skillsHtml}</div><div id="v2-ctx-col-links" class="space-y-2 max-h-64 overflow-y-auto custom-scroll rounded-xl p-1 transition-all"><div class="font-bold text-amber-600">🔗 ${tr('Linkek és tudástár','Links & knowledge')}</div>${linksHtml}</div>`;
      }
    }

    function openV2FilePreviewByIndex(idx) {
      const f = (window._swarmCtxFiles || [])[idx];
      if (f && f.path) openV2FilePreview(f.path);
    }

    function focusV2SwarmCtx(sec) {
      const det = document.getElementById('v2-swarm-ctx-details');
      if (det && det.classList.contains('hidden')) det.classList.remove('hidden');
      ['chat', 'files', 'links'].forEach(k => {
        const col = document.getElementById('v2-ctx-col-' + k);
        if (col) { col.classList.toggle('ring-2', k === sec); col.classList.toggle('ring-indigo-500/50', k === sec); }
      });
      det?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    async function openV2FilePreview(filePath) {
      if (!filePath) return;
      try {
        const r = await fetch(`/api/console/file_preview?path=${encodeURIComponent(filePath)}`);
        const d = await r.json();
        document.getElementById('v2-insp-title').innerText = `📄 ${d.name || filePath}`;
        document.getElementById('v2-insp-badge').innerText = d.size_kb ? `${d.size_kb} KB` : tr('Fájl előnézet','File preview');
        lastV2InspectorText = d.error ? `${tr('Hiba','Error')}: ${d.error}` : (d.content || '');
        document.getElementById('v2-insp-output').innerText = lastV2InspectorText;
        switchV2InspectorTab('output');
        const insp = document.getElementById('v2-node-inspector');
        if (insp) { insp.classList.remove('hidden'); insp.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); }
      } catch(e) { alert(tr('Hiba a fájl betöltésekor: ','Error loading file: ') + e.message); }
    }

    function renderV2SwarmBody(s) {
      const nc = document.getElementById('v2-nodes-container');
      if (nc && s.nodes) {
        const colClass = s.nodes.length <= 4 ? 'lg:grid-cols-4' : (s.nodes.length <= 5 ? 'lg:grid-cols-5' : 'lg:grid-cols-6');
        nc.className = `grid grid-cols-1 sm:grid-cols-2 ${colClass} gap-3`;
        nc.innerHTML = s.nodes.map((n, idx) => {
          const isRun = !!s.active && n.status === 'RUNNING';
          const isDone = n.status === 'COMPLETED' || (!s.active && (n.status === 'RUNNING' || n.status === 'WAITING'));
          const cls = isRun ? 'border-indigo-500 bg-indigo-500/10 agent-node-running' : (isDone ? 'border-teal-500/40 bg-teal-500/5' : 'brd-soft bg-muted/50');
          const costBadge = Number(n.cost_usd || 0) > 0 ? `<span class="text-amber-500 font-semibold">$${Number(n.cost_usd).toFixed(4)}</span>` : '';
          const toolBadge = Array.isArray(n.tool_events) && n.tool_events.length ? `<span class="text-indigo-500">🔧 ${n.tool_events.length}</span>` : '';
          return `<div onclick="openV2NodeInspector(${idx})" class="cursor-pointer rounded-2xl border p-3 transition-all hover:scale-[1.02] ${cls}"><div class="flex items-center justify-between text-xs mb-1"><span class="font-bold txt-main truncate">${escapeHtml(n.name)}</span><i class="fa-solid ${isDone?'fa-circle-check text-teal-500':(isRun?'fa-spinner fa-spin text-indigo-500':'fa-clock txt-muted')}"></i></div><div class="text-[10px] font-mono text-indigo-500 truncate">${escapeHtml(n.model)}</div><div class="text-[10px] font-mono txt-muted mt-2 flex justify-between gap-1"><span>${n.thinking_level||'HIGH'}</span><span class="flex items-center gap-1.5">${toolBadge}${costBadge}<span>${n.elapsed_sec?n.elapsed_sec+'s':(isRun?tr('Fut...','Running...'):'-')}</span></span></div></div>`;
        }).join('');
      }
      const bpText = s.final_blueprint || (s.nodes && s.nodes[s.nodes.length - 1]?.output) || '';
      const bpEl = document.getElementById('v2-subtab-blueprint');
      if (bpEl && bpText !== lastV2BpText) {
        bpEl.innerHTML = bpText ? renderMarkdownSafe(bpText) : `<div class="txt-muted italic text-center py-8">${s.active ? tr('A blueprint generálása folyamatban van...','Generating blueprint...') : tr('Nincs blueprint.','No blueprint.')}</div>`;
        if (bpText) attachSectionCopyButtons(bpEl);
        lastV2BpText = bpText;
      }
      const thEl = document.getElementById('v2-subtab-thoughts');
      if (thEl) {
        const liveCards = (s.nodes || [])
          .filter(n => !!s.active && n.status === 'RUNNING' && n.live_thought)
          .map(n => `<div class="island-soft p-3 border border-indigo-500/40 bg-indigo-500/5"><div class="flex justify-between text-[11px] font-bold text-indigo-500 mb-1"><span>⚡ ${escapeHtml(n.name)} (${escapeHtml(n.model)})</span><span class="txt-muted">${tr('Élő gondolatmenet...','Live thinking...')}</span></div><div class="txt-sec whitespace-pre-wrap">${escapeHtml(n.live_thought)}</div></div>`);
        const doneCards = (s.thoughts_log || []).map(t => `<div class="island-soft p-3"><div class="flex justify-between text-[11px] font-bold text-indigo-500 mb-1"><span>${escapeHtml(t.agent)} (${escapeHtml(t.model)})</span><span class="txt-muted">${escapeHtml(t.timestamp||'')}</span></div><div class="txt-sec whitespace-pre-wrap">${escapeHtml(t.text||'')}</div></div>`);
        thEl.innerHTML = [...liveCards, ...doneCards].join('') || `<div class="txt-muted italic">${tr('Nincs rögzített gondolatmenet.','No recorded thoughts.')}</div>`;
      }
      const telEl = document.getElementById('v2-subtab-telemetry');
      if (telEl) telEl.innerHTML = (s.telemetry || []).map(x => `<div class="island-soft px-3 py-2 txt-sec">• ${escapeHtml(x)}</div>`).join('') || `<div class="txt-muted italic">${tr('Nincs telemetria.','No telemetry.')}</div>`;

      const toolsEl = document.getElementById('v2-subtab-tools');
      if (toolsEl) {
        const evs = Array.isArray(s.tool_events) ? s.tool_events : [];
        const uniqFiles = new Set(evs.map(e => e.file_path).filter(Boolean));
        const hdrHtml = `<div class="flex flex-wrap items-center justify-between gap-2 p-3 rounded-2xl bg-muted/60 border brd-soft text-[11px] font-mono">
          <div class="flex flex-wrap items-center gap-3">
            <span class="font-bold txt-main">🔧 ${evs.length} ${tr('tool hívás','tool calls')}</span>
            <span class="txt-sec">📄 ${uniqFiles.size} ${tr('érintett fájl','files touched')}</span>
            <span class="text-amber-500 font-bold">💰 $${Number(s.total_cost_usd || 0).toFixed(4)}</span>
            ${s.total_cached_tokens ? `<span class="text-teal-500">⚡ ${Number(s.total_cached_tokens).toLocaleString()} cached tok</span>` : ''}
          </div>
          <span class="txt-muted">${s.active ? tr('Élő frissítés...','Live streaming...') : tr('Befejezve','Completed')}</span>
        </div>`;
        if (!evs.length) {
          toolsEl.innerHTML = hdrHtml + `<div class="txt-muted italic py-6 text-center">${tr('Még nincs rögzített fájl-olvasás vagy tool hívás.','No file reads or tool calls recorded yet.')}</div>`;
        } else {
          const cardsHtml = [...evs].reverse().map(ev => {
            const fPath = String(ev.file_path || '');
            const fBase = fPath ? fPath.split(/[\\/]/).pop() : '';
            const lineBadge = (ev.start_line != null) ? `<span class="px-2 py-0.5 rounded-full bg-indigo-500/15 text-indigo-500 font-mono font-bold">L${ev.start_line}${ev.end_line != null ? '-' + ev.end_line : ''}</span>` : '';
            const patBadge = ev.pattern ? `<span class="px-2 py-0.5 rounded-full bg-purple-500/15 text-purple-500 font-mono">🔍 ${escapeHtml(String(ev.pattern).slice(0, 48))}</span>` : '';
            const costPill = (ev.turn_cost_usd || ev.turn_tokens) ? `<span class="px-2 py-0.5 rounded-full bg-amber-500/10 text-amber-500 font-mono font-semibold">+$${Number(ev.turn_cost_usd || 0).toFixed(4)} · ${Number(ev.turn_tokens || 0).toLocaleString()} tok${ev.cached_tokens ? ` (${Number(ev.cached_tokens).toLocaleString()} cached)` : ''}</span>` : '';
            const fileBtn = fPath ? `<button type="button" onclick="openV2FilePreview('${escapeHtml(fPath.replace(/\\/g, '\\\\'))}')" class="text-left font-mono text-[11px] text-teal-600 hover:underline cursor-pointer truncate max-w-[420px]" title="${escapeHtml(fPath)}">📄 ${escapeHtml(fBase || fPath)}</button>` : '';
            const thoughtBlock = ev.turn_thought ? `<div class="mt-1.5 p-2 rounded-xl bg-indigo-500/5 border border-indigo-500/20 text-[11px] txt-sec whitespace-pre-wrap"><strong class="text-indigo-500">💭 ${tr('Gondolat / Cél:','Reasoning:')}</strong> ${escapeHtml(ev.turn_thought)}</div>` : '';
            const prevBlock = ev.result_preview ? `<details class="mt-1.5"><summary class="cursor-pointer text-[10px] font-mono txt-muted hover:txt-main">${tr('Eredmény előnézet','Result preview')} (${Number(ev.result_chars || 0).toLocaleString()} chars)</summary><pre class="mt-1 p-2 rounded-xl bg-muted text-[10px] font-mono txt-sec overflow-x-auto max-h-40 whitespace-pre-wrap">${escapeHtml(ev.result_preview)}</pre></details>` : '';
            return `<div class="island-soft p-3 space-y-1">
              <div class="flex flex-wrap items-center justify-between gap-2">
                <div class="flex flex-wrap items-center gap-1.5 min-w-0">
                  <span class="text-[10px] font-mono txt-muted">${escapeHtml(ev.timestamp || '')}</span>
                  <span class="px-2 py-0.5 rounded-full bg-muted border brd-soft text-[10px] font-bold txt-main">${escapeHtml(ev.agent || 'Agent')}</span>
                  <span class="px-2 py-0.5 rounded-full bg-teal-500/10 text-teal-600 text-[10px] font-mono font-bold">${escapeHtml(ev.tool || 'tool')}</span>
                  ${lineBadge}${patBadge}
                </div>
                ${costPill}
              </div>
              ${fileBtn ? `<div class="flex items-center gap-2 pt-0.5">${fileBtn}</div>` : ''}
              ${thoughtBlock}
              ${prevBlock}
            </div>`;
          }).join('');
          toolsEl.innerHTML = hdrHtml + cardsHtml;
        }
      }

      const astB = document.getElementById('v2-swarm-ast-badge');
      if (astB) {
        const rep = s.ast_gate_report;
        if (rep && rep.checked_blocks > 0) {
          astB.classList.remove('hidden');
          astB.className = rep.passed
            ? 'px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-emerald-500/15 text-emerald-600 border border-emerald-500/30'
            : 'px-2.5 py-0.5 rounded-full text-[11px] font-mono bg-rose-500/15 text-rose-500 border border-rose-500/30';
          astB.innerText = rep.passed ? `🛡️ AST: OK (${rep.checked_blocks} ${tr('blokk','blocks')})` : `⚠️ AST: ${(rep.errors||[]).length} ${tr('hiba','errors')}`;
        } else {
          astB.classList.add('hidden');
        }
      }
      if (typeof renderPauseGateInto === 'function') renderPauseGateInto('v2-swarm-pause-island', s);
      if (typeof renderClarificationChipsInto === 'function') renderClarificationChipsInto('v2-swarm-suggestions', s);
      renderV2SwarmDiff(s);
      if (v2SwarmSubTab === 'cachelog' && typeof window.refreshCacheLog === 'function') {
        window.refreshCacheLog('swarm');
      }
    }

    function renderV2SwarmDiff(s) {
      const diffEl = document.getElementById('v2-subtab-diff');
      if (!diffEl || !s) return;

      // Ha vannak strukturált diff patchek (Coding / Patch swarm mód), interaktív stúdió megjelenítése
      if (s.diff_patches && Array.isArray(s.diff_patches) && s.diff_patches.length > 0) {
        renderInteractiveDiffStudio(diffEl, s);
        return;
      }

      if (!s.nodes) return;
      let aLabel = '', aText = '', bLabel = '', bText = '';
      if ((s.mode === 'patch' || s.mode === 'coding' || s.session_id?.startsWith('coding_') || s.session_id?.startsWith('patch_')) && s.nodes.length >= 2) {
        const genNode = s.nodes.find(n => n.id === 'generator');
        const isLegacyArbiter = s.nodes.some(n => n.id === 'arbiter');
        aLabel = tr('Eredeti Báziskód (Generator)', 'Base Code (Generator)');
        aText = s.base_code || genNode?.output || s.nodes[0]?.output || '';
        bLabel = isLegacyArbiter ? tr('Jóváhagyott Kész Kód (Arbiter)', 'Approved Code (Arbiter)') : tr('Jóváhagyott Kész Kód (Verified)', 'Verified Final Code');
        bText = s.patched_code || s.final_blueprint || s.nodes[s.nodes.length - 1]?.output || '';
      } else if (s.mode === 'refine' && s.nodes.length >= 3) {
        aLabel = s.nodes[0].name; aText = s.nodes[0].output || '';
        bLabel = (s.nodes[2].output && !s.nodes[2].output.startsWith('No optimization')) ? s.nodes[2].name : s.nodes[3]?.name || '';
        bText = (s.nodes[2].output && !s.nodes[2].output.startsWith('No optimization')) ? s.nodes[2].output : (s.nodes[3]?.output || '');
      } else if (s.nodes.length >= 2) {
        const fixer = s.nodes.find(n => n.id === 'feedback-fixer');
        if (fixer) {
          aLabel = s.nodes[1]?.name || 'Worker'; aText = s.nodes[1]?.output || '';
          bLabel = fixer.name; bText = fixer.output || '';
        } else {
          aLabel = s.nodes[0].name; aText = s.nodes[0].output || '';
          bLabel = s.nodes[s.nodes.length - 1].name; bText = s.nodes[s.nodes.length - 1].output || '';
        }
      }
      if (!aText || !bText) {
        diffEl.innerHTML = `<div class="txt-muted italic p-4">${tr('Nincs elegendő összehasonlítható verzió a diff megjelenítéséhez.','Not enough comparable versions to display diff.')}</div>`;
        return;
      }
      diffEl.innerHTML = `<div class="flex items-center justify-between text-[11px] px-2 pb-1"><span><strong class="text-rose-500">− ${escapeHtml(aLabel)}</strong> → <strong class="text-emerald-600">+ ${escapeHtml(bLabel)}</strong></span></div>` + renderSimpleDiffHtml(aText, bText);
    }

    function renderInteractiveDiffStudio(diffEl, s) {
      const patches = s.diff_patches || [];
      const appliedCount = patches.filter(p => p.enabled !== false).length;
      const rejectedCount = patches.filter(p => p.enabled === false).length;
      const sid = s.session_id || 'live_swarm';

      let cardsHtml = '';
      patches.forEach((p, idx) => {
        const isSyntax = (p.source || '').toLowerCase().includes('syntax');
        const badgeClass = isSyntax ? 'bg-sky-950/80 text-sky-300 border-sky-700/60' : 'bg-purple-950/80 text-purple-300 border-purple-700/60';
        const icon = isSyntax ? 'fa-code' : 'fa-vial-circle-check';
        const isEnabled = p.enabled !== false;
        const statusBadge = isEnabled ? 
          `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30 flex items-center gap-1"><i class="fa-solid fa-check text-[9px]"></i>${tr('Alkalmazva','Applied')}</span>` :
          `<span class="px-2 py-0.5 rounded-full text-[10px] font-bold bg-muted text-slate-500 dark:text-slate-400 border brd-soft flex items-center gap-1"><i class="fa-solid fa-xmark text-[9px]"></i>${tr('Kihagyva','Skipped')}</span>`;

        const btnHtml = isEnabled ?
          `<button type="button" onclick="toggleV2Patch('${sid}', '${p.id}', 'reject')" class="px-2.5 py-1 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-600 dark:text-rose-400 text-[11px] font-bold transition cursor-pointer flex items-center gap-1 shadow-sm">
             <i class="fa-solid fa-xmark text-[10px]"></i><span>${tr('Elutasít','Reject')}</span>
           </button>` :
          `<button type="button" onclick="toggleV2Patch('${sid}', '${p.id}', 'accept')" class="px-2.5 py-1 rounded-lg bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-600 dark:text-emerald-400 text-[11px] font-bold transition cursor-pointer flex items-center gap-1 shadow-sm">
             <i class="fa-solid fa-check text-[10px]"></i><span>${tr('Elfogad','Accept')}</span>
           </button>`;

        cardsHtml += `
          <div class="rounded-2xl border brd-soft ${isEnabled ? 'island-soft' : 'bg-muted/40 opacity-70'} p-3.5 space-y-2.5 transition">
            <div class="flex items-center justify-between gap-2 flex-wrap">
              <div class="flex items-center gap-2 flex-wrap">
                <span class="px-2.5 py-0.5 rounded-full text-[10px] font-mono font-bold border ${badgeClass} flex items-center gap-1">
                  <i class="fa-solid ${icon} text-[9px]"></i><span>${escapeHtml(p.source || 'Auditor')} #${idx+1}</span>
                </span>
                <span class="text-xs font-semibold txt-main">${escapeHtml(p.scenario || tr('Kódrészlet korrekció','Code snippet patch'))}</span>
              </div>
              <div class="flex items-center gap-2">
                ${statusBadge}
                ${btnHtml}
              </div>
            </div>

            <div class="rounded-xl border border-slate-700/60 bg-slate-900 dark:bg-slate-950 text-xs font-mono p-2.5 overflow-x-auto custom-scroll space-y-1.5">
              <div class="text-[10px] uppercase font-bold text-rose-400 flex items-center gap-1"><i class="fa-solid fa-minus"></i> ${tr('Törlendő blokk (SEARCH):','Remove block (SEARCH):')}</div>
              <pre class="m-0 text-rose-300 bg-rose-950/40 p-2 rounded-lg whitespace-pre-wrap">${escapeHtml(p.search)}</pre>
              <div class="text-[10px] uppercase font-bold text-emerald-400 flex items-center gap-1 pt-1"><i class="fa-solid fa-plus"></i> ${tr('Beillesztendő javítás (REPLACE):','Replace with (REPLACE):')}</div>
              <pre class="m-0 text-emerald-300 bg-emerald-950/40 p-2 rounded-lg whitespace-pre-wrap">${escapeHtml(p.replace)}</pre>
            </div>
            ${p.reason ? `<div class="text-[11px] txt-muted italic">${escapeHtml(p.reason)}</div>` : ''}
          </div>
        `;
      });

      diffEl.innerHTML = `
        <div class="space-y-4">
          <!-- Fejléc & Vezérlősáv -->
          <div class="flex items-center justify-between gap-3 p-3 rounded-2xl island-soft border brd-soft flex-wrap">
            <div class="flex items-center gap-2">
              <span class="w-8 h-8 rounded-full bg-indigo-500/20 text-indigo-500 flex items-center justify-center font-bold text-sm"><i class="fa-solid fa-code-compare"></i></span>
              <div>
                <div class="text-xs font-bold txt-main flex items-center gap-1.5">
                  <span>${tr('Interaktív Diff Stúdió','Interactive Diff Studio')}</span>
                  <span class="px-2 py-0.5 rounded-full text-[10px] font-mono bg-indigo-500/15 text-indigo-600 dark:text-indigo-400 border border-indigo-500/30">1-Click Merge Engine</span>
                </div>
                <div class="text-[10px] txt-muted mt-0.5">
                  ${tr('Összes javaslat:','Total patches:')} <strong class="txt-main font-bold">${patches.length}</strong> | ${tr('Elfogadva:','Accepted:')} <strong class="text-emerald-500 font-bold">${appliedCount}</strong> | ${tr('Elutasítva:','Rejected:')} <strong class="text-rose-500 font-bold">${rejectedCount}</strong>
                </div>
              </div>
            </div>
            <div class="flex items-center gap-2 flex-wrap">
              <button type="button" onclick="toggleV2Patch('${sid}', 'all', 'accept')" class="px-3 py-1.5 rounded-xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-600 dark:text-emerald-400 text-xs font-bold transition cursor-pointer flex items-center gap-1.5 shadow-sm">
                <i class="fa-solid fa-check-double text-[10px]"></i><span>${tr('Mind Elfogad','Accept All')}</span>
              </button>
              <button type="button" onclick="toggleV2Patch('${sid}', 'all', 'reject')" class="px-3 py-1.5 rounded-xl bg-muted hover:bg-muted/80 border brd-soft txt-sec hover:txt-main text-xs font-bold transition cursor-pointer flex items-center gap-1.5 shadow-sm">
                <i class="fa-solid fa-ban text-[10px]"></i><span>${tr('Mind Elutasít','Reject All')}</span>
              </button>
              <button type="button" onclick="copyPatchedCodeToClipboard('${sid}')" class="px-3 py-1.5 rounded-xl bg-indigo-500/15 hover:bg-indigo-500/25 border border-indigo-500/30 text-indigo-600 dark:text-indigo-400 text-xs font-bold transition cursor-pointer flex items-center gap-1.5 shadow-sm">
                <i class="fa-regular fa-copy text-[10px]"></i><span>${tr('Patched Kód Másolása','Copy Patched Code')}</span>
              </button>
              <button type="button" onclick="openDeployFromStudio('${sid}')" class="px-3 py-1.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold transition cursor-pointer flex items-center gap-1.5 shadow-lg">
                <i class="fa-solid fa-rocket text-[10px]"></i><span>Deploy & Verify</span>
              </button>
            </div>
          </div>

          <!-- Patch kártyák listája -->
          <div class="space-y-3">
            ${cardsHtml}
          </div>
        </div>
      `;
    }

    async function toggleV2Patch(sessionId, patchId, action) {
      try {
        const resp = await fetch('/api/swarm/patch/toggle', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({ session_id: sessionId, patch_id: patchId, action: action })
        });
        const res = await resp.json();
        if (res.success) {
          const s = selectedSessionId ? knownSessions[selectedSessionId] : latestStateData;
          if (s) {
            s.diff_patches = res.patches;
            s.patched_code = res.patched_code;
            s.patch_stats = res.summary;
            renderV2SwarmDiff(s);
          }
        } else {
          alert('Patch módosítási hiba: ' + (res.error || 'Ismeretlen hiba'));
        }
      } catch (e) {
        console.error('toggleV2Patch failed:', e);
      }
    }

    function copyPatchedCodeToClipboard(sessionId) {
      const s = selectedSessionId ? knownSessions[selectedSessionId] : latestStateData;
      const code = (s && s.patched_code) ? s.patched_code : (s && s.base_code ? s.base_code : '');
      if (!code) { alert('Nincs másolható kód.'); return; }
      navigator.clipboard.writeText(code).then(() => {
        alert('Patched kód vágólapra másolva!');
      });
    }

    function openDeployFromStudio(sessionId) {
      const s = selectedSessionId ? knownSessions[selectedSessionId] : latestStateData;
      const code = (s && s.patched_code) ? s.patched_code : (s && s.final_blueprint ? s.final_blueprint : (s && s.base_code ? s.base_code : ''));
      if (!code) { alert('Nincs elérhető kód a telepítéshez.'); return; }
      const tempId = 'studio_' + Date.now();
      window._codeSnippets = window._codeSnippets || {};
      window._codeSnippets[tempId] = code;
      openDeployModal(tempId);
    }

    function renderSimpleDiffHtml(oldStr, newStr) {
      const a = String(oldStr || '').split('\n').slice(0, 350);
      const b = String(newStr || '').split('\n').slice(0, 350);
      const setA = new Set(a), setB = new Set(b);
      let out = '<div class="rounded-2xl border brd-soft bg-slate-900 dark:bg-slate-950 text-slate-100 p-3 overflow-x-auto leading-relaxed">';
      let shown = 0;
      for (let i = 0; i < a.length && shown < 400; i++) {
        if (!setB.has(a[i]) && a[i].trim()) { out += `<span class="diff-line-del">- ${escapeHtml(a[i])}</span>`; shown++; }
      }
      for (let j = 0; j < b.length && shown < 500; j++) {
        if (!setA.has(b[j]) && b[j].trim()) { out += `<span class="diff-line-add">+ ${escapeHtml(b[j])}</span>`; shown++; }
        else if (b[j].trim() && shown < 500) { out += `<span class="diff-line-ctx">  ${escapeHtml(b[j])}</span>`; shown++; }
      }
      return out + '</div>';
    }

    function openV2NodeInspector(idx) {
      const s = selectedSessionId ? knownSessions[selectedSessionId] : null;
      const n = s && s.nodes ? s.nodes[idx] : null;
      if (!n) return;
      document.getElementById('v2-insp-title').innerText = n.name;
      document.getElementById('v2-insp-badge').innerText = `${n.model} (${n.thinking_level || 'HIGH'})`;
      lastV2InspectorText = n.output || n.thought_text || tr('Nincs rögzített kimenet.','No output recorded.');
      document.getElementById('v2-insp-output').innerText = lastV2InspectorText;

      const ctxEl = document.getElementById('v2-insp-context');
      const ci = n.context_info;
      if (ctxEl) {
        if (ci) {
          const tempDisp = (ci.temperature !== null && ci.temperature !== undefined) ? String(ci.temperature) : 'Omitted (SDK)';
          const maxTokDisp = ci.max_output_tokens ? Number(ci.max_output_tokens).toLocaleString() : '65,536';
          const extraFlags = [
            ci.enable_url_context ? 'URL Context' : null,
            ci.enable_code_execution ? 'Code Exec' : null,
            ci.service_tier && ci.service_tier !== 'STANDARD' ? `Tier: ${ci.service_tier}` : null,
            ci.media_resolution && ci.media_resolution !== 'MEDIA_RESOLUTION_UNSPECIFIED' ? ci.media_resolution.replace('MEDIA_RESOLUTION_', 'Media: ') : null,
            ci.response_mime_type && ci.response_mime_type !== 'text/plain' ? ci.response_mime_type : null,
          ].filter(Boolean);
          ctxEl.innerHTML = `
            <div class="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2">
              <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">${tr('Bemenet','Input')}</div><div class="font-mono font-bold text-indigo-500">${(ci.prompt_chars||0).toLocaleString()} ${tr('kar.','chars')} (~${(ci.approx_input_tokens||0).toLocaleString()} tok)</div></div>
              <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">${tr('Chat előzmény','Chat history')}</div><div class="font-mono font-bold txt-main">${ci.sees_chat_turns||0} ${tr('fordulat','turns')}</div></div>
              <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">${tr('Látott fájlok','Seen files')}</div><div class="font-mono font-bold text-teal-600">${(ci.sees_files||[]).length}</div></div>
              <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">Google Search</div><div class="font-mono font-bold ${ci.enable_search?'text-teal-600':'txt-muted'}">${ci.enable_search?'ON':'OFF'}</div></div>
              <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">Max Output</div><div class="font-mono font-bold txt-main">${escapeHtml(maxTokDisp)}</div></div>
              <div class="island-soft p-2.5"><div class="text-[10px] txt-muted">Temperature</div><div class="font-mono font-bold txt-main">${escapeHtml(tempDisp)}</div></div>
            </div>
            ${extraFlags.length ? `<div class="flex flex-wrap gap-1.5 pt-1">${extraFlags.map(f => `<span class="px-2 py-0.5 rounded-full bg-indigo-500/10 border border-indigo-500/25 text-indigo-400 font-mono text-[10px]">${escapeHtml(f)}</span>`).join('')}</div>` : ''}
            <div><div class="text-[11px] font-bold txt-sec mb-1">${tr('Beépített előző ágensek:','Upstream agents included:')}</div><div class="flex flex-wrap gap-1.5">${(ci.sees_upstream&&ci.sees_upstream.length)?ci.sees_upstream.map(u=>`<span class="px-2.5 py-0.5 rounded-full bg-indigo-500/10 text-indigo-500 font-mono text-[11px]">← ${escapeHtml(u)}</span>`).join(''):`<span class="txt-muted italic">${tr('Első láncszem','First in chain')}</span>`}</div></div>
            <div><div class="text-[11px] font-bold txt-sec mb-1">${tr('Látott fájlok:','Seen files:')}</div><div class="flex flex-wrap gap-1.5">${(ci.sees_files&&ci.sees_files.length)?ci.sees_files.map(fn=>`<span class="px-2.5 py-0.5 rounded-full bg-muted border brd-soft font-mono text-[11px]">📄 ${escapeHtml(fn)}</span>`).join(''):`<span class="txt-muted italic">${tr('Nincs','None')}</span>`}</div></div>
            <div><div class="text-[11px] font-bold txt-sec mb-1">${tr('Látott mentett linkek és tudástár:','Seen saved links & knowledge:')}</div><div class="space-y-1">${[...(ci.sees_knowledge_topics||[]).map(tp=>`<div class="text-amber-600 font-mono">📚 ${escapeHtml(tp)}</div>`),...(ci.sees_links||[]).map(u=>`<a href="${escapeHtml(u)}" target="_blank" class="text-indigo-500 hover:underline font-mono block truncate">🔗 ${escapeHtml(u)}</a>`)].join('')||`<span class="txt-muted italic">${tr('Nincs','None')}</span>`}</div></div>`;
        } else {
          ctxEl.innerHTML = `<div class="txt-muted italic">${tr('Ehhez a korábbi futáshoz nem készült ágens-szintű kontextus-napló.','No per-agent context log was recorded for this previous run.')}</div>`;
        }
      }
      switchV2InspectorTab('output');
      document.getElementById('v2-node-inspector').classList.remove('hidden');
    }

    function switchV2InspectorTab(tab) {
      document.getElementById('v2-insp-output').classList.toggle('hidden', tab !== 'output');
      document.getElementById('v2-insp-context').classList.toggle('hidden', tab !== 'context');
      document.getElementById('v2-insp-tab-out').className = tab === 'output' ? 'px-3 py-1 rounded-full bg-indigo-600 text-white font-semibold cursor-pointer' : 'px-3 py-1 rounded-full txt-sec font-semibold cursor-pointer';
      document.getElementById('v2-insp-tab-ctx').className = tab === 'context' ? 'px-3 py-1 rounded-full bg-indigo-600 text-white font-semibold cursor-pointer' : 'px-3 py-1 rounded-full txt-sec font-semibold cursor-pointer';
    }

    function copyV2Inspector() { if (lastV2InspectorText) navigator.clipboard.writeText(lastV2InspectorText); }

    function switchV2SwarmSub(sub) {
      v2SwarmSubTab = sub;
      ['blueprint', 'thoughts', 'telemetry', 'tools', 'diff', 'cachelog'].forEach(k => {
        const tab = document.getElementById('v2-subtab-' + k);
        const btn = document.getElementById('v2-sub-' + k);
        if (tab) tab.classList.toggle('hidden', k !== sub);
        if (btn) btn.className = k === sub ? 'px-3.5 py-1.5 rounded-full text-xs font-semibold bg-indigo-600 text-white cursor-pointer' : 'px-3.5 py-1.5 rounded-full text-xs font-semibold bg-muted txt-sec cursor-pointer';
      });
      if (sub === 'cachelog' && typeof window.refreshCacheLog === 'function') {
        window.refreshCacheLog('swarm');
      }
    }

    function copyV2Blueprint() {
      const s = selectedSessionId ? knownSessions[selectedSessionId] : null;
      const txt = (s && (s.final_blueprint || s.nodes?.[s.nodes.length-1]?.output)) || '';
      if (!txt) return;
      navigator.clipboard.writeText(txt).then(() => {
        const el = document.getElementById('v2-copy-bp-txt');
        if (el) { el.innerText = tr('Másolva!','Copied!'); setTimeout(() => el.innerText = tr('Másolás','Copy'), 1800); }
      });
    }

    async function deleteV2SwarmSession(sid, ev) {
      if (ev) ev.stopPropagation();
      if (!confirm(tr('Törlöd ezt a Swarm futást?','Delete this Swarm run?'))) return;
      await fetch(`/api/session/delete?id=${encodeURIComponent(sid)}`);
      selectedSessionId = null; updateDashboard();
    }
    async function deleteAllV2SwarmSessions() {
      const sessions = latestSessionsData || [];
      if (!sessions.length) return;
      if (!confirm(tr(`Biztosan törlöd az összes (${sessions.length} db) Swarm futást?`, `Are you sure you want to delete all (${sessions.length}) Swarm runs?`))) return;
      await Promise.all(sessions.map(s => fetch(`/api/session/delete?id=${encodeURIComponent(s.session_id)}`)));
      selectedSessionId = null;
      knownSessions = {};
      latestSessionsData = [];
      v2SwarmTabsExpanded = false;
      v2SwarmGoalExpanded = false;
      await updateDashboard();
      renderV2Swarm();
    }
    async function forceCompleteCurrentSession() {
      if (!selectedSessionId || !confirm(tr('Lezárod a futást?','Force complete this run?'))) return;
      await fetch(`/api/session/complete?id=${encodeURIComponent(selectedSessionId)}`);
      updateDashboard();
    }
    function exportSwarmDocx() { if (selectedSessionId) window.location.href = `/api/swarm/export/docx?id=${encodeURIComponent(selectedSessionId)}`; }
    function exportSwarmPdf() { if (selectedSessionId) window.location.href = `/api/swarm/export/pdf?id=${encodeURIComponent(selectedSessionId)}`; }

    // ========================================================
    // DIRECT CALLS VIEW
    // ========================================================
    function setV2DirectFilter(f) {
      v2DirectFilter = f;
      ['all', 'running', 'carbon', 'argon', 'neon', 'hydrogen'].forEach(k => {
        const b = document.getElementById('v2-df-' + k);
        if (b) b.className = k === f ? 'px-3 py-1.5 rounded-full text-xs font-semibold bg-indigo-600 text-white cursor-pointer' : 'px-3 py-1.5 rounded-full text-xs font-semibold bg-muted txt-sec cursor-pointer';
      });
      renderV2Direct();
    }

    function renderV2Direct() {
      const listEl = document.getElementById('v2-direct-list');
      const detEl = document.getElementById('v2-direct-detail');
      if (!listEl || !detEl) return;

      let calls = Object.values(knownDirectCalls);
      if (v2DirectFilter === 'running') calls = calls.filter(c => c.status === 'RUNNING');
      else if (v2DirectFilter !== 'all') calls = calls.filter(c => (c.model || '').toLowerCase().includes(v2DirectFilter));
      calls.sort((a, b) => (b.status === 'RUNNING' ? 1 : 0) - (a.status === 'RUNNING' ? 1 : 0) || (b.start_timestamp || 0) - (a.start_timestamp || 0));

      if (!selectedDirectCallId || !knownDirectCalls[selectedDirectCallId]) selectedDirectCallId = calls[0]?.call_id || null;

      const listScrollTop = listEl.scrollTop;
      listEl.innerHTML = calls.length ? calls.map(c => {
        const sel = c.call_id === selectedDirectCallId;
        const isRun = c.status === 'RUNNING';
        return `<div onclick="selectedDirectCallId='${escapeHtml(c.call_id)}'; renderV2Direct();" class="p-3 rounded-2xl border cursor-pointer transition-all ${sel ? 'border-indigo-500 bg-indigo-500/10' : 'brd-soft bg-muted/40 hover:bg-muted'}"><div class="flex items-center justify-between text-xs"><span class="font-bold txt-main truncate">${escapeHtml(c.model || 'Vertex')}</span><span class="text-[10px] font-mono ${isRun?'text-amber-500 font-bold':'text-teal-600'}">${isRun?tr('FUT','RUNNING'):(c.elapsed_sec||0)+'s'}</span></div><div class="text-[11px] txt-sec truncate mt-1">${escapeHtml(c.prompt_preview || c.prompt_full || '')}</div></div>`;
      }).join('') : `<div class="text-xs txt-muted text-center py-8">${tr('Nincs találat.','No calls found.')}</div>`;
      listEl.scrollTop = listScrollTop;

      const c = selectedDirectCallId ? knownDirectCalls[selectedDirectCallId] : null;
      if (!c) {
        detEl.dataset.renderedCallId = '';
        detEl.dataset.lastThought = '';
        detEl.dataset.lastAnswer = '';
        detEl.innerHTML = `<div class="text-xs txt-muted text-center py-12">${tr('Válassz ki egy hívást a bal oldali listából...','Select a call from the list on the left...')}</div>`;
        if (typeof window.refreshCacheLog === 'function') window.refreshCacheLog('direct');
        return;
      }

      const isRun = c.status === 'RUNNING';
      const thought = isRun ? (c.live_thought || tr('Gondolatfolyam várakozik...','Waiting for reasoning thoughts...')) : (c.thought_text || tr('Nincs rögzített gondolatmenet.','No recorded thoughts.'));
      const answer = isRun ? (c.live_answer || tr('Válasz generálása folyamatban...','Generating response...')) : (c.answer_text || tr('Nincs válasz.','No response.'));

      const existingThoughtBox = document.getElementById('v2-direct-thought-box');
      const existingThoughtBody = document.getElementById('v2-direct-thought-body');
      const existingAnswerBody = document.getElementById('v2-direct-answer-body');
      const sameCall = detEl.dataset.renderedCallId === c.call_id && existingThoughtBox && existingThoughtBody && existingAnswerBody;

      if (!sameCall) {
        detEl.dataset.renderedCallId = c.call_id;
        detEl.dataset.lastThought = thought;
        detEl.dataset.lastAnswer = answer;
        detEl.innerHTML = `
          <div class="flex flex-wrap items-center justify-between gap-2 border-b brd-soft pb-3">
            <div><div class="text-sm font-bold txt-main">${escapeHtml(c.model)} (${escapeHtml(c.thinking_level || 'HIGH')})</div><div class="text-[11px] font-mono txt-muted">${escapeHtml(c.call_id)} • ${escapeHtml(c.timestamp || '')}</div></div>
            <div class="flex items-center gap-2" id="v2-direct-action-btns">
              <button onclick="openV2ContextPayloadModal('${escapeHtml(c.call_id)}')" class="px-3 py-1.5 rounded-full bg-indigo-500/10 text-indigo-500 text-xs font-semibold cursor-pointer" title="${tr('Hívás kontextus és nyers payload megtekintése','View call context and raw payload')}">${tr('Kontextus payload','Context payload')}</button>
              ${isRun ? `<button id="v2-direct-stop-btn" onclick="killV2DirectCall('${escapeHtml(c.call_id)}')" class="px-3 py-1.5 rounded-full bg-rose-500/15 text-rose-500 text-xs font-semibold cursor-pointer" title="${tr('Futó hívás megszakítása','Kill running call')}">${tr('Leállítás','Stop')}</button>` : ''}
            </div>
          </div>
          <div id="v2-direct-prompt-box" class="island-soft p-3 text-xs font-mono txt-sec max-h-32 overflow-y-auto custom-scroll whitespace-pre-wrap"><strong class="txt-main block mb-1">Prompt:</strong>${escapeHtml(c.prompt_full || c.prompt_preview || '')}</div>
          <div id="v2-direct-thought-box" class="island-soft p-3 text-xs font-mono txt-sec min-h-[260px] max-h-[460px] resize-y overflow-y-auto custom-scroll whitespace-pre-wrap"><strong class="text-indigo-500 block mb-1">${tr('Gondolatfolyam:','Thoughts:')}</strong><span id="v2-direct-thought-body"></span></div>
          <div id="v2-direct-answer-body" class="v2-markdown"></div>
        `;
        const tb = document.getElementById('v2-direct-thought-body');
        const ab = document.getElementById('v2-direct-answer-body');
        if (tb) tb.textContent = thought;
        if (ab) ab.innerHTML = renderMarkdownSafe(answer);
      } else {
        const stopBtn = document.getElementById('v2-direct-stop-btn');
        if (!isRun && stopBtn) stopBtn.remove();
        if (detEl.dataset.lastThought !== thought) {
          const prevScroll = existingThoughtBox.scrollTop;
          const wasAtBottom = (existingThoughtBox.scrollHeight - existingThoughtBox.scrollTop - existingThoughtBox.clientHeight) < 28;
          detEl.dataset.lastThought = thought;
          existingThoughtBody.textContent = thought;
          if (wasAtBottom && isRun) {
            existingThoughtBox.scrollTop = existingThoughtBox.scrollHeight;
          } else {
            existingThoughtBox.scrollTop = prevScroll;
          }
        }
        if (detEl.dataset.lastAnswer !== answer) {
          const prevDetScroll = detEl.scrollTop;
          detEl.dataset.lastAnswer = answer;
          existingAnswerBody.innerHTML = renderMarkdownSafe(answer);
          detEl.scrollTop = prevDetScroll;
        }
      }
      if (typeof window.refreshCacheLog === 'function') {
        window.refreshCacheLog('direct');
      }
    }

    async function killV2DirectCall(cid) { if (confirm(tr('Leállítod?','Stop this call?'))) { await fetch(`/api/direct/kill?id=${encodeURIComponent(cid)}`); updateDashboard(); } }
    async function killAllDirectCalls() { if (confirm(tr('Leállítod az összeset?','Stop all running calls?'))) { await fetch('/api/direct/kill_all'); updateDashboard(); } }

    async function openV2ContextPayloadModal(callId) {
      const m = document.getElementById('modal-context-inspector');
      const b = document.getElementById('v2-modal-payload-body');
      if (!m || !b) return;
      b.innerHTML = `<div class="txt-muted">${tr('Betöltés...','Loading...')}</div>`;
      m.classList.remove('hidden');
      const res = await fetch(`/api/context_payload?call_id=${encodeURIComponent(callId)}`);
      const d = await res.json();
      document.getElementById('modal-model-badge').innerText = d.model || 'Gemini';
      const skills = (d.all_catalog_skills && d.all_catalog_skills.length) ? d.all_catalog_skills : (d.injected_skills || []);
      const turns = d.chat_history_turns || [];
      b.innerHTML = `
        <div class="flex justify-end"><button onclick="navigator.clipboard.writeText(${JSON.stringify(JSON.stringify(d, null, 2))}); this.innerText='${tr('JSON másolva!','JSON copied!')}';" class="px-3 py-1 rounded-full bg-indigo-600 text-white text-xs font-semibold cursor-pointer" title="${tr('Nyers JSON másolása a vágólapra','Copy raw JSON to clipboard')}">${tr('Teljes JSON másolása','Copy full JSON')}</button></div>
        <details open class="island-soft p-3"><summary class="cursor-pointer font-bold txt-main">1. System Instruction (${(d.system_instruction||'').length.toLocaleString()} ${tr('kar.','chars')})</summary><div class="mt-2 whitespace-pre-wrap txt-sec max-h-48 overflow-y-auto custom-scroll">${escapeHtml(d.system_instruction || tr('Nincs','None'))}</div></details>
        <details class="island-soft p-3"><summary class="cursor-pointer font-bold text-indigo-500">2. ${tr('Skillek','Skills')} (${skills.filter(s=>s.is_active).length}/${skills.length} ${tr('aktív','active')})</summary><div class="mt-2 space-y-1.5">${skills.map(sk=>`<div class="p-2 rounded-xl border brd-soft flex justify-between"><span>${escapeHtml(sk.name||sk.id)}</span><span class="font-bold ${sk.is_active?'text-teal-600':'txt-muted'}">${sk.is_active?tr('✅ AKTÍV','✅ ACTIVE'):tr('⏸️ KÉSZENLÉT','⏸️ STANDBY')}</span></div>`).join('')||tr('Nincs','None')}</div></details>
        <details class="island-soft p-3"><summary class="cursor-pointer font-bold text-teal-600">3. ${tr('Chat előzmények','Chat history')} (${turns.length} ${tr('fordulat','turns')})</summary><div class="mt-2 space-y-1.5 max-h-48 overflow-y-auto custom-scroll">${turns.map((t,i)=>`<div class="p-2 rounded-xl border brd-soft"><strong>#${i+1} ${t.role==='user'?tr('Felhasználó','User'):'AI'}:</strong> ${escapeHtml((t.text||'').slice(0,300))}</div>`).join('')||tr('Nincs korábbi fordulat.','No previous turns.')}</div></details>
        <details class="island-soft p-3"><summary class="cursor-pointer font-bold text-amber-600">4. ${tr('Csatolt fájlok','Attached files')} (${(d.grounding_files||[]).length})</summary><div class="mt-2 space-y-1">${(d.grounding_files||[]).map(f=>`<div class="text-teal-600">📄 ${escapeHtml(f)}</div>`).join('')||tr('Nincs','None')}</div></details>
        <details class="island-soft p-3"><summary class="cursor-pointer font-bold text-purple-500">5. ${tr('Session tudástár','Session knowledge')}</summary><div class="mt-2 whitespace-pre-wrap txt-sec max-h-40 overflow-y-auto custom-scroll">${escapeHtml(d.session_knowledge || tr('Üres','Empty'))}</div></details>
        <details class="island-soft p-3"><summary class="cursor-pointer font-bold txt-main">6. ${tr('Gondolatfolyam és válasz','Thoughts & response')}</summary><div class="mt-2 space-y-2 max-h-56 overflow-y-auto custom-scroll"><div class="whitespace-pre-wrap txt-sec">${escapeHtml(d.thought_text||tr('Nincs gondolatfolyam','No thoughts'))}</div><div class="border-t brd-soft pt-2 whitespace-pre-wrap txt-main">${escapeHtml(d.answer_text||tr('Nincs válasz','No response'))}</div></div></details>
        <details class="island-soft p-3"><summary class="cursor-pointer font-bold txt-muted">7. ${tr('Nyers JSON','Raw JSON')}</summary><pre class="mt-2 overflow-x-auto text-[11px] max-h-56 overflow-y-auto custom-scroll">${escapeHtml(JSON.stringify(d, null, 2))}</pre></details>
      `;
    }

    function onV2CacheScopeChange(val) { v2CacheScope = val; renderV2Cache(); }

    function renderV2Cache() {
      const sel = document.getElementById('v2-cache-scope');
      if (sel && sel.options.length <= 1 && latestSessionsData.length) {
        latestSessionsData.slice(0, 10).forEach(s => {
          const opt = document.createElement('option');
          opt.value = 'swarm_' + s.session_id;
          opt.text = '🐝 ' + (s.goal || s.session_id).slice(0, 42);
          sel.appendChild(opt);
        });
      }
      const d = (latestCacheData && latestCacheData.disk_cache) || {};
      const k = (latestCacheData && latestCacheData.session_knowledge) || {};
      let files = [];
      let totalTok = 0;

      if (v2CacheScope.startsWith('swarm_')) {
        const sid = v2CacheScope.replace('swarm_', '');
        const s = knownSessions[sid];
        if (s) { files = s.grounding_files || []; totalTok = s.total_tokens || 0; }
      } else {
        (latestSessionsData || []).forEach(s => { if (s.grounding_files) files = files.concat(s.grounding_files); totalTok = Math.max(totalTok, s.total_tokens || 0); });
        Object.values(knownDirectCalls).forEach(c => { if (c.grounding_files) c.grounding_files.forEach(p => files.push({ name: p.split(/[\\/]/).pop(), path: p, size_kb: 0 })); });
      }

      const metaEl = document.getElementById('v2-cache-meta');
      if (metaEl) metaEl.innerHTML = `<div class="island-soft p-2.5"><div class="text-[10px] txt-muted">${tr('Aktív szál','Active thread')}</div><div class="font-mono font-bold truncate">${escapeHtml(d.conversation_id || '-')}</div></div><div class="island-soft p-2.5"><div class="text-[10px] txt-muted">${tr('Fordulatok','Turns')}</div><div class="font-mono font-bold">${d.total_recorded_turns || 0}</div></div>`;

      const pct = Math.min(100, Math.max(1, (totalTok / 2000000) * 100)).toFixed(2);
      document.getElementById('v2-cache-tok-pct').innerText = pct + '%';
      document.getElementById('v2-cache-tok-bar').style.width = pct + '%';
      document.getElementById('v2-cache-tok-info').innerText = `${Number(totalTok).toLocaleString()} / 2,000,000 tokens`;

      const uniq = []; const seen = new Set();
      files.forEach(f => { const p = f.path || f.name; if (p && !seen.has(p)) { seen.add(p); uniq.push(f); } });
      document.getElementById('v2-cache-files-count').innerText = `${uniq.length} ${tr('db','files')}`;
      document.getElementById('v2-cache-files').innerHTML = uniq.map(f => `<div class="island-soft p-2.5 flex justify-between gap-2"><span class="font-mono truncate txt-main">${escapeHtml(f.name)}</span><span class="text-[10px] txt-muted truncate max-w-[180px]">${escapeHtml(f.path||'')}</span></div>`).join('') || `<div class="txt-muted italic">${tr('Nincs csatolt fájl.','No attached files.')}</div>`;

      const topics = k.topics || [];
      document.getElementById('v2-cache-knowledge').innerHTML = topics.map(tp => `<div class="island-soft p-2.5 font-semibold text-amber-600">📚 ${escapeHtml(tp)}</div>`).join('') || `<div class="txt-muted italic">${tr('Üres tudástár.','Knowledge base is empty.')}</div>`;
    }

