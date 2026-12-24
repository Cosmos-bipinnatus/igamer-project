// 遊戲資料由 Django 從資料庫讀取，並安全嵌入目前網頁。
const GAMES_DATA = JSON.parse(document.getElementById('games-data').textContent);

let filteredGames = [...GAMES_DATA];
let currentCategory = '全部';
let currentUser = JSON.parse(document.getElementById('viewer-data').textContent);
let authMode = 'register';
let selectedGame = null;

document.addEventListener('DOMContentLoaded', () => {
  updateCategoryCounts();
  updateUserUI();
  setupSearchListeners();

  const params = new URLSearchParams(window.location.search);
  if (params.has('category')) {
    const requestedCat = params.get('category');
    currentCategory = requestedCat || '全部';
    document.getElementById('sectionTitle').textContent = currentCategory === '全部' ? '精選推薦遊戲' : `${currentCategory} 專區`;
    document.querySelectorAll('.nav-item').forEach((btn) => {
      btn.classList.toggle('active', btn.dataset.category === currentCategory);
    });
  }
  if (params.has('q')) {
    const input = document.getElementById('searchInput');
    input.value = params.get('q');
    document.getElementById('clearSearchBtn').classList.toggle('hidden', !input.value.trim());
  }

  applyFilters();

  if (window.IGAMER_PAGE === 'detail') renderGameDetail(window.IGAMER_GAME_ID);
  if (window.IGAMER_PAGE === 'play') {
    const game = GAMES_DATA.find((g) => g.id === window.IGAMER_GAME_ID);
    if (game) launchActiveGameplay(game);
  }
});

function updateCategoryCounts() {
  const counts = { '全部': GAMES_DATA.length };
  GAMES_DATA.forEach((g) => {
    counts[g.category] = (counts[g.category] || 0) + 1;
  });
  document.querySelectorAll('[data-count-for]').forEach((el) => {
    const cat = el.getAttribute('data-count-for');
    el.textContent = String(counts[cat] ?? 0);
  });
}

// 純前端篩選與排序遊戲列表
function applyFilters() {
  const q = document.getElementById('searchInput').value.trim().toLowerCase();
  const sort = document.getElementById('sortSelect').value;

  filteredGames = GAMES_DATA.filter((g) => {
    const matchCategory = currentCategory === '全部' || g.category === currentCategory;
    const matchQuery = !q
      || g.title.toLowerCase().includes(q)
      || g.en_title.toLowerCase().includes(q)
      || g.tags.toLowerCase().includes(q);
    return matchCategory && matchQuery;
  });

  if (sort === 'rating') {
    filteredGames.sort((a, b) => (a.rating_level - b.rating_level) || (b.score - a.score) || (a.id - b.id));
  } else {
    filteredGames.sort((a, b) => (b.score - a.score) || (a.id - b.id));
  }

  renderGameGrid(filteredGames);
}

function formatCardSummary(text, maxLen = 48) {
  const trimmed = String(text || '').trim();
  if (trimmed.length <= maxLen) return trimmed;
  return trimmed.slice(0, maxLen).replace(/[，、。！？；：,.!?;:\s]+$/, '') + '...';
}

function resetAllFilters() {
  currentCategory = '全部';
  const input = document.getElementById('searchInput');
  input.value = '';
  document.getElementById('clearSearchBtn').classList.add('hidden');
  document.getElementById('searchDropdown').classList.add('hidden');
  document.getElementById('sectionTitle').textContent = '精選推薦遊戲';
  document.querySelectorAll('.nav-item').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.category === '全部');
  });
  applyFilters();
}

function renderGameGrid(games) {
  const grid = document.getElementById('gameGrid');
  if (games.length === 0) {
    grid.innerHTML = `
      <div class="empty-state">
        <p>找不到符合條件的遊戲，請嘗試其他關鍵字或重設篩選條件。</p>
        <button type="button" class="btn-outline" onclick="resetAllFilters()">顯示全部遊戲</button>
      </div>
    `;
    return;
  }

  grid.innerHTML = games.map((g) => {
    const rateClass = g.rating_level >= 18 ? 'rate-18' : (g.rating_level >= 12 ? 'rate-12' : 'rate-6');
    const previewBadge = g.game_url ? '' : '<span class="preview-badge">展示頁・尚未開放</span>';
    const launchLabel = g.game_url ? '立即玩' : '查看展示';
    const summary = escapeHtml(formatCardSummary(g.description));
    const safeCover = escapeHtml(g.cover_gradient);
    const safeTitle = escapeHtml(g.title);
    const safeCategory = escapeHtml(g.category);
    const safePlayers = escapeHtml(g.players);
    const safeRatingLabel = escapeHtml(g.rating_label);
    const safeScore = escapeHtml(g.score);
    return `
      <article class="game-card">
        <div class="card-cover" style="background: ${safeCover}">
          <div class="card-cover-badges">
            ${previewBadge}
            <span class="rating-badge ${rateClass}">${safeRatingLabel}</span>
          </div>
          <div class="card-cover-title">${safeTitle}</div>
        </div>
        <div class="card-body">
          <div class="card-content">
            <div class="card-meta">${safeCategory} ・ ${safePlayers}</div>
            <p class="card-desc">${summary}</p>
          </div>
          <div class="card-footer">
            <span class="card-score">★ ${safeScore}</span>
            <div class="card-actions">
              <button type="button" class="btn-outline btn-sm" onclick="openGameDetail(${Number(g.id)})">詳情</button>
              <button type="button" class="btn-primary btn-sm" onclick="initiateGameLaunch(${Number(g.id)})">${launchLabel}</button>
            </div>
          </div>
        </div>
      </article>
    `;
  }).join('');
}

// 即時智慧搜尋下拉建議
function setupSearchListeners() {
  const input = document.getElementById('searchInput');
  const clearBtn = document.getElementById('clearSearchBtn');
  const dropdown = document.getElementById('searchDropdown');
  const container = document.querySelector('.search-container');

  const setDropdownOpen = (isOpen) => {
    dropdown.classList.toggle('hidden', !isOpen);
    input.setAttribute('aria-expanded', isOpen ? 'true' : 'false');
    if (!isOpen) input.removeAttribute('aria-activedescendant');
  };

  let activeIdx = -1;
  const updateActiveSuggestion = (items) => {
    items.forEach((el, idx) => {
      const selected = idx === activeIdx;
      el.classList.toggle('is-active', selected);
      el.setAttribute('aria-selected', selected ? 'true' : 'false');
      if (selected) {
        input.setAttribute('aria-activedescendant', el.id);
        el.scrollIntoView({ block: 'nearest' });
      }
    });
    if (activeIdx < 0) input.removeAttribute('aria-activedescendant');
  };

  input.addEventListener('input', () => {
    const val = input.value.trim();
    clearBtn.classList.toggle('hidden', !val);
    applyFilters();
    activeIdx = -1;

    if (!val) {
      setDropdownOpen(false);
      return;
    }

    if (filteredGames.length > 0) {
      const topMatches = filteredGames.slice(0, 8);
      const moreHtml = filteredGames.length > 8
        ? `<div class="suggestion-more">還有 ${filteredGames.length - 8} 款符合遊戲，請於下方列表檢視</div>`
        : '';
      dropdown.innerHTML = topMatches.map((g, idx) => `
        <button type="button" id="searchOpt-${idx}" class="suggestion-item" role="option" aria-selected="false" onclick="openGameDetail(${Number(g.id)}); document.getElementById('searchDropdown').classList.add('hidden');">
          <div class="suggestion-info">
            <strong>${escapeHtml(g.title)}</strong> <small class="suggestion-en">(${escapeHtml(g.en_title)})</small>
            <div class="suggestion-meta">${escapeHtml(g.category)} ｜ ★ ${escapeHtml(g.score)}</div>
          </div>
          <span class="rating-badge ${g.rating_level >= 18 ? 'rate-18' : (g.rating_level >= 12 ? 'rate-12' : 'rate-6')}">${escapeHtml(g.rating_label)}</span>
        </button>
      `).join('') + moreHtml;
      setDropdownOpen(true);
    } else {
      setDropdownOpen(false);
    }
  });

  clearBtn.addEventListener('click', () => {
    window.UITracker?.track?.('button_click', 'clear_search');
    input.value = '';
    clearBtn.classList.add('hidden');
    activeIdx = -1;
    setDropdownOpen(false);
    applyFilters();
    input.focus();
  });

  document.addEventListener('click', (e) => {
    if (container && !container.contains(e.target)) {
      activeIdx = -1;
      setDropdownOpen(false);
    }
  });

  input.addEventListener('keydown', (e) => {
    const items = Array.from(dropdown.querySelectorAll('.suggestion-item'));
    if (e.key === 'Escape') {
      activeIdx = -1;
      setDropdownOpen(false);
      return;
    }
    if (dropdown.classList.contains('hidden') || !items.length) return;
    if (e.key === 'ArrowDown') {
      e.preventDefault();
      activeIdx = (activeIdx + 1) % items.length;
      updateActiveSuggestion(items);
    } else if (e.key === 'ArrowUp') {
      e.preventDefault();
      activeIdx = (activeIdx - 1 + items.length) % items.length;
      updateActiveSuggestion(items);
    } else if (e.key === 'Enter' && activeIdx >= 0 && items[activeIdx]) {
      e.preventDefault();
      items[activeIdx].click();
    }
  });
}

function quickTagSearch(tag) {
  const resultCount = GAMES_DATA.filter((g) => (
    (window.IGAMER_PAGE !== 'home' || currentCategory === '全部' || g.category === currentCategory)
    && [g.title, g.en_title, g.tags].some((x) => x.toLowerCase().includes(tag.toLowerCase()))
  )).length;
  window.UITracker?.track?.('search', 'quick_tag', { keyword_length: tag.length, result_count: resultCount });
  if (window.IGAMER_PAGE !== 'home') {
    window.location.href = '/?q=' + encodeURIComponent(tag);
    return;
  }
  const input = document.getElementById('searchInput');
  input.value = tag;
  document.getElementById('clearSearchBtn').classList.remove('hidden');
  showHomeView();
  applyFilters();
}

function filterCategory(cat, btnEl) {
  const q = document.getElementById('searchInput').value.trim().toLowerCase();
  const resultCount = GAMES_DATA.filter((g) => (
    (cat === '全部' || g.category === cat)
    && (window.IGAMER_PAGE !== 'home' || [g.title, g.en_title, g.tags].some((x) => x.toLowerCase().includes(q)))
  )).length;
  window.UITracker?.track?.('filter_change', 'category_filter', { category: cat, result_count: resultCount });
  if (window.IGAMER_PAGE !== 'home') {
    window.location.href = '/?category=' + encodeURIComponent(cat);
    return;
  }
  currentCategory = cat;
  document.querySelectorAll('.nav-item').forEach((b) => b.classList.remove('active'));
  if (btnEl) btnEl.classList.add('active');
  document.getElementById('sectionTitle').textContent = cat === '全部' ? '精選推薦遊戲' : `${cat} 專區`;
  showHomeView();
  applyFilters();
}

// 遊戲詳情與 1P/2P 鍵盤配置渲染
function openGameDetail(gameId) {
  window.UITracker?.track?.('nav_click', 'game_detail', { game_id: gameId });
  window.location.href = `/games/${gameId}/`;
}

function renderGameDetail(gameId) {
  selectedGame = GAMES_DATA.find((g) => g.id === gameId);
  if (!selectedGame) return;

  const rateClass = selectedGame.rating_level >= 18 ? 'rate-18' : (selectedGame.rating_level >= 12 ? 'rate-12' : 'rate-6');
  const controlsHTML = renderVisualControls(selectedGame.controls_type);
  const previewChip = selectedGame.game_url ? '' : '<span class="tag-chip preview-chip">🚧 展示頁・尚未開放遊玩</span>';
  const launchText = selectedGame.game_url ? '▶ 開始遊戲' : '👁️ 檢視展示畫面';
  const safeCover = escapeHtml(selectedGame.cover_gradient);
  const safeTitle = escapeHtml(selectedGame.title);
  const safeEnTitle = escapeHtml(selectedGame.en_title);
  const safeCategory = escapeHtml(selectedGame.category);
  const safePlayers = escapeHtml(selectedGame.players);
  const safeRatingLabel = escapeHtml(selectedGame.rating_label);
  const safeDesc = escapeHtml(selectedGame.description);
  const safeScore = escapeHtml(selectedGame.score);

  const detailSection = document.getElementById('detailView');
  detailSection.innerHTML = `
    <div class="detail-container">
      <button type="button" class="btn-outline btn-sm" onclick="showHomeView()">← 返回遊戲列表</button>
      <div class="detail-hero">
        <div class="detail-cover" style="background: ${safeCover}">${safeTitle}</div>
        <div class="detail-hero-info">
          <div class="detail-badges">
            <span class="rating-badge ${rateClass}">${safeRatingLabel}</span>
            <span class="tag-chip static-chip">👥 ${safePlayers}</span>
            <span class="tag-chip static-chip">📂 ${safeCategory}</span>
            ${previewChip}
          </div>
          <h2 class="detail-title">${safeTitle} <small class="detail-en-title">(${safeEnTitle})</small></h2>
          <p class="detail-desc">${safeDesc}</p>
          <button type="button" class="btn-primary btn-lg" onclick="initiateGameLaunch(${Number(selectedGame.id)})">${launchText}</button>
        </div>
      </div>

      <div class="stats-strip">
        <div class="stat-cell"><span class="stat-label">綜合玩家評分</span><strong class="stat-value stat-score">★ ${safeScore} / 5.0</strong></div>
        <div class="stat-cell"><span class="stat-label">遊戲內容分級</span><strong class="stat-value">${safeRatingLabel}</strong></div>
        <div class="stat-cell"><span class="stat-label">遊玩支援模式</span><strong class="stat-value stat-mode">${safePlayers}</strong></div>
      </div>

      <h3 class="detail-section-title">⌨️ 操作指南</h3>
      ${controlsHTML}
    </div>
  `;

  document.getElementById('homeView').classList.add('hidden');
  document.getElementById('playView').classList.add('hidden');
  detailSection.classList.remove('hidden');
}

function renderVisualControls(type) {
  if (type === 'DUAL_KEYBOARD') {
    return `
      <div class="controls-grid">
        <div class="control-card control-card--p1">
          <h4 class="control-title-p1">🔥 1P 玩家一（左側鍵盤 WASD）</h4>
          <div class="kbd-group">
            <div class="kbd-row"><div class="kbd-key">W</div></div>
            <div class="kbd-row"><div class="kbd-key">A</div><div class="kbd-key">S</div><div class="kbd-key">D</div></div>
          </div>
          <p class="control-hint">[W][A][S][D] 移動與跳躍控制</p>
        </div>
        <div class="control-card control-card--p2">
          <h4 class="control-title-p2">❄️ 2P 玩家二（右側方向鍵）</h4>
          <div class="kbd-group">
            <div class="kbd-row"><div class="kbd-key">↑</div></div>
            <div class="kbd-row"><div class="kbd-key">←</div><div class="kbd-key">↓</div><div class="kbd-key">→</div></div>
          </div>
          <p class="control-hint">[↑][←][↓][→] 移動與跳躍控制</p>
        </div>
      </div>
    `;
  }
  if (type === 'PUZZLE_SLIDE') {
    return `
      <div class="controls-grid">
        <div class="control-card">
          <h4>⌨️ 方向鍵 / WASD 滑動合併</h4>
          <div class="kbd-group">
            <div class="kbd-row"><div class="kbd-key">↑</div></div>
            <div class="kbd-row"><div class="kbd-key">←</div><div class="kbd-key">↓</div><div class="kbd-key">→</div></div>
          </div>
          <p class="control-hint">使用方向鍵或 WASD 將相同數字方塊往同方向滑動合併</p>
        </div>
        <div class="control-card">
          <h4>🖱️ 畫面按鈕輔助操作</h4>
          <div class="control-emoji" aria-hidden="true">🖱️</div>
          <p class="control-hint">也可直接點擊遊戲畫面下方的 ▲ ◀ ▼ ▶ 方向按鈕操作</p>
        </div>
      </div>
    `;
  }
  return `
    <div class="controls-grid">
      <div class="control-card">
        <h4>⌨️ 鍵盤方向控制</h4>
        <div class="kbd-group">
          <div class="kbd-row"><div class="kbd-key">W</div></div>
          <div class="kbd-row"><div class="kbd-key">A</div><div class="kbd-key">S</div><div class="kbd-key">D</div></div>
        </div>
        <p class="control-hint">使用 WASD 或方向鍵控制移動與平衡</p>
      </div>
      <div class="control-card">
        <h4>🖱️ 滑鼠輔助操作</h4>
        <div class="control-emoji" aria-hidden="true">🖱️</div>
        <p class="control-hint">左鍵點擊互動 / 移動準心視角</p>
      </div>
    </div>
  `;
}

// 顯示分級說明，實際通行權限由 Django 伺服器驗證。
function initiateGameLaunch(gameId) {
  window.UITracker?.track?.('button_click', 'launch_game', { game_id: gameId });
  selectedGame = GAMES_DATA.find((g) => g.id === gameId);
  if (!selectedGame) return;
  const game = selectedGame;
  const dialog = document.getElementById('ratingDialog');
  const badgeHeader = document.getElementById('ratingBadgeHeader');
  const verifyBox = document.getElementById('ageVerifySection');
  const verifyMsg = document.getElementById('ageVerifyMessage');
  const errorText = document.getElementById('ageVerifyError');
  const confirmBtn = document.getElementById('confirmPlayBtn');

  errorText.textContent = '';
  verifyMsg.textContent = '';
  verifyBox.classList.remove('verified');
  confirmBtn.disabled = false;

  badgeHeader.className = 'rating-header ' + (game.rating_level >= 18 ? 'rate-18' : (game.rating_level >= 12 ? 'rate-12' : 'rate-6'));
  badgeHeader.innerHTML = `【遊戲分級告知】本遊戲為<span class="rating-label-nowrap">「${escapeHtml(game.rating_label)}」</span>`;
  document.getElementById('ratingGameTitle').textContent = game.title;
  document.getElementById('ratingDescText').textContent = game.rating_desc;

  const needsAgeGate = game.rating_level >= 12;
  const actionLabel = game.game_url ? '我已了解分級規範，開始遊戲' : '我已了解分級規範，檢視展示';

  const submitAccessCheck = async () => {
    try {
      const response = await fetch(`/api/games/${game.id}/access/`, { credentials: 'same-origin' });
      const isJson = (response.headers.get('Content-Type') || '').includes('application/json');
      const result = isJson ? await response.json() : {};
      if (!response.ok || !result.allowed) {
        errorText.textContent = result.error || '目前沒有遊玩權限';
        verifyBox.classList.remove('hidden');
        return;
      }
      window.UITracker?.track?.('button_click', 'confirm_play', { game_id: game.id });
      dialog.close();
      window.location.href = `/games/${game.id}/play/`;
    } catch (e) {
      errorText.textContent = '無法連線至伺服器，請稍後再試。';
      verifyBox.classList.remove('hidden');
    }
  };

  if (needsAgeGate && !currentUser) {
    verifyBox.classList.remove('hidden');
    verifyMsg.textContent = '⚠️ 此遊戲需要先登入，且會員登記年齡須符合分級要求。';
    confirmBtn.textContent = '前往登入 / 註冊';
    confirmBtn.onclick = () => {
      dialog.close();
      openAuthModal('login');
    };
  } else if (needsAgeGate && currentUser.age < game.rating_level) {
    verifyBox.classList.remove('hidden');
    verifyMsg.textContent = `⚠️ 您目前登記年齡為 ${currentUser.age} 歲，未達本遊戲 ${game.rating_level} 歲分級要求。`;
    confirmBtn.textContent = '年齡未達標準';
    confirmBtn.disabled = true;
    confirmBtn.onclick = null;
  } else if (needsAgeGate) {
    verifyBox.classList.remove('hidden');
    verifyBox.classList.add('verified');
    verifyMsg.textContent = `✅ 已驗證登入會員年齡（${currentUser.age} 歲）符合本遊戲分級規範。`;
    confirmBtn.textContent = actionLabel;
    confirmBtn.onclick = submitAccessCheck;
  } else {
    verifyBox.classList.add('hidden');
    confirmBtn.textContent = actionLabel;
    confirmBtn.onclick = submitAccessCheck;
  }

  dialog.showModal();
}

function closeRatingModal() {
  document.getElementById('ratingDialog').close();
}

// 進入沉浸式劇院遊玩畫面
function launchActiveGameplay(game) {
  const rateClass = game.rating_level >= 18 ? 'rate-18' : (game.rating_level >= 12 ? 'rate-12' : 'rate-6');
  const playSection = document.getElementById('playView');
  const isPlayable = Boolean(game.game_url);
  const safeCover = escapeHtml(game.cover_gradient);
  const safeTitle = escapeHtml(game.title);
  const safePlayers = escapeHtml(game.players);
  const safeRatingLabel = escapeHtml(game.rating_label);
  const safeGameUrl = escapeHtml(game.game_url);

  const gameViewportHTML = isPlayable
    ? `<iframe id="gameIframe" class="game-iframe" src="${safeGameUrl}" sandbox="allow-scripts" title="${safeTitle}" allowfullscreen></iframe>`
    : `<div class="preview-stage" style="background:${safeCover};">
         <div class="preview-stage-card">
           <h2>🎮 ${safeTitle} — 展示預覽畫面</h2>
           <p>此遊戲目前僅供介紹展示，尚未提供可遊玩的 HTML5 內容。</p>
         </div>
       </div>`;

  const actionControlsHTML = isPlayable
    ? `<button type="button" class="btn-outline btn-sm" onclick="reloadGameIframe()">↻ 重新開始</button>
       <button type="button" class="btn-outline btn-sm" onclick="toggleFullscreenGame()">⛶ 全螢幕</button>
       <button type="button" class="btn-outline btn-sm" onclick="openGameDetail(${Number(game.id)})">✕ 離開遊戲</button>`
    : `<button type="button" class="btn-outline btn-sm" onclick="openGameDetail(${Number(game.id)})">✕ 返回詳情</button>`;

  playSection.innerHTML = `
    <div class="detail-container">
      <div class="play-header">
        <div class="play-title-wrap">
          <span class="play-status-label">${isPlayable ? '正在遊玩：' : '展示預覽：'}</span>
          <strong class="play-game-title">${safeTitle}</strong>
          <span class="play-players">(${safePlayers})</span>
        </div>
        <div class="play-toolbar">
          <span class="rating-badge ${rateClass}">${safeRatingLabel}</span>
          ${actionControlsHTML}
        </div>
      </div>
      ${gameViewportHTML}
    </div>
  `;

  document.getElementById('homeView').classList.add('hidden');
  document.getElementById('detailView').classList.add('hidden');
  playSection.classList.remove('hidden');

  // 自動聚焦至沙盒遊戲 iframe，讓玩家直接按鍵盤即可操作
  const iframe = document.getElementById('gameIframe');
  if (iframe) iframe.onload = () => focusGameIframe(iframe);
}

function focusGameIframe(iframe) {
  if (!iframe) return;
  iframe.focus();
  try {
    iframe.contentWindow?.focus();
  } catch (_) {}
}

function reloadGameIframe() {
  window.UITracker?.track?.('button_click', 'restart_game', { game_id: window.IGAMER_GAME_ID });
  const iframe = document.getElementById('gameIframe');
  if (iframe) {
    iframe.src = iframe.src;
    iframe.onload = () => focusGameIframe(iframe);
  }
}

function toggleFullscreenGame() {
  window.UITracker?.track?.('button_click', 'fullscreen_game', { game_id: window.IGAMER_GAME_ID });
  const iframe = document.getElementById('gameIframe');
  if (iframe && iframe.requestFullscreen) {
    iframe.requestFullscreen();
  }
}

function showHomeView() {
  if (window.IGAMER_PAGE !== 'home') {
    window.UITracker?.track?.('nav_click', 'home');
    window.location.href = '/';
    return;
  }
  document.getElementById('detailView').classList.add('hidden');
  document.getElementById('playView').classList.add('hidden');
  document.getElementById('homeView').classList.remove('hidden');
}

// 正式會員功能：Django session 認證、CSRF 保護
function openAuthModal(mode) {
  window.UITracker?.track?.('button_click', 'open_auth', { mode });
  switchAuthTab(mode);
  document.getElementById('authDialog').showModal();
}

function closeAuthModal() {
  document.getElementById('authDialog').close();
}

function switchAuthTab(mode) {
  authMode = mode;
  document.getElementById('tabLogin').classList.toggle('active', mode === 'login');
  document.getElementById('tabRegister').classList.toggle('active', mode === 'register');
  document.getElementById('emailGroup').classList.toggle('hidden', mode === 'login');
  document.getElementById('birthdateGroup').classList.toggle('hidden', mode === 'login');
  document.getElementById('passwordHint').classList.toggle('hidden', mode === 'login');
  document.getElementById('authPassword').autocomplete = mode === 'login' ? 'current-password' : 'new-password';
  document.getElementById('authModalTitle').textContent = mode === 'login' ? '會員登入' : '免費會員註冊';
  document.getElementById('authSubmitBtn').textContent = mode === 'login' ? '登入系統' : '立即註冊';
  const feedback = document.getElementById('authFeedback');
  feedback.textContent = '';
  feedback.className = 'feedback-msg';
}

function getCsrfToken() {
  return (document.cookie.match(/(?:^|; )csrftoken=([^;]*)/) || [])[1] || '';
}

async function postJson(url, body) {
  const response = await fetch(url, {
    method: 'POST',
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': decodeURIComponent(getCsrfToken()) },
    body: JSON.stringify(body),
  });
  const isJson = (response.headers.get('Content-Type') || '').includes('application/json');
  const result = isJson ? await response.json() : {};
  if (!response.ok) throw new Error(result.error || `請求失敗 (HTTP ${response.status})`);
  return result;
}

async function handleAuthSubmit(e) {
  e.preventDefault();
  const username = document.getElementById('authUsername').value.trim();
  const email = document.getElementById('authEmail').value.trim();
  const password = document.getElementById('authPassword').value;
  const birthdate = document.getElementById('authBirthdate').value;
  const feedback = document.getElementById('authFeedback');
  if (!username || !password || (authMode === 'register' && (!email || !birthdate))) {
    window.UITracker?.track?.('form_invalid', 'auth_form', { field: 'auth', mode: authMode });
    feedback.className = 'feedback-msg error';
    feedback.textContent = '請填寫必要欄位';
    return;
  }
  feedback.className = 'feedback-msg info';
  feedback.textContent = '處理中...';
  const btn = document.getElementById('authSubmitBtn');
  btn.disabled = true;
  try {
    const payload = authMode === 'login' ? { username, password } : { username, email, password, birthdate };
    const result = await postJson(`/api/auth/${authMode}/`, payload);
    currentUser = result.user;
    const nextPhase = currentUser?.is_staff ? 'self_test' : 'live';
    window.IGAMER_TRACK_PHASE = nextPhase;
    if (window.UITracker?.switchPhase) {
      window.UITracker.switchPhase(nextPhase, 'auth_change');
    } else {
      window.UITracker?.setPhase?.(nextPhase);
    }
    window.UITracker?.track?.('form_validated', 'auth_form', { field: 'auth', mode: authMode });
    updateUserUI();
    closeAuthModal();
  } catch (err) {
    window.UITracker?.track?.('form_invalid', 'auth_form', { field: 'auth', mode: authMode });
    feedback.className = 'feedback-msg error';
    feedback.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
}

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function updateUserUI() {
  const panel = document.getElementById('userPanel');
  const safetyText = document.getElementById('safetyStatusText');
  if (currentUser) {
    const uname = escapeHtml(currentUser.username);
    panel.innerHTML = `<span class="user-chip">👤 <strong>${uname}</strong> <small>(${Number(currentUser.age)} 歲)</small></span>
      <button type="button" class="btn-outline btn-sm" onclick="logoutUser()">登出</button>`;
    safetyText.textContent = `已登入為 ${currentUser.username}（登記年齡 ${currentUser.age} 歲），系統將依分級規範自動保護遊玩權限。`;
  } else {
    panel.innerHTML = `<button type="button" class="btn-outline btn-sm" onclick="openAuthModal('login')">登入</button>
      <button type="button" class="btn-primary btn-sm" onclick="openAuthModal('register')">會員註冊</button>`;
    safetyText.textContent = '目前為訪客模式，可暢玩 0+／6+ 遊戲；登入會員後將依登記年齡解鎖對應分級。';
  }
}

async function logoutUser() {
  window.UITracker?.track?.('button_click', 'logout');
  try {
    await postJson('/api/auth/logout/', {});
    currentUser = null;
    updateUserUI();
    window.location.href = '/';
  } catch (err) {
    alert(err.message);
  }
}
