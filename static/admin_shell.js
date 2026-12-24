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

  window.IGSafeMarkdown = Object.freeze({ render: renderSafeMarkdown });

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

  function getPageContext() {
    if (isDashboardPage()) {
      const d = getDashCtx();
      return {
        page_scope: 'dashboard',
        view_type: d.viewType,
        view_id: d.viewId,
        phase: d.phase,
        time_range: d.timeRange,
        viewLabel: d.viewLabel,
        contextKey: d.contextKey,
      };
    }
    const raw = window.IG_PAGE_CONTEXT || {};
    if (raw.page_scope === 'game_changeform' && raw.game_id) {
      return {
        page_scope: 'game_changeform',
        game_id: Number(raw.game_id),
        game_title: raw.game_title || `#${raw.game_id}`,
        contextKey: `game_changeform:${raw.game_id}`,
        viewLabel: `遊戲協作：${raw.game_title || `#${raw.game_id}`}`,
      };
    }
    if (raw.page_scope === 'game_changelist') {
      return {
        page_scope: 'game_changelist',
        contextKey: 'game_changelist',
        viewLabel: '遊戲目錄協作',
      };
    }
    return {
      page_scope: 'other_admin',
      contextKey: 'other_admin',
      viewLabel: '站內導覽',
    };
  }

  function updateProposalStatusInThreads(proposalId, nextStatus, statusMsg, statusTone = '') {
    const threads = loadThreads();
    let changed = false;
    threads.forEach((t) => {
      (t.messages || []).forEach((m) => {
        (m.cards || []).forEach((c) => {
          if (c && c.kind === 'proposal_confirm' && Number(c.proposal_id) === Number(proposalId)) {
            c.status = nextStatus;
            if (statusMsg) c.resolved_message = statusMsg;
            if (statusTone) c.resolved_tone = statusTone;
            changed = true;
          }
        });
      });
    });
    if (changed) saveThreads(threads);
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
    const targetKey = ctxKey || 'other_admin';
    const threads = loadThreads();
    let thread = activeThreadId ? threads.find((t) => t.id === activeThreadId) : null;
    if (!thread || thread.contextKey !== targetKey) {
      activeThreadId = `t_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
      thread = {
        id: activeThreadId,
        title: (firstPrompt || '新對話').trim().slice(0, 32),
        routeKind,
        contextKey: targetKey,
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

  function getDashCtx() {
    return isDashboardPage() ? window.igGetDashboardContext() : null;
  }

  function renderProposalConfirmCard(card) {
    const isElevated = card.risk_level === 'elevated';
    const wrap = document.createElement('div');
    wrap.className = `ig-proposal-card${isElevated ? ' ig-proposal-card--elevated' : ''}`;
    wrap.setAttribute('data-proposal-id', String(card.proposal_id || ''));

    const head = document.createElement('div');
    head.className = 'ig-proposal-head';

    const titleWrap = document.createElement('div');
    const titleEl = document.createElement('h4');
    titleEl.textContent = `遊戲變更提案 #${card.proposal_id}｜${card.game_title || ''}`;
    titleWrap.appendChild(titleEl);

    const badgeRow = document.createElement('div');
    badgeRow.className = 'ig-proposal-badges';

    const riskBadge = document.createElement('span');
    riskBadge.className = `ig-badge ${isElevated ? 'ig-badge--red' : 'ig-badge--sky'}`;
    riskBadge.textContent = isElevated ? '⚠️ 高風險權限／上下架' : '📝 一般元資料';
    badgeRow.appendChild(riskBadge);

    const statusBadge = document.createElement('span');
    const applyStatusBadge = (st) => {
      const map = {
        pending: ['ig-badge--amber', '待人工確認'],
        committed: ['ig-badge--green', '✓ 已確認套用'],
        rejected: ['ig-badge--slate', '✕ 已取消'],
        expired: ['ig-badge--slate', '⏱ 已逾時'],
        conflict: ['ig-badge--red', '⚠️ 版本衝突'],
      };
      const [cls, txt] = map[st] || ['ig-badge--slate', st || '未知'];
      statusBadge.className = `ig-badge ${cls}`;
      statusBadge.textContent = txt;
    };
    applyStatusBadge(card.status || 'pending');
    badgeRow.appendChild(statusBadge);

    titleWrap.appendChild(badgeRow);
    head.appendChild(titleWrap);
    wrap.appendChild(head);

    if (card.reason || card.expires_at) {
      const sub = document.createElement('p');
      sub.className = 'ig-evidence-sub';
      const parts = [];
      if (card.reason) parts.push(card.reason);
      if (card.expires_at && card.status === 'pending') parts.push(`確認時限至 ${card.expires_at}`);
      sub.textContent = parts.join(' · ');
      wrap.appendChild(sub);
    }

    if (Array.isArray(card.warnings) && card.warnings.length) {
      const warnBox = document.createElement('div');
      warnBox.className = 'ig-proposal-warn';
      card.warnings.forEach((w) => {
        const p = document.createElement('p');
        p.textContent = `⚠️ ${w}`;
        warnBox.appendChild(p);
      });
      wrap.appendChild(warnBox);
    }

    if (Array.isArray(card.diffs) && card.diffs.length) {
      const list = document.createElement('div');
      list.className = 'ig-proposal-diff-list';
      card.diffs.forEach((d) => {
        const row = document.createElement('div');
        row.className = `ig-proposal-diff-row${d.is_elevated ? ' elevated' : ''}`;
        const label = document.createElement('strong');
        label.textContent = d.label || d.field;
        const vals = document.createElement('div');
        vals.className = 'ig-proposal-diff-vals';
        const beforeEl = document.createElement('span');
        beforeEl.className = 'ig-diff-before';
        beforeEl.textContent = d.before;
        const arrow = document.createElement('span');
        arrow.className = 'ig-diff-arrow';
        arrow.textContent = ' → ';
        const afterEl = document.createElement('span');
        afterEl.className = 'ig-diff-after';
        afterEl.textContent = d.after;
        vals.appendChild(beforeEl);
        vals.appendChild(arrow);
        vals.appendChild(afterEl);
        row.appendChild(label);
        row.appendChild(vals);
        list.appendChild(row);
      });
      wrap.appendChild(list);
    }

    const pid = Number(card.proposal_id);
    const hasValidPid = Number.isInteger(pid) && pid >= 1;
    const resultNote = document.createElement('div');
    const initTone = card.resolved_tone === 'ok' || card.resolved_tone === 'err' ? ` ${card.resolved_tone}` : '';
    resultNote.className = `ig-proposal-result${initTone}`;
    if (card.resolved_message) {
      resultNote.textContent = card.resolved_message;
    } else {
      resultNote.hidden = true;
    }

    if (card.status === 'pending' && hasValidPid) {
      const actions = document.createElement('div');
      actions.className = 'ig-proposal-actions';

      const confirmBtn = document.createElement('button');
      confirmBtn.type = 'button';
      confirmBtn.className = isElevated ? 'ig-btn-danger ig-btn-sm' : 'ig-btn-primary ig-btn-sm';
      confirmBtn.textContent = '✓ 確認套用變更';

      const rejectBtn = document.createElement('button');
      rejectBtn.type = 'button';
      rejectBtn.className = 'ig-mini-btn';
      rejectBtn.textContent = '✕ 取消提案';

      async function executeDecision(actionKind) {
        confirmBtn.disabled = true;
        rejectBtn.disabled = true;
        resultNote.hidden = false;
        resultNote.className = 'ig-proposal-result';
        resultNote.textContent = actionKind === 'commit' ? '正在二次驗權並套用變更…' : '正在取消提案…';

        const base = window.IG_AGENT_PROPOSAL_BASE_URL || '/admin/api/agent/proposals/';
        try {
          const resp = await fetch(`${base}${pid}/${actionKind}/`, {
            method: 'POST',
            credentials: 'same-origin',
            headers: {
              'Content-Type': 'application/json',
              'X-CSRFToken': getCookie('csrftoken'),
            },
            body: '{}',
          });
          let payload = {};
          try {
            payload = await resp.json();
          } catch (e) {}

          if (resp.ok && payload.ok) {
            const nextStatus = payload.status || (actionKind === 'commit' ? 'committed' : 'rejected');
            const tone = actionKind === 'commit' ? 'ok' : '';
            const msg = payload.message || (actionKind === 'commit' ? '已成功套用變更。' : '已取消提案。');
            card.status = nextStatus;
            card.resolved_message = msg;
            card.resolved_tone = tone;
            applyStatusBadge(nextStatus);
            resultNote.className = `ig-proposal-result${tone ? ` ${tone}` : ''}`;
            resultNote.textContent = msg;
            updateProposalStatusInThreads(pid, nextStatus, msg, tone);
            actions.hidden = true;

            if (actionKind === 'commit' && (window.IG_PAGE_CONTEXT?.page_scope || '').startsWith('game_')) {
              const reloadBtn = document.createElement('button');
              reloadBtn.type = 'button';
              reloadBtn.className = 'ig-mini-btn';
              reloadBtn.textContent = '↻ 重新整理檢視最新資料';
              reloadBtn.addEventListener('click', () => window.location.reload());
              wrap.appendChild(reloadBtn);
            }
          } else {
            const errMsg = payload.error || `操作失敗 (HTTP ${resp.status})`;
            resultNote.className = 'ig-proposal-result err';
            resultNote.textContent = errMsg;
            if (payload.status && payload.status !== 'pending') {
              card.status = payload.status;
              card.resolved_message = errMsg;
              card.resolved_tone = 'err';
              applyStatusBadge(payload.status);
              updateProposalStatusInThreads(pid, payload.status, errMsg, 'err');
              actions.hidden = true;
            } else {
              confirmBtn.disabled = false;
              rejectBtn.disabled = false;
            }
          }
        } catch (e) {
          resultNote.className = 'ig-proposal-result err';
          resultNote.textContent = '網路異常，無法完成確認請求，請稍後再試。';
          confirmBtn.disabled = false;
          rejectBtn.disabled = false;
        }
      }

      confirmBtn.addEventListener('click', () => executeDecision('commit'));
      rejectBtn.addEventListener('click', () => executeDecision('reject'));
      actions.appendChild(confirmBtn);
      actions.appendChild(rejectBtn);
      wrap.appendChild(actions);
    }

    wrap.appendChild(resultNote);
    return wrap;
  }

  function renderEvidenceCard(card) {
    if (card && card.kind === 'proposal_confirm') {
      return renderProposalConfirmCard(card);
    }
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
            submitQuestion(act.followup_question);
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
      setBusy(false);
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
      setBusy(false);
    }
    activeThreadId = null;
    if (msgContainer) msgContainer.replaceChildren();
    if (input) {
      input.value = '';
      if (focusInput) input.focus();
    }
  }

  // Context badge & quick chips across all 4 RBAC-aware page scopes
  function refreshContextUI() {
    const pageCtx = getPageContext();
    quickPromptsEl.replaceChildren();
    const chips = [];

    if (pageCtx.page_scope === 'dashboard') {
      const PHASE_NAMES = { live: '一般使用', peer_test: '同儕測試', self_test: '功能驗證' };
      const phaseName = PHASE_NAMES[pageCtx.phase] || '全部階段';
      contextBadge.textContent = `📊 ${pageCtx.viewLabel}｜${phaseName}`;
      navOnlyNote.hidden = true;
      input.placeholder = '輸入分析問題或「前往遊戲管理」…（Ctrl+K）';
      const prompts = VIEW_PROMPTS[pageCtx.view_id] || ['分析目前畫面數據重點'];
      prompts.slice(0, 2).forEach((p) => chips.push({ label: p, query: p }));
      if (perms.view_game) chips.push({ label: '↗ 遊戲管理', query: '/go 遊戲管理' });
    } else if (pageCtx.page_scope === 'game_changelist') {
      contextBadge.textContent = '🕹️ 遊戲目錄協作';
      navOnlyNote.hidden = true;
      input.placeholder = '診斷遊戲沙盒健康度、查詢或提議修改…（Ctrl+K）';
      chips.push({ label: '🩺 檢查沙盒健康度', query: '檢查所有遊戲的沙盒合約與設定健康度' });
      chips.push({ label: '👀 僅預覽清單', query: '目前有哪些遊戲僅供預覽？' });
      if (perms.view_analytics) chips.push({ label: '📊 營運分析', query: '/go 營運分析' });
    } else if (pageCtx.page_scope === 'game_changeform') {
      contextBadge.textContent = `🕹️ ${pageCtx.viewLabel}`;
      navOnlyNote.hidden = true;
      input.placeholder = perms.change_game
        ? '檢查此遊戲健康度，或輸入修改需求產生確認卡…（Ctrl+K）'
        : '檢查此遊戲沙盒合約與分級設定…（Ctrl+K）';
      chips.push({ label: '🩺 檢查此遊戲設定', query: '檢查目前這款遊戲的沙盒合約與分級設定是否正常' });
      if (perms.change_game) {
        chips.push({ label: '📝 設為僅預覽提案', query: '將此遊戲設為僅預覽並產生確認卡' });
      }
      chips.push({ label: '↗ 遊戲清單', query: '/go 遊戲清單管理' });
    } else {
      contextBadge.textContent = '🧭 站內導覽模式';
      navOnlyNote.hidden = false;
      input.placeholder = '輸入想去的頁面或遊戲名稱…（Ctrl+K）';
      if (perms.view_analytics) chips.push({ label: '📊 營運分析', query: '/go 營運分析' });
      if (perms.view_game) chips.push({ label: '🕹️ 遊戲管理', query: '/go 遊戲清單管理' });
      if (perms.view_uievent) chips.push({ label: '🧾 行為事件', query: '/go 行為事件唯讀紀錄' });
      if (perms.view_feedback) chips.push({ label: '👎 同儕倒讚', query: '/go 查看同儕測試倒讚回饋' });
    }

    chips.forEach((c) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ig-prompt-chip';
      btn.textContent = c.label;
      btn.addEventListener('click', () => {
        input.value = c.query;
        submitQuestion(c.query);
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
    if (msgContainer) msgContainer.setAttribute('aria-busy', busy ? 'true' : 'false');
  }

  async function runChatRequest(question, pageCtx, forceLocalArg, history, aiCard, statusText, dot, timeline, toolSlots, textBody, actionsRow, initialSkeleton, threadId) {
    const forceLocal = Boolean(forceLocalArg || (forceLocalChk && forceLocalChk.checked));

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

    function clearPendingSlots() {
      Object.keys(callSlotMap).forEach((cid) => {
        const slot = callSlotMap[cid];
        if (slot && slot.parentNode) slot.remove();
        delete callSlotMap[cid];
      });
      Object.values(stepItemMap).forEach((step) => {
        if (step && step.classList.contains('running')) {
          step.className = 'ig-step-item';
          step.textContent = step.textContent.replace(/^◉/, '✕');
        }
      });
    }

    function handleSseEvent(evName, payload) {
      if (evName === 'status') {
        statusText.textContent = payload.message || '正在處理…';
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
        delete callSlotMap[payload.call_id];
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
        clearPendingSlots();
        dot.style.animation = 'none';
        dot.style.background = '#ef4444';
        statusText.textContent = '處理中斷';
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
            submitQuestion(question, true);
          });
          errBox.appendChild(retryBtn);
        }
        aiCard.appendChild(errBox);
      } else if (evName === 'done') {
        receivedTerminal = true;
        clearInitialSkeleton();
        dot.style.animation = 'none';
        dot.style.background = '#10b981';
        const modeTag = payload.mode === 'gemini'
          ? 'Gemini AI'
          : (payload.mode === 'fast_nav' ? '快速導覽' : '離線規則模式');
        statusText.textContent = `完成 · ${modeTag} (${payload.elapsed_ms || 0} ms)`;

        appendMessageToThread(threadId, {
          role: 'assistant',
          meta: `${pageCtx.viewLabel} · ${modeTag}`,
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

      const reqPageContext = { page_scope: pageCtx.page_scope };
      if (pageCtx.page_scope === 'dashboard') {
        reqPageContext.view_type = pageCtx.view_type;
        reqPageContext.view_id = pageCtx.view_id;
        reqPageContext.phase = pageCtx.phase;
        reqPageContext.time_range = pageCtx.time_range;
      } else if (pageCtx.page_scope === 'game_changeform' && pageCtx.game_id) {
        reqPageContext.game_id = pageCtx.game_id;
      }

      const resp = await fetch(window.IG_AGENT_CHAT_URL || '/admin/api/agent/chat/', {
        method: 'POST',
        credentials: 'same-origin',
        signal: controller.signal,
        headers,
        body: JSON.stringify({
          message: question,
          context_key: pageCtx.contextKey,
          history,
          force_local: forceLocal,
          page_context: reqPageContext,
        }),
      });

      const contentType = resp.headers.get('Content-Type') || '';
      if (!resp.ok || !contentType.includes('text/event-stream') || !resp.body) {
        let errText = `請求失敗 (HTTP ${resp.status})`;
        try {
          const j = await resp.json();
          if (j && j.error) errText = j.error;
        } catch (e) {}
        handleSseEvent('error', { message: errText, can_fallback_local: !forceLocal && resp.status >= 500 });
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
        clearPendingSlots();
        dot.style.animation = 'none';
        dot.style.background = '#f59e0b';
        statusText.textContent = '已手動停止';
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

  async function submitQuestion(rawMessage, forceLocalArg = false) {
    const question = (rawMessage || '').trim();
    if (!question || !msgContainer) return;
    if (activeAbort) {
      activeAbort.abort();
      activeAbort = null;
    }

    openWidget();
    closeSubModals({ restoreFocus: false });

    const pageCtx = getPageContext();
    const ctxKey = pageCtx.contextKey;
    const ctxLabel = pageCtx.viewLabel;

    const history = getHistoryForActiveContext(ctxKey);
    const thread = ensureActiveThread(question, pageCtx.page_scope, ctxKey, ctxLabel);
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
    statusText.textContent = 'Agent 思考中…';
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

    await runChatRequest(question, pageCtx, forceLocalArg, history, aiCard, statusText, dot, timeline, toolSlots, textBody, actionsRow, initialSkeleton, thread.id);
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

  function closeWidget({ restoreFocus = false } = {}) {
    setDockedMode(false);
    closeSubModals({ restoreFocus: false });
    widget.hidden = true;
    fab.setAttribute('aria-expanded', 'false');
    if (restoreFocus && fab && typeof fab.focus === 'function') {
      fab.focus();
    }
  }

  fab.addEventListener('click', () => {
    if (widget.hidden) openWidget();
    else closeWidget({ restoreFocus: true });
  });
  if (closeBtn) closeBtn.addEventListener('click', () => closeWidget({ restoreFocus: true }));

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
        closeWidget({ restoreFocus: true });
      }
    }
  });

  window.addEventListener('ig:dashboard-view-changed', refreshContextUI);

  // Initial sync
  refreshModeBadge();
  refreshContextUI();
  updateHistoryBadge();
})();
