(() => {
  const root = document.getElementById('igDashboardRoot');
  const chartDataEl = document.getElementById('analytics-data');
  if (!root || !chartDataEl) return;

  const data = JSON.parse(chartDataEl.textContent);
  const exportSummaryEl = document.getElementById('analytics-export-summary');
  const exportSummary = exportSummaryEl ? JSON.parse(exportSummaryEl.textContent) : null;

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

  const state = {
    viewId: root.getAttribute('data-initial-view') || 'daily',
    viewType: (root.getAttribute('data-initial-view') || '').startsWith('snap_') ? 'snapshot' : 'chart',
    phase: root.getAttribute('data-phase') || 'all',
    timeRange: root.getAttribute('data-range') || 'all',
    charts: {},
    tableOpen: {},
    allTablesOpen: false,
    cdnFailed: Boolean(window.__igChartLoadFailed) || typeof window.Chart === 'undefined',
  };

  function getContextKey() {
    return `${state.viewType}:${state.viewId}:${state.phase}:${state.timeRange}`;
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

  // 2. View Switcher + Context Broadcast for Global Floating AI Widget
  function buildContextDetail() {
    return {
      viewId: state.viewId,
      viewType: state.viewType,
      phase: state.phase,
      timeRange: state.timeRange,
      viewLabel: VIEW_LABELS[state.viewId] || state.viewId,
      contextKey: getContextKey(),
    };
  }

  function switchWorkspaceView(viewId, highlight = false) {
    const btn = Array.from(document.querySelectorAll('.ig-view-btn')).find(
      (b) => b.getAttribute('data-view-id') === viewId
    );
    if (!btn) return;

    state.viewId = viewId;
    state.viewType = btn.getAttribute('data-view-type') || 'chart';

    document.querySelectorAll('.ig-view-btn').forEach((b) => {
      b.classList.toggle('active', b.getAttribute('data-view-id') === viewId);
    });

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

    // Update URL query ?view= without reload
    try {
      const url = new URL(window.location.href);
      url.searchParams.set('view', viewId);
      window.history.replaceState({}, '', url.toString());
    } catch (e) {}

    window.dispatchEvent(new CustomEvent('ig:dashboard-view-changed', { detail: buildContextDetail() }));
  }

  window.igGetDashboardContext = buildContextDetail;
  window.igSwitchDashboardView = (vid) => switchWorkspaceView(vid, true);

  document.querySelectorAll('.ig-view-btn').forEach((btn) => {
    btn.addEventListener('click', () => {
      switchWorkspaceView(btn.getAttribute('data-view-id'), false);
    });
  });

  // Initial view setup
  switchWorkspaceView(state.viewId, false);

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

})();
