    // ========================================================
    // DASHBOARD 2 CORE CONTROLLER (Theme, Nav, Billing, Polling, Markdown)
    // ========================================================
    let currentV2View = localStorage.getItem('v2_active_view') || 'console';
    let latestStateData = null;
    let latestSessionsData = [];
    let latestDirectData = null;
    let latestCacheData = null;
    let knownSessions = {};
    let knownDirectCalls = {};
    let selectedSessionId = null;
    let selectedDirectCallId = null;
    let v2DirectFilter = 'all';
    let v2SwarmSubTab = 'blueprint';
    let v2CacheScope = 'all';
    let v2PollTimer = null;
    let v2IsPolling = false;
    let previousRunningState = false;

    function escapeHtml(text) {
      return String(text || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function initV2Theme() {
      const saved = localStorage.getItem('v2_theme') || 'light';
      applyV2Theme(saved);
    }

    function applyV2Theme(theme) {
      const html = document.documentElement;
      const icon = document.getElementById('v2-theme-icon');
      if (theme === 'dark') {
        html.classList.remove('light'); html.classList.add('dark');
        if (icon) icon.className = 'fa-solid fa-sun text-amber-400 text-xs';
      } else {
        html.classList.remove('dark'); html.classList.add('light');
        if (icon) icon.className = 'fa-solid fa-moon text-indigo-500 text-xs';
      }
      try { localStorage.setItem('v2_theme', theme); } catch(e) {}
    }

    function toggleV2Theme() {
      applyV2Theme(document.documentElement.classList.contains('dark') ? 'light' : 'dark');
    }

    function toggleV2BillingPopover() {
      const pop = document.getElementById('v2-billing-popover');
      if (pop) pop.classList.toggle('hidden');
    }

    function toggleV2Sidebar() {
      const sb = document.getElementById('v2-console-sidebar');
      if (sb) sb.classList.toggle('hidden');
    }

    function toggleV2Island(bodyId, btnEl) {
      const body = document.getElementById(bodyId);
      if (!body) return;
      const isHidden = body.classList.contains('hidden');
      body.classList.toggle('hidden');
      if (btnEl) {
        const icon = btnEl.querySelector('i');
        if (icon) icon.className = isHidden ? 'fa-solid fa-chevron-up text-[9px]' : 'fa-solid fa-chevron-down text-[9px]';
      }
    }

    function switchV2View(view) {
      currentV2View = view;
      try { localStorage.setItem('v2_active_view', view); } catch(e) {}
      ['console', 'swarm', 'direct', 'cache', 'analytics', 'skills'].forEach(v => {
        const sec = document.getElementById('v2-view-' + v);
        const btn = document.getElementById('v2-nav-' + v);
        const mbtn = document.getElementById('v2-mnav-' + v);
        if (sec) sec.classList.toggle('hidden', v !== view);
        if (btn) btn.className = v === view
          ? 'px-4 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 bg-indigo-600 text-white shadow-sm'
          : 'px-4 py-1.5 rounded-full text-xs font-semibold transition-all cursor-pointer flex items-center gap-1.5 txt-sec hover:txt-main';
        if (mbtn) mbtn.className = v === view
          ? 'px-3 py-1 rounded-full text-xs font-semibold bg-indigo-600 text-white whitespace-nowrap'
          : 'px-3 py-1 rounded-full text-xs font-semibold bg-muted txt-sec whitespace-nowrap';
      });
      if (view === 'console') initConsole();
      else if (view === 'swarm') renderV2Swarm();
      else if (view === 'direct') renderV2Direct();
      else if (view === 'cache') renderV2Cache();
      else if (view === 'skills' && typeof loadSkillsCatalog === 'function') loadSkillsCatalog(true);
    }

    function playChime() {
      try {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (!AC) return;
        const ctx = new AC(), now = ctx.currentTime;
        const osc = ctx.createOscillator(), gain = ctx.createGain();
        osc.type = 'sine'; osc.frequency.setValueAtTime(587.33, now);
        osc.frequency.exponentialRampToValueAtTime(880, now + 0.25);
        gain.gain.setValueAtTime(0.001, now);
        gain.gain.linearRampToValueAtTime(0.14, now + 0.05);
        gain.gain.exponentialRampToValueAtTime(0.0001, now + 0.45);
        osc.connect(gain); gain.connect(ctx.destination);
        osc.start(now); osc.stop(now + 0.45);
      } catch(e) {}
    }

    document.addEventListener('click', (e) => {
      const codeBtn = e.target && e.target.closest ? e.target.closest('[data-code-action]') : null;
      if (codeBtn) {
        e.stopPropagation();
        const action = codeBtn.getAttribute('data-code-action');
        const snippetId = codeBtn.getAttribute('data-snippet-id');
        if (snippetId) {
          if (action === 'collapse') toggleCodeCollapse(snippetId);
          else if (action === 'preview') toggleMarkdownPreview(snippetId);
          else if (action === 'save') quickSaveArtifact(snippetId, codeBtn);
          else if (action === 'deploy') openDeployModal(snippetId);
          else if (action === 'audit') auditCodeSnippet(snippetId, codeBtn);
          else if (action === 'copy') copyCodeSnippet(snippetId, codeBtn);
          else if (action === 'exclude-artifact' && typeof handleInlineArtifactExclude === 'function') handleInlineArtifactExclude(snippetId, codeBtn);
          else if (action === 'delete-artifact' && typeof handleInlineArtifactDelete === 'function') handleInlineArtifactDelete(snippetId, codeBtn);
        }
        return;
      }
      const bp = document.getElementById('v2-billing-popover');
      const bbtn = document.getElementById('v2-billing-pill-btn');
      if (bp && bbtn && !bp.contains(e.target) && !bbtn.contains(e.target)) bp.classList.add('hidden');
      const am = document.getElementById('console-attach-menu');
      const ab = document.getElementById('console-attach-menu-btn');
      if (am && ab && !am.contains(e.target) && !ab.contains(e.target)) am.classList.add('hidden');
      const em = document.getElementById('console-export-menu');
      const eb = document.getElementById('console-export-btn');
      if (em && eb && !em.contains(e.target) && !eb.contains(e.target)) em.classList.add('hidden');
    });

    // ========================================================
    // MARKDOWN ENGINE (100% v1 Parity: Depth-Balanced Fences + Section Copy)
    // ========================================================
    window._codeSnippets = window._codeSnippets || {};
    window._markedConfigured = false;

    const PS_KEYWORDS = new Set([
      'begin','break','catch','class','continue','data','define','do','dynamicparam',
      'else','elseif','end','enum','exit','filter','finally','for','foreach','from',
      'function','if','in','param','process','return','switch','throw','trap','try',
      'until','using','var','while','workflow','parallel','sequence'
    ]);
    const PS_OPERATORS = new Set([
      '-eq','-ne','-gt','-ge','-lt','-le','-ieq','-ine','-igt','-ige','-ilt','-ile',
      '-ceq','-cne','-cgt','-cge','-clt','-cle','-like','-notlike','-ilike','-inotlike',
      '-clike','-cnotlike','-match','-notmatch','-imatch','-inotmatch','-cmatch','-cnotmatch',
      '-replace','-ireplace','-creplace','-split','-isplit','-csplit','-join',
      '-in','-notin','-contains','-notcontains','-is','-isnot','-as','-and','-or','-not','-xor',
      '-band','-bor','-bnot','-bxor','-shl','-shr','-f'
    ]);

    function highlightPowerShellISE(code) {
      const src = String(code || '');
      const n = src.length;
      let i = 0;
      let out = '';
      const span = (cls, txt) => `<span class="${cls}">${escapeHtml(txt)}</span>`;

      while (i < n) {
        const ch = src[i];

        // Block comment <# ... #>
        if (ch === '<' && src[i + 1] === '#') {
          const end = src.indexOf('#>', i + 2);
          const stop = end === -1 ? n : end + 2;
          out += span('ps-tok-comment', src.slice(i, stop));
          i = stop;
          continue;
        }

        // Line comment # ...
        if (ch === '#') {
          let end = src.indexOf('\n', i);
          if (end === -1) end = n;
          out += span('ps-tok-comment', src.slice(i, end));
          i = end;
          continue;
        }

        // Here-strings @"..."@ or @'...'@
        if (ch === '@' && (src[i + 1] === '"' || src[i + 1] === "'") && (src[i + 2] === '\n' || src[i + 2] === '\r')) {
          const q = src[i + 1];
          const term = '\n' + q + '@';
          const end = src.indexOf(term, i + 2);
          const stop = end === -1 ? n : end + term.length;
          out += span('ps-tok-string', src.slice(i, stop));
          i = stop;
          continue;
        }

        // Double-quoted string (backtick escape)
        if (ch === '"') {
          let j = i + 1;
          while (j < n) {
            if (src[j] === '`') { j += 2; continue; }
            if (src[j] === '"') { j++; break; }
            j++;
          }
          out += span('ps-tok-string', src.slice(i, j));
          i = j;
          continue;
        }

        // Single-quoted string ('' escape)
        if (ch === "'") {
          let j = i + 1;
          while (j < n) {
            if (src[j] === "'" && src[j + 1] === "'") { j += 2; continue; }
            if (src[j] === "'") { j++; break; }
            j++;
          }
          out += span('ps-tok-string', src.slice(i, j));
          i = j;
          continue;
        }

        // Variables: $var, ${var}, $env:PATH, $_
        if (ch === '$') {
          if (src[i + 1] === '{') {
            const end = src.indexOf('}', i + 2);
            const stop = end === -1 ? n : end + 1;
            out += span('ps-tok-var', src.slice(i, stop));
            i = stop;
            continue;
          }
          const m = src.slice(i).match(/^\$(?:[A-Za-z_][A-Za-z0-9_]*(?::[A-Za-z0-9_]+)?|_|\?|\^|\$)/);
          if (m) {
            out += span('ps-tok-var', m[0]);
            i += m[0].length;
            continue;
          }
        }

        // Type literal [Type.Name]
        if (ch === '[') {
          const m = src.slice(i).match(/^\[[A-Za-z_][A-Za-z0-9_.\[\]]*\]/);
          if (m) {
            out += span('ps-tok-type', m[0]);
            i += m[0].length;
            continue;
          }
        }

        // Parameter or -operator: -Name
        if (ch === '-' && /[A-Za-z]/.test(src[i + 1] || '')) {
          const m = src.slice(i).match(/^-[A-Za-z][A-Za-z0-9_]*/);
          if (m) {
            const cls = PS_OPERATORS.has(m[0].toLowerCase()) ? 'ps-tok-operator' : 'ps-tok-param';
            out += span(cls, m[0]);
            i += m[0].length;
            continue;
          }
        }

        // Numbers
        if (/[0-9]/.test(ch) && (i === 0 || !/[A-Za-z0-9_]/.test(src[i - 1]))) {
          const m = src.slice(i).match(/^(?:0x[0-9a-fA-F]+|\d+(?:\.\d+)?)/);
          if (m) {
            out += span('ps-tok-number', m[0]);
            i += m[0].length;
            continue;
          }
        }

        // Identifiers, Keywords, Verb-Noun Cmdlets
        if (/[A-Za-z_]/.test(ch)) {
          const m = src.slice(i).match(/^[A-Za-z_][A-Za-z0-9_-]*/);
          if (m) {
            const word = m[0];
            const lower = word.toLowerCase();
            if (PS_KEYWORDS.has(lower)) {
              out += span('ps-tok-keyword', word);
            } else if (/^[A-Za-z]+-[A-Za-z][A-Za-z0-9]*$/.test(word)) {
              out += span('ps-tok-cmdlet', word);
            } else {
              out += escapeHtml(word);
            }
            i += word.length;
            continue;
          }
        }

        // Operators / punctuation
        if ('|=+*/!<>@'.includes(ch)) {
          out += span('ps-tok-operator', ch);
          i++;
          continue;
        }

        out += escapeHtml(ch);
        i++;
      }
      return out;
    }

    const SAFE_HTML_TAGS = new Set([
      'a','b','blockquote','br','code','del','details','div','em','h1','h2','h3','h4','h5','h6',
      'hr','i','img','ins','kbd','li','mark','ol','p','pre','s','span','strong','sub','summary',
      'sup','table','tbody','td','th','thead','tr','u','ul'
    ]);

    function highlightOtherLang(codeText, lang) {
      if (typeof hljs !== 'undefined' && lang) {
        const aliasMap = {
          py: 'python', ps1: 'powershell', pwsh: 'powershell',
          powerfx: 'yaml', fx: 'yaml', tsql: 'sql', sh: 'bash',
          md: 'markdown', prompt: 'markdown', system_prompt: 'markdown'
        };
        const hlLang = aliasMap[lang] || lang;
        try {
          if (hljs.getLanguage(hlLang)) {
            return hljs.highlight(codeText, { language: hlLang, ignoreIllegals: true }).value;
          }
        } catch (e) {}
      }
      return escapeHtml(codeText);
    }

    function getV2MarkedInstance() {
      if (window._v2Marked) return window._v2Marked;
      if (typeof marked === 'undefined' || !marked.Marked) return null;

      const baseRenderer = new marked.Renderer();

      const instance = new marked.Marked({
        gfm: true,
        breaks: false,
        pedantic: false,
      });

      instance.use({
        tokenizer: {
          lheading(src) {
            // Require at least 3 '=' or '-' underline chars so stray '-' or '--' lines never become Setext H2 headings
            const match = src.match(/^([^\n]+(?:\n[^\n]+)*?)\n {0,3}(={3,}|-{3,}) *(?:\n+|$)/);
            if (!match) return undefined;
            return false;
          }
        },
        walkTokens(token) {
          if (token.type === 'list' && token.ordered && Array.isArray(token.items) && token.items.length > 0) {
            const allExplicit = token.items.every(it => {
              const rawText = String(it.text || '').replace(/^[\s*_`]+/, '');
              return /^\d+\.\s/.test(rawText);
            });
            if (allExplicit) token._noMarker = true;
          }
        },
        renderer: {
          list(token) {
            const html = baseRenderer.list.call(this, token);
            if (token._noMarker) {
              return html.replace(/^<ol(\s|>)/, '<ol class="v2-ol-no-marker"$1');
            }
            return html;
          },
          table(token) {
            const html = baseRenderer.table.call(this, token);
            return `<div class="v2-table-wrap">${html}</div>`;
          },
          html(token) {
            const raw = String(token.raw || token.text || '');
            if (/^\s*<!--[\s\S]*?-->\s*$/.test(raw)) return raw;
            const tagMatch = raw.match(/^\s*<\/?\s*([a-zA-Z0-9:_-]+)/);
            if (tagMatch) {
              const tagName = tagMatch[1].toLowerCase();
              if (!SAFE_HTML_TAGS.has(tagName)) {
                return escapeHtml(raw);
              }
            }
            return raw;
          },
          link(token) {
            const html = baseRenderer.link.call(this, token);
            if (/^https?:/i.test(token.href || '')) {
              return html.replace(/^<a\s/, '<a target="_blank" rel="noopener noreferrer" ');
            }
            return html;
          },
          code(token) {
            const codeText = typeof token === 'object' ? (token.text || '') : String(token || '');
            const rawLang = typeof token === 'object' ? (token.lang || '') : '';
            const lang = (rawLang || '').toLowerCase().trim().split(/\s+/)[0] || '';
            const isPowerShell = lang === 'powershell' || lang === 'ps1' || lang === 'pwsh';
            const displayLang = isPowerShell ? 'PowerShell (ISE)' :
                                lang === 'sql' || lang === 'tsql' ? 'T-SQL' :
                                lang === 'python' || lang === 'py' ? 'Python' :
                                lang === 'powerfx' || lang === 'fx' || lang === 'yaml' ? 'Power Fx / YAML' :
                                lang === 'json' ? 'JSON' :
                                lang === 'bash' || lang === 'sh' ? 'Bash' :
                                (lang ? lang.toUpperCase() : tr('SZKRIPT / KÓD','SCRIPT / CODE'));

            const snippetId = 'code_' + Math.random().toString(36).substr(2, 9);
            window._codeSnippets[snippetId] = codeText;
            window._codeSnippetLangs = window._codeSnippetLangs || {};
            window._codeSnippetLangs[snippetId] = lang;
            const lineCount = codeText.trim().split('\n').length;

            const isMarkdown = lang === 'markdown' || lang === 'md' || lang === 'prompt' || lang === 'system_prompt';
            const previewBtnHtml = isMarkdown ? `
              <button type="button" id="preview-btn-${snippetId}" data-code-action="preview" data-snippet-id="${snippetId}" class="px-2.5 py-0.5 rounded-full bg-indigo-500/20 hover:bg-indigo-500/30 text-indigo-300 border border-indigo-500/30 text-[10px] font-mono font-bold transition-all flex items-center gap-1 cursor-pointer" title="${tr('Váltás formázott előnézet és nyers kód között','Toggle formatted preview / raw code')}">
                <i class="fa-solid fa-eye text-[9px]" id="preview-icon-${snippetId}"></i> <span id="preview-lbl-${snippetId}">${tr('Előnézet','Preview')}</span>
              </button>` : '';

            const highlighted = isPowerShell ? highlightPowerShellISE(codeText) : highlightOtherLang(codeText, lang);

            return `
              <div id="code-card-${snippetId}" class="my-3 rounded-2xl overflow-hidden border border-slate-700/60 shadow-sm transition-opacity" style="background: var(--code-bg);">
                <div class="px-3.5 py-2 bg-slate-900/90 border-b border-slate-800 flex items-center justify-between gap-2 flex-wrap cursor-pointer select-none hover:bg-slate-800/80 transition-colors" data-code-action="collapse" data-snippet-id="${snippetId}" title="${tr('Kódblokk összecsukása / kinyitása','Collapse / expand code block')}">
                  <div class="flex items-center gap-2">
                    <span class="w-2 h-2 rounded-full bg-amber-400"></span>
                    <span class="text-xs font-mono font-bold text-amber-300 uppercase tracking-wide">${escapeHtml(displayLang)}</span>
                    <span class="text-[10px] font-mono text-slate-400 bg-slate-800 px-2 py-0.5 rounded-full">${lineCount} ${tr('sor','lines')}</span>
                    <span id="art-excl-badge-${snippetId}" class="hidden px-1.5 py-0.5 rounded bg-rose-500/25 text-rose-300 border border-rose-500/40 text-[9px] font-mono font-bold uppercase">EXCLUDED</span>
                  </div>
                  <div class="flex items-center gap-1.5 flex-wrap">
                    ${previewBtnHtml}
                    <button type="button" data-code-action="save" data-snippet-id="${snippetId}" class="px-2.5 py-0.5 rounded-full bg-sky-700/80 hover:bg-sky-600 text-white text-[10px] font-mono font-bold cursor-pointer transition shadow flex items-center gap-1" title="Instant save to default folder without popup">
                      <i class="fa-solid fa-floppy-disk text-[9px]"></i><span>Save</span>
                    </button>
                    <button type="button" data-code-action="deploy" data-snippet-id="${snippetId}" class="px-2.5 py-0.5 rounded-full bg-emerald-700/80 hover:bg-emerald-600 text-white text-[10px] font-mono font-bold cursor-pointer transition shadow flex items-center gap-1" title="${tr('Mentés a Workspace-be és automatikus Pre-Flight teszt futtatása','Deploy to Workspace and run automatic Pre-Flight verification')}">
                      <i class="fa-solid fa-rocket text-[9px]"></i><span>Deploy</span>
                    </button>
                    <button type="button" data-code-action="audit" data-snippet-id="${snippetId}" class="px-2.5 py-0.5 rounded-full bg-purple-700/80 hover:bg-purple-600 text-white text-[10px] font-mono font-bold cursor-pointer transition shadow flex items-center gap-1" title="Audit against Microsoft Best Practices and Learn MCP standards">
                      <i class="fa-solid fa-shield-halved text-[9px]"></i><span>MS Audit</span>
                    </button>
                    <button type="button" id="art-excl-btn-${snippetId}" data-code-action="exclude-artifact" data-snippet-id="${snippetId}" class="hidden px-2 py-0.5 rounded-full bg-rose-500/20 hover:bg-rose-500/35 text-rose-300 border border-rose-500/30 text-[10px] font-mono font-bold cursor-pointer transition flex items-center gap-1" title="${tr('Artifact kizárása a kontextusból','Exclude artifact from context')}">
                      <i class="fa-solid fa-eye-slash text-[9px]"></i><span>${tr('Kizárás','Exclude')}</span>
                    </button>
                    <button type="button" id="art-del-btn-${snippetId}" data-code-action="delete-artifact" data-snippet-id="${snippetId}" class="hidden px-2 py-0.5 rounded-full bg-rose-900/60 hover:bg-rose-700 text-rose-200 border border-rose-600/40 text-[10px] font-mono font-bold cursor-pointer transition flex items-center gap-1" title="${tr('Artifact végleges törlése az üzenetből','Permanently delete artifact from message')}">
                      <i class="fa-solid fa-trash-can text-[9px]"></i><span>${tr('Törlés','Delete')}</span>
                    </button>
                    <button type="button" data-code-action="copy" data-snippet-id="${snippetId}" class="px-2.5 py-0.5 rounded-full bg-slate-800 hover:bg-slate-700 text-slate-200 text-[10px] font-mono font-semibold cursor-pointer" title="${tr('Teljes kódblokk másolása','Copy full code block')}">
                      <i class="fa-regular fa-copy mr-1"></i><span>${tr('Másolás','Copy')}</span>
                    </button>
                    <button type="button" id="toggle-btn-${snippetId}" class="px-2.5 py-0.5 rounded-full bg-slate-800 text-slate-300 text-[10px] font-mono font-bold flex items-center gap-1 cursor-pointer" title="${tr('Teljes kód összecsukása vagy kibontása','Collapse or expand code block')}">
                      <i class="fa-solid fa-chevron-up text-[9px]" id="toggle-icon-${snippetId}"></i><span id="toggle-lbl-${snippetId}">${tr('Becsukás','Collapse')}</span>
                    </button>
                  </div>
                </div>
                <pre id="pre-${snippetId}" class="p-3.5 text-xs font-mono ${isPowerShell ? 'ps-ise-pre' : 'text-slate-100'} overflow-x-auto custom-scroll leading-relaxed m-0"><code>${highlighted}</code></pre>
                ${isMarkdown ? `<div id="preview-${snippetId}" class="hidden p-4 v2-markdown border-t border-slate-800"></div>` : ''}
              </div>`;
          }
        },
        hooks: {
          preprocess(markdown) {
            return preprocessMarkdown(markdown);
          },
          postprocess(html) {
            if (typeof DOMPurify !== 'undefined' && DOMPurify.sanitize) {
              return DOMPurify.sanitize(html, {
                ADD_TAGS: ['details', 'summary'],
                ADD_ATTR: ['target', 'rel', 'data-code-action', 'data-snippet-id']
              });
            }
            return html;
          }
        }
      });

      window._v2Marked = instance;
      window._markedConfigured = true;
      return instance;
    }

    function setupMarkedRenderer() {
      getV2MarkedInstance();
    }

    function preprocessMarkdown(text) {
      if (!text) return '';
      const norm = String(text).replace(/\r\n?/g, '\n');
      const lines = norm.split('\n');
      const outLines = [];

      // State-machine CommonMark fence scanner: balances nested fences & preserves code verbatim
      let i = 0;
      while (i < lines.length) {
        const line = lines[i];
        const openMatch = line.match(/^( {0,3})(`{3,}|~{3,})(.*)$/);
        if (openMatch) {
          const indent = openMatch[1];
          const fenceChars = openMatch[2];
          const fChar = fenceChars[0];
          const fLen = fenceChars.length;
          const info = openMatch[3].trim();

          // Find matching closer, tracking nested ```lang / ``` pairs when outer is a backtick block
          let depth = 0;
          let maxInnerBackticks = fLen;
          let hasNested = false;
          let closingIndex = -1;

          for (let j = i + 1; j < lines.length; j++) {
            const candidate = lines[j];
            const mClose = candidate.match(/^ {0,3}(`{3,}|~{3,})[ \t]*$/);
            const mOpen = candidate.match(/^ {0,3}(`{3,}|~{3,})([^\n]*)$/);

            if (mClose && mClose[1][0] === fChar && mClose[1].length >= fLen) {
              if (depth > 0) {
                depth--;
                maxInnerBackticks = Math.max(maxInnerBackticks, mClose[1].length);
              } else {
                closingIndex = j;
                break;
              }
            } else if (info && fChar === '`' && mOpen && mOpen[1][0] === '`' && mOpen[2].trim() !== '' && !mOpen[2].includes('`')) {
              depth++;
              hasNested = true;
              maxInnerBackticks = Math.max(maxInnerBackticks, mOpen[1].length);
            }
          }

          if (closingIndex !== -1) {
            const outerFence = hasNested ? fChar.repeat(Math.max(fLen, maxInnerBackticks + 1)) : fenceChars;
            outLines.push(`${indent}${outerFence}${info ? info : ''}`);
            for (let k = i + 1; k < closingIndex; k++) outLines.push(lines[k]);
            outLines.push(`${indent}${outerFence}`);
            i = closingIndex + 1;
            continue;
          } else {
            // Unclosed fence (e.g. during live streaming) -> emit & auto-close cleanly
            outLines.push(line);
            for (let k = i + 1; k < lines.length; k++) outLines.push(lines[k]);
            outLines.push(`${indent}${fenceChars}`);
            i = lines.length;
            continue;
          }
        }

        // Prose line (outside fenced code blocks)
        let prose = line.replace(/`([^`\n]*?)```([^`\n]*?)`/g, (m, a, b) => '<code>' + escapeHtml(a) + '&#96;&#96;&#96;' + escapeHtml(b) + '</code>');
        prose = prose.replace(/\$\\rightarrow\$/g, '→').replace(/\$\\to\$/g, '→')
                     .replace(/\$\\leftarrow\$/g, '←').replace(/\$\\leftrightarrow\$/g, '↔')
                     .replace(/\$\\Rightarrow\$/g, '⇒').replace(/\$\\Leftarrow\$/g, '⇐')
                     .replace(/\$\\Leftrightarrow\$/g, '⇔')
                     .replace(/\$Z\s*\\leftarrow\s*Y\s*\\leftarrow\s*X\$/g, 'Z ← Y ← X');
        outLines.push(prose);
        i++;
      }

      return outLines.join('\n');
    }

    function renderMarkdownSafe(text) {
      if (!text) return '';
      const parser = getV2MarkedInstance();
      if (parser && parser.parse) {
        try {
          return parser.parse(text);
        } catch (e) { console.error('MD parse err:', e); }
      }
      return escapeHtml(String(text)).replace(/\n/g, '<br/>');
    }

    function toggleCodeCollapse(snippetId) {
      const pre = document.getElementById('pre-' + snippetId);
      const icon = document.getElementById('toggle-icon-' + snippetId);
      const lbl = document.getElementById('toggle-lbl-' + snippetId);
      if (!pre) return;
      const isHidden = pre.classList.contains('hidden');
      pre.classList.toggle('hidden', !isHidden);
      if (icon) icon.className = isHidden ? 'fa-solid fa-chevron-up text-[9px]' : 'fa-solid fa-chevron-down text-[9px]';
      if (lbl) lbl.textContent = isHidden ? tr('Becsukás','Collapse') : tr('Kinyitás','Expand');
    }

    function copyCodeSnippet(snippetId, btn) {
      const code = (window._codeSnippets && window._codeSnippets[snippetId]) || '';
      if (!code) return;
      navigator.clipboard.writeText(code).then(() => {
        const origHtml = btn.innerHTML;
        btn.innerHTML = `<i class="fa-solid fa-check text-emerald-400 mr-1"></i><span class="text-emerald-400 font-bold">${tr('Másolva!','Copied!')}</span>`;
        setTimeout(() => { btn.innerHTML = origHtml; }, 1800);
      });
    }

    const DEFAULT_DEPLOY_FILENAME = 'Update-ScrHCRUVisualAudit-v4.ps1';
    const DEFAULT_DEPLOY_DIR = 'C:\\Workspace\\scripts';
    const DEFAULT_JSON_DEPLOY_DIR = 'C:\\Workspace\\scripts\\json';
    const DEFAULT_YAML_DEPLOY_DIR = 'G:\\My Drive\\workspace\\Folyamatok\\Vállalatirányítás\\App\\src\\Src';
    const DEFAULT_OTHER_DEPLOY_DIR = 'C:\\Workspace\\scripts\\Artifacts';
    let currentDeploySnippetCode = '';
    let currentDetectedDeployFilename = '';
    let currentDeployArtifactKind = 'ps1';

    // ═══════════════════════════════════════════════════════════════════
    // Debug AI Loop (Phase 1 – Semi-Automatic Evaluator-Optimizer)
    // ═══════════════════════════════════════════════════════════════════
    const DEBUG_LOOP_MAX_ITER_DEFAULT = 3;
    const DEBUG_LOOP_MAX_BUDGET_USD = 0.50;
    let debugLoopState = {
      active: false,
      iteration: 0,
      maxIterations: DEBUG_LOOP_MAX_ITER_DEFAULT,
      pauseEachIteration: true,
      stopOnSameError: true,
      lastDeploySettings: null,   // { filename, targetDir, runFxJson, ... }
      lastErrorHash: null,
      cumulativeCostUsd: 0,
      history: [],                // [{ iter, errorSnippet, codeHash, costUsd }]
      awaitingAiResponse: false,
      lastCodeSnippetId: null
    };

    function _simpleHash(str) {
      let h = 0;
      for (let i = 0; i < str.length; i++) {
        h = ((h << 5) - h + str.charCodeAt(i)) | 0;
      }
      return h.toString(16);
    }

    function resetDebugLoop() {
      debugLoopState = {
        active: false, iteration: 0,
        maxIterations: DEBUG_LOOP_MAX_ITER_DEFAULT,
        pauseEachIteration: true, stopOnSameError: true,
        lastDeploySettings: null, lastErrorHash: null,
        cumulativeCostUsd: 0, history: [], awaitingAiResponse: false,
        lastCodeSnippetId: null
      };
      _updateDebugLoopBadge();
    }

    function _updateDebugLoopBadge() {
      const badge = document.getElementById('debug-loop-active-badge');
      if (!badge) return;
      if (debugLoopState.active && debugLoopState.iteration > 0) {
        badge.classList.remove('hidden');
        badge.innerHTML = `<i class="fa-solid fa-rotate text-[9px]"></i> Debug Loop ${debugLoopState.iteration}/${debugLoopState.maxIterations}`;
      } else {
        badge.classList.add('hidden');
      }
    }

    function _extractFirstCodeBlock(answerText) {
      if (!answerText) return null;
      const regex = /```(\w*)\n([\s\S]*?)```/g;
      let match;
      while ((match = regex.exec(answerText)) !== null) {
        const lang = (match[1] || '').toLowerCase();
        const code = match[2].trim();
        if (!code || code.length < 10) continue;
        // Skip blocks that are clearly not deployable artifacts
        if (['bash', 'sh', 'shell', 'cmd', 'text', 'diff', 'log', 'output', 'console', 'markdown', 'md'].includes(lang)) continue;
        // Priority: json, powershell, yaml, then any other substantial block
        if (['json', 'powershell', 'ps1', 'yaml', 'yml'].includes(lang) || code.length > 50) {
          return { lang, code };
        }
      }
      return null;
    }

    function onDebugLoopAiResponseReceived() {
      if (!debugLoopState.active || !debugLoopState.awaitingAiResponse) return;
      debugLoopState.awaitingAiResponse = false;

      const msgs = currentConsoleSessionData?.messages || [];
      if (!msgs.length) return;
      const lastAi = [...msgs].reverse().find(m => m.role === 'model');
      if (!lastAi) return;

      const answerText = lastAi.answer_text || lastAi.text || '';
      const extracted = _extractFirstCodeBlock(answerText);
      const cost = Number(lastAi.cost_usd || 0);
      debugLoopState.cumulativeCostUsd += cost;

      if (!extracted) {
        _showDebugLoopToast('⚠️ Debug Loop: AI response has no deployable code block. Loop paused.', 'warn');
        debugLoopState.active = false;
        _updateDebugLoopBadge();
        return;
      }

      // Budget guard
      if (debugLoopState.cumulativeCostUsd >= DEBUG_LOOP_MAX_BUDGET_USD) {
        _showDebugLoopToast(`🛑 Debug Loop: Budget limit reached ($${debugLoopState.cumulativeCostUsd.toFixed(4)} / $${DEBUG_LOOP_MAX_BUDGET_USD}). Loop stopped.`, 'error');
        debugLoopState.active = false;
        _updateDebugLoopBadge();
        return;
      }

      // Store for 1-click re-deploy
      const tempId = 'dbgloop_' + Date.now();
      window._codeSnippets = window._codeSnippets || {};
      window._codeSnippets[tempId] = extracted.code;
      window._codeSnippetLangs = window._codeSnippetLangs || {};
      window._codeSnippetLangs[tempId] = extracted.lang;
      debugLoopState.lastCodeSnippetId = tempId;

      if (debugLoopState.pauseEachIteration) {
        // Show Re-Deploy button banner in chat
        _showDebugLoopReDeployBanner(tempId, extracted.lang, extracted.code);
      } else {
        // Fully automatic: re-deploy immediately
        _autoReDeployFromLoop(tempId, extracted.code, extracted.lang);
      }
      _updateDebugLoopBadge();
    }

    function _showDebugLoopReDeployBanner(snippetId, lang, code) {
      const container = document.getElementById('console-messages-container');
      if (!container) return;
      const defaults = detectArtifactDefaults(code, lang);
      const bannerHtml = `
        <div id="debug-loop-redeploy-banner" class="mx-auto max-w-4xl my-3 p-4 rounded-2xl border-2 border-dashed border-amber-500/60 bg-amber-950/40 space-y-2 animate-pulse-once">
          <div class="flex items-center justify-between">
            <div class="flex items-center gap-2">
              <span class="w-7 h-7 rounded-full bg-amber-500/20 text-amber-400 flex items-center justify-center"><i class="fa-solid fa-rotate text-sm"></i></span>
              <span class="font-bold text-amber-300 text-sm">Debug AI Loop – Iteration ${debugLoopState.iteration}/${debugLoopState.maxIterations}</span>
            </div>
            <span class="text-[10px] txt-muted font-mono">Cost: $${debugLoopState.cumulativeCostUsd.toFixed(4)}</span>
          </div>
          <div class="text-xs text-slate-300">AI generated a fix (<span class="font-mono text-amber-300">${escapeHtml(defaults.filename)}</span>). Re-deploy to test?</div>
          <div class="flex items-center gap-2 pt-1">
            <button type="button" onclick="debugLoopReDeploy('${snippetId}')" class="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-xs shadow-lg transition flex items-center gap-2 cursor-pointer">
              <i class="fa-solid fa-rocket"></i><span>Re-Deploy & Test</span>
            </button>
            <button type="button" onclick="openDeployModal('${snippetId}')" class="px-3 py-2 rounded-xl bg-sky-600 hover:bg-sky-500 text-white font-bold text-xs shadow transition flex items-center gap-1.5 cursor-pointer">
              <i class="fa-solid fa-sliders"></i><span>Deploy with Options</span>
            </button>
            <button type="button" onclick="debugLoopStop()" class="px-3 py-2 rounded-xl bg-rose-700 hover:bg-rose-600 text-white font-bold text-xs shadow transition flex items-center gap-1.5 cursor-pointer">
              <i class="fa-solid fa-stop"></i><span>Stop Loop</span>
            </button>
          </div>
        </div>`;
      container.insertAdjacentHTML('beforeend', bannerHtml);
      const banner = document.getElementById('debug-loop-redeploy-banner');
      if (banner) banner.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    }

    function debugLoopStop() {
      debugLoopState.active = false;
      _showDebugLoopToast('Debug Loop stopped by user.', 'info');
      _updateDebugLoopBadge();
      const banner = document.getElementById('debug-loop-redeploy-banner');
      if (banner) banner.remove();
    }

    function debugLoopReDeploy(snippetId) {
      const code = window._codeSnippets?.[snippetId];
      if (!code) { alert('Code snippet not found!'); return; }
      const lang = window._codeSnippetLangs?.[snippetId] || '';
      const banner = document.getElementById('debug-loop-redeploy-banner');
      if (banner) banner.remove();
      _autoReDeployFromLoop(snippetId, code, lang);
    }

    async function _autoReDeployFromLoop(snippetId, code, lang) {
      const settings = debugLoopState.lastDeploySettings;
      if (!settings) {
        _showDebugLoopToast('⚠️ No previous deploy settings found. Opening deploy modal.', 'warn');
        openDeployModal(snippetId);
        return;
      }

      const defaults = detectArtifactDefaults(code, lang);
      const fn = settings.filename || defaults.filename;
      const targetDir = settings.targetDir || defaults.targetDir;

      const statusBox = document.getElementById('deploy-status-box');
      // Show inline progress in chat
      const container = document.getElementById('console-messages-container');
      const progressId = 'debug-loop-progress-' + Date.now();
      if (container) {
        container.insertAdjacentHTML('beforeend', `
          <div id="${progressId}" class="mx-auto max-w-4xl my-3 p-3 rounded-2xl border border-cyan-500/40 bg-cyan-950/30 text-xs text-cyan-300 font-mono flex items-center gap-2">
            <i class="fa-solid fa-spinner fa-spin"></i>
            <span>Debug Loop iter ${debugLoopState.iteration}: Re-deploying <strong>${escapeHtml(fn)}</strong>...</span>
          </div>`);
        document.getElementById(progressId)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      }

      try {
        const safeSessionId = currentConsoleSessionId || 'default';
        const resp = await fetch('/api/console/deploy_artifact', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            session_id: safeSessionId,
            code: code,
            filename: fn,
            target_dir: targetDir,
            run_verify: !!settings.runVerify,
            run_fx_json: !!settings.runFxJson,
            fx_json_verify2x: !!settings.fxJsonVerify2x,
            fx_json_optimize: !!settings.fxJsonOptimize,
            fx_json_fullflight: !!settings.fxJsonFullFlight,
            run_mcp_cloud: !!settings.runMcpCloud,
            mcp_pack_msapp: !!settings.mcpPackMsapp,
            create_backup: true
          })
        });

        const res = await resp.json();
        const progressEl = document.getElementById(progressId);

        // Check if everything passed
        const allPassed = res.success &&
          (!res.verify?.ran || res.verify?.passed) &&
          (!res.fx_json?.ran || res.fx_json?.passed) &&
          (!res.mcp_cloud?.ran || res.mcp_cloud?.passed);

        if (allPassed) {
          if (progressEl) {
            progressEl.className = 'mx-auto max-w-4xl my-3 p-3 rounded-2xl border border-emerald-500/40 bg-emerald-950/30 text-xs text-emerald-400 font-bold';
            progressEl.innerHTML = `<i class="fa-solid fa-check-circle"></i> <span>Debug Loop: ALL CHECKS PASSED on iteration ${debugLoopState.iteration}! 🎉</span> <span class="font-mono text-[10px] txt-muted ml-auto">Total cost: $${debugLoopState.cumulativeCostUsd.toFixed(4)}</span>`;
          }
          _showDebugLoopToast(`✅ Debug Loop succeeded on iteration ${debugLoopState.iteration}!`, 'success');
          debugLoopState.active = false;
          _updateDebugLoopBadge();
          return;
        }

        // --- FAIL path ---
        debugLoopState.iteration++;
        const errorOutput = _collectDeployErrors(res);
        const errorHash = _simpleHash(errorOutput);
        debugLoopState.history.push({
          iter: debugLoopState.iteration,
          errorSnippet: errorOutput.slice(0, 300),
          codeHash: _simpleHash(code),
          costUsd: debugLoopState.cumulativeCostUsd
        });

        // Same-error detection
        if (debugLoopState.stopOnSameError && debugLoopState.lastErrorHash === errorHash) {
          if (progressEl) {
            progressEl.className = 'mx-auto max-w-4xl my-3 p-3 rounded-2xl border border-rose-500/40 bg-rose-950/30 text-xs text-rose-400 font-bold';
            progressEl.innerHTML = `<i class="fa-solid fa-rotate-left"></i> <span>Debug Loop STOPPED: Same error repeated (semantic loop detected). Manual intervention needed.</span>`;
          }
          _showDebugLoopToast('🔄 Debug Loop stopped: identical error repeated.', 'error');
          debugLoopState.active = false;
          _updateDebugLoopBadge();
          return;
        }
        debugLoopState.lastErrorHash = errorHash;

        // Max iterations guard
        if (debugLoopState.iteration >= debugLoopState.maxIterations) {
          if (progressEl) {
            progressEl.className = 'mx-auto max-w-4xl my-3 p-3 rounded-2xl border border-rose-500/40 bg-rose-950/30 text-xs text-rose-400 font-bold';
            progressEl.innerHTML = `<i class="fa-solid fa-ban"></i> <span>Debug Loop STOPPED: Max iterations (${debugLoopState.maxIterations}) reached without success.</span>`;
          }
          _showDebugLoopToast(`🛑 Debug Loop: max ${debugLoopState.maxIterations} iterations reached.`, 'error');
          debugLoopState.active = false;
          _updateDebugLoopBadge();
          return;
        }

        // Update progress element
        if (progressEl) {
          progressEl.className = 'mx-auto max-w-4xl my-3 p-3 rounded-2xl border border-amber-500/40 bg-amber-950/30 text-xs text-amber-300';
          progressEl.innerHTML = `<i class="fa-solid fa-triangle-exclamation"></i> <span>Iteration ${debugLoopState.iteration}: FAILED – forwarding error to AI for fix...</span>`;
        }

        // Build the error prompt and send to AI
        window._lastDeployResult = res;
        const promptText = _buildDebugLoopPrompt(res, fn, debugLoopState.iteration, debugLoopState.maxIterations);
        debugLoopState.awaitingAiResponse = true;

        // Send to chat
        const inp = document.getElementById('console-input-textarea');
        if (inp) {
          inp.value = promptText;
          inp.style.height = 'auto';
          inp.style.height = Math.min(inp.scrollHeight, 280) + 'px';
          setTimeout(() => { sendConsoleMessage(); }, 200);
        }

      } catch (err) {
        const progressEl = document.getElementById(progressId);
        if (progressEl) {
          progressEl.className = 'mx-auto max-w-4xl my-3 p-3 rounded-2xl border border-rose-500/40 bg-rose-950/30 text-xs text-rose-400';
          progressEl.innerHTML = `<i class="fa-solid fa-xmark"></i> <span>Debug Loop error: ${escapeHtml(err.message)}</span>`;
        }
        debugLoopState.active = false;
        _updateDebugLoopBadge();
      }
    }

    function _collectDeployErrors(res) {
      let parts = [];
      if (!res.success) parts.push(`Deploy error: ${res.error || 'Unknown'}`);
      if (res.verify?.ran && !res.verify.passed) parts.push(`Pre-Flight: ${res.verify.output || 'FAIL'}`);
      if (res.fx_json?.ran && !res.fx_json.passed) parts.push(`Invoke-FxJson: ${res.fx_json.output || 'FAIL'}`);
      if (res.mcp_cloud?.ran && !res.mcp_cloud.passed) parts.push(`MCP Cloud: ${res.mcp_cloud.output || 'FAIL'}`);
      return parts.join('\n\n');
    }

    function _buildDebugLoopPrompt(res, filename, iteration, maxIter) {
      let lines = [];
      lines.push(`🔄 **Debug AI Loop – Iteration ${iteration}/${maxIter}**\n`);
      lines.push(`The previous code for \`${filename}\` failed verification. Please analyze the error(s) below and provide a **complete corrected version** of the file in a single code block.\n`);

      if (res.verify?.ran && !res.verify.passed) {
        lines.push(`### Pre-Flight Error:\n\`\`\`\n${(res.verify.output || '').trim()}\n\`\`\`\n`);
      }
      if (res.fx_json?.ran && !res.fx_json.passed) {
        lines.push(`### Invoke-FxJson Error (Exit ${res.fx_json.exit_code}):\n\`\`\`\n${(res.fx_json.output || '').trim()}\n\`\`\`\n`);
      }
      if (res.mcp_cloud?.ran && !res.mcp_cloud.passed && !res.mcp_cloud.auth_required) {
        lines.push(`### MCP Cloud Validation Error:\n\`\`\`\n${(res.mcp_cloud.output || '').trim()}\n\`\`\`\n`);
      }

      lines.push(`⚠️ Provide ONLY the corrected file content in a single code block. Do NOT explain what you changed – just the fixed code.`);
      return lines.join('\n');
    }

    function _showDebugLoopToast(message, type) {
      const colors = { success: 'bg-emerald-600', error: 'bg-rose-600', warn: 'bg-amber-600', info: 'bg-indigo-600' };
      const toast = document.createElement('div');
      toast.className = `fixed bottom-6 right-6 z-[200] px-5 py-3 rounded-2xl ${colors[type] || colors.info} text-white text-sm font-bold shadow-2xl transition-all`;
      toast.textContent = message;
      document.body.appendChild(toast);
      setTimeout(() => { toast.style.opacity = '0'; setTimeout(() => toast.remove(), 400); }, 4000);
    }

    function detectArtifactDefaults(code, lang) {
      const l = (lang || '').toLowerCase();
      const trimmed = (code || '').trim();
      let detectedFn = '';
      const m1 = code.match(/(?:file|path|fájl|spec):\s*([a-zA-Z0-9_\-\.]+\.(?:pa\.yaml|yaml|yml|ps1|json|py|md|txt|sql|html|css|js|ts))/i);
      if (m1) {
        detectedFn = m1[1];
      } else {
        const mSpec = code.match(/-SpecPath\s+['"]?([^'"\s]+\.json)['"]?/i);
        if (mSpec) {
          detectedFn = mSpec[1].split(/[\\/]/).pop();
        }
      }

      const lowerFn = detectedFn.toLowerCase();
      let kind = 'other';
      if (l === 'json' || lowerFn.endsWith('.json') || (!l && (trimmed.startsWith('{') || trimmed.startsWith('[')))) {
        kind = 'json';
      } else if (l === 'yaml' || l === 'yml' || lowerFn.endsWith('.pa.yaml') || lowerFn.endsWith('.yaml') || lowerFn.endsWith('.yml') || code.includes('Screens:') || code.includes('ComponentDefinitions:') || code.includes('conRoot')) {
        kind = 'yaml';
      } else if (l === 'powershell' || l === 'ps1' || lowerFn.endsWith('.ps1') || code.includes('New-PaCtrl') || code.includes('Save-FxFile') || code.includes('Set-StrictMode')) {
        kind = 'ps1';
      }

      if (!detectedFn) {
        const ts = Date.now();
        if (kind === 'json') {
          detectedFn = `spec_${ts}.json`;
        } else if (kind === 'yaml') {
          detectedFn = 'scrGenerated.pa.yaml';
        } else if (kind === 'ps1') {
          detectedFn = (code.includes('New-PaCtrl') || code.includes('Save-FxFile') || code.includes('Set-StrictMode'))
            ? 'Build-GeneratedArtifact.ps1'
            : `artifact_${ts}.ps1`;
        } else {
          const extMap = { python: 'py', py: 'py', markdown: 'md', md: 'md', sql: 'sql', html: 'html', css: 'css', javascript: 'js', js: 'js', typescript: 'ts', ts: 'ts', bash: 'sh', sh: 'sh' };
          const ext = extMap[l] || 'txt';
          detectedFn = `artifact_${ts}.${ext}`;
        }
      }

      let targetDir = DEFAULT_OTHER_DEPLOY_DIR;
      if (kind === 'json') targetDir = DEFAULT_JSON_DEPLOY_DIR;
      else if (kind === 'ps1') targetDir = DEFAULT_DEPLOY_DIR;
      else if (kind === 'yaml') targetDir = DEFAULT_YAML_DEPLOY_DIR;

      return { filename: detectedFn, targetDir, kind };
    }

    async function quickSaveArtifact(snippetId, btnEl) {
      const code = (window._codeSnippets && window._codeSnippets[snippetId]) || '';
      if (!code) return;
      const lang = (window._codeSnippetLangs && window._codeSnippetLangs[snippetId]) || '';
      const defaults = detectArtifactDefaults(code, lang);
      const origHtml = btnEl ? btnEl.innerHTML : '';
      if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = `<i class="fa-solid fa-spinner fa-spin text-[9px]"></i><span>Saving...</span>`;
      }

      const safeSessionId = (typeof currentConsoleSessionId !== 'undefined' && currentConsoleSessionId)
        || (typeof selectedSessionId !== 'undefined' && selectedSessionId)
        || (typeof latestStateData !== 'undefined' && latestStateData?.session_id)
        || 'default';

      try {
        const resp = await fetch('/api/console/deploy_artifact', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({
            session_id: safeSessionId,
            code: code,
            filename: defaults.filename,
            target_dir: defaults.targetDir,
            run_verify: false,
            run_fx_json: false,
            run_mcp_cloud: false,
            create_backup: false
          })
        });
        const data = await resp.json();
        if (!resp.ok || !data.success) {
          throw new Error(data.error || `HTTP ${resp.status}`);
        }
        if (btnEl) {
          btnEl.innerHTML = `<i class="fa-solid fa-check text-[9px]"></i><span>Saved!</span>`;
          btnEl.title = `Saved to: ${data.deployed_path}`;
          setTimeout(() => {
            btnEl.innerHTML = origHtml;
            btnEl.disabled = false;
          }, 2200);
        }
      } catch (err) {
        alert(`Save failed: ${err.message}`);
        if (btnEl) {
          btnEl.innerHTML = origHtml;
          btnEl.disabled = false;
        }
      }
    }

    function onToggleDeployFxJson(checked) {
      const sub = document.getElementById('deploy-fxjson-suboptions');
      if (sub) {
        if (checked) sub.classList.remove('hidden');
        else sub.classList.add('hidden');
      }
    }

    function onToggleDeployUseScriptName(checked) {
      const fnInput = document.getElementById('deploy-filename');
      if (!fnInput) return;
      if (checked) {
        if (fnInput.value && fnInput.value !== currentDetectedDeployFilename) {
          fnInput.dataset.manualName = fnInput.value;
        }
        fnInput.value = currentDetectedDeployFilename || DEFAULT_DEPLOY_FILENAME;
      } else {
        fnInput.value = fnInput.dataset.manualName || currentDetectedDeployFilename || DEFAULT_DEPLOY_FILENAME;
      }
    }

    window._lastAuditMarkdown = '';

    async function auditCodeSnippet(snippetId, btnEl) {
      const code = (window._codeSnippets && window._codeSnippets[snippetId]) || '';
      if (!code) return;
      const lang = (window._codeSnippetLangs && window._codeSnippetLangs[snippetId]) || '';

      const origHtml = btnEl ? btnEl.innerHTML : '';
      if (btnEl) {
        btnEl.disabled = true;
        btnEl.innerHTML = '<i class="fa-solid fa-spinner fa-spin text-[9px]"></i><span>Auditing...</span>';
      }

      try {
        const resp = await fetch('/api/audit/microsoft_best_practices', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code: code, language: lang, enrich_with_learn_mcp: true })
        });
        const res = await resp.json();

        if (!res.success) {
          alert('Microsoft Audit failed: ' + (res.error || 'Unknown error'));
          return;
        }

        window._lastAuditMarkdown = res.markdown_report || '';
        renderAuditModal(res);
      } catch (err) {
        alert('Audit request failed: ' + err.message);
      } finally {
        if (btnEl) {
          btnEl.disabled = false;
          btnEl.innerHTML = origHtml;
        }
      }
    }

    function renderAuditModal(res) {
      const summaryEl = document.getElementById('audit-modal-summary');
      const bodyEl = document.getElementById('audit-modal-body');
      const durationEl = document.getElementById('audit-duration-badge');

      if (durationEl) {
        durationEl.textContent = `Completed in ${res.analysis_duration_sec || 0}s (Target: ${res.language?.toUpperCase() || 'CODE'})`;
      }

      if (summaryEl) {
        summaryEl.innerHTML = `
          <div class="p-2.5 rounded-2xl bg-slate-800/80 border border-slate-700/60">
            <div class="text-xl font-bold font-mono text-purple-400">${res.total_violations || 0}</div>
            <div class="text-[10px] txt-muted uppercase font-semibold">Total Issues</div>
          </div>
          <div class="p-2.5 rounded-2xl bg-rose-950/40 border border-rose-800/50">
            <div class="text-xl font-bold font-mono text-rose-400">${res.error_count || 0}</div>
            <div class="text-[10px] text-rose-300 uppercase font-semibold">Errors (P0/P1)</div>
          </div>
          <div class="p-2.5 rounded-2xl bg-amber-950/40 border border-amber-800/50">
            <div class="text-xl font-bold font-mono text-amber-400">${res.warning_count || 0}</div>
            <div class="text-[10px] text-amber-300 uppercase font-semibold">Warnings (P2)</div>
          </div>
          <div class="p-2.5 rounded-2xl bg-sky-950/40 border border-sky-800/50">
            <div class="text-xl font-bold font-mono text-sky-400">${res.info_count || 0}</div>
            <div class="text-[10px] text-sky-300 uppercase font-semibold">Info (P3)</div>
          </div>
        `;
      }

      if (bodyEl) {
        if (!res.violations || res.violations.length === 0) {
          bodyEl.innerHTML = `
            <div class="p-4 rounded-2xl bg-emerald-950/40 border border-emerald-500/40 text-emerald-400 font-bold flex items-center gap-2">
              <i class="fa-solid fa-check-circle text-base"></i>
              <span>All checks passed! No Microsoft Best Practice violations detected.</span>
            </div>
          `;
        } else {
          const guidance = res.rule_guidance || {};
          bodyEl.innerHTML = res.violations.map((v, i) => {
            const rule = v.rule_name || 'GenericRule';
            const sev = v.severity || 'Warning';
            const isErr = sev === 'Error' || sev === 'ParseError';
            const badgeClass = isErr ? 'bg-rose-500/20 text-rose-400 border-rose-500/40' : (sev === 'Warning' ? 'bg-amber-500/20 text-amber-400 border-amber-500/40' : 'bg-sky-500/20 text-sky-400 border-sky-500/40');
            const g = guidance[rule];

            return `
              <div class="p-3.5 rounded-2xl border border-slate-700/60 bg-slate-900/80 space-y-2">
                <div class="flex items-center justify-between">
                  <div class="flex items-center gap-2">
                    <span class="px-2 py-0.5 rounded-full text-[10px] font-mono font-bold border ${badgeClass}">${sev.toUpperCase()}</span>
                    <span class="font-mono font-bold text-amber-300 text-xs">${escapeHtml(rule)}</span>
                  </div>
                  <span class="text-[10px] font-mono text-slate-400">Line ${v.line || 1}, Col ${v.column || 1}</span>
                </div>
                <div class="text-slate-200 leading-relaxed text-xs">${escapeHtml(v.message || '')}</div>
                ${v.suggested_corrections && v.suggested_corrections.length ? `
                  <div class="p-2 rounded-xl bg-slate-800/80 border border-slate-700 font-mono text-[11px] text-emerald-400">
                    <i class="fa-solid fa-wand-magic-sparkles mr-1"></i> Fix: ${escapeHtml(v.suggested_corrections[0])}
                  </div>` : ''}
                ${g ? `
                  <div class="mt-2 p-2.5 rounded-xl bg-purple-950/30 border border-purple-800/40 text-[11px] space-y-1">
                    <div class="flex items-center justify-between text-purple-300 font-bold">
                      <span><i class="fa-brands fa-microsoft mr-1"></i> Microsoft Learn Official Guidance</span>
                      ${g.reference_url ? `<a href="${escapeHtml(g.reference_url)}" target="_blank" class="text-indigo-400 hover:underline flex items-center gap-1"><i class="fa-solid fa-arrow-up-right-from-square text-[9px]"></i> View Doc</a>` : ''}
                    </div>
                    ${g.official_guidance ? `<div class="text-slate-300 line-clamp-3 leading-normal">${escapeHtml(g.official_guidance)}</div>` : ''}
                  </div>` : ''}
              </div>
            `;
          }).join('');
        }
      }

      document.getElementById('modal-microsoft-audit')?.classList.remove('hidden');
    }

    function closeAuditModal() {
      document.getElementById('modal-microsoft-audit')?.classList.add('hidden');
    }

    function sendAuditReportToChat() {
      closeAuditModal();
      const inputEl = document.getElementById('console-input');
      if (inputEl && window._lastAuditMarkdown) {
        inputEl.value = `Please review and fix these Microsoft Best Practice violations in the code according to official documentation:\n\n${window._lastAuditMarkdown}\n\nProvide the corrected code with surgical explanations.`;
        inputEl.focus();
        inputEl.dispatchEvent(new Event('input', { bubbles: true }));
      }
    }

    function openDeployModal(snippetId) {
      const code = (window._codeSnippets && window._codeSnippets[snippetId]) || '';
      if (!code) return;
      const lang = (window._codeSnippetLangs && window._codeSnippetLangs[snippetId]) || '';
      currentDeploySnippetCode = code;

      const defaults = detectArtifactDefaults(code, lang);
      const detectedFn = defaults.filename;
      currentDetectedDeployFilename = detectedFn;
      currentDeployArtifactKind = defaults.kind;

      const badge = document.getElementById('deploy-detected-name-badge');
      if (badge) {
        badge.textContent = detectedFn;
        badge.title = detectedFn;
      }

      const chk = document.getElementById('deploy-use-script-name');
      const fnInput = document.getElementById('deploy-filename');
      if (fnInput) {
        delete fnInput.dataset.manualName;
        fnInput.oninput = () => {
          if (!chk?.checked) fnInput.dataset.manualName = fnInput.value;
        };
        fnInput.value = detectedFn;
      }
      if (chk) chk.checked = true;

      const targetDirInput = document.getElementById('deploy-target-dir');
      if (targetDirInput) {
        targetDirInput.value = defaults.targetDir;
      }

      const preflightSec = document.getElementById('deploy-preflight-section');
      const runVerifyChk = document.getElementById('deploy-run-verify');
      const fxJsonSec = document.getElementById('deploy-fxjson-section');
      const runFxJsonChk = document.getElementById('deploy-run-fx-json');
      const runMcpChk = document.getElementById('deploy-run-mcp-cloud');

      if (defaults.kind === 'json') {
        if (preflightSec) preflightSec.classList.add('hidden');
        if (runVerifyChk) runVerifyChk.checked = false;
        if (fxJsonSec) fxJsonSec.classList.remove('hidden');
        if (runFxJsonChk) {
          runFxJsonChk.checked = true;
          onToggleDeployFxJson(true);
        }
        if (runMcpChk) {
          runMcpChk.checked = false;
          onToggleDeployMcpCloud(false);
        }
      } else if (defaults.kind === 'ps1' || defaults.kind === 'yaml') {
        if (preflightSec) preflightSec.classList.remove('hidden');
        if (runVerifyChk) runVerifyChk.checked = true;
        if (fxJsonSec) fxJsonSec.classList.add('hidden');
        if (runFxJsonChk) runFxJsonChk.checked = false;
        if (runMcpChk) {
          runMcpChk.checked = true;
          onToggleDeployMcpCloud(true);
        }
      } else {
        if (preflightSec) preflightSec.classList.add('hidden');
        if (runVerifyChk) runVerifyChk.checked = false;
        if (fxJsonSec) fxJsonSec.classList.add('hidden');
        if (runFxJsonChk) runFxJsonChk.checked = false;
        if (runMcpChk) {
          runMcpChk.checked = false;
          onToggleDeployMcpCloud(false);
        }
      }

      const statusBox = document.getElementById('deploy-status-box');
      if (statusBox) {
        statusBox.classList.add('hidden');
        statusBox.innerHTML = '';
      }
      const authBox = document.getElementById('deploy-mcp-auth-box');
      if (authBox) {
        authBox.classList.add('hidden');
        authBox.innerHTML = '';
      }

      // Reset AI Send Section & model synchronization
      const curConsoleModel = document.getElementById('console-model-select')?.value || 'gemini-4-neon';
      const deployModelSel = document.getElementById('deploy-ai-model-select');
      if (deployModelSel) {
        deployModelSel.value = curConsoleModel;
        syncThinkingOptions('deploy-ai-model-select', 'deploy-ai-thinking-select');
        const curConsoleThinking = document.getElementById('console-thinking-select')?.value || 'HIGH';
        const deployThinkingSel = document.getElementById('deploy-ai-thinking-select');
        if (deployThinkingSel) deployThinkingSel.value = curConsoleThinking;
      }
      const sendToAiChk = document.getElementById('deploy-send-to-ai');
      if (sendToAiChk) sendToAiChk.checked = true;
      const aiCard = document.getElementById('deploy-ai-send-card');
      if (aiCard) aiCard.classList.add('hidden');

      window._lastDeployResult = null;
      document.getElementById('modal-deploy-artifact').classList.remove('hidden');
    }

    function abortDeployArtifact() {
      if (window._deployAbortController) {
        try { window._deployAbortController.abort(); } catch (e) {}
        window._deployAbortController = null;
      }
      if (window._deployTimer) {
        clearInterval(window._deployTimer);
        window._deployTimer = null;
      }
      if (window._mcpAuthPollTimer) {
        clearInterval(window._mcpAuthPollTimer);
        window._mcpAuthPollTimer = null;
      }
    }

    function closeDeployModal() {
      abortDeployArtifact();
      document.getElementById('modal-deploy-artifact').classList.add('hidden');
    }

    function toggleDeployAiSendSection(checked) {
      const card = document.getElementById('deploy-ai-send-card');
      if (!card) return;
      if (!checked) {
        card.classList.add('hidden');
      } else if (window._lastDeployResult) {
        updateDeployAiPromptText();
        card.classList.remove('hidden');
      }
    }

    function toggleDeployDebugLoop(checked) {
      const opts = document.getElementById('deploy-debug-loop-options');
      if (opts) {
        if (checked) opts.classList.remove('hidden');
        else opts.classList.add('hidden');
      }
    }

    function sendDeployResultToAi() {
      const promptArea = document.getElementById('deploy-ai-prompt-textarea');
      const promptText = (promptArea?.value || '').trim();
      if (!promptText) { alert('A küldendő üzenet üres.'); return; }

      const chosenModel = document.getElementById('deploy-ai-model-select')?.value || 'gemini-4-neon';
      const chosenThinking = document.getElementById('deploy-ai-thinking-select')?.value || 'HIGH';

      closeDeployModal();
      switchV2View('console');
      if (typeof selectConsoleMode === 'function') {
        selectConsoleMode('standard');
      }

      const modelSel = document.getElementById('console-model-select');
      if (modelSel) {
        modelSel.value = chosenModel;
        syncThinkingOptions('console-model-select', 'console-thinking-select');
      }
      const thinkingSel = document.getElementById('console-thinking-select');
      if (thinkingSel) {
        thinkingSel.value = chosenThinking;
      }
      if (typeof updateV2OptionSummary === 'function') {
        updateV2OptionSummary();
      }

      const inp = document.getElementById('console-input-textarea');
      if (inp) {
        inp.value = promptText;
        inp.style.height = 'auto';
        inp.style.height = Math.min(inp.scrollHeight, 280) + 'px';
        setTimeout(() => {
          sendConsoleMessage();
        }, 150);
      } else {
        alert('Console input textarea not found!');
      }
    }

    function onToggleDeployMcpCloud(checked) {
      const sub = document.getElementById('deploy-mcp-suboptions');
      if (sub) {
        if (checked) sub.classList.remove('hidden');
        else sub.classList.add('hidden');
      }
    }

    async function startMcpDeviceCodeAuth(autoRetryDeploy = false) {
      const authBox = document.getElementById('deploy-mcp-auth-box');
      if (!authBox) return;
      if (window._mcpAuthPollTimer) {
        clearInterval(window._mcpAuthPollTimer);
        window._mcpAuthPollTimer = null;
      }
      authBox.classList.remove('hidden');
      authBox.innerHTML = `<div class="flex items-center gap-2 text-amber-200"><i class="fa-solid fa-spinner fa-spin"></i><span>Microsoft Device Code belépés indítása a háttérszervizhez...</span></div>`;

      try {
        const resp = await fetch('/api/console/mcp_auth_start', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({})
        });
        const data = await resp.json();
        if (!data.success && data.status === 'error') {
          authBox.innerHTML = `<div class="text-rose-300 font-bold"><i class="fa-solid fa-triangle-exclamation mr-1"></i> Auth indítási hiba: ${escapeHtml(data.error || 'Ismeretlen hiba')}</div>`;
          return;
        }
        renderMcpAuthState(data, autoRetryDeploy);
        if (data.status !== 'authenticated' && data.status !== 'error') {
          window._mcpAuthPollTimer = setInterval(() => pollMcpAuthStatus(autoRetryDeploy), 2500);
        }
      } catch (e) {
        authBox.innerHTML = `<div class="text-rose-300 font-bold">Hálózati hiba az Auth indításakor: ${escapeHtml(e.message)}</div>`;
      }
    }

    async function pollMcpAuthStatus(autoRetryDeploy = false) {
      try {
        const resp = await fetch('/api/console/mcp_auth_status');
        const data = await resp.json();
        renderMcpAuthState(data, autoRetryDeploy);
        if (data.status === 'authenticated') {
          clearInterval(window._mcpAuthPollTimer);
          window._mcpAuthPollTimer = null;
          if (autoRetryDeploy) {
            setTimeout(() => executeDeployArtifact(), 600);
          }
        } else if (data.status === 'error') {
          clearInterval(window._mcpAuthPollTimer);
          window._mcpAuthPollTimer = null;
        }
      } catch (e) {}
    }

    function renderMcpAuthState(data, autoRetryDeploy = false) {
      const authBox = document.getElementById('deploy-mcp-auth-box');
      if (!authBox) return;
      if (data.status === 'authenticated') {
        authBox.className = 'p-3 rounded-xl bg-emerald-950/60 border border-emerald-500/60 text-emerald-100 text-xs space-y-2';
        authBox.innerHTML = `
          <div class="flex items-center justify-between gap-2">
            <span class="font-bold text-emerald-300"><i class="fa-solid fa-check-circle mr-1"></i> Sikeres Microsoft MCP hitelesítés! A token elmentve.</span>
            <button type="button" onclick="executeDeployArtifact()" class="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-bold text-[11px] cursor-pointer">🔄 Validálás Futtatása</button>
          </div>`;
        return;
      }
      if (data.status === 'error') {
        authBox.className = 'p-3 rounded-xl bg-rose-950/60 border border-rose-500/60 text-rose-100 text-xs space-y-1';
        authBox.innerHTML = `<div class="font-bold text-rose-300"><i class="fa-solid fa-triangle-exclamation mr-1"></i> Hitelesítési hiba: ${escapeHtml(data.error || 'Ismeretlen')}</div>`;
        return;
      }
      if (data.status === 'waiting_user' && data.user_code) {
        const vUrl = data.verification_url || 'https://login.microsoft.com/device';
        const code = data.user_code;
        authBox.className = 'p-3 rounded-xl bg-amber-950/70 border border-amber-400/70 text-amber-100 text-xs space-y-2';
        authBox.innerHTML = `
          <div class="font-bold text-amber-300"><i class="fa-solid fa-key mr-1"></i> Jelentkezz be a Microsoft fiókoddal (1x szükséges a háttérszerviznek):</div>
          <div class="flex flex-wrap items-center gap-2 bg-black/50 p-2 rounded-lg border border-amber-500/30">
            <span>1. Másold ki a kódot:</span>
            <code class="px-2 py-0.5 rounded bg-amber-500/20 text-amber-200 font-mono font-bold text-sm tracking-wider select-all">${escapeHtml(code)}</code>
            <button type="button" onclick="navigator.clipboard.writeText('${escapeHtml(code)}'); this.textContent='Másolva!'; setTimeout(()=>this.textContent='📋 Másolás',1500)" class="px-2 py-0.5 rounded bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] border border-slate-600 cursor-pointer">📋 Másolás</button>
          </div>
          <div class="flex flex-wrap items-center gap-2">
            <span>2. Nyisd meg a belépést:</span>
            <a href="${escapeHtml(vUrl)}" target="_blank" rel="noopener noreferrer" class="underline text-cyan-300 hover:text-cyan-200 font-bold">${escapeHtml(vUrl)} ↗</a>
            <span class="text-amber-300/80 text-[11px] ml-auto"><i class="fa-solid fa-spinner fa-spin mr-1"></i> Várakozás a belépésre...</span>
          </div>`;
        return;
      }
      authBox.innerHTML = `<div class="flex items-center gap-2 text-amber-200"><i class="fa-solid fa-spinner fa-spin"></i><span>Kód lekérése a Microsoft szervertől...</span></div>`;
    }

    function updateDeployAiPromptText() {
      const res = window._lastDeployResult;
      if (!res) return;
      const promptArea = document.getElementById('deploy-ai-prompt-textarea');
      if (!promptArea) return;

      const mode = document.querySelector('input[name="deploy-ai-output-mode"]:checked')?.value || 'combined';
      const includeJson = !!document.getElementById('deploy-ai-include-json')?.checked;
      const fn = res.filename || 'Update-ScrHCRUVisualAudit-v4.ps1';

      let lines = [];
      lines.push(`A deploy mentés és a kért vizsgálatok lefutottak az alábbi eredménnyel:\n`);
      lines.push(`• Célfájl: ${fn}`);
      lines.push(`• Kiírt fájl: ${res.deployed_path} (${res.size_bytes} bájt)`);

      const hasVerify = res.verify && res.verify.ran;
      const hasFxJson = res.fx_json && res.fx_json.ran;
      const hasMcp = res.mcp_cloud && res.mcp_cloud.ran;

      if (mode === 'combined' || mode === 'fxjson_only') {
        if (hasFxJson) {
          const fjSummary = res.fx_json.timed_out ? 'TIMEOUT (Stopped)' : (res.fx_json.passed ? 'PASSED (Exit Code 0)' : `ERROR (Exit Code: ${res.fx_json.exit_code})`);
          const fFlags = res.fx_json.flags || {};
          const flagStr = [fFlags.Verify2x ? '-Verify2x' : '', fFlags.Optimize ? '-Optimize' : '', fFlags.FullFlight ? '-FullFlight' : ''].filter(Boolean).join(' ');
          lines.push(`\n### ⚡ Invoke-FxJson.ps1 (${flagStr || 'default'}):\n• Status: ${fjSummary}`);
          if (res.fx_json.output) {
            lines.push(`\`\`\`\n${res.fx_json.output.trim()}\n\`\`\``);
          }
        } else if (mode === 'fxjson_only') {
          lines.push(`\n### ⚡ Invoke-FxJson.ps1:\n• Not enabled or did not run.`);
        }
      }

      if (mode === 'combined' || mode === 'preflight_only') {
        if (hasVerify) {
          const vSummary = res.verify.timed_out ? tr('IDŐTÚLLÉPÉS (Leállítva)','TIMEOUT (Stopped)') : (res.verify.passed ? tr('SIKERES (Exit Code 0)','PASSED (Exit Code 0)') : tr(`HIBA (Exit Code: ${res.verify.exit_code})`,`ERROR (Exit Code: ${res.verify.exit_code})`));
          lines.push(`\n### 🛡️ 1. ${tr('Pre-Flight Ellenőrzés','Pre-Flight Check')} (AST & Test-CanvasFullFlight.ps1):\n• ${tr('Állapot','Status')}: ${vSummary}`);
          if (res.verify.output) {
            lines.push(`\`\`\`\n${res.verify.output.trim()}\n\`\`\``);
          }
        } else if (mode === 'preflight_only') {
          lines.push(`\n### 🛡️ 1. ${tr('Pre-Flight Ellenőrzés','Pre-Flight Check')}:\n• ${tr('Nem volt bekapcsolva vagy erre a fájltípusra nem futott ellenőrzés.','Not enabled or not applicable to this file type.')}`);
        }
      }

      if (mode === 'combined' || mode === 'mcp_only') {
        if (hasMcp) {
          let mSummary = '';
          if (res.mcp_cloud.auth_required) mSummary = 'HITELESÍTÉS SZÜKSÉGES (Device Code belépésre vár)';
          else if (res.mcp_cloud.timed_out) mSummary = 'IDŐTÚLLÉPÉS (Leállítva)';
          else mSummary = res.mcp_cloud.passed ? 'SIKERES (0 valós kódhiba)' : `FIGYELMEZTETÉSEK / HIBÁK (Exit Code: ${res.mcp_cloud.exit_code})`;
          lines.push(`\n### ☁️ 2. Microsoft Canvas MCP Felhős Validáció (PaYaml SchemaV3 / Authoring Service):\n• Állapot: ${mSummary}`);
          if (res.mcp_cloud.pack_msapp) {
            lines.push(`• Publish / .msapp mód: ${res.mcp_cloud.passed ? '✓ Sikeresen újracsomagolva' : 'Megállítva'}`);
          }
          if (res.mcp_cloud.output) {
            lines.push(`\`\`\`\n${res.mcp_cloud.output.trim()}\n\`\`\``);
          }
          if (includeJson && res.mcp_cloud.diag) {
            const cleanDiag = Object.assign({}, res.mcp_cloud.diag);
            delete cleanDiag.raw_text;
            lines.push(`\n### 📋 MCP Diagnosztika JSON kivonat:\n\`\`\`json\n${JSON.stringify(cleanDiag, null, 2)}\n\`\`\``);
          }
        } else if (mode === 'mcp_only') {
          lines.push(`\n### ☁️ 2. Microsoft Canvas MCP Felhős Validáció:\n• Nem volt bekapcsolva a futtatásnál.`);
        }
      }

      lines.push(`\nKérlek elemezd a kimenetet, és folytassuk a munkát a szükséges javításokkal vagy a következő lépéssel!`);
      promptArea.value = lines.join('\n');
    }

    async function executeDeployArtifact(saveOnly = false) {
      const fn = document.getElementById('deploy-filename').value.trim();
      const targetDir = document.getElementById('deploy-target-dir').value.trim() || DEFAULT_DEPLOY_DIR;
      const runVerify = saveOnly ? false : !!document.getElementById('deploy-run-verify')?.checked;
      const runFxJson = saveOnly ? false : !!document.getElementById('deploy-run-fx-json')?.checked;
      const fxJsonVerify2x = !!document.getElementById('deploy-fxjson-verify2x')?.checked;
      const fxJsonOptimize = !!document.getElementById('deploy-fxjson-optimize')?.checked;
      const fxJsonFullFlight = !!document.getElementById('deploy-fxjson-fullflight')?.checked;
      const runMcpCloud = saveOnly ? false : !!document.getElementById('deploy-run-mcp-cloud')?.checked;
      const mcpPackMsapp = !!document.getElementById('deploy-mcp-pack-msapp')?.checked;
      const createBackup = !!document.getElementById('deploy-create-backup')?.checked;
      const statusBox = document.getElementById('deploy-status-box');
      const btn = document.getElementById('deploy-submit-btn');
      const saveOnlyBtn = document.getElementById('deploy-save-only-btn');

      if (!fn) { alert('Please enter a target filename!'); return; }
      abortDeployArtifact();

      // Capture deploy settings for Debug AI Loop re-use
      const isDebugLoopEnabled = !saveOnly && !!document.getElementById('deploy-debug-loop')?.checked;
      if (isDebugLoopEnabled && !debugLoopState.active) {
        resetDebugLoop();
        debugLoopState.active = true;
        debugLoopState.maxIterations = parseInt(document.getElementById('deploy-debug-max-iter')?.value || '3');
        debugLoopState.pauseEachIteration = !!document.getElementById('deploy-debug-pause-each')?.checked;
        debugLoopState.stopOnSameError = !!document.getElementById('deploy-debug-stop-same')?.checked;
      }
      debugLoopState.lastDeploySettings = {
        filename: fn, targetDir: targetDir,
        runVerify, runFxJson, fxJsonVerify2x, fxJsonOptimize, fxJsonFullFlight,
        runMcpCloud: runMcpCloud, mcpPackMsapp: mcpPackMsapp
      };

      const startTime = Date.now();
      const ctrl = new AbortController();
      window._deployAbortController = ctrl;
      const timeoutHandle = setTimeout(() => ctrl.abort('timeout'), 180000);

      btn.disabled = true;
      if (saveOnlyBtn) saveOnlyBtn.disabled = true;
      btn.innerHTML = `<i class="fa-solid fa-spinner fa-spin mr-1"></i><span>Running...</span>`;
      statusBox.classList.remove('hidden');

      const updateProgressUi = () => {
        const elapsed = Math.floor((Date.now() - startTime) / 1000);
        const steps = ['Write File', runVerify ? 'Pre-Flight' : null, runFxJson ? 'Invoke-FxJson' : null, runMcpCloud ? 'MCP Cloud' : null].filter(Boolean).join(' + ');
        statusBox.innerHTML = `
          <div class="flex items-center justify-between gap-2 text-slate-200">
            <div><i class="fa-solid fa-spinner fa-spin text-cyan-400 mr-1.5"></i><span>Running ${escapeHtml(steps)}...</span> <span class="text-cyan-300 font-bold">(${elapsed} s)</span></div>
            <button type="button" onclick="abortDeployArtifact()" class="px-2 py-0.5 rounded bg-rose-900/70 hover:bg-rose-800 text-rose-200 border border-rose-600/50 text-[10px] cursor-pointer">Abort</button>
          </div>`;
      };
      updateProgressUi();
      window._deployTimer = setInterval(updateProgressUi, 1000);

      const safeSessionId = (typeof currentConsoleSessionId !== 'undefined' && currentConsoleSessionId)
        || (typeof selectedSessionId !== 'undefined' && selectedSessionId)
        || (typeof latestStateData !== 'undefined' && latestStateData?.session_id)
        || 'default';

      try {
        const resp = await fetch('/api/console/deploy_artifact', {
          method: 'POST',
          headers: {'Content-Type': 'application/json'},
          signal: ctrl.signal,
          body: JSON.stringify({
            session_id: safeSessionId,
            code: currentDeploySnippetCode,
            filename: fn,
            target_dir: targetDir,
            run_verify: runVerify,
            run_fx_json: runFxJson,
            fx_json_verify2x: fxJsonVerify2x,
            fx_json_optimize: fxJsonOptimize,
            fx_json_fullflight: fxJsonFullFlight,
            run_mcp_cloud: runMcpCloud,
            mcp_pack_msapp: mcpPackMsapp,
            create_backup: createBackup
          })
        });
        const rawBody = await resp.text();
        if (!resp.ok) {
          throw new Error(`HTTP ${resp.status}: ${rawBody.slice(0, 300)}`);
        }
        let res;
        try {
          res = JSON.parse(rawBody);
        } catch (je) {
          throw new Error(`Érvénytelen JSON válasz a szervertől: ${rawBody.slice(0, 300)}`);
        }
        window._lastDeployResult = res;

        if (res.success) {
          const totalElapsed = ((Date.now() - startTime) / 1000).toFixed(1);
          let outHtml = `
            <div class="flex items-center justify-between text-emerald-400 font-bold mb-1">
              <span><i class="fa-solid fa-check-circle mr-1"></i> Fájl sikeresen kiírva!</span>
              <span class="text-[10px] text-slate-400 font-normal">Futásidő: ${totalElapsed} mp</span>
            </div>
            <div class="text-slate-200">Útvonal: <span class="text-amber-300 font-mono font-bold">${escapeHtml(res.deployed_path)}</span> (${res.size_bytes} bájt)</div>
            ${res.backup_path ? `<div class="text-slate-400">Biztonsági mentés: ${escapeHtml(res.backup_path)}</div>` : ''}
          `;
          if (res.verify && res.verify.ran) {
            const vBadge = res.verify.timed_out ?
              `<span class="px-2 py-0.5 rounded-full bg-amber-950 text-amber-300 border border-amber-700/60 font-bold">PRE-FLIGHT IDŐTÚLLÉPÉS</span>` :
              (res.verify.passed ? 
                `<span class="px-2 py-0.5 rounded-full bg-emerald-950 text-emerald-400 border border-emerald-700/60 font-bold">PRE-FLIGHT SIKERES</span>` :
                `<span class="px-2 py-0.5 rounded-full bg-rose-950 text-rose-400 border border-rose-700/60 font-bold">PRE-FLIGHT HIBA</span>`);
            outHtml += `
              <div class="mt-2 pt-2 border-t border-slate-700/60">
                <div class="flex items-center justify-between mb-1">
                  <span class="font-bold text-slate-200">Pre-Flight Ellenőrzés (AST & Test-CanvasFullFlight.ps1):</span>
                  ${vBadge}
                </div>
                <pre class="bg-black/80 border border-slate-700/60 p-2.5 rounded-xl text-[11px] text-slate-100 overflow-x-auto whitespace-pre-wrap leading-relaxed max-h-44">${escapeHtml(res.verify.output || '')}</pre>
              </div>`;
          }

          if (res.fx_json && res.fx_json.ran) {
            const fjBadge = res.fx_json.timed_out ?
              `<span class="px-2 py-0.5 rounded-full bg-amber-950 text-amber-300 border border-amber-700/60 font-bold">INVOKE-FXJSON TIMEOUT</span>` :
              (res.fx_json.passed ?
                `<span class="px-2 py-0.5 rounded-full bg-emerald-950 text-emerald-400 border border-emerald-700/60 font-bold">INVOKE-FXJSON PASSED</span>` :
                `<span class="px-2 py-0.5 rounded-full bg-rose-950 text-rose-400 border border-rose-700/60 font-bold">INVOKE-FXJSON FAILED (Exit ${res.fx_json.exit_code})</span>`);
            outHtml += `
              <div class="mt-2 pt-2 border-t border-slate-700/60">
                <div class="flex items-center justify-between mb-1">
                  <span class="font-bold text-slate-200">Invoke-FxJson.ps1 Execution Output:</span>
                  ${fjBadge}
                </div>
                <pre class="bg-black/80 border border-slate-700/60 p-2.5 rounded-xl text-[11px] text-slate-100 overflow-x-auto whitespace-pre-wrap leading-relaxed max-h-56">${escapeHtml(res.fx_json.output || '')}</pre>
              </div>`;
          }

          if (res.mcp_cloud && res.mcp_cloud.ran) {
            let mBadge = '';
            if (res.mcp_cloud.auth_required) {
              mBadge = `<span class="px-2 py-0.5 rounded-full bg-amber-950 text-amber-300 border border-amber-600/70 font-bold">🔐 HITELESÍTÉS SZÜKSÉGES</span>`;
            } else if (res.mcp_cloud.timed_out) {
              mBadge = `<span class="px-2 py-0.5 rounded-full bg-amber-950 text-amber-300 border border-amber-600/70 font-bold">IDŐTÚLLÉPÉS</span>`;
            } else {
              mBadge = res.mcp_cloud.passed ? 
                `<span class="px-2 py-0.5 rounded-full bg-cyan-950 text-cyan-400 border border-cyan-700/60 font-bold">MCP FELHŐS SIKERES</span>` :
                `<span class="px-2 py-0.5 rounded-full bg-rose-950 text-rose-400 border border-rose-700/60 font-bold">MCP FELHŐS HIBA</span>`;
            }
            const packBadge = res.mcp_cloud.pack_msapp ? 
              (res.mcp_cloud.passed ?
                `<span class="px-2 py-0.5 rounded-full bg-emerald-950 text-emerald-400 border border-emerald-700/60 text-[10px] font-bold ml-1">✓ .MSAPP FRISSÍTVE</span>` :
                `<span class="px-2 py-0.5 rounded-full bg-amber-950 text-amber-400 border border-amber-700/60 text-[10px] font-bold ml-1">CSOMAGOLÁS MEGÁLLÍTVA</span>`) : '';

            let authActionBanner = '';
            if (res.mcp_cloud.auth_required) {
              authActionBanner = `
                <div class="my-2 p-2.5 rounded-xl bg-amber-950/60 border border-amber-500/60 flex flex-wrap items-center justify-between gap-2">
                  <span class="text-amber-200 text-[11px]">A háttérszerviznek egyszeri Microsoft Device Code belépés szükséges.</span>
                  <button type="button" onclick="startMcpDeviceCodeAuth(true)" class="px-3 py-1 rounded-lg bg-amber-500 hover:bg-amber-400 text-slate-950 font-bold text-[11px] cursor-pointer">🔑 Bejelentkezés Indítása & Újrafuttatás</button>
                </div>`;
            }

            outHtml += `
              <div class="mt-2 pt-2 border-t border-slate-700/60">
                <div class="flex items-center justify-between mb-1">
                  <span class="font-bold text-slate-200">Microsoft Canvas MCP Felhős Validáció (PaYaml SchemaV3):</span>
                  <div class="flex items-center">${mBadge}${packBadge}</div>
                </div>
                <div class="text-[11px] text-slate-400 mb-1">Cél: <span class="font-mono text-cyan-300">${escapeHtml(res.mcp_cloud.target || '')}</span></div>
                ${authActionBanner}
                <pre class="bg-black/80 border border-slate-700/60 p-2.5 rounded-xl text-[11px] text-slate-100 overflow-x-auto whitespace-pre-wrap leading-relaxed max-h-56">${escapeHtml(res.mcp_cloud.output || '')}</pre>
              </div>`;
          }

          statusBox.innerHTML = outHtml;

          // Check if Debug AI Loop should trigger (deploy succeeded but verification failed)
          const anyCheckFailed = (res.verify?.ran && !res.verify.passed) ||
                                 (res.fx_json?.ran && !res.fx_json.passed) ||
                                 (res.mcp_cloud?.ran && !res.mcp_cloud.passed && !res.mcp_cloud.auth_required);
          if (debugLoopState.active && anyCheckFailed) {
            debugLoopState.iteration++;
            const errorOutput = _collectDeployErrors(res);
            const errorHash = _simpleHash(errorOutput);
            debugLoopState.history.push({
              iter: debugLoopState.iteration,
              errorSnippet: errorOutput.slice(0, 300),
              codeHash: _simpleHash(currentDeploySnippetCode),
              costUsd: 0
            });

            // Same-error guard
            if (debugLoopState.stopOnSameError && debugLoopState.lastErrorHash === errorHash) {
              _showDebugLoopToast('🔄 Debug Loop: identical error – stopping.', 'error');
              debugLoopState.active = false;
              _updateDebugLoopBadge();
            } else if (debugLoopState.iteration >= debugLoopState.maxIterations) {
              _showDebugLoopToast(`🛑 Debug Loop: max ${debugLoopState.maxIterations} iterations reached.`, 'error');
              debugLoopState.active = false;
              _updateDebugLoopBadge();
            } else {
              debugLoopState.lastErrorHash = errorHash;
              debugLoopState.awaitingAiResponse = true;
              _updateDebugLoopBadge();

              // Auto-send error to AI
              const promptText = _buildDebugLoopPrompt(res, fn, debugLoopState.iteration, debugLoopState.maxIterations);
              closeDeployModal();
              switchV2View('console');
              if (typeof selectConsoleMode === 'function') selectConsoleMode('standard');

              const chosenModel = document.getElementById('deploy-ai-model-select')?.value || 'gemini-4-neon';
              const chosenThinking = document.getElementById('deploy-ai-thinking-select')?.value || 'HIGH';
              const modelSel = document.getElementById('console-model-select');
              if (modelSel) { modelSel.value = chosenModel; syncThinkingOptions('console-model-select', 'console-thinking-select'); }
              const thinkingSel = document.getElementById('console-thinking-select');
              if (thinkingSel) thinkingSel.value = chosenThinking;
              if (typeof updateV2OptionSummary === 'function') updateV2OptionSummary();

              const inp = document.getElementById('console-input-textarea');
              if (inp) {
                inp.value = promptText;
                inp.style.height = 'auto';
                inp.style.height = Math.min(inp.scrollHeight, 280) + 'px';
                setTimeout(() => { sendConsoleMessage(); }, 200);
              }
              return; // Skip normal AI send card – debug loop handles it
            }
          } else if (debugLoopState.active && !anyCheckFailed) {
            debugLoopState.active = false;
            _updateDebugLoopBadge();
            _showDebugLoopToast('✅ All checks passed! Debug Loop not needed.', 'success');
          }

          const sendToAiChecked = !!document.getElementById('deploy-send-to-ai')?.checked;
          const aiCard = document.getElementById('deploy-ai-send-card');
          if (sendToAiChecked && aiCard) {
            updateDeployAiPromptText();
            aiCard.classList.remove('hidden');
            setTimeout(() => aiCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 100);
          }
        } else {
          statusBox.innerHTML = `<div class="text-rose-400 font-bold"><i class="fa-solid fa-triangle-exclamation mr-1"></i> Hiba a mentés során: ${escapeHtml(res.error || 'Ismeretlen hiba')}</div>`;
          const sendToAiChecked = !!document.getElementById('deploy-send-to-ai')?.checked;
          const aiCard = document.getElementById('deploy-ai-send-card');
          if (sendToAiChecked && aiCard) {
            let pText = `A deploy mentés során hiba lépett fel:\n\n` +
              `• Célfájl: ${fn}\n` +
              `• Célmappa: ${targetDir}\n` +
              `• Hibaüzenet: ${res.error || 'Ismeretlen hiba'}\n\n` +
              `Kérlek segíts az elhárításban és a következő lépésben!`;
            const promptArea = document.getElementById('deploy-ai-prompt-textarea');
            if (promptArea) promptArea.value = pText;
            aiCard.classList.remove('hidden');
            setTimeout(() => aiCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' }), 100);
          }
        }
      } catch (err) {
        const msg = err.name === 'AbortError'
          ? (ctrl.signal.reason === 'timeout' ? 'Kliens oldali időtúllépés (180 mp).' : 'A folyamatot a felhasználó megszakította.')
          : err.message;
        statusBox.innerHTML = `<div class="text-rose-400 font-bold"><i class="fa-solid fa-triangle-exclamation mr-1"></i> Hiba: ${escapeHtml(msg)}</div>`;
      } finally {
        clearTimeout(timeoutHandle);
        if (window._deployTimer) {
          clearInterval(window._deployTimer);
          window._deployTimer = null;
        }
        window._deployAbortController = null;
        btn.disabled = false;
        if (saveOnlyBtn) saveOnlyBtn.disabled = false;
        btn.innerHTML = `<i class="fa-solid fa-cloud-arrow-up mr-1"></i><span>Save & Run</span>`;
      }
    }

    function toggleMarkdownPreview(snippetId) {
      const pre = document.getElementById('pre-' + snippetId);
      const prev = document.getElementById('preview-' + snippetId);
      const lbl = document.getElementById('preview-lbl-' + snippetId);
      const icon = document.getElementById('preview-icon-' + snippetId);
      if (!pre || !prev) return;
      if (pre.classList.contains('hidden')) {
        pre.classList.remove('hidden'); prev.classList.add('hidden');
        if (lbl) lbl.textContent = tr('Előnézet','Preview');
        if (icon) icon.className = 'fa-solid fa-eye text-[9px]';
      } else {
        if (!prev.hasChildNodes()) prev.innerHTML = renderMarkdownSafe((window._codeSnippets && window._codeSnippets[snippetId]) || '');
        pre.classList.add('hidden'); prev.classList.remove('hidden');
        if (lbl) lbl.textContent = tr('Nyers kód','Raw code');
        if (icon) icon.className = 'fa-solid fa-code text-[9px]';
      }
    }

    let globalThoughtsVisible = true;
    function toggleGlobalThoughtsVisibility() {
      globalThoughtsVisible = !globalThoughtsVisible;
      const lbl = document.getElementById('console-global-thoughts-label');
      if (lbl) lbl.innerText = globalThoughtsVisible ? tr('Gondolatok: Be', 'Thoughts: On') : tr('Gondolatok: Ki', 'Thoughts: Off');
      document.querySelectorAll('.v2-thought-card').forEach(c => c.style.display = globalThoughtsVisible ? 'block' : 'none');
    }

    function attachSectionCopyButtons(containerEl) {
      if (!containerEl) return;
      const headings = containerEl.querySelectorAll('.v2-markdown h1, .v2-markdown h2, .v2-markdown h3, .v2-markdown h4, .v2-markdown h5, .v2-markdown h6');
      headings.forEach(h => {
        if (!h.querySelector('.v2-sec-chevron')) {
          h.classList.add('v2-heading-collapsible');
          h.dataset.collapsed = 'false';
          const chev = document.createElement('span');
          chev.className = 'v2-sec-chevron';
          chev.title = 'Collapse / expand section';
          chev.innerHTML = '<i class="fa-solid fa-chevron-down"></i>';
          h.insertBefore(chev, h.firstChild);
          h.addEventListener('click', (e) => {
            if (e.target.closest('.section-copy-group')) return;
            toggleMarkdownSection(h);
          });
        }
        if (h.querySelector('.section-copy-group')) return;
        const group = document.createElement('span');
        group.className = 'section-copy-group inline-flex items-center gap-1.5 font-mono text-[10px] font-normal not-italic select-none float-right ml-3';
        group.innerHTML = `
          <button type="button" class="px-2 py-0.5 rounded-full bg-muted hover:opacity-80 txt-sec border brd-soft text-[10px] font-semibold cursor-pointer transition-all flex items-center gap-1" title="Quote this section in chat input"><i class="fa-solid fa-reply text-[9px] text-indigo-500"></i> Ask</button>
          <button type="button" class="px-2 py-0.5 rounded-full bg-muted hover:opacity-80 txt-sec border brd-soft text-[10px] font-semibold cursor-pointer transition-all flex items-center gap-1" title="${tr('Fejezet másolása Markdown formátumban','Copy section as Markdown')}"><i class="fa-regular fa-copy text-[9px] text-amber-500"></i> MD</button>
          <button type="button" class="px-2 py-0.5 rounded-full bg-muted hover:opacity-80 txt-sec border brd-soft text-[10px] font-semibold cursor-pointer transition-all flex items-center gap-1" title="${tr('Fejezet másolása tiszta szövegként','Copy section as plain text')}"><i class="fa-regular fa-file-lines text-[9px] text-teal-500"></i> ${tr('Szöveg','Text')}</button>
        `;
        const btns = group.querySelectorAll('button');
        btns[0].onclick = (e) => { e.stopPropagation(); askFollowUpOnSection(h); };
        btns[1].onclick = (e) => { e.stopPropagation(); copySectionContent(h, 'md', btns[1]); };
        btns[2].onclick = (e) => { e.stopPropagation(); copySectionContent(h, 'text', btns[2]); };
        h.appendChild(group);
      });
    }

    function toggleMarkdownSection(headingEl) {
      if (!headingEl || !headingEl.tagName) return;
      const targetLevel = parseInt(headingEl.tagName.substring(1), 10) || 2;
      const willCollapse = headingEl.dataset.collapsed !== 'true';
      headingEl.dataset.collapsed = willCollapse ? 'true' : 'false';

      let curr = headingEl.nextElementSibling;
      let skipCollapsedSubtreeLevel = null;

      while (curr) {
        const isHeading = curr.tagName && /^H[1-6]$/.test(curr.tagName);
        if (isHeading) {
          const currLevel = parseInt(curr.tagName.substring(1), 10) || 2;
          if (currLevel <= targetLevel) break;

          if (willCollapse) {
            curr.classList.add('v2-sec-hidden');
          } else {
            if (skipCollapsedSubtreeLevel !== null) {
              if (currLevel <= skipCollapsedSubtreeLevel) {
                skipCollapsedSubtreeLevel = null;
              }
            }
            if (skipCollapsedSubtreeLevel === null) {
              curr.classList.remove('v2-sec-hidden');
              if (curr.dataset.collapsed === 'true') {
                skipCollapsedSubtreeLevel = currLevel;
              }
            } else {
              curr.classList.add('v2-sec-hidden');
            }
          }
        } else {
          if (willCollapse) {
            curr.classList.add('v2-sec-hidden');
          } else {
            if (skipCollapsedSubtreeLevel === null) {
              curr.classList.remove('v2-sec-hidden');
            } else {
              curr.classList.add('v2-sec-hidden');
            }
          }
        }
        curr = curr.nextElementSibling;
      }
    }

    function extractSectionContent(headingEl, format) {
      const headingTitle = headingEl.innerText.replace(/Ask\s+MD\s+(Szöveg|Text)/g, '').replace(/MD\s+(Szöveg|Text)/g, '').replace(/(Másolva!|Copied!)/g, '').trim();
      let sectionContent = '';
      const mdContainer = headingEl.closest('.v2-markdown');
      const msgId = mdContainer ? mdContainer.getAttribute('data-msg-id') : null;
      const rawText = (msgId && window._rawAnswers && window._rawAnswers[msgId]) || '';

      if (rawText && format === 'md') {
        const lines = rawText.split('\n');
        let capturing = false, captureLevel = 0, capturedLines = [];
        for (let i = 0; i < lines.length; i++) {
          const line = lines[i], m = line.match(/^(#{1,6})\s+(.*)$/);
          if (m) {
            const lvl = m[1].length, title = m[2].trim();
            if (!capturing) {
              if (title.toLowerCase().includes(headingTitle.toLowerCase()) || headingTitle.toLowerCase().includes(title.toLowerCase())) {
                capturing = true; captureLevel = lvl; capturedLines.push(line);
              }
            } else {
              if (lvl <= captureLevel) break;
              capturedLines.push(line);
            }
          } else if (capturing) capturedLines.push(line);
        }
        if (capturedLines.length > 0) sectionContent = capturedLines.join('\n').trim();
      }

      if (!sectionContent) {
        sectionContent = headingTitle + '\n\n';
        let curr = headingEl.nextElementSibling;
        const level = parseInt(headingEl.tagName.substring(1), 10) || 2;
        while (curr) {
          if (curr.tagName && curr.tagName.match(/^H[1-6]$/)) {
            if ((parseInt(curr.tagName.substring(1), 10) || 2) <= level) break;
          }
          sectionContent += (curr.innerText || '') + '\n\n';
          curr = curr.nextElementSibling;
        }
      }

      if (format === 'text') {
        sectionContent = sectionContent.replace(/```[a-zA-Z]*\n[\s\S]*?\n```/g, m => m.replace(/```[a-zA-Z]*\n?/g, ''))
                                       .replace(/[#*_`>]/g, '').replace(/\[(.*?)\]\(.*?\)/g, '$1').trim();
      }
      return { headingTitle, sectionContent };
    }

    function askFollowUpOnSection(headingEl) {
      const { headingTitle, sectionContent } = extractSectionContent(headingEl, 'md');
      const inp = document.getElementById('console-input-textarea');
      if (!inp) return;
      const snippet = sectionContent.length > 600 ? sectionContent.slice(0, 597) + '...' : sectionContent;
      const quoted = snippet.split('\n').map(l => '> ' + l).join('\n');
      const prefix = inp.value.trim() ? inp.value.trim() + '\n\n' : '';
      inp.value = `${prefix}Regarding "${headingTitle}":\n${quoted}\n\n`;
      if (typeof autoResizeTextarea === 'function') autoResizeTextarea(inp);
      if (typeof onConsoleInputTyping === 'function') onConsoleInputTyping();
      inp.focus();
      inp.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }

    async function copySectionContent(headingEl, format, btnEl) {
      const { sectionContent } = extractSectionContent(headingEl, format);
      await navigator.clipboard.writeText(sectionContent);
      if (btnEl) {
        const origHtml = btnEl.innerHTML;
        btnEl.innerHTML = `<i class="fa-solid fa-check text-teal-500"></i> <span class="text-teal-500 font-bold">${tr('Másolva!','Copied!')}</span>`;
        setTimeout(() => { btnEl.innerHTML = origHtml; }, 1800);
      }
    }

