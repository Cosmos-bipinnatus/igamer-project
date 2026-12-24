/* Default-on, privacy-safe background event tracking; never store form values or PII. */
(() => {
  const KEY = 'igamer-tracker-v3';
  const MAX_PENDING = 200;
  const MAX_403_RETRIES = 2;
  const VALID_PHASES = new Set(['live', 'peer_test', 'self_test']);
  const ALLOWED_FIELDS = [
    'game_id', 'keyword_length', 'result_count', 'visible_ms',
    'reason', 'field', 'mode', 'rating', 'sort', 'category',
  ];

  const resolveDefaultPhase = () => (
    window.IGAMER_TRACK_PHASE === 'self_test' ? 'self_test' : 'live'
  );
  const page = () => window.IGAMER_PAGE || 'home';
  const uuid = () => (
    globalThis.crypto?.randomUUID?.()
    || `${Date.now()}-${Math.random().toString(36).slice(2)}-${Math.random().toString(36).slice(2)}`
  );
  const csrf = () => decodeURIComponent(
    (document.cookie.match(/(?:^|; )csrftoken=([^;]*)/) || [])[1] || ''
  );

  const fresh = () => ({
    enabled: true,
    manual_stopped: false,
    session_id: uuid(),
    seq: 0,
    phase: resolveDefaultPhase(),
    pending: [],
  });

  let state = fresh();
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY));
    if (saved && typeof saved.session_id === 'string' && saved.session_id && Array.isArray(saved.pending)) {
      state = {
        enabled: saved.manual_stopped ? false : true,
        manual_stopped: Boolean(saved.manual_stopped),
        session_id: saved.session_id,
        seq: Number.isInteger(saved.seq) && saved.seq >= 0 ? saved.seq : 0,
        phase: VALID_PHASES.has(saved.phase) ? saved.phase : resolveDefaultPhase(),
        pending: saved.pending.slice(-MAX_PENDING),
      };
      if (!state.manual_stopped) {
        state.enabled = true;
        state.phase = resolveDefaultPhase();
      }
    }
  } catch (_) {
    state = fresh();
  }

  let visibleStart = null;
  let sending = false;
  let searchTimer;
  let authInvalidTimer;
  const retryCounts = new Map();

  function capPending() {
    if (state.pending.length > MAX_PENDING) {
      state.pending = state.pending.slice(-MAX_PENDING);
    }
  }

  function save() {
    try {
      capPending();
      sessionStorage.setItem(KEY, JSON.stringify(state));
    } catch (_) {
      // Storage quota exceeded or unavailable; keep running in memory.
    }
  }

  async function sendEvent(event) {
    const response = await fetch('/api/events/', {
      method: 'POST',
      credentials: 'same-origin',
      headers: {
        'Content-Type': 'application/json',
        'X-CSRFToken': csrf(),
      },
      body: JSON.stringify(event),
      keepalive: true,
    });
    if (response.status === 400 || response.status === 409 || response.status === 413) {
      return { drop: true, status: response.status };
    }
    if (response.status === 403) {
      const tries = (retryCounts.get(event.event_id) || 0) + 1;
      retryCounts.set(event.event_id, tries);
      if (tries >= MAX_403_RETRIES) {
        retryCounts.delete(event.event_id);
        return { drop: true, status: response.status };
      }
      throw new Error('HTTP 403');
    }
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    retryCounts.delete(event.event_id);
    const result = await response.json();
    if (!result.success || result.event_id !== event.event_id) {
      throw new Error('API 未確認事件');
    }
    return { drop: false };
  }

  async function flush() {
    if (sending || !state.pending.length) return;
    sending = true;
    try {
      while (state.pending.length) {
        const event = state.pending[0];
        const res = await sendEvent(event);
        if (res && res.drop) {
          console.warn('[UITracker] 捨棄不可重試事件', res.status, event.event_id);
        }
        state.pending = state.pending.filter((e) => e.event_id !== event.event_id);
        save();
      }
    } catch (_) {
      // Keep pending queue for next retry cycle.
    } finally {
      sending = false;
    }
  }

  function track(event_type, target_id = '', data = {}, options = {}) {
    if (!state.enabled) return;
    const safe = Object.fromEntries(
      Object.entries(data || {}).filter(([key]) => ALLOWED_FIELDS.includes(key))
    );
    const event = {
      event_id: uuid(),
      session_id: state.session_id,
      seq: ++state.seq,
      event_type,
      page_id: page(),
      target_id,
      occurred_at: new Date().toISOString(),
      ui_version: 'v3',
      test_phase: state.phase,
      data: safe,
    };
    state.pending.push(event);
    capPending();
    save();
    console.debug('[UITracker]', event);
    if (options.forceKeepalive && sending) {
      // Server deduplicates by event_id, so an extra keepalive beacon is safe on unload.
      sendEvent(event).then((res) => {
        if (res) {
          state.pending = state.pending.filter((e) => e.event_id !== event.event_id);
          save();
        }
      }).catch(() => {});
    } else {
      flush();
    }
    return event;
  }

  function begin() {
    if (state.enabled && !document.hidden && visibleStart === null) {
      visibleStart = performance.now();
    }
  }

  function settle(reason) {
    if (visibleStart === null) return;
    const ms = Math.round(performance.now() - visibleStart);
    visibleStart = null;
    if (ms > 0) {
      return track(
        'page_duration',
        'page',
        { visible_ms: ms, reason },
        { forceKeepalive: reason === 'pagehide' || reason === 'hidden' }
      );
    }
  }

  function pageView() {
    track(
      'page_view',
      'page',
      window.IGAMER_GAME_ID ? { game_id: window.IGAMER_GAME_ID } : {}
    );
  }

  function setPhase(phase) {
    if (!VALID_PHASES.has(phase)) return state.phase;
    state.phase = phase;
    save();
    return state.phase;
  }

  function switchPhase(phase, reason = 'phase_change') {
    if (!VALID_PHASES.has(phase) || phase === state.phase) return state.phase;
    if (state.enabled) {
      settle(reason);
    }
    state.phase = phase;
    state.session_id = uuid();
    state.seq = 0;
    save();
    if (state.enabled) {
      pageView();
      begin();
    }
    return state.phase;
  }

  function start(phase) {
    const nextPhase = VALID_PHASES.has(phase) ? phase : resolveDefaultPhase();
    state.enabled = true;
    state.manual_stopped = false;
    state.session_id = uuid();
    state.seq = 0;
    state.phase = nextPhase;
    save();
    pageView();
    begin();
  }

  function stop() {
    if (!state.enabled && state.manual_stopped) return;
    clearTimeout(searchTimer);
    clearTimeout(authInvalidTimer);
    settle('stop');
    state.enabled = false;
    state.manual_stopped = true;
    save();
    flush();
  }

  function reset() {
    state.pending = [];
    retryCounts.clear();
    state.session_id = uuid();
    state.seq = 0;
    save();
  }

  save();

  window.UITracker = {
    start,
    stop,
    setPhase,
    switchPhase,
    isEnabled: () => state.enabled,
    getPhase: () => state.phase || resolveDefaultPhase(),
    track,
    pendingCount: () => state.pending.length,
    reset,
  };

  document.addEventListener('visibilitychange', () => {
    if (document.hidden) {
      settle('hidden');
    } else {
      begin();
      flush();
    }
  });
  window.addEventListener('pagehide', () => {
    settle('pagehide');
  });
  window.addEventListener('pageshow', (e) => {
    if (e.persisted && state.enabled) {
      pageView();
      begin();
      flush();
    }
  });
  window.addEventListener('online', flush);
  setInterval(flush, 10000);

  document.addEventListener('DOMContentLoaded', () => {
    const searchInput = document.getElementById('searchInput');
    if (searchInput) {
      searchInput.addEventListener('input', () => {
        clearTimeout(searchTimer);
        if (state.enabled) {
          searchTimer = setTimeout(() => {
            const len = searchInput.value.trim().length;
            if (len > 0) {
              const count = Array.isArray(window.filteredGames)
                ? window.filteredGames.length
                : (typeof filteredGames !== 'undefined' && Array.isArray(filteredGames) ? filteredGames.length : 0);
              track('search', 'game_search', { keyword_length: len, result_count: count });
            }
          }, 500);
        }
      });
    }

    const sortSelect = document.getElementById('sortSelect');
    if (sortSelect) {
      sortSelect.addEventListener('change', (e) => {
        const count = Array.isArray(window.filteredGames)
          ? window.filteredGames.length
          : (typeof filteredGames !== 'undefined' && Array.isArray(filteredGames) ? filteredGames.length : 0);
        track('filter_change', 'game_sort', { sort: e.target.value, result_count: count });
      });
    }

    const authForm = document.getElementById('authForm');
    if (authForm) {
      authForm.addEventListener('invalid', () => {
        clearTimeout(authInvalidTimer);
        authInvalidTimer = setTimeout(() => track('form_invalid', 'auth_form', { field: 'auth' }), 50);
      }, true);
    }

    if (state.enabled) {
      pageView();
      begin();
    }
    flush();
  });
})();
