(() => {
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
