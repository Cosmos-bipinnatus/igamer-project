import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createDomEnv, flushMicrotasks } from './helpers.mjs';

const FEEDBACK_HTML = `<!DOCTYPE html><html><body>
  <form id="siteFeedbackForm">
    <label class="rating-pill"><input type="radio" name="rating" value="like" /> 喜歡</label>
    <label class="rating-pill"><input type="radio" name="rating" value="dislike" /> 改進</label>
    <textarea id="siteFeedbackComment"></textarea>
    <span id="siteFeedbackCount"></span>
    <span id="siteFeedbackStatus"></span>
    <button id="siteFeedbackSubmit" type="submit">送出</button>
  </form>
</body></html>`;

test('feedback form updates live character counter and flags near-limit state', async () => {
  const env = createDomEnv({ html: FEEDBACK_HTML, globals: { IGAMER_PAGE: 'home', IGAMER_GAME_ID: 0 } });
  try {
    env.loadScript('static/feedback.js');
    await env.waitDomReady();

    const textarea = env.window.document.getElementById('siteFeedbackComment');
    const counter = env.window.document.getElementById('siteFeedbackCount');
    assert.equal(counter.textContent, '0 / 2000');

    textarea.value = 'a'.repeat(1850);
    textarea.dispatchEvent(new env.window.Event('input', { bubbles: true }));
    assert.equal(counter.textContent, '1850 / 2000');
    assert.equal(counter.classList.contains('is-near-limit'), true);
  } finally {
    env.cleanup();
  }
});

test('feedback form validates required fields and submits payload with test_phase', async () => {
  const tracked = [];
  const posted = [];
  const env = createDomEnv({
    html: FEEDBACK_HTML,
    globals: {
      IGAMER_PAGE: 'detail',
      IGAMER_GAME_ID: 7,
      IGAMER_TRACK_PHASE: 'live',
      UITracker: {
        getPhase: () => 'live',
        track: (t, target, data) => tracked.push({ t, target, data }),
      },
      postJson: async (url, payload) => {
        posted.push({ url, payload });
        return { success: true, id: 42 };
      },
    },
  });
  try {
    env.loadScript('static/feedback.js');
    await env.waitDomReady();

    const form = env.window.document.getElementById('siteFeedbackForm');
    const status = env.window.document.getElementById('siteFeedbackStatus');
    const textarea = env.window.document.getElementById('siteFeedbackComment');

    // Empty submit fails client validation
    form.dispatchEvent(new env.window.Event('submit', { bubbles: true, cancelable: true }));
    await flushMicrotasks();
    assert.equal(posted.length, 0);
    assert.ok(status.className.includes('is-error'));
    assert.equal(tracked[0].t, 'form_invalid');

    // Valid submit posts payload and shows success
    form.querySelector('input[value="like"]').checked = true;
    textarea.value = '整體體驗很好';
    form.dispatchEvent(new env.window.Event('submit', { bubbles: true, cancelable: true }));
    await flushMicrotasks();
    assert.equal(posted.length, 1);
    assert.equal(posted[0].url, '/api/feedback/');
    assert.deepEqual(JSON.parse(JSON.stringify(posted[0].payload)), {
      page_id: 'detail',
      rating: 'like',
      comment: '整體體驗很好',
      test_phase: 'live',
      game_id: 7,
    });
    assert.ok(status.textContent.includes('#42'));
    assert.ok(status.className.includes('is-success'));
  } finally {
    env.cleanup();
  }
});
