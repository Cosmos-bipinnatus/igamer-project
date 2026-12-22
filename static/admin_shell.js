(() => {
  const SESSION_KEY_NAME = 'ig_gemini_api_key';
  const HISTORY_PREFIX = 'ig_admin_ai_recent_v1:';
  const HISTORY_KEY = `${HISTORY_PREFIX}${window.IG_ADMIN_USER || 'staff'}`;
  const MAX_HISTORY_THREADS = 5;
  const MAX_MSGS_PER_THREAD = 10;

  // Keep CSS var --ig-topbar-h synced to live sticky Top Bar height (prevents docked AI overlap)
  const topbarEl = document.getElementById('header');
  function syncTopbarHeight() {
    if (!topbarEl) return;
    const h = Math.ceil(topbarEl.getBoundingClientRect().height);
    if (h > 0) document.documentElement.style.setProperty('--ig-topbar-h', `${h}px`);
  }
  syncTopbarHeight();
  if (topbarEl && typeof ResizeObserver !== 'undefined') {
    new ResizeObserver(syncTopbarHeight).observe(topbarEl);
  }
  window.addEventListener('resize', syncTopbarHeight);

  // Logout cleanup: wipe API key + all recent chat caches in sessionStorage
  const logoutForm = document.getElementById('logout-form');
  if (logoutForm) {
    logoutForm.addEventListener('submit', () => {
      try {
        sessionStorage.removeItem(SESSION_KEY_NAME);
        const toRemove = [];
        for (let i = 0; i < sessionStorage.length; i += 1) {
          const k = sessionStorage.key(i);
          if (k && k.startsWith(HISTORY_PREFIX)) toRemove.push(k);
        }
        toRemove.forEach((k) => sessionStorage.removeItem(k));
      } catch (e) {}
    });
  }

  // Inline ModelAdmin dropdown filter navigation (Game / UIEvent / Feedback)
  document.querySelectorAll('.ig-filter-select').forEach((sel) => {
    sel.addEventListener('change', () => {
      const qs = sel.value || '';
      if (qs.startsWith('?')) {
        window.location.assign(window.location.pathname + qs);
      }
    });
  });

  function getCookie(name) {
    const match = document.cookie.match(new RegExp('(?:^|; )' + name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '=([^;]*)'));
    return match ? decodeURIComponent(match[1]) : '';
  }

  function isSafeRelativeUrl(url) {
    return typeof url === 'string' && url.startsWith('/') && !url.startsWith('//') && !/[\\\x00]/.test(url);
  }

  // Pure-DOM Safe Allowlisted Markdown Renderer (Zero innerHTML)
  function normalizeLatexToUnicode(text) {
    if (typeof text !== 'string') return '';
    return text
      .replace(/\$\\rightarrow\$/g, '→')
      .replace(/\\rightarrow/g, '→')
      .replace(/\$\\leftarrow\$/g, '←')
      .replace(/\\leftarrow/g, '←')
      .replace(/\$\\leftrightarrow\$/g, '↔')
      .replace(/\\leftrightarrow/g, '↔')
      .replace(/\$\\ge(?:q)?\$/g, '≥')
      .replace(/\\ge(?:q)?\b/g, '≥')
      .replace(/\$\\le(?:q)?\$/g, '≤')
      .replace(/\\le(?:q)?\b/g, '≤')
      .replace(/\$\\times\$/g, '×')
      .replace(/\\times\b/g, '×')
      .replace(/\$\\approx\$/g, '≈')
      .replace(/\\approx\b/g, '≈')
      .replace(/\$\\neq\$/g, '≠')
      .replace(/\\neq\b/g, '≠');
  }

  function appendInlineMarkdown(parent, rawLine) {
    const text = normalizeLatexToUnicode(rawLine);
    const tokenRe = /(`[^`\n]+`|\*\*[^*\n]+\*\*)/g;
    let lastIndex = 0;
    let match;
    while ((match = tokenRe.exec(text)) !== null) {
      if (match.index > lastIndex) {
        parent.appendChild(document.createTextNode(text.slice(lastIndex, match.index)));
      }
      const tok = match[0];
      if (tok.startsWith('`') && tok.endsWith('`') && tok.length >= 2) {
        const code = document.createElement('code');
        code.className = 'ig-md-code';
        code.textContent = tok.slice(1, -1);
        parent.appendChild(code);
      } else if (tok.startsWith('**') && tok.endsWith('**') && tok.length >= 4) {
        const strong = document.createElement('strong');
        strong.textContent = tok.slice(2, -2);
        parent.appendChild(strong);
      } else {
        parent.appendChild(document.createTextNode(tok));
      }
      lastIndex = tokenRe.lastIndex;
    }
    if (lastIndex < text.length) {
      parent.appendChild(document.createTextNode(text.slice(lastIndex)));
    }
  }

  function renderSafeMarkdown(container, rawText) {
    container.replaceChildren();
    const lines = normalizeLatexToUnicode(rawText || '').replace(/\r\n/g, '\n').split('\n');
    let activeList = null;
    let activeListTag = '';

    function closeList() {
      activeList = null;
      activeListTag = '';
    }

    lines.forEach((rawLine) => {
      const trimmed = rawLine.trim();
      if (!trimmed) {
        closeList();
        return;
      }

      const headingMatch = trimmed.match(/^#{1,4}\s+(.+)$/);
      if (headingMatch) {
        closeList();
        const h = document.createElement('div');
        h.className = 'ig-md-heading';
        appendInlineMarkdown(h, headingMatch[1]);
        container.appendChild(h);
        return;
      }

      const ulMatch = trimmed.match(/^[-*•]\s+(.+)$/);
      if (ulMatch) {
        if (activeListTag !== 'ul') {
          activeList = document.createElement('ul');
          activeList.className = 'ig-md-list';
          container.appendChild(activeList);
          activeListTag = 'ul';
        }
        const li = document.createElement('li');
        appendInlineMarkdown(li, ulMatch[1]);
        activeList.appendChild(li);
        return;
      }

      const olMatch = trimmed.match(/^\d+\.\s+(.+)$/);
      if (olMatch) {
        if (activeListTag !== 'ol') {
          activeList = document.createElement('ol');
          activeList.className = 'ig-md-list';
          container.appendChild(activeList);
          activeListTag = 'ol';
        }
        const li = document.createElement('li');
        appendInlineMarkdown(li, olMatch[1]);
        activeList.appendChild(li);
        return;
      }

      closeList();
      const p = document.createElement('p');
      p.className = 'ig-md-p';
      appendInlineMarkdown(p, trimmed);
      container.appendChild(p);
    });
  }

  // Unified Floating AI Assistant
  const fab = document.getElementById('igAiFab');
  const fabDot = document.getElementById('igAiFabDot');
  const widget = document.getElementById('igAiWidget');
  if (!fab || !widget) return;

  const contextBadge = document.getElementById('igAiContextBadge');
  const modeBadge = document.getElementById('igAiModeBadge');
  const navOnlyNote = document.getElementById('igAiNavOnlyNote');
  const quickPromptsEl = document.getElementById('igAiQuickPrompts');
  const msgContainer = document.getElementById('igAiMessages');
  const form = document.getElementById('igAiForm');
  const input = document.getElementById('igAiInput');
  const sendBtn = document.getElementById('igAiSendBtn');
  const stopBtn = document.getElementById('igAiStopBtn');

  const newChatBtn = document.getElementById('igAiNewChatBtn');
  const modalBackdrop = document.getElementById('igAiModalBackdrop');
  const historyBtn = document.getElementById('igAiHistoryBtn');
  const historyCount = document.getElementById('igAiHistoryCount');
  const historyPanel = document.getElementById('igAiHistoryPanel');
  const historyCloseBtn = document.getElementById('igAiHistoryCloseBtn');
  const historyList = document.getElementById('igAiHistoryList');
  const clearHistoryBtn = document.getElementById('igAiClearHistoryBtn');

  const settingsBtn = document.getElementById('igAiSettingsBtn');
  const settingsPanel = document.getElementById('igAiSettingsPanel');
  const settingsCloseBtn = document.getElementById('igAiSettingsCloseBtn');
  const expandBtn = document.getElementById('igAiExpandBtn');
  const closeBtn = document.getElementById('igAiCloseBtn');

  const keyInput = document.getElementById('igGeminiKeyInput');
  const toggleVisBtn = document.getElementById('igToggleKeyVisBtn');
  const clearKeyBtn = document.getElementById('igClearKeyBtn');
  const persistChk = document.getElementById('igPersistKeySession');
  const forceLocalChk = document.getElementById('igForceLocalMode');

  const aiConfigEl = document.getElementById('ig-admin-ai-config');
  const aiConfig = aiConfigEl ? JSON.parse(aiConfigEl.textContent) : { server_key_configured: false };
  const perms = window.IG_ADMIN_PERMS || {};

  const VIEW_PROMPTS = {
    daily: ['哪一天的測試事件最多？', '分析每日事件與工作階段趨勢'],
    funnel: ['哪一個轉換關卡流失最嚴重？', '分級確認彈窗有沒有造成流失？'],
    types: ['最常觸發的事件類型是什麼？', '表單驗證失敗佔比正常嗎？'],
    pages: ['三個主要頁面的互動分布如何？', '哪一頁操作密度最高？'],
    duration: ['平均停留與中位數落差大嗎？', '哪個頁面停留最久？可能代表什麼？'],
    feedback: ['各頁面的按讚率分布如何？', '我想看詳細倒讚文字意見'],
    snap_games: ['哪一款遊戲最受歡迎？', '目前有哪些遊戲僅供預覽？'],
    snap_events: ['近期樣本中出現哪些高頻操作？', '有沒有表單驗證失敗樣本？'],
    snap_feedback: ['整理目前文字回饋的主要痛點', '倒讚集中在哪些頁面？'],
  };

  let activeAbort = null;
  let activeThreadId = null;

  function isDashboardPage() {
    return Boolean(window.IG_IS_DASHBOARD && typeof window.igGetDashboardContext === 'function');
  }

  function getDashCtx() {
    return isDashboardPage() ? window.igGetDashboardContext() : null;
  }

  // Recent 5 Conversations Store (sessionStorage, per-user, cleared on logout)
  function loadThreads() {
    try {
      const raw = sessionStorage.getItem(HISTORY_KEY);
      if (!raw) return [];
      const parsed = JSON.parse(raw);
      return Array.isArray(parsed) ? parsed.slice(0, MAX_HISTORY_THREADS) : [];
    } catch (e) {
      return [];
    }
  }

  function saveThreads(threads) {
    try {
      sessionStorage.setItem(HISTORY_KEY, JSON.stringify(threads.slice(0, MAX_HISTORY_THREADS)));
    } catch (e) {}
    updateHistoryBadge(threads);
  }

  function updateHistoryBadge(threadsArg) {
    const threads = threadsArg || loadThreads();
    if (!historyCount) return;
    if (threads.length > 0) {
      historyCount.textContent = String(threads.length);
      historyCount.hidden = false;
    } else {
      historyCount.hidden = true;
    }
  }

  function ensureActiveThread(firstPrompt, routeKind, ctxKey, ctxLabel) {
    const threads = loadThreads();
    let thread = activeThreadId ? threads.find((t) => t.id === activeThreadId) : null;
    if (!thread) {
      activeThreadId = `t_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      thread = {
        id: activeThreadId,
        title: (firstPrompt || '新對話').trim().slice(0, 32),
        routeKind,
        contextKey: ctxKey || 'nav',
        contextLabel: ctxLabel || '站內導覽',
        updatedAt: new Date().toISOString(),
        messages: [],
      };
      threads.unshift(thread);
    } else {
      thread.updatedAt = new Date().toISOString();
      const idx = threads.indexOf(thread);
      if (idx > 0) {
        threads.splice(idx, 1);
        threads.unshift(thread);
      }
    }
    saveThreads(threads);
    return thread;
  }

  function appendMessageToThread(threadId, entry) {
    const threads = loadThreads();
    const thread = threads.find((t) => t.id === threadId);
    if (!thread) return;
    thread.messages = Array.isArray(thread.messages) ? thread.messages : [];
    thread.messages.push(entry);
    if (thread.messages.length > MAX_MSGS_PER_THREAD) {
      thread.messages = thread.messages.slice(-MAX_MSGS_PER_THREAD);
    }
    thread.updatedAt = new Date().toISOString();
    saveThreads(threads);
    if (historyPanel && !historyPanel.hidden) renderHistoryList();
  }

  function getHistoryForActiveContext(expectedContextKey) {
    if (!activeThreadId || !expectedContextKey) return [];
    const thread = loadThreads().find((t) => t.id === activeThreadId);
    if (!thread || thread.contextKey !== expectedContextKey) return [];
    const out = [];
    (thread.messages || []).forEach((m) => {
      if ((m.role === 'user' || m.role === 'assistant') && typeof m.text === 'string' && m.text.trim()) {
        out.push({ role: m.role, text: m.text.trim().slice(0, 1000) });
      }
    });
    return out.slice(-4);
  }

  function formatRelativeTime(iso) {
    try {
      const dt = new Date(iso);
      const hh = String(dt.getHours()).padStart(2, '0');
      const mm = String(dt.getMinutes()).padStart(2, '0');
      return `${hh}:${mm}`;
    } catch (e) {
      return '';
    }
  }

  function renderHistoryList() {
    if (!historyList) return;
    historyList.replaceChildren();
    const threads = loadThreads();
    updateHistoryBadge(threads);
    if (!threads.length) {
      const empty = document.createElement('div');
      empty.className = 'ig-ai-history-empty';
      empty.textContent = '尚無對話紀錄，發問後會自動保留最近 5 筆。';
      historyList.appendChild(empty);
      return;
    }
    threads.forEach((t) => {
      const row = document.createElement('div');
      row.className = `ig-ai-history-item${t.id === activeThreadId ? ' active' : ''}`;

      const loadBtn = document.createElement('button');
      loadBtn.type = 'button';
      loadBtn.className = 'ig-ai-history-load';
      const titleEl = document.createElement('strong');
      titleEl.textContent = t.title || '未命名對話';
      const metaEl = document.createElement('small');
      metaEl.textContent = `${t.contextLabel || '站內導覽'} · ${formatRelativeTime(t.updatedAt)} · ${(t.messages || []).length} 則`;
      loadBtn.appendChild(titleEl);
      loadBtn.appendChild(metaEl);
      loadBtn.addEventListener('click', () => {
        replayThread(t.id);
        closeSubModals({ restoreFocus: false });
        if (input) input.focus();
      });

      const delBtn = document.createElement('button');
      delBtn.type = 'button';
      delBtn.className = 'ig-ai-history-del';
      delBtn.setAttribute('aria-label', '刪除此筆對話');
      delBtn.textContent = '×';
      delBtn.addEventListener('click', (e) => {
        e.stopPropagation();
        const next = loadThreads().filter((item) => item.id !== t.id);
        saveThreads(next);
        if (activeThreadId === t.id) {
          startNewChat();
        }
        renderHistoryList();
      });

      row.appendChild(loadBtn);
      row.appendChild(delBtn);
      historyList.appendChild(row);
    });
  }

  function createShapeSkeleton(skeletonType) {
    const box = document.createElement('div');
    box.className = 'ig-skel-box';

    if (skeletonType === 'kpi_grid') {
      const grid = document.createElement('div');
      grid.className = 'ig-skel-grid';
      for (let i = 0; i < 3; i += 1) {
        const bar = document.createElement('div');
        bar.className = 'ig-skel';
        bar.style.height = '44px';
        grid.appendChild(bar);
      }
      box.appendChild(grid);
      return box;
    }

    if (skeletonType === 'chart_preview') {
      const head = document.createElement('div');
      head.className = 'ig-skel';
      head.style.height = '14px';
      head.style.width = '55%';
      const bars = document.createElement('div');
      bars.className = 'ig-skel-bars';
      ['45%', '82%', '64%', '92%', '52%'].forEach((h) => {
        const b = document.createElement('div');
        b.className = 'ig-skel';
        b.style.height = h;
        bars.appendChild(b);
      });
      box.appendChild(head);
      box.appendChild(bars);
      return box;
    }

    if (skeletonType === 'feedback_list') {
      for (let i = 0; i < 3; i += 1) {
        const row = document.createElement('div');
        row.className = 'ig-skel';
        row.style.height = '24px';
        row.style.width = i === 2 ? '72%' : '100%';
        box.appendChild(row);
      }
      return box;
    }

    if (skeletonType === 'nav_actions') {
      const row = document.createElement('div');
      row.className = 'ig-skel-pills';
      ['140px', '110px'].forEach((w) => {
        const pill = document.createElement('div');
        pill.className = 'ig-skel';
        pill.style.height = '30px';
        pill.style.width = w;
        pill.style.borderRadius = '999px';
        row.appendChild(pill);
      });
      box.appendChild(row);
      return box;
    }

    ['85%', '100%', '62%'].forEach((w) => {
      const line = document.createElement('div');
      line.className = 'ig-skel';
      line.style.height = '13px';
      line.style.width = w;
      box.appendChild(line);
    });
    return box;
  }

  function renderEvidenceCard(card) {
    const wrap = document.createElement('div');
    wrap.className = 'ig-evidence-card';
    const h4 = document.createElement('h4');
    h4.textContent = card.title || '查詢摘要';
    wrap.appendChild(h4);

    if (card.subtitle) {
      const sub = document.createElement('p');
      sub.className = 'ig-evidence-sub';
      sub.textContent = card.subtitle;
      wrap.appendChild(sub);
    }

    if (card.kind === 'chart_preview') {
      if (card.empty) {
        const p = document.createElement('p');
        p.className = 'ig-evidence-sub';
        p.textContent = '目前篩選範圍尚無數據列。';
        wrap.appendChild(p);
      } else if (Array.isArray(card.rows) && card.rows.length) {
        const ul = document.createElement('ul');
        ul.className = 'ig-evidence-list';
        card.rows.forEach((r) => {
          const li = document.createElement('li');
          if ('likes' in r) {
            li.textContent = `${r.label}：👍 ${r.likes} / 👎 ${r.dislikes}（按讚率 ${r.like_rate}）`;
          } else if ('median' in r) {
            li.textContent = `${r.label}：平均 ${r.value}s｜中位數 ${r.median}s（${r.count} 筆）`;
          } else if ('sessions' in r) {
            li.textContent = `${r.label}：${r.value} 筆（${r.sessions} 階段）`;
          } else {
            li.textContent = `${r.label}：${r.value}${r.share ? ` (${r.share})` : ''}`;
          }
          ul.appendChild(li);
        });
        wrap.appendChild(ul);
      }
      if (card.note) {
        const note = document.createElement('p');
        note.className = 'ig-evidence-sub';
        note.textContent = card.note;
        wrap.appendChild(note);
      }
      return wrap;
    }

    if (card.kind === 'kpi_grid') {
      if (Array.isArray(card.metrics)) {
        const row = document.createElement('div');
        row.className = 'ig-evidence-sub';
        row.textContent = card.metrics.map((m) => `${m.label} ${m.value}`).join(' · ');
        wrap.appendChild(row);
      }
      if (Array.isArray(card.items)) {
        const ul = document.createElement('ul');
        ul.className = 'ig-evidence-list';
        card.items.forEach((it) => {
          const li = document.createElement('li');
          li.textContent = `${it.title} — ${it.meta}`;
          ul.appendChild(li);
        });
        wrap.appendChild(ul);
      }
      return wrap;
    }

    if (card.kind === 'feedback_list' && Array.isArray(card.items)) {
      const ul = document.createElement('ul');
      ul.className = 'ig-evidence-list';
      card.items.forEach((it) => {
        const li = document.createElement('li');
        const icon = it.rating === 'like' ? '👍' : '👎';
        li.textContent = `[${it.page_label} ${icon}] ${it.comment}`;
        ul.appendChild(li);
      });
      wrap.appendChild(ul);
      return wrap;
    }

    if (card.kind === 'text_report' && Array.isArray(card.items)) {
      const ul = document.createElement('ul');
      ul.className = 'ig-evidence-list';
      card.items.forEach((txt) => {
        const li = document.createElement('li');
        li.textContent = txt;
        ul.appendChild(li);
      });
      wrap.appendChild(ul);
    }

    return wrap;
  }

  function renderActionButtons(actionsContainer, actions) {
    if (!Array.isArray(actions)) return;
    actions.forEach((act) => {
      if (!act) return;
      if (act.kind === 'switch_view' && act.target_view_id && isDashboardPage()) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'ig-action-pill';
        btn.textContent = `📌 ${act.label}`;
        btn.addEventListener('click', () => {
          window.igSwitchDashboardView(act.target_view_id);
          if (act.followup_question) {
            input.value = act.followup_question;
            submitQuestion(act.followup_question, 'analyze');
          }
        });
        actionsContainer.appendChild(btn);
      } else if (act.kind === 'navigate' && isSafeRelativeUrl(act.url)) {
        const a = document.createElement('a');
        a.className = 'ig-action-pill';
        a.href = act.url;
        a.textContent = `↗ ${act.label || act.url}`;
        if (act.url === '/') {
          a.target = '_blank';
          a.rel = 'noopener noreferrer';
        } else if (isDashboardPage()) {
          try {
            const targetUrl = new URL(act.url, window.location.origin);
            if (targetUrl.pathname === '/admin/dashboard/') {
              const cur = getDashCtx();
              const tgtPhase = targetUrl.searchParams.get('phase') || 'all';
              const tgtRange = targetUrl.searchParams.get('range') || 'all';
              if (cur && tgtPhase === cur.phase && tgtRange === cur.timeRange) {
                const tgtView = targetUrl.searchParams.get('view') || 'daily';
                a.addEventListener('click', (ev) => {
                  ev.preventDefault();
                  window.igSwitchDashboardView(tgtView);
                });
              }
            }
          } catch (e) {}
        }
        actionsContainer.appendChild(a);
      }
    });
  }

  function replayThread(threadId) {
    const thread = loadThreads().find((t) => t.id === threadId);
    if (!thread || !msgContainer) return;
    if (activeAbort) {
      activeAbort.abort();
      activeAbort = null;
    }
    activeThreadId = thread.id;
    msgContainer.replaceChildren();
    (thread.messages || []).forEach((m) => {
      if (m.role === 'user') {
        const u = document.createElement('div');
        u.className = 'ig-msg-user';
        u.textContent = m.text || '';
        msgContainer.appendChild(u);
      } else {
        const card = document.createElement('div');
        card.className = 'ig-msg-ai';
        const meta = document.createElement('div');
        meta.className = 'ig-ai-meta-bar';
        const tag = document.createElement('span');
        tag.textContent = m.meta || thread.contextLabel || '歷史對話';
        meta.appendChild(tag);
        card.appendChild(meta);

        if (Array.isArray(m.cards) && m.cards.length) {
          m.cards.forEach((c) => card.appendChild(renderEvidenceCard(c)));
        }
        if (m.text) {
          const body = document.createElement('div');
          body.className = 'ig-md-body';
          renderSafeMarkdown(body, m.text);
          card.appendChild(body);
        }
        if (Array.isArray(m.actions) && m.actions.length) {
          const row = document.createElement('div');
          row.className = 'ig-ai-actions';
          renderActionButtons(row, m.actions);
          card.appendChild(row);
        }
        msgContainer.appendChild(card);
      }
    });
    msgContainer.scrollTop = msgContainer.scrollHeight;
  }

  function startNewChat({ focusInput = true } = {}) {
    if (activeAbort) {
      activeAbort.abort();
      activeAbort = null;
    }
    activeThreadId = null;
    if (msgContainer) msgContainer.replaceChildren();
    if (input) {
      input.value = '';
      if (focusInput) input.focus();
    }
  }

  // Single-Input Auto-Router (Decision 2B)
  function detectRoute(rawText, forcedKind) {
    if (forcedKind === 'nav' || forcedKind === 'analyze') return forcedKind;
    if (!isDashboardPage()) return 'nav';
    const q = (rawText || '').trim();
    const lower = q.toLowerCase();
    if (lower.startsWith('/go ') || lower.startsWith('/nav ')) return 'nav';

    const navVerbs = /(?:^|\s)(前往|跳轉|跳到|帶我去|打開|開啟|切換到|進入)/;
    const analysisHints = /(為什麼|統計|趨勢|多少|比例|流失|痛點|整理|比較|哪一|排行|正常嗎|落差|分布|最受歡迎|最常|建議|異常|樣本|分析一下|幫我分析|進行分析)/;
    const crudTargets = /(遊戲管理|遊戲清單|新增遊戲|編輯遊戲|會員檔案|會員管理|帳號管理|員工權限|行為事件|文字回饋|原始紀錄|稽核|營運分析|前台首頁|玩家前台)/;

    if (navVerbs.test(q) && !analysisHints.test(q)) return 'nav';
    if (crudTargets.test(q) && !analysisHints.test(q)) return 'nav';
    return 'analyze';
  }

  // Context badge & quick chips
  function refreshContextUI() {
    const dash = getDashCtx();
    if (dash) {
      const phaseName = dash.phase === 'peer_test' ? '同儕測試' : dash.phase === 'self_test' ? '功能驗證' : '全部階段';
      contextBadge.textContent = `📊 ${dash.viewLabel}｜${phaseName}`;
      navOnlyNote.hidden = true;
      input.placeholder = '輸入分析問題或「前往遊戲管理」…（Ctrl+K）';
    } else {
      contextBadge.textContent = '🧭 站內導覽模式';
      navOnlyNote.hidden = false;
      input.placeholder = '輸入想去的頁面或遊戲名稱…（Ctrl+K）';
    }

    quickPromptsEl.replaceChildren();
    const chips = [];
    if (dash) {
      const prompts = VIEW_PROMPTS[dash.viewId] || ['分析目前畫面數據重點'];
      prompts.slice(0, 2).forEach((p) => chips.push({ label: p, query: p, kind: 'analyze' }));
      if (perms.view_game) chips.push({ label: '↗ 遊戲管理', query: '前往遊戲管理', kind: 'nav' });
    } else {
      chips.push({ label: '📊 營運分析', query: '轉換漏斗分析', kind: 'nav' });
      if (perms.view_game) chips.push({ label: '🕹️ 遊戲管理', query: '新增或編輯遊戲', kind: 'nav' });
      if (perms.view_uievent) chips.push({ label: '🧾 行為事件', query: '行為事件唯讀紀錄', kind: 'nav' });
      if (perms.view_feedback) chips.push({ label: '👎 同儕倒讚', query: '查看同儕測試倒讚回饋', kind: 'nav' });
    }

    chips.forEach((c) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ig-prompt-chip';
      btn.setAttribute('data-chip-kind', c.kind);
      btn.textContent = c.label;
      btn.addEventListener('click', () => {
        input.value = c.query;
        submitQuestion(c.query, c.kind);
      });
      quickPromptsEl.appendChild(btn);
    });
  }

  // API Key / Mode Management
  function refreshModeBadge() {
    if (!modeBadge || !fabDot) return;
    if (forceLocalChk && forceLocalChk.checked) {
      modeBadge.className = 'ig-badge ig-badge--slate';
      modeBadge.textContent = '🧭 離線規則模式';
      fabDot.dataset.mode = 'local';
      return;
    }
    const hasPersonalKey = Boolean(keyInput && keyInput.value.trim());
    if (hasPersonalKey) {
      modeBadge.className = 'ig-badge ig-badge--green';
      modeBadge.textContent = '✨ 個人 Key 就緒';
      fabDot.dataset.mode = 'ai';
    } else if (aiConfig.server_key_configured) {
      modeBadge.className = 'ig-badge ig-badge--green';
      modeBadge.textContent = '✨ 伺服器 Gemini 就緒';
      fabDot.dataset.mode = 'ai';
    } else {
      modeBadge.className = 'ig-badge ig-badge--slate';
      modeBadge.textContent = '🧭 離線規則模式';
      fabDot.dataset.mode = 'local';
    }
  }

  if (keyInput) {
    try {
      const storedKey = sessionStorage.getItem(SESSION_KEY_NAME);
      if (storedKey) {
        keyInput.value = storedKey;
        if (persistChk) persistChk.checked = true;
      }
    } catch (e) {}

    keyInput.addEventListener('input', () => {
      refreshModeBadge();
      if (persistChk && persistChk.checked) {
        try {
          if (keyInput.value.trim()) sessionStorage.setItem(SESSION_KEY_NAME, keyInput.value.trim());
          else sessionStorage.removeItem(SESSION_KEY_NAME);
        } catch (e) {}
      }
    });
  }
  if (persistChk && keyInput) {
    persistChk.addEventListener('change', () => {
      try {
        if (persistChk.checked && keyInput.value.trim()) sessionStorage.setItem(SESSION_KEY_NAME, keyInput.value.trim());
        else sessionStorage.removeItem(SESSION_KEY_NAME);
      } catch (e) {}
    });
  }
  if (toggleVisBtn && keyInput) {
    toggleVisBtn.addEventListener('click', () => {
      keyInput.type = keyInput.type === 'password' ? 'text' : 'password';
    });
  }
  if (clearKeyBtn && keyInput) {
    clearKeyBtn.addEventListener('click', () => {
      keyInput.value = '';
      if (persistChk) persistChk.checked = false;
      try {
        sessionStorage.removeItem(SESSION_KEY_NAME);
      } catch (e) {}
      refreshModeBadge();
    });
  }
  if (forceLocalChk) forceLocalChk.addEventListener('change', refreshModeBadge);

  function setBusy(busy) {
    sendBtn.disabled = busy;
    stopBtn.hidden = !busy;
  }

  async function runNavRequest(question, aiCard, statusText, dot, toolSlots, textBody, actionsRow, initialSkeleton, threadId) {
    const cleanQuery = question.replace(/^\/(?:go|nav)\s+/i, '').trim() || question;
    statusText.textContent = `正在搜尋「${cleanQuery.slice(0, 24)}」的站內入口…`;
    const navSkel = createShapeSkeleton('nav_actions');
    initialSkeleton.replaceWith(navSkel);

    const controller = new AbortController();
    activeAbort = controller;
    setBusy(true);

    try {
      const resp = await fetch(window.IG_AGENT_NAV_URL || '/admin/api/agent/nav/', {
        method: 'POST',
        credentials: 'same-origin',
        signal: controller.signal,
        headers: {
          'Content-Type': 'application/json',
          'X-CSRFToken': getCookie('csrftoken'),
        },
        body: JSON.stringify({ query: cleanQuery }),
      });
      const data = await resp.json();
      navSkel.remove();
      if (!resp.ok || !data.ok) {
        dot.style.animation = 'none';
        dot.style.background = '#ef4444';
        statusText.textContent = '導覽查詢失敗';
        const errBox = document.createElement('div');
        errBox.className = 'ig-ai-error-box';
        errBox.textContent = data.error || '無法完成導覽查詢，請稍後再試。';
        aiCard.appendChild(errBox);
        return;
      }

      dot.style.animation = 'none';
      dot.style.background = '#10b981';
      statusText.textContent = '站內導覽結果';
      const replyText = data.text || '以下為建議前往的站內入口：';
      textBody.hidden = false;
      renderSafeMarkdown(textBody, replyText);

      const actions = Array.isArray(data.actions) ? data.actions : [];
      if (actions.length) {
        renderActionButtons(actionsRow, actions);
      } else {
        const empty = document.createElement('p');
        empty.className = 'ig-evidence-sub';
        empty.textContent = '找不到對應頁面，請換個關鍵字試試。';
        toolSlots.appendChild(empty);
      }

      appendMessageToThread(threadId, {
        role: 'assistant',
        meta: '🧭 站內導覽',
        text: replyText,
        actions,
      });
    } catch (err) {
      navSkel.remove();
      if (err && err.name === 'AbortError') {
        dot.style.animation = 'none';
        dot.style.background = '#f59e0b';
        statusText.textContent = '已停止查詢';
      } else {
        dot.style.animation = 'none';
        dot.style.background = '#ef4444';
        statusText.textContent = '連線異常';
        const errBox = document.createElement('div');
        errBox.className = 'ig-ai-error-box';
        errBox.textContent = '網路異常，無法完成導覽查詢。';
        aiCard.appendChild(errBox);
      }
    } finally {
      if (activeAbort === controller) {
        activeAbort = null;
        setBusy(false);
      }
      msgContainer.scrollTop = msgContainer.scrollHeight;
    }
  }

  async function runAnalyzeRequest(question, dashCtx, forceLocalArg, aiCard, statusText, dot, timeline, toolSlots, textBody, actionsRow, initialSkeleton, threadId) {
    const forceLocal = Boolean(forceLocalArg || (forceLocalChk && forceLocalChk.checked));
    const history = getHistoryForActiveContext(dashCtx.contextKey);

    const controller = new AbortController();
    activeAbort = controller;
    setBusy(true);

    const callSlotMap = {};
    const stepItemMap = {};
    const savedCards = [];
    const savedActions = [];
    let fullText = '';
    let initialCleared = false;
    let receivedTerminal = false;

    function clearInitialSkeleton() {
      if (!initialCleared) {
        initialSkeleton.remove();
        initialCleared = true;
      }
    }

    function handleSseEvent(evName, payload) {
      if (evName === 'status') {
        statusText.textContent = payload.message || '正在分析…';
      } else if (evName === 'tool_start') {
        clearInitialSkeleton();
        timeline.hidden = false;
        const step = document.createElement('div');
        step.className = 'ig-step-item running';
        step.textContent = `◉ Tool Using：${payload.title || payload.tool}`;
        timeline.appendChild(step);
        stepItemMap[payload.call_id] = step;

        const skel = createShapeSkeleton(payload.skeleton || 'text_report');
        toolSlots.appendChild(skel);
        callSlotMap[payload.call_id] = skel;
      } else if (evName === 'tool_result') {
        clearInitialSkeleton();
        const step = stepItemMap[payload.call_id];
        if (step) {
          step.className = 'ig-step-item done';
          step.textContent = step.textContent.replace(/^◉/, '✓');
        }
        const slot = callSlotMap[payload.call_id];
        if (payload.card && payload.card.kind !== 'nav_actions') {
          savedCards.push(payload.card);
          const realCard = renderEvidenceCard(payload.card);
          if (slot && slot.parentNode) slot.replaceWith(realCard);
          else toolSlots.appendChild(realCard);
        } else if (slot) {
          slot.remove();
        }
        if (Array.isArray(payload.actions) && payload.actions.length) {
          savedActions.push(...payload.actions);
          renderActionButtons(actionsRow, payload.actions);
        }
      } else if (evName === 'text_start') {
        clearInitialSkeleton();
        if (textBody.hidden) {
          textBody.hidden = false;
          if (!fullText) {
            const textSkel = createShapeSkeleton('text_report');
            textSkel.classList.add('ig-text-pending-skel');
            textBody.appendChild(textSkel);
          }
        }
      } else if (evName === 'delta') {
        clearInitialSkeleton();
        textBody.hidden = false;
        fullText += payload.text || '';
        renderSafeMarkdown(textBody, fullText);
      } else if (evName === 'error') {
        receivedTerminal = true;
        clearInitialSkeleton();
        dot.style.animation = 'none';
        dot.style.background = '#ef4444';
        statusText.textContent = '分析中斷';
        const errBox = document.createElement('div');
        errBox.className = 'ig-ai-error-box';
        const errMsg = document.createElement('span');
        errMsg.textContent = payload.message || '發生未知錯誤';
        errBox.appendChild(errMsg);
        if (payload.can_fallback_local) {
          const retryBtn = document.createElement('button');
          retryBtn.type = 'button';
          retryBtn.className = 'ig-mini-btn';
          retryBtn.textContent = '🧭 改用離線規則模式重試';
          retryBtn.addEventListener('click', () => {
            submitQuestion(question, 'analyze', true);
          });
          errBox.appendChild(retryBtn);
        }
        aiCard.appendChild(errBox);
      } else if (evName === 'done') {
        receivedTerminal = true;
        clearInitialSkeleton();
        dot.style.animation = 'none';
        dot.style.background = '#10b981';
        const modeTag = payload.mode === 'gemini' ? 'Gemini AI' : '離線規則模式';
        statusText.textContent = `完成 · ${modeTag} (${payload.elapsed_ms || 0} ms)`;

        appendMessageToThread(threadId, {
          role: 'assistant',
          meta: `${dashCtx.viewLabel} · ${modeTag}`,
          text: fullText,
          cards: savedCards,
          actions: savedActions,
        });
      }
      msgContainer.scrollTop = msgContainer.scrollHeight;
    }

    try {
      const headers = {
        'Content-Type': 'application/json',
        'Accept': 'text/event-stream',
        'X-CSRFToken': getCookie('csrftoken'),
      };
      const userKey = keyInput ? keyInput.value.trim() : '';
      if (userKey && !forceLocal) {
        if (!/^[\x21-\x7e]{10,256}$/.test(userKey)) {
          handleSseEvent('error', {
            message: 'Gemini API Key 格式不正確（僅限 10～256 位英數與可見符號，不可含空白或中文）。',
            can_fallback_local: true,
          });
          return;
        }
        headers['X-Gemini-Api-Key'] = userKey;
      }

      const resp = await fetch(window.IG_AGENT_ANALYZE_URL || '/admin/api/agent/analyze/', {
        method: 'POST',
        credentials: 'same-origin',
        signal: controller.signal,
        headers,
        body: JSON.stringify({
          message: question,
          context_key: dashCtx.contextKey,
          history,
          force_local: forceLocal,
          active_context: {
            view_type: dashCtx.viewType,
            view_id: dashCtx.viewId,
            phase: dashCtx.phase,
            time_range: dashCtx.timeRange,
          },
        }),
      });

      const contentType = resp.headers.get('Content-Type') || '';
      if (!resp.ok || !contentType.includes('text/event-stream') || !resp.body) {
        let errText = `請求失敗 (HTTP ${resp.status})`;
        try {
          const j = await resp.json();
          if (j && j.error) errText = j.error;
        } catch (e) {}
        handleSseEvent('error', { message: errText, can_fallback_local: !forceLocal });
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder('utf-8');
      let buffer = '';

      function processSseFrame(frame) {
        const lines = frame.split(/\r?\n/);
        let evName = 'message';
        const dataLines = [];
        lines.forEach((line) => {
          if (line.startsWith(':')) return;
          if (line.startsWith('event:')) evName = line.slice(6).trim();
          else if (line.startsWith('data:')) dataLines.push(line.slice(5).trim());
        });
        if (!dataLines.length) return;
        try {
          handleSseEvent(evName, JSON.parse(dataLines.join('\n')));
        } catch (e) {}
      }

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        const frames = buffer.split(/\r?\n\r?\n/);
        buffer = frames.pop() || '';
        frames.forEach(processSseFrame);
      }
      buffer += decoder.decode();
      if (buffer.trim()) processSseFrame(buffer);
      if (!receivedTerminal && !controller.signal.aborted) {
        handleSseEvent('error', {
          message: '串流意外結束，未收到完整回覆，請重試或改用離線規則模式。',
          can_fallback_local: !forceLocal,
        });
      }
    } catch (err) {
      if (err && err.name === 'AbortError') {
        clearInitialSkeleton();
        dot.style.animation = 'none';
        dot.style.background = '#f59e0b';
        statusText.textContent = '已手動停止分析';
      } else {
        handleSseEvent('error', { message: '連線中斷，請稍後再試或改用離線規則模式。', can_fallback_local: !forceLocal });
      }
    } finally {
      if (activeAbort === controller) {
        activeAbort = null;
        setBusy(false);
      }
    }
  }

  async function submitQuestion(rawMessage, forcedKind = '', forceLocalArg = false) {
    const question = (rawMessage || '').trim();
    if (!question || !msgContainer) return;
    if (activeAbort) {
      activeAbort.abort();
      activeAbort = null;
    }

    openWidget();
    closeSubModals({ restoreFocus: false });

    const routeKind = detectRoute(question, forcedKind);
    const dashCtx = getDashCtx();
    const ctxKey = routeKind === 'analyze' && dashCtx ? dashCtx.contextKey : 'nav';
    const ctxLabel = routeKind === 'analyze' && dashCtx ? `分析：${dashCtx.viewLabel}` : '站內導覽';

    const thread = ensureActiveThread(question, routeKind, ctxKey, ctxLabel);
    appendMessageToThread(thread.id, { role: 'user', text: question });

    const userBubble = document.createElement('div');
    userBubble.className = 'ig-msg-user';
    userBubble.textContent = question;
    msgContainer.appendChild(userBubble);

    const aiCard = document.createElement('div');
    aiCard.className = 'ig-msg-ai';
    const metaBar = document.createElement('div');
    metaBar.className = 'ig-ai-meta-bar';
    const ctxTag = document.createElement('span');
    ctxTag.textContent = ctxLabel;
    metaBar.appendChild(ctxTag);
    aiCard.appendChild(metaBar);

    const statusLine = document.createElement('div');
    statusLine.className = 'ig-ai-status';
    const dot = document.createElement('span');
    dot.className = 'ig-pulse-dot';
    const statusText = document.createElement('span');
    statusText.textContent = routeKind === 'nav' ? '正在解析導覽目標…' : 'Agent 思考中…';
    statusLine.appendChild(dot);
    statusLine.appendChild(statusText);
    aiCard.appendChild(statusLine);

    const timeline = document.createElement('div');
    timeline.className = 'ig-step-timeline';
    timeline.hidden = true;
    aiCard.appendChild(timeline);

    const toolSlots = document.createElement('div');
    const initialSkeleton = createShapeSkeleton('text_report');
    toolSlots.appendChild(initialSkeleton);
    aiCard.appendChild(toolSlots);

    const textBody = document.createElement('div');
    textBody.className = 'ig-md-body';
    textBody.hidden = true;
    aiCard.appendChild(textBody);

    const actionsRow = document.createElement('div');
    actionsRow.className = 'ig-ai-actions';
    aiCard.appendChild(actionsRow);

    msgContainer.appendChild(aiCard);
    msgContainer.scrollTop = msgContainer.scrollHeight;
    input.value = '';

    if (routeKind === 'nav') {
      await runNavRequest(question, aiCard, statusText, dot, toolSlots, textBody, actionsRow, initialSkeleton, thread.id);
    } else if (dashCtx) {
      await runAnalyzeRequest(question, dashCtx, forceLocalArg, aiCard, statusText, dot, timeline, toolSlots, textBody, actionsRow, initialSkeleton, thread.id);
    }
  }

  let lastModalTrigger = null;
  let dockedResizeTimer = null;
  const desktopSplitMql = window.matchMedia ? window.matchMedia('(min-width: 1121px)') : null;

  function getActiveSubModal() {
    if (historyPanel && !historyPanel.hidden) return historyPanel;
    if (settingsPanel && !settingsPanel.hidden) return settingsPanel;
    return null;
  }

  function closeSubModals({ restoreFocus = true } = {}) {
    const wasOpen = Boolean(getActiveSubModal());
    if (historyPanel) historyPanel.hidden = true;
    if (settingsPanel) settingsPanel.hidden = true;
    if (modalBackdrop) modalBackdrop.hidden = true;
    if (historyBtn) historyBtn.setAttribute('aria-expanded', 'false');
    if (settingsBtn) settingsBtn.setAttribute('aria-expanded', 'false');
    if (restoreFocus && wasOpen && lastModalTrigger && typeof lastModalTrigger.focus === 'function') {
      lastModalTrigger.focus();
    }
    lastModalTrigger = null;
  }

  function openSubModal(kind, triggerEl = null) {
    const isHistory = kind === 'history';
    lastModalTrigger = triggerEl || (isHistory ? historyBtn : settingsBtn);
    if (historyPanel) historyPanel.hidden = !isHistory;
    if (settingsPanel) settingsPanel.hidden = isHistory;
    if (modalBackdrop) modalBackdrop.hidden = false;
    if (historyBtn) historyBtn.setAttribute('aria-expanded', isHistory ? 'true' : 'false');
    if (settingsBtn) settingsBtn.setAttribute('aria-expanded', isHistory ? 'false' : 'true');
    if (isHistory) {
      renderHistoryList();
      if (historyCloseBtn) requestAnimationFrame(() => historyCloseBtn.focus());
    } else if (keyInput) {
      requestAnimationFrame(() => keyInput.focus());
    } else if (settingsCloseBtn) {
      requestAnimationFrame(() => settingsCloseBtn.focus());
    }
  }

  function updateExpandButtonCopy(expanded) {
    if (!expandBtn) return;
    const isDesktop = desktopSplitMql ? desktopSplitMql.matches : window.innerWidth >= 1121;
    expandBtn.setAttribute('aria-pressed', expanded ? 'true' : 'false');
    expandBtn.textContent = expanded ? '⤡' : '⤢';
    if (isDesktop) {
      expandBtn.title = expanded ? '還原懸浮視窗' : '左右分割檢視（左主畫面／右AI對話）';
      expandBtn.setAttribute('aria-label', expanded ? '還原為懸浮視窗' : '切換為左右分割檢視');
    } else {
      expandBtn.title = expanded ? '還原視窗' : '放大檢視';
      expandBtn.setAttribute('aria-label', expanded ? '還原視窗' : '放大檢視');
    }
  }

  function setDockedMode(docked) {
    const flag = Boolean(docked);
    const prev = widget.getAttribute('data-expanded') === 'true';
    widget.setAttribute('data-expanded', flag ? 'true' : 'false');
    document.body.classList.toggle('ig-ai-docked', flag);
    updateExpandButtonCopy(flag);
    if (prev !== flag) {
      if (dockedResizeTimer) clearTimeout(dockedResizeTimer);
      requestAnimationFrame(() => window.dispatchEvent(new Event('resize')));
      dockedResizeTimer = setTimeout(() => {
        dockedResizeTimer = null;
        window.dispatchEvent(new Event('resize'));
      }, 220);
    }
  }

  if (desktopSplitMql && typeof desktopSplitMql.addEventListener === 'function') {
    desktopSplitMql.addEventListener('change', () => {
      updateExpandButtonCopy(widget.getAttribute('data-expanded') === 'true');
    });
  }

  function openWidget() {
    widget.hidden = false;
    fab.setAttribute('aria-expanded', 'true');
    refreshContextUI();
    requestAnimationFrame(() => input && input.focus());
  }

  function closeWidget() {
    setDockedMode(false);
    closeSubModals({ restoreFocus: false });
    widget.hidden = true;
    fab.setAttribute('aria-expanded', 'false');
  }

  fab.addEventListener('click', () => {
    if (widget.hidden) openWidget();
    else closeWidget();
  });
  if (closeBtn) closeBtn.addEventListener('click', closeWidget);

  if (expandBtn) {
    expandBtn.addEventListener('click', () => {
      const next = widget.getAttribute('data-expanded') !== 'true';
      setDockedMode(next);
    });
  }

  if (newChatBtn) {
    newChatBtn.addEventListener('click', () => {
      closeSubModals({ restoreFocus: false });
      startNewChat();
    });
  }

  if (historyBtn) {
    historyBtn.addEventListener('click', () => {
      if (historyPanel && historyPanel.hidden) openSubModal('history', historyBtn);
      else closeSubModals();
    });
  }

  if (clearHistoryBtn) {
    clearHistoryBtn.addEventListener('click', () => {
      saveThreads([]);
      startNewChat({ focusInput: false });
      renderHistoryList();
    });
  }

  if (settingsBtn) {
    settingsBtn.addEventListener('click', () => {
      if (settingsPanel && settingsPanel.hidden) openSubModal('settings', settingsBtn);
      else closeSubModals();
    });
  }

  if (historyCloseBtn) historyCloseBtn.addEventListener('click', () => closeSubModals());
  if (settingsCloseBtn) settingsCloseBtn.addEventListener('click', () => closeSubModals());
  if (modalBackdrop) modalBackdrop.addEventListener('click', () => closeSubModals());

  if (stopBtn) {
    stopBtn.addEventListener('click', () => {
      if (activeAbort) activeAbort.abort();
    });
  }

  if (form && input) {
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      submitQuestion(input.value);
    });

    input.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        submitQuestion(input.value);
      }
    });
  }

  window.addEventListener('keydown', (e) => {
    const activeModal = getActiveSubModal();
    if (e.key === 'Tab' && activeModal) {
      const focusables = Array.from(
        activeModal.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"])')
      ).filter((el) => el.offsetParent !== null);
      if (focusables.length) {
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        if (e.shiftKey && (document.activeElement === first || !activeModal.contains(document.activeElement))) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && (document.activeElement === last || !activeModal.contains(document.activeElement))) {
          e.preventDefault();
          first.focus();
        }
      }
      return;
    }

    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
      e.preventDefault();
      if (widget.hidden) openWidget();
      else {
        closeSubModals({ restoreFocus: false });
        if (input) {
          input.focus();
          input.select();
        }
      }
    } else if (e.key === 'Escape') {
      if (activeModal) {
        closeSubModals({ restoreFocus: true });
      } else if (!widget.hidden) {
        closeWidget();
        fab.focus();
      }
    }
  });

  window.addEventListener('ig:dashboard-view-changed', refreshContextUI);

  // Initial sync
  refreshModeBadge();
  refreshContextUI();
  updateHistoryBadge();
})();
