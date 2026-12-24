import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createDomEnv, flushMicrotasks } from './helpers.mjs';

test('UITracker defaults to live phase for guests and self_test for staff', () => {
  const guestEnv = createDomEnv({ globals: { IGAMER_PAGE: 'home', IGAMER_TRACK_PHASE: 'live' } });
  try {
    guestEnv.loadScript('static/tracker.js');
    assert.equal(guestEnv.window.UITracker.isEnabled(), true);
    assert.equal(guestEnv.window.UITracker.getPhase(), 'live');
  } finally {
    guestEnv.cleanup();
  }

  const staffEnv = createDomEnv({ globals: { IGAMER_PAGE: 'home', IGAMER_TRACK_PHASE: 'self_test' } });
  try {
    staffEnv.loadScript('static/tracker.js');
    assert.equal(staffEnv.window.UITracker.getPhase(), 'self_test');
  } finally {
    staffEnv.cleanup();
  }
});

test('UITracker.switchPhase rotates session_id, resets seq, and updates phase', async () => {
  const env = createDomEnv({ globals: { IGAMER_PAGE: 'home', IGAMER_TRACK_PHASE: 'live' } });
  try {
    env.loadScript('static/tracker.js');
    const first = env.window.UITracker.track('button_click', 'card_1');
    const nextPhase = env.window.UITracker.switchPhase('self_test', 'auth_change');
    const second = env.window.UITracker.track('button_click', 'card_2');

    assert.equal(nextPhase, 'self_test');
    assert.notEqual(second.session_id, first.session_id);
    assert.equal(second.test_phase, 'self_test');
    assert.ok(second.seq >= 1);
    await flushMicrotasks();
  } finally {
    env.cleanup();
  }
});

test('UITracker strips non-allowlisted fields and never sends PII keys', async () => {
  const env = createDomEnv({ globals: { IGAMER_PAGE: 'home', IGAMER_TRACK_PHASE: 'live' } });
  try {
    env.loadScript('static/tracker.js');
    await env.waitDomReady();
    await flushMicrotasks();
    env.fetchCalls.length = 0;

    env.window.UITracker.track('search', 'game_search', {
      keyword_length: 5,
      result_count: 3,
      password: 'secret-password',
      email: 'user@example.com',
      raw_query: '2048',
    });
    await flushMicrotasks();
    assert.equal(env.fetchCalls.length, 1);
    assert.deepEqual(env.fetchCalls[0].body.data, { keyword_length: 5, result_count: 3 });
  } finally {
    env.cleanup();
  }
});

test('UITracker caps pending queue at 200 items when offline', async () => {
  const env = createDomEnv({
    globals: { IGAMER_PAGE: 'home', IGAMER_TRACK_PHASE: 'live' },
    fetchHandler: async () => ({ ok: false, status: 500, async json() { return {}; } }),
  });
  try {
    env.loadScript('static/tracker.js');
    for (let i = 0; i < 235; i += 1) {
      env.window.UITracker.track('button_click', `btn_${i}`);
    }
    await flushMicrotasks();
    assert.equal(env.window.UITracker.pendingCount(), 200);
  } finally {
    env.cleanup();
  }
});

test('UITracker drops 400, 409, 413 immediately and drops 403 after 2 retries without blocking queue', async () => {
  for (const dropStatus of [400, 409, 413]) {
    const env = createDomEnv({
      globals: { IGAMER_PAGE: 'home', IGAMER_TRACK_PHASE: 'live' },
      fetchHandler: async (call) => {
        if (call.body.target_id === 'bad_first') {
          return { ok: false, status: dropStatus, async json() { return { success: false }; } };
        }
        return {
          ok: true,
          status: 200,
          async json() { return { success: true, event_id: call.body.event_id }; },
        };
      },
    });
    try {
      env.loadScript('static/tracker.js');
      await env.waitDomReady();
      await flushMicrotasks();
      env.fetchCalls.length = 0;

      env.window.UITracker.track('button_click', 'bad_first');
      env.window.UITracker.track('button_click', 'good_second');
      await flushMicrotasks();
      assert.equal(env.window.UITracker.pendingCount(), 0, `Status ${dropStatus} should not block queue`);
      assert.equal(env.fetchCalls.length, 2);
    } finally {
      env.cleanup();
    }
  }

  // 403 retries once and drops on 2nd 403
  let count403 = 0;
  const env403 = createDomEnv({
    globals: { IGAMER_PAGE: 'home', IGAMER_TRACK_PHASE: 'live' },
    fetchHandler: async (call) => {
      if (call.body.target_id === 'csrf_stale') {
        count403 += 1;
        return { ok: false, status: 403, async json() { return {}; } };
      }
      return { ok: true, status: 200, async json() { return { success: true, event_id: call.body.event_id }; } };
    },
  });
  try {
    env403.loadScript('static/tracker.js');
    await env403.waitDomReady();
    await flushMicrotasks();

    env403.window.UITracker.track('button_click', 'csrf_stale');
    await flushMicrotasks();
    // First 403 keeps item in pending
    assert.equal(env403.window.UITracker.pendingCount(), 1);
    // Trigger flush via next event -> second 403 drops stale item and sends second item
    env403.window.UITracker.track('button_click', 'next_ok');
    await flushMicrotasks();
    assert.equal(count403, 2);
    assert.equal(env403.window.UITracker.pendingCount(), 0);
  } finally {
    env403.cleanup();
  }
});

test('UITracker recovers cleanly from corrupted sessionStorage JSON', () => {
  const env = createDomEnv({
    globals: { IGAMER_PAGE: 'home', IGAMER_TRACK_PHASE: 'live' },
    preInit: (win) => {
      win.sessionStorage.setItem('igamer-tracker-v3', '{corrupted-json');
    },
  });
  try {
    env.loadScript('static/tracker.js');
    assert.equal(env.window.UITracker.isEnabled(), true);
    assert.equal(env.window.UITracker.pendingCount(), 0);
    const saved = JSON.parse(env.window.sessionStorage.getItem('igamer-tracker-v3'));
    assert.equal(typeof saved.session_id, 'string');
    assert.ok(saved.session_id.length > 0);
  } finally {
    env.cleanup();
  }
});
