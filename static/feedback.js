document.addEventListener('DOMContentLoaded', () => {
  const form = document.getElementById('siteFeedbackForm');
  const status = document.getElementById('siteFeedbackStatus');
  const submit = document.getElementById('siteFeedbackSubmit');
  const commentEl = document.getElementById('siteFeedbackComment');
  const counterEl = document.getElementById('siteFeedbackCount');
  if (!form || !status || !submit || !commentEl) return;

  const updateCount = () => {
    if (!counterEl) return;
    const len = commentEl.value.length;
    counterEl.textContent = `${len} / 2000`;
    counterEl.classList.toggle('is-near-limit', len >= 1800);
  };
  const syncRatingPills = () => {
    form.querySelectorAll('.rating-pill').forEach((pill) => {
      const radio = pill.querySelector('input[type="radio"]');
      pill.classList.toggle('is-checked', Boolean(radio && radio.checked));
    });
  };
  form.querySelectorAll('input[name="rating"]').forEach((radio) => {
    radio.addEventListener('change', syncRatingPills);
  });
  form.addEventListener('reset', () => setTimeout(syncRatingPills, 0));
  commentEl.addEventListener('input', updateCount);
  updateCount();
  syncRatingPills();

  const setStatus = (msg, tone = '') => {
    status.textContent = msg;
    status.className = tone ? `feedback-status is-${tone}` : 'feedback-status';
  };

  let invalidTimer;
  form.addEventListener('invalid', () => {
    clearTimeout(invalidTimer);
    invalidTimer = setTimeout(
      () => window.UITracker?.track?.('form_invalid', 'feedback_form', { field: 'feedback' }),
      50
    );
  }, true);

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const rating = new FormData(form).get('rating');
    const comment = commentEl.value.trim();
    if (!rating || !comment || comment.length > 2000) {
      setStatus('請選擇評價並填寫 1～2000 字意見。', 'error');
      window.UITracker?.track?.('form_invalid', 'feedback_form', { field: 'feedback' });
      return;
    }
    submit.disabled = true;
    setStatus('傳送中…', 'info');
    try {
      const payload = {
        page_id: window.IGAMER_PAGE,
        rating,
        comment,
        test_phase: window.UITracker?.getPhase?.() || window.IGAMER_TRACK_PHASE || 'live',
        game_id: window.IGAMER_GAME_ID > 0 ? window.IGAMER_GAME_ID : null,
      };
      const result = await postJson('/api/feedback/', payload);
      if (!result.success) throw new Error('儲存失敗');
      window.UITracker?.track?.('form_validated', 'feedback_form', { field: 'feedback' });
      window.UITracker?.track?.('button_click', 'submit_feedback', { rating });
      form.reset();
      updateCount();
      setStatus(`感謝您的回饋！（編號 #${result.id}）`, 'success');
    } catch (err) {
      window.UITracker?.track?.('form_invalid', 'feedback_form', { field: 'feedback' });
      setStatus(err.message, 'error');
    } finally {
      submit.disabled = false;
    }
  });
});
