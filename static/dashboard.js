(() => {
  const root = document.getElementById('igDashboardRoot');
  const chartDataEl = document.getElementById('analytics-data');
  if (!root || !chartDataEl) return;

  const data = JSON.parse(chartDataEl.textContent);
  const exportSummaryEl = document.getElementById('analytics-export-summary');
  const exportSummary = exportSummaryEl ? JSON.parse(exportSummaryEl.textContent) : null;
  const aiConfigEl = document.getElementById('analytics-ai-config');
  const aiConfig = aiConfigEl ? JSON.parse(aiConfigEl.textContent) : { server_key_configured: false };

  const VIEW_LABELS = {
    daily: '每日趨勢',
    funnel: '轉換漏斗',
    types: '事件排行',
    pages: '頁面熱度',
    duration: '停留秒數',
    feedback: '回饋統計',
    snap_games: '遊戲健康度',
    snap_events: '事件樣本',
    snap_feedback: '回饋審閱',
  };

  const VIEW_PROMPTS = {
    daily: ['哪一天的測試事件最多？', '分析每日事件與工作階段的變化趨勢', '為什麼這幾天會有倒讚？'],
    funnel: ['哪一個轉換關卡流失最嚴重？', '分級確認彈窗有沒有造成流失？', '看詳細遊戲健康度狀況'],
    types: ['最常觸發的事件類型是什麼？', '表單驗證失敗佔比正常嗎？', '切換去看頁面停留時間'],
    pages: ['三個主要頁面的互動分布如何？', '哪一頁操作密度最高？'],
    duration: ['平均停留與中位數落差大嗎？', '哪個頁面停留最久？可能代表什麼？'],
    feedback: ['各頁面的按讚率分布如何？', '我想看詳細倒讚文字意見'],
    snap_games: ['哪一款遊戲最受歡迎或互動最多？', '目前有哪些遊戲僅供預覽？'],
    snap_events: ['近期樣本中出現哪些高頻操作？', '有沒有表單驗證失敗樣本？'],
    snap_feedback: ['整理目前文字回饋的主要痛點', '倒讚集中在哪些頁面與問題？'],
  };

  const state = {
    viewId: root.getAttribute('data-initial-view') || 'daily',
    viewType: (root.getAttribute('data-initial-view') || '').startsWith('snap_') ? 'snapshot' : 'chart',
    phase: root.getAttribute('data-phase') || 'all',
    timeRange: root.getAttribute('data-range') || 'all',
    charts: {},
    tableOpen: {},
    allTablesOpen: false,
    cdnFailed: Boolean(window.__igChartLoadFailed) || typeof window.Chart === 'undefined',
    historiesByContext: {},
    activeAbort: null,
  };

  function getContextKey() {
    return `${state.viewType}:${state.viewId}:${state.phase}:${state.timeRange}`;
  }

  function getCookie(name) {
    const match = document.cookie.match(new RegExp('(?:^|; )' + name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '=([^;]*)'));
    return match ? decodeURIComponent(match[1]) : '';
  }

  function getThemeColors() {
    const style = getComputedStyle(document.documentElement);
    const textColor = style.getPropertyValue('--ig-muted').trim() || '#9ca3af';
    const gridColor = style.getPropertyValue('--ig-hairline').trim() || '#273244';
    const cardBg = style.getPropertyValue('--ig-surface').trim() || '#18202c';
    const fgColor = style.getPropertyValue('--ig-text').trim() || '#f3f4f6';
    return { textColor, gridColor, cardBg, fgColor };
  }

  // 1. Pre-build ALL 6 chart tables immediately (AGENTS.md invariant #6)
  const chartConfigs = [
    {
      hostId: 'chartDaily',
      panelId: 'daily',
      d: data.daily || { labels: [], values: [], sessions: [] },
      type: 'line',
      horizontal: false,
      series: [
        { label: '事件數', data: (data.daily && data.daily.values) || [], color: '#38bdf8', fill: true },
        { label: '工作階段數', data: (data.daily && data.daily.sessions) || [], color: '#818cf8', fill: false },
      ],
      emptyText: '目前篩選條件下尚無事件紀錄，請至前台開啟「使用者測試與操作紀錄」並點擊「開始測試」。',
    },
    {
      hostId: 'chartFunnel',
      panelId: 'funnel',
      d: data.funnel || { labels: [], values: [] },
      type: 'bar',
      horizontal: true,
      series: [
        { label: '不重複工作階段數', data: (data.funnel && data.funnel.values) || [], color: '#38bdf8' },
      ],
      emptyText: '目前尚無完整工作階段可繪製任務轉換漏斗。',
    },
    {
      hostId: 'chartTypes',
      panelId: 'types',
      d: data.types || { labels: [], values: [], raw_keys: [] },
      type: 'bar',
      horizontal: true,
      highlightInvalid: true,
      series: [
        { label: '事件次數', data: (data.types && data.types.values) || [], color: '#6366f1' },
      ],
      emptyText: '目前篩選條件下尚無事件類型資料。',
    },
    {
      hostId: 'chartPages',
      panelId: 'pages',
      d: data.pages || { labels: [], values: [], sessions: [] },
      type: 'bar',
      horizontal: false,
      series: [
        { label: '事件次數', data: (data.pages && data.pages.values) || [], color: '#0ea5e9' },
        { label: '觸及階段數', data: (data.pages && data.pages.sessions) || [], color: '#818cf8' },
      ],
      emptyText: '目前尚無各頁面瀏覽與操作紀錄。',
    },
    {
      hostId: 'chartDuration',
      panelId: 'duration',
      d: data.duration || { labels: [], values: [], medians: [], counts: [] },
      type: 'bar',
      horizontal: false,
      series: [
        { label: '平均秒數', data: (data.duration && data.duration.values) || [], color: '#14b8a6' },
        { label: '中位數秒數', data: (data.duration && data.duration.medians) || [], color: '#38bdf8' },
      ],
      emptyText: '尚無已結算的可見時間紀錄（須切換頁面、切分頁或按下「停止測試」才會結算送出）。',
    },
    {
      hostId: 'chartFeedback',
      panelId: 'feedback',
      d: data.feedback || { labels: [], likes: [], dislikes: [] },
      type: 'bar',
      horizontal: false,
      series: [
        { label: '按讚', data: (data.feedback && data.feedback.likes) || [], color: '#10b981' },
        { label: '倒讚', data: (data.feedback && data.feedback.dislikes) || [], color: '#ef4444' },
      ],
      emptyText: '目前時間範圍內尚無使用者頁面回饋紀錄。',
    },
  ];

  function buildChartTable(cfg) {
    const table = document.createElement('table');
    table.className = 'chart-table';
    const thead = table.createTHead().insertRow();
    ['項目', ...cfg.series.map((s) => s.label)].forEach((txt) => {
      const th = document.createElement('th');
      th.scope = 'col';
      th.textContent = txt;
      thead.appendChild(th);
    });
    const tbody = table.createTBody();
    cfg.d.labels.forEach((lbl, idx) => {
      const tr = tbody.insertRow();
      const tdLbl = document.createElement('td');
      tdLbl.textContent = lbl;
      tr.appendChild(tdLbl);
      cfg.series.forEach((s) => {
        const td = document.createElement('td');
        const val = Array.isArray(s.data) && idx < s.data.length ? s.data[idx] : 0;
        td.textContent = val;
        tr.appendChild(td);
      });
    });
    return table;
  }

  function buildChartDatasets(cfg) {
    return cfg.series.map((s) => {
      let bg = s.color;
      if (cfg.highlightInvalid && Array.isArray(cfg.d.raw_keys)) {
        bg = cfg.d.raw_keys.map((k) => (k === 'form_invalid' ? '#ef4444' : s.color));
      }
      return {
        label: s.label,
        data: s.data,
        backgroundColor: cfg.type === 'line' && s.fill ? 'rgba(56, 189, 248, 0.16)' : bg,
        borderColor: s.color,
        borderRadius: cfg.type === 'bar' ? 6 : 0,
        tension: 0.25,
        fill: Boolean(s.fill),
      };
    });
  }

  function renderChartsAndTables() {
    const cdnNotice = document.getElementById('igCdnNotice');
    const themeColors = getThemeColors();
    const reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    if (state.cdnFailed && cdnNotice) {
      cdnNotice.hidden = false;
    }

    chartConfigs.forEach((cfg) => {
      const host = document.getElementById(cfg.hostId);
      if (!host) return;
      host.replaceChildren();

      if (!cfg.d.labels || !cfg.d.labels.length) {
        const empty = document.createElement('div');
        empty.className = 'ig-empty-state';
        const title = document.createElement('strong');
        title.textContent = '尚無可顯示的統計資料';
        const desc = document.createElement('span');
        desc.textContent = cfg.emptyText;
        empty.appendChild(title);
        empty.appendChild(desc);
        host.appendChild(empty);
        return;
      }

      const table = buildChartTable(cfg);
      if (state.cdnFailed) {
        const note = document.createElement('p');
        note.className = 'ig-plain-hint';
        note.textContent = '圖表套件未載入，以下保留完整統計數值。';
        host.appendChild(note);
        table.hidden = false;
        host.appendChild(table);
      } else {
        const frame = document.createElement('div');
        frame.className = 'chart-frame';
        const canvas = document.createElement('canvas');
        canvas.setAttribute('role', 'img');
        canvas.setAttribute('aria-label', `${VIEW_LABELS[cfg.panelId] || cfg.panelId} 圖表`);
        frame.appendChild(canvas);
        host.appendChild(frame);

        const isOpen = Boolean(state.tableOpen[cfg.hostId] || state.allTablesOpen);
        table.hidden = !isOpen;
        host.appendChild(table);

        try {
          const chart = new window.Chart(canvas, {
            type: cfg.type,
            data: {
              labels: cfg.d.labels,
              datasets: buildChartDatasets(cfg),
            },
            options: {
              responsive: true,
              maintainAspectRatio: false,
              animation: reduceMotion ? false : undefined,
              indexAxis: cfg.horizontal ? 'y' : 'x',
              plugins: {
                legend: {
                  display: cfg.series.length > 1,
                  labels: { color: themeColors.textColor },
                },
                tooltip: {
                  backgroundColor: themeColors.cardBg,
                  titleColor: themeColors.fgColor,
                  bodyColor: themeColors.fgColor,
                  borderColor: themeColors.gridColor,
                  borderWidth: 1,
                },
              },
              scales: {
                x: {
                  beginAtZero: cfg.horizontal,
                  ticks: { color: themeColors.textColor, precision: 0 },
                  grid: { color: themeColors.gridColor },
                },
                y: {
                  beginAtZero: !cfg.horizontal,
                  ticks: { color: themeColors.textColor, precision: 0 },
                  grid: { color: themeColors.gridColor },
                },
              },
            },
          });
          state.charts[cfg.hostId] = { chart, table, frame };
        } catch (e) {
          frame.remove();
          table.hidden = false;
        }
      }
    });

    if (state.cdnFailed) {
      document.querySelectorAll('.ig-table-toggle').forEach((btn) => {
        btn.disabled = true;
      });
      const allBtn = document.getElementById('igToggleAllTablesBtn');
      if (allBtn) allBtn.disabled = true;
    }
  }

  renderChartsAndTables();

  // Table toggle buttons
  document.querySelectorAll('.ig-table-toggle').forEach((btn) => {
    btn.addEventListener('click', () => {
      if (state.cdnFailed) return;
      const hostId = btn.getAttribute('data-table-toggle');
      state.tableOpen[hostId] = !state.tableOpen[hostId];
      const entry = state.charts[hostId];
      if (entry && entry.table) {
        entry.table.hidden = !state.tableOpen[hostId];
      }
      btn.classList.toggle('active', Boolean(state.tableOpen[hostId]));
    });
  });

  const allTablesBtn = document.getElementById('igToggleAllTablesBtn');
  if (allTablesBtn) {
    allTablesBtn.addEventListener('click', () => {
      if (state.cdnFailed) return;
      state.allTablesOpen = !state.allTablesOpen;
      allTablesBtn.classList.toggle('active', state.allTablesOpen);
      Object.entries(state.charts).forEach(([hostId, entry]) => {
        if (entry && entry.table) {
          entry.table.hidden = !(state.allTablesOpen || state.tableOpen[hostId]);
        }
      });
    });
  }

  // Sync chart colors when light/dark theme toggles
  const themeObserver = new MutationObserver(() => {
    const c = getThemeColors();
    Object.values(state.charts).forEach(({ chart }) => {
      if (!chart) return;
      chart.options.plugins.legend.labels.color = c.textColor;
      chart.options.plugins.tooltip.backgroundColor = c.cardBg;
      chart.options.plugins.tooltip.titleColor = c.fgColor;
      chart.options.plugins.tooltip.bodyColor = c.fgColor;
      chart.options.plugins.tooltip.borderColor = c.gridColor;
      chart.options.scales.x.ticks.color = c.textColor;
      chart.options.scales.x.grid.color = c.gridColor;
      chart.options.scales.y.ticks.color = c.textColor;
      chart.options.scales.y.grid.color = c.gridColor;
      chart.update('none');
    });
  });
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });

  // Resize charts on sidebar toggle or container resize
  window.addEventListener('ig:sidebar-toggled', () => {
    setTimeout(() => {
      Object.values(state.charts).forEach(({ chart }) => chart && chart.resize());
    }, 220);
  });

  // 2. View Switcher + Strict Context Binding with Agent 2
  const scopeBadge = document.getElementById('igAgentScopeBadge');
  const promptContainer = document.getElementById('igAgentQuickPrompts');
  const msgContainer = document.getElementById('igAgentMessages');
  const agentInput = document.getElementById('igAgentInput');

  function renderQuickPrompts() {
    if (!promptContainer) return;
    promptContainer.replaceChildren();
    const prompts = VIEW_PROMPTS[state.viewId] || ['分析目前畫面數據重點'];
    prompts.forEach((p) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'ig-prompt-chip';
      btn.textContent = p;
      btn.addEventListener('click', () => {
        if (agentInput) agentInput.value = p;
        submitAgentQuestion(p);
      });
      promptContainer.appendChild(btn);
    });
  }

  function updateScopeBadge() {
    if (!scopeBadge) return;
    const viewName = VIEW_LABELS[state.viewId] || state.viewId;
    const phaseName = state.phase === 'peer_test' ? '同儕測試' : state.phase === 'self_test' ? '功能驗證' : '全部階段';
    scopeBadge.textContent = `🔒 鎖定：${viewName}｜${phaseName}`;
  }

  function switchWorkspaceView(viewId, highlight = false) {
    const btn = Array.from(document.querySelectorAll('.ig-view-btn')).find(
      (b) => b.getAttribute('data-view-id') === viewId
    );
    if (!btn) return;
    const prevKey = getContextKey();

    state.viewId = viewId;
    state.viewType = btn.getAttribute('data-view-type') || 'chart';

    document.querySelectorAll('.ig-view-btn').forEach((b) => {
      b.classList.toggle('active', b.getAttribute('data-view-id') === viewId);
    });

    // Sync left S1 sidebar active item
    const sidebarLinks = document.querySelectorAll('#ig-admin-sidebar [data-dash-view]');
    if (sidebarLinks.length) {
      sidebarLinks.forEach((el) => {
        const target = el.getAttribute('data-dash-view');
        const isFeedbackMatch = viewId === 'feedback' && target === 'snap_feedback';
        el.classList.toggle('active', target === viewId || isFeedbackMatch);
      });
    }

    // Sync top filter pills ?view= parameter so clicking time/phase preserves active view
    document.querySelectorAll('.ig-filter-pill').forEach((pill) => {
      try {
        const u = new URL(pill.href, window.location.origin);
        u.searchParams.set('view', viewId);
        pill.href = u.pathname + u.search;
      } catch (e) {}
    });

    document.querySelectorAll('.ig-stage-card[data-panel-id]').forEach((card) => {
      const pid = card.getAttribute('data-panel-id');
      const match = pid === viewId;
      const isChartCard = !pid.startsWith('snap_');
      // In CDN fallback mode, keep all 6 chart tables visible on the page
      card.hidden = state.cdnFailed && isChartCard ? false : !match;
      card.classList.remove('ig-highlight-focus');
      if (match && highlight) {
        card.classList.add('ig-highlight-focus');
        setTimeout(() => card.classList.remove('ig-highlight-focus'), 1600);
      }
    });

    // Resize chart if switching to a chart view
    const hostMap = {
      daily: 'chartDaily',
      funnel: 'chartFunnel',
      types: 'chartTypes',
      pages: 'chartPages',
      duration: 'chartDuration',
      feedback: 'chartFeedback',
    };
    const hostId = hostMap[viewId];
    if (hostId && state.charts[hostId] && state.charts[hostId].chart) {
      requestAnimationFrame(() => state.charts[hostId].chart.resize());
    }

    updateScopeBadge();
    renderQuickPrompts();

    const newKey = getContextKey();
    if (prevKey !== newKey && msgContainer) {
      const div = document.createElement('div');
      div.className = 'ig-context-divider';
      div.textContent = `已切換鎖定範圍：${VIEW_LABELS[viewId] || viewId}`;
      msgContainer.appendChild(div);
      msgContainer.scrollTop = msgContainer.scrollHeight;
    }

    // Update URL query ?view= without reload
    try {
      const url = new URL(window.location.href);
      url.searchParams.set('view', viewId);
      window.history.replaceState({}, '', url.toString());
    } catch (e) {}
  }

  window.igSwitchDashboardView = (vid) => switchWorkspaceView(vid, true);

  document.querySelectorAll('.ig-view-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      switchWorkspaceView(btn.getAttribute('data-view-id'), false);
    });
  });

  // Initial view setup
  switchWorkspaceView(state.viewId, false);
  // Remove redundant initial divider created by switchWorkspaceView on load
  if (msgContainer) {
    msgContainer.querySelectorAll('.ig-context-divider').forEach((el) => el.remove());
  }

  // Mobile pane tabs (<=1100px)
  document.querySelectorAll('.ig-pane-tab').forEach((tab) => {
    tab.addEventListener('click', () => {
      const target = tab.getAttribute('data-pane-target');
      root.setAttribute('data-mobile-pane', target);
      document.querySelectorAll('.ig-pane-tab').forEach((t) => {
        const active = t === tab;
        t.classList.toggle('active', active);
        t.setAttribute('aria-selected', active ? 'true' : 'false');
      });
      Object.values(state.charts).forEach(({ chart }) => chart && chart.resize());
    });
  });
  root.setAttribute('data-mobile-pane', 'workspace');

  // 3. Feedback snapshot client-side filter
  const fbTable = document.getElementById('igFeedbackTable');
  const fbRatingGroup = document.getElementById('igFbRatingFilter');
  const fbPageSelect = document.getElementById('igFbPageFilter');
  const fbCountText = document.getElementById('igFbCountText');
  let fbRatingFilter = 'all';

  function applyFeedbackFilter() {
    if (!fbTable) return;
    const pageVal = fbPageSelect ? fbPageSelect.value : 'all';
    const rows = fbTable.querySelectorAll('tbody tr[data-fb-rating]');
    let shown = 0;
    rows.forEach((tr) => {
      const matchRating = fbRatingFilter === 'all' || tr.getAttribute('data-fb-rating') === fbRatingFilter;
      const matchPage = pageVal === 'all' || tr.getAttribute('data-fb-page') === pageVal;
      const visible = matchRating && matchPage;
      tr.hidden = !visible;
      if (visible) shown += 1;
    });
    if (fbCountText) {
      fbCountText.textContent = `顯示 ${shown} / ${rows.length} 筆`;
    }
  }

  if (fbRatingGroup) {
    fbRatingGroup.querySelectorAll('[data-fb-rating]').forEach((btn) => {
      btn.addEventListener('click', () => {
        fbRatingFilter = btn.getAttribute('data-fb-rating') || 'all';
        fbRatingGroup.querySelectorAll('[data-fb-rating]').forEach((b) => b.classList.toggle('active', b === btn));
        applyFeedbackFilter();
      });
    });
  }
  if (fbPageSelect) {
    fbPageSelect.addEventListener('change', applyFeedbackFilter);
  }
  applyFeedbackFilter();

  // 4. Safe Exports (JSON & UTF-8 BOM CSV with Formula Injection Guard)
  const exportStatus = document.getElementById('igExportStatus');
  function setExportStatus(msg) {
    if (!exportStatus) return;
    exportStatus.textContent = msg;
    setTimeout(() => {
      if (exportStatus.textContent === msg) exportStatus.textContent = '';
    }, 3000);
  }

  function safeCsvCell(raw) {
    let s = raw === null || raw === undefined ? '' : String(raw);
    if (/^[\s\t\r\n]*[=+\-@]|^[\t\r\n]/.test(s)) {
      s = "'" + s;
    }
    return `"${s.replace(/"/g, '""')}"`;
  }

  function downloadCsv(filename, rows) {
    const csv = '\uFEFF' + rows.map((r) => r.map(safeCsvCell).join(',')).join('\r\n');
    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  const copySummaryBtn = document.getElementById('igCopySummaryBtn');
  if (copySummaryBtn && exportSummary) {
    copySummaryBtn.addEventListener('click', async () => {
      const txt = JSON.stringify(exportSummary, null, 2);
      try {
        await navigator.clipboard.writeText(txt);
        setExportStatus('已複製摘要 JSON');
      } catch (e) {
        const blob = new Blob([txt], { type: 'application/json;charset=utf-8' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = 'igamer-analytics-summary.json';
        a.click();
        URL.revokeObjectURL(url);
        setExportStatus('已下載摘要 JSON');
      }
    });
  }

  const exportStatsBtn = document.getElementById('igExportStatsCsvBtn');
  if (exportStatsBtn && exportSummary) {
    exportStatsBtn.addEventListener('click', () => {
      const k = exportSummary.kpis || {};
      const likeRateText = k.like_rate !== null && k.like_rate !== undefined ? `${k.like_rate}%` : '—';
      const zeroRateText = k.zero_result_rate !== null && k.zero_result_rate !== undefined ? `${k.zero_result_rate}%` : '—';
      const formFailText = k.form_fail_rate !== null && k.form_fail_rate !== undefined ? `${k.form_fail_rate}%` : '—';
      const playConvText = k.play_conversion_rate !== null && k.play_conversion_rate !== undefined ? `${k.play_conversion_rate}%` : '—';
      const rows = [
        ['區塊', '項目', '數值', '補充說明'],
        ['篩選範圍', '測試階段', exportSummary.scope.phase_label, ''],
        ['篩選範圍', '時間範圍', exportSummary.scope.time_range_label, exportSummary.scope.feedback_phase_note],
        ['KPI', '總行為事件', k.total, ''],
        ['KPI', '工作階段數', k.sessions, `平均 ${k.avg_events_per_session ?? 0} 筆/階段（不等於人數）`],
        ['KPI', '按讚 / 倒讚', `${k.likes} / ${k.dislikes}`, `按讚率 ${likeRateText}`],
        ['KPI', '搜尋零結果', `${k.zero_result_searches} / ${k.search_count}`, `佔搜尋 ${zeroRateText}`],
        ['KPI', '表單驗證失敗 / 通過', `${k.form_invalid_count} / ${k.form_validated_count}`, `失敗率 ${formFailText}`],
        ['KPI', '遊玩轉換率', playConvText, `進入遊玩階段 ${k.play_sessions ?? 0}`],
      ];
      const charts = exportSummary.charts || {};
      const dDaily = charts.daily || {};
      (dDaily.labels || []).forEach((lbl, i) => {
        rows.push(['每日趨勢', lbl, dDaily.values[i] ?? 0, `工作階段 ${dDaily.sessions[i] ?? 0}`]);
      });
      const dFunnel = charts.funnel || {};
      (dFunnel.labels || []).forEach((lbl, i) => {
        rows.push(['轉換漏斗', lbl, dFunnel.values[i] ?? 0, '不重複工作階段']);
      });
      const dTypes = charts.types || {};
      (dTypes.labels || []).forEach((lbl, i) => {
        rows.push(['事件排行', lbl, dTypes.values[i] ?? 0, '次']);
      });
      const dPages = charts.pages || {};
      (dPages.labels || []).forEach((lbl, i) => {
        rows.push(['頁面熱度', lbl, dPages.values[i] ?? 0, `觸及階段 ${dPages.sessions[i] ?? 0}`]);
      });
      const dDur = charts.duration || {};
      (dDur.labels || []).forEach((lbl, i) => {
        rows.push(['停留秒數', lbl, dDur.values[i] ?? 0, `中位數 ${dDur.medians[i] ?? 0}s / ${dDur.counts[i] ?? 0} 筆區段`]);
      });
      const dFb = charts.feedback || {};
      (dFb.labels || []).forEach((lbl, i) => {
        rows.push(['回饋統計', lbl, `讚 ${dFb.likes[i] ?? 0} / 倒讚 ${dFb.dislikes[i] ?? 0}`, '']);
      });
      (exportSummary.games_summary || []).forEach((g) => {
        rows.push([
          '遊戲健康度',
          g.title,
          g.health_label,
          `詳情 ${g.detail_views} / 啟動 ${g.launch_clicks} (首${g.home_launch_clicks ?? 0}/詳${g.detail_launch_clicks ?? 0}) / 確認 ${g.confirm_clicks} / 遊玩 ${g.play_views} / 額外互動 ${g.extra_actions ?? 0}`,
        ]);
      });
      downloadCsv(`igamer-stats-${state.phase}-${state.timeRange}.csv`, rows);
      setExportStatus('已下載完整統計 CSV');
    });
  }

  const exportFbBtn = document.getElementById('igExportFeedbackCsvBtn');
  if (exportFbBtn) {
    exportFbBtn.addEventListener('click', () => {
      const base = window.IG_EXPORT_FEEDBACK_CSV_URL || '/admin/dashboard/export/feedback/';
      const pageVal = fbPageSelect ? fbPageSelect.value : 'all';
      const params = new URLSearchParams({
        phase: state.phase,
        range: state.timeRange,
        rating: fbRatingFilter || 'all',
        page: pageVal || 'all',
      });
      const a = document.createElement('a');
      a.href = `${base}?${params.toString()}`;
      a.download = `igamer-feedback-${state.phase}-${state.timeRange}.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      setExportStatus('正在下載全量回饋 CSV');
    });
  }

  // 5. Gemini API Key Config (model & thinking level are fixed server-side)
  const keyInput = document.getElementById('igGeminiKeyInput');
  const toggleVisBtn = document.getElementById('igToggleKeyVisBtn');
  const clearKeyBtn = document.getElementById('igClearKeyBtn');
  const persistChk = document.getElementById('igPersistKeySession');
  const forceLocalChk = document.getElementById('igForceLocalMode');
  const modeBadge = document.getElementById('igAgentModeBadge');
  const SESSION_KEY_NAME = 'ig_gemini_api_key';

  function refreshModeBadge() {
    if (!modeBadge) return;
    if (forceLocalChk && forceLocalChk.checked) {
      modeBadge.className = 'ig-badge ig-badge--slate';
      modeBadge.textContent = '🧭 離線規則模式（手動）';
      return;
    }
    const hasPersonalKey = Boolean(keyInput && keyInput.value.trim());
    if (hasPersonalKey) {
      modeBadge.className = 'ig-badge ig-badge--green';
      modeBadge.textContent = '✨ 個人 Gemini Key 就緒';
    } else if (aiConfig.server_key_configured) {
      modeBadge.className = 'ig-badge ig-badge--green';
      modeBadge.textContent = '✨ 伺服器 Gemini 就緒';
    } else {
      modeBadge.className = 'ig-badge ig-badge--slate';
      modeBadge.textContent = '🧭 離線規則模式';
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
        if (persistChk.checked && keyInput.value.trim()) {
          sessionStorage.setItem(SESSION_KEY_NAME, keyInput.value.trim());
        } else {
          sessionStorage.removeItem(SESSION_KEY_NAME);
        }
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

  if (forceLocalChk) {
    forceLocalChk.addEventListener('change', refreshModeBadge);
  }

  refreshModeBadge();

  // 6. Agent 2 Skeleton Engine & SSE Stream Client
  const agentForm = document.getElementById('igAgentForm');
  const agentSendBtn = document.getElementById('igAgentSendBtn');
  const agentStopBtn = document.getElementById('igAgentStopBtn');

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

    // text_report / generic initial skeleton (NO fake numbers or text)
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
    h4.textContent = card.title || '工具查詢結果';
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
      if (act.kind === 'switch_view' && act.target_view_id) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'ig-action-pill';
        btn.textContent = `📌 ${act.label}`;
        btn.addEventListener('click', () => {
          switchWorkspaceView(act.target_view_id, true);
          if (act.followup_question) {
            if (agentInput) agentInput.value = act.followup_question;
            submitAgentQuestion(act.followup_question);
          }
        });
        actionsContainer.appendChild(btn);
      } else if (act.kind === 'navigate' && typeof act.url === 'string' && act.url.startsWith('/') && !act.url.startsWith('//') && !/[\\\x00]/.test(act.url)) {
        const a = document.createElement('a');
        a.className = 'ig-action-pill';
        a.href = act.url;
        a.textContent = `↗ ${act.label}`;
        actionsContainer.appendChild(a);
      }
    });
  }

  async function submitAgentQuestion(rawMessage, forceLocalArg = false) {
    const forceLocal = Boolean(forceLocalArg || (forceLocalChk && forceLocalChk.checked));
    const question = (rawMessage || '').trim();
    if (!question || !msgContainer) return;

    if (state.activeAbort) {
      state.activeAbort.abort();
      state.activeAbort = null;
    }

    const boundContextKey = getContextKey();
    const boundViewId = state.viewId;
    const boundViewType = state.viewType;
    const boundPhase = state.phase;
    const boundRange = state.timeRange;

    // Switch to Agent pane automatically on small screens
    if (window.innerWidth <= 1100) {
      root.setAttribute('data-mobile-pane', 'agent');
      document.querySelectorAll('.ig-pane-tab').forEach((t) => {
        t.classList.toggle('active', t.getAttribute('data-pane-target') === 'agent');
      });
    }

    const userBubble = document.createElement('div');
    userBubble.className = 'ig-msg-user';
    userBubble.textContent = question;
    msgContainer.appendChild(userBubble);

    // t=0ms: Immediately render Assistant card with bound context label, pulsing status, and blank Shimmer Skeleton
    const aiCard = document.createElement('div');
    aiCard.className = 'ig-msg-ai';

    const metaBar = document.createElement('div');
    metaBar.className = 'ig-ai-meta-bar';
    const ctxTag = document.createElement('span');
    ctxTag.textContent = `鎖定：${VIEW_LABELS[boundViewId] || boundViewId}`;
    metaBar.appendChild(ctxTag);
    aiCard.appendChild(metaBar);

    const statusLine = document.createElement('div');
    statusLine.className = 'ig-ai-status';
    const dot = document.createElement('span');
    dot.className = 'ig-pulse-dot';
    const statusText = document.createElement('span');
    statusText.textContent = 'Agent 思考中，正在拆解目前介面需求…';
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
    textBody.className = 'ig-ai-text-body';
    textBody.hidden = true;
    aiCard.appendChild(textBody);

    const actionsRow = document.createElement('div');
    actionsRow.className = 'ig-ai-actions';
    aiCard.appendChild(actionsRow);

    msgContainer.appendChild(aiCard);
    msgContainer.scrollTop = msgContainer.scrollHeight;

    if (agentInput) agentInput.value = '';
    if (agentSendBtn) agentSendBtn.disabled = true;
    if (agentStopBtn) agentStopBtn.hidden = false;

    const controller = new AbortController();
    state.activeAbort = controller;

    const callSlotMap = {};
    const stepItemMap = {};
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
          const realCard = renderEvidenceCard(payload.card);
          if (slot && slot.parentNode) slot.replaceWith(realCard);
          else toolSlots.appendChild(realCard);
        } else if (slot) {
          slot.remove();
        }
        if (Array.isArray(payload.actions) && payload.actions.length) {
          renderActionButtons(actionsRow, payload.actions);
        }
      } else if (evName === 'text_start') {
        clearInitialSkeleton();
        if (textBody.hidden) {
          textBody.hidden = false;
          if (!fullText) {
            // Keep placeholder until first delta arrives
            const textSkel = createShapeSkeleton('text_report');
            textSkel.classList.add('ig-text-pending-skel');
            textBody.appendChild(textSkel);
          }
        }
      } else if (evName === 'delta') {
        clearInitialSkeleton();
        textBody.hidden = false;
        const pendingSkel = textBody.querySelector('.ig-text-pending-skel');
        if (pendingSkel) pendingSkel.remove();
        fullText += payload.text || '';
        textBody.textContent = fullText;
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
            if (state.viewId !== boundViewId) switchWorkspaceView(boundViewId, false);
            submitAgentQuestion(question, true);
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

        // Store clean plain-text history under current context_key only
        if (fullText) {
          const bucket = state.historiesByContext[boundContextKey] || [];
          bucket.push({ role: 'user', text: question }, { role: 'assistant', text: fullText });
          state.historiesByContext[boundContextKey] = bucket.slice(-4);
        }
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
          context_key: boundContextKey,
          history: state.historiesByContext[boundContextKey] || [],
          force_local: forceLocal,
          active_context: {
            view_type: boundViewType,
            view_id: boundViewId,
            phase: boundPhase,
            time_range: boundRange,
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
          const parsed = JSON.parse(dataLines.join('\n'));
          handleSseEvent(evName, parsed);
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
      if (buffer.trim()) {
        processSseFrame(buffer);
      }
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
      if (state.activeAbort === controller) {
        state.activeAbort = null;
        if (agentSendBtn) agentSendBtn.disabled = false;
        if (agentStopBtn) agentStopBtn.hidden = true;
      }
    }
  }

  if (agentForm && agentInput) {
    agentForm.addEventListener('submit', (e) => {
      e.preventDefault();
      submitAgentQuestion(agentInput.value);
    });
    agentInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        submitAgentQuestion(agentInput.value);
      }
    });
  }

  if (agentStopBtn) {
    agentStopBtn.addEventListener('click', () => {
      if (state.activeAbort) {
        state.activeAbort.abort();
      }
    });
  }
})();
