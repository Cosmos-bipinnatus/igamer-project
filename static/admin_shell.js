(() => {
  const body = document.body;
  const sidebar = document.getElementById('ig-admin-sidebar');
  const toggleBtn = document.getElementById('ig-sidebar-toggle');
  const mobileBtn = document.getElementById('ig-mobile-menu-btn');
  const backdrop = document.getElementById('ig-sidebar-backdrop');
  const tooltip = document.getElementById('ig-sidebar-tooltip');
  const logoutForm = document.getElementById('logout-form');

  if (logoutForm) {
    logoutForm.addEventListener('submit', () => {
      try {
        sessionStorage.removeItem('ig_gemini_api_key');
      } catch (e) {}
    });
  }

  function getCookie(name) {
    const match = document.cookie.match(new RegExp('(?:^|; )' + name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '=([^;]*)'));
    return match ? decodeURIComponent(match[1]) : '';
  }

  // S1 Sidebar collapse / expand & context-aware auto-collapse on <1440px dashboard
  const STORAGE_KEY = 'ig_sidebar_collapsed';
  function applyCollapsedState(collapsed) {
    body.classList.toggle('ig-sidebar-collapsed', collapsed);
    if (toggleBtn) {
      toggleBtn.setAttribute('aria-expanded', collapsed ? 'false' : 'true');
      const icon = toggleBtn.querySelector('.ig-toggle-icon');
      if (icon) icon.textContent = collapsed ? '»' : '«';
    }
    window.dispatchEvent(new CustomEvent('ig:sidebar-toggled', { detail: { collapsed } }));
  }

  if (sidebar) {
    let saved = null;
    try {
      saved = sessionStorage.getItem(STORAGE_KEY);
    } catch (e) {}
    const shouldDefaultCollapse = Boolean(window.IG_IS_DASHBOARD) && window.innerWidth < 1440;
    const initialCollapsed = saved !== null ? saved === '1' : shouldDefaultCollapse;
    applyCollapsedState(initialCollapsed);

    if (toggleBtn) {
      toggleBtn.addEventListener('click', () => {
        const next = !body.classList.contains('ig-sidebar-collapsed');
        applyCollapsedState(next);
        try {
          sessionStorage.setItem(STORAGE_KEY, next ? '1' : '0');
        } catch (e) {}
        hideTooltip();
      });
    }

    // Mobile Drawer
    function setMobileOpen(open) {
      body.classList.toggle('ig-sidebar-mobile-open', open);
      if (backdrop) backdrop.hidden = !open;
      if (mobileBtn) mobileBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
    }
    if (mobileBtn) {
      mobileBtn.addEventListener('click', () => {
        setMobileOpen(!body.classList.contains('ig-sidebar-mobile-open'));
      });
    }
    if (backdrop) {
      backdrop.addEventListener('click', () => setMobileOpen(false));
    }

    // Body-level Portal Tooltip for collapsed sidebar (never clipped by overflow-y)
    let activeTooltipEl = null;
    function showTooltip(target) {
      if (!tooltip || !body.classList.contains('ig-sidebar-collapsed') || window.innerWidth <= 767) return;
      const text = target.getAttribute('data-tooltip');
      if (!text) return;
      const rect = target.getBoundingClientRect();
      tooltip.textContent = text;
      tooltip.style.top = `${Math.round(rect.top + rect.height / 2)}px`;
      tooltip.style.left = `${Math.round(rect.right + 10)}px`;
      tooltip.hidden = false;
      activeTooltipEl = target;
    }

    function hideTooltip() {
      if (!tooltip) return;
      tooltip.hidden = true;
      activeTooltipEl = null;
    }

    sidebar.addEventListener('mouseover', (e) => {
      const target = e.target.closest('[data-tooltip]');
      if (target && target !== activeTooltipEl) showTooltip(target);
    });
    sidebar.addEventListener('mouseout', (e) => {
      if (!activeTooltipEl) return;
      const related = e.relatedTarget;
      if (!related || !activeTooltipEl.contains(related)) hideTooltip();
    });
    sidebar.addEventListener('focusin', (e) => {
      const target = e.target.closest('[data-tooltip]');
      if (target) showTooltip(target);
    });
    sidebar.addEventListener('focusout', () => hideTooltip());
    sidebar.addEventListener('scroll', () => hideTooltip(), { passive: true });
    window.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        hideTooltip();
        setMobileOpen(false);
      }
    });

    // Smooth in-page view switch when already on dashboard
    if (window.IG_IS_DASHBOARD) {
      sidebar.querySelectorAll('[data-dash-view]').forEach((link) => {
        link.addEventListener('click', (e) => {
          const vid = link.getAttribute('data-dash-view');
          if (!vid || typeof window.igSwitchDashboardView !== 'function') return;
          e.preventDefault();
          window.igSwitchDashboardView(vid);
          sidebar.querySelectorAll('[data-dash-view]').forEach((el) => el.classList.remove('active'));
          link.classList.add('active');
          setMobileOpen(false);
        });
      });
    }
  }

  // Top Bar Agent 1: Global Quick Navigation Command Bar (Ctrl+K)
  const navAgent = document.getElementById('ig-nav-agent');
  const navForm = document.getElementById('ig-nav-agent-form');
  const navInput = document.getElementById('ig-nav-agent-input');
  const navPopover = document.getElementById('ig-nav-agent-popover');
  const navResults = document.getElementById('ig-nav-agent-results');

  if (navAgent && navForm && navInput && navPopover && navResults) {
    let navAbort = null;

    function openPopover() {
      navPopover.hidden = false;
    }
    function closePopover() {
      navPopover.hidden = true;
    }

    function renderNavSkeleton(queryText) {
      navResults.replaceChildren();
      const status = document.createElement('div');
      status.className = 'ig-nav-status-line';
      status.textContent = `◉ 導覽 Agent 正在搜尋「${queryText.slice(0, 30)}」的站內入口…`;
      navResults.appendChild(status);
      for (let i = 0; i < 2; i += 1) {
        const skel = document.createElement('div');
        skel.className = 'ig-skel';
        skel.style.height = '44px';
        navResults.appendChild(skel);
      }
    }

    function renderNavResults(payload) {
      navResults.replaceChildren();
      if (payload.text) {
        const msg = document.createElement('div');
        msg.className = 'ig-nav-status-line';
        msg.textContent = payload.text;
        navResults.appendChild(msg);
      }
      const actions = Array.isArray(payload.actions) ? payload.actions : [];
      if (!actions.length) {
        const empty = document.createElement('div');
        empty.className = 'ig-nav-status-line';
        empty.textContent = '找不到對應頁面，請換個關鍵字（例如：漏斗、倒讚、遊戲、會員、事件）。';
        navResults.appendChild(empty);
        return;
      }
      actions.forEach((act) => {
        if (!act || typeof act.url !== 'string' || !act.url.startsWith('/') || act.url.startsWith('//') || /[\\\x00]/.test(act.url)) return;
        const a = document.createElement('a');
        a.className = 'ig-nav-result-link';
        a.href = act.url;
        const info = document.createElement('div');
        const title = document.createElement('strong');
        title.textContent = act.label || act.url;
        const sub = document.createElement('small');
        sub.textContent = act.subtitle || '';
        info.appendChild(title);
        info.appendChild(sub);
        const arrow = document.createElement('span');
        arrow.textContent = '→';
        a.appendChild(info);
        a.appendChild(arrow);
        navResults.appendChild(a);
      });
    }

    async function runGlobalNav(queryText) {
      const q = (queryText || '').trim();
      if (!q) {
        openPopover();
        return;
      }
      openPopover();
      renderNavSkeleton(q);

      if (navAbort) navAbort.abort();
      navAbort = new AbortController();

      try {
        const resp = await fetch(window.IG_AGENT_NAV_URL || '/admin/api/agent/nav/', {
          method: 'POST',
          credentials: 'same-origin',
          signal: navAbort.signal,
          headers: {
            'Content-Type': 'application/json',
            'X-CSRFToken': getCookie('csrftoken'),
          },
          body: JSON.stringify({ query: q }),
        });
        const data = await resp.json();
        if (!resp.ok || !data.ok) {
          navResults.replaceChildren();
          const err = document.createElement('div');
          err.className = 'ig-nav-status-line';
          err.textContent = data.error || '導覽查詢失敗，請稍後再試。';
          navResults.appendChild(err);
          return;
        }
        renderNavResults(data);
      } catch (err) {
        if (err && err.name === 'AbortError') return;
        navResults.replaceChildren();
        const msg = document.createElement('div');
        msg.className = 'ig-nav-status-line';
        msg.textContent = '網路異常，無法完成導覽查詢。';
        navResults.appendChild(msg);
      }
    }

    navInput.addEventListener('focus', () => openPopover());
    navForm.addEventListener('submit', (e) => {
      e.preventDefault();
      runGlobalNav(navInput.value);
    });

    navPopover.querySelectorAll('[data-nav-query]').forEach((chip) => {
      chip.addEventListener('click', () => {
        const q = chip.getAttribute('data-nav-query') || '';
        navInput.value = q;
        runGlobalNav(q);
      });
    });

    document.addEventListener('click', (e) => {
      if (!navAgent.contains(e.target)) closePopover();
    });

    window.addEventListener('keydown', (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        navInput.focus();
        navInput.select();
        openPopover();
      } else if (e.key === 'Escape' && !navPopover.hidden) {
        closePopover();
        navInput.blur();
      }
    });
  }
})();
