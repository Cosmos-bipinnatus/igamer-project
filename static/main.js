// 遊戲資料由 Django 從資料庫讀取，並安全嵌入目前網頁。
const GAMES_DATA = JSON.parse(document.getElementById('games-data').textContent);

let filteredGames = [...GAMES_DATA];
let currentCategory = '全部';
let currentUser = JSON.parse(document.getElementById('viewer-data').textContent);
let authMode = 'register';
let selectedGame = null;

document.addEventListener('DOMContentLoaded', () => {
  updateUserUI();
  applyFilters();
  setupSearchListeners();
  const params = new URLSearchParams(window.location.search);
  if (params.has('category')) {
    currentCategory = params.get('category');
    document.getElementById('sectionTitle').textContent = currentCategory === '全部' ? '精選推薦遊戲' : `${currentCategory} 專區`;
    applyFilters();
  }
  if (params.has('q')) {
    document.getElementById('searchInput').value = params.get('q');
    applyFilters();
  }
  if (window.IGAMER_PAGE === 'detail') renderGameDetail(window.IGAMER_GAME_ID);
  if (window.IGAMER_PAGE === 'play') {
    const game = GAMES_DATA.find(g => g.id === window.IGAMER_GAME_ID);
    if (game) launchActiveGameplay(game);
  }
});

// 1 & 2. 純前端篩選與排序遊戲列表
function applyFilters() {
  const q = document.getElementById('searchInput').value.trim().toLowerCase();
  const sort = document.getElementById('sortSelect').value;

  filteredGames = GAMES_DATA.filter(g => {
    const matchCategory = currentCategory === '全部' || g.category === currentCategory;
    const matchQuery = !q ||
      g.title.toLowerCase().includes(q) ||
      g.en_title.toLowerCase().includes(q) ||
      g.tags.toLowerCase().includes(q);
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
  document.querySelectorAll('.nav-item').forEach(btn => {
    const onclickAttr = btn.getAttribute('onclick') || '';
    btn.classList.toggle('active', onclickAttr.includes("'全部'"));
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

  grid.innerHTML = games.map(g => {
    const rateClass = g.rating_level >= 18 ? 'rate-18' : (g.rating_level >= 12 ? 'rate-12' : 'rate-6');
    const previewBadge = g.game_url ? '' : '<span class="preview-badge">展示頁・尚未開放遊玩</span>';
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
          <div style="font-size:20px; text-shadow:0 2px 6px rgba(0,0,0,0.6);">${safeTitle}</div>
        </div>
        <div class="card-body">
          <div>
            <div style="font-size:12px; color:#38bdf8; margin-bottom:4px;">${safeCategory} ・ ${safePlayers}</div>
            <p style="font-size:13px; color:#9ca3af; margin-bottom:14px;">${summary}</p>
          </div>
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <span style="font-weight:bold; color:#fbbf24;">★ ${safeScore}</span>
            <div style="display:flex; gap:8px;">
              <button class="btn-outline" style="padding:6px 12px; font-size:13px;" onclick="openGameDetail(${Number(g.id)})">詳情說明</button>
              <button class="btn-primary" style="padding:6px 14px; font-size:13px;" onclick="initiateGameLaunch(${Number(g.id)})">${launchLabel}</button>
            </div>
          </div>
        </div>
      </article>
    `;
  }).join('');
}

// 2. 即時智慧搜尋下拉建議
function setupSearchListeners() {
  const input = document.getElementById('searchInput');
  const clearBtn = document.getElementById('clearSearchBtn');
  const dropdown = document.getElementById('searchDropdown');

  input.addEventListener('input', () => {
    const val = input.value.trim();
    clearBtn.classList.toggle('hidden', !val);
    applyFilters();

    if (!val) {
      dropdown.classList.add('hidden');
      return;
    }

    if (filteredGames.length > 0) {
      const topMatches = filteredGames.slice(0, 8);
      const moreHtml = filteredGames.length > 8
        ? `<div class="suggestion-more">還有 ${filteredGames.length - 8} 款符合遊戲，請於下方列表檢視</div>`
        : '';
      dropdown.innerHTML = topMatches.map(g => `
        <div class="suggestion-item" onclick="openGameDetail(${Number(g.id)}); document.getElementById('searchDropdown').classList.add('hidden');">
          <div>
            <strong>${escapeHtml(g.title)}</strong> <small style="color:#9ca3af;">(${escapeHtml(g.en_title)})</small>
            <div style="font-size:12px; color:#38bdf8;">${escapeHtml(g.category)} ｜ ★ ${escapeHtml(g.score)}</div>
          </div>
          <span class="rating-badge ${g.rating_level >= 18 ? 'rate-18' : (g.rating_level >= 12 ? 'rate-12' : 'rate-6')}">${escapeHtml(g.rating_label)}</span>
        </div>
      `).join('') + moreHtml;
      dropdown.classList.remove('hidden');
    } else {
      dropdown.classList.add('hidden');
    }
  });

  clearBtn.addEventListener('click', () => {
    UITracker.track('button_click','clear_search');
    input.value = '';
    clearBtn.classList.add('hidden');
    dropdown.classList.add('hidden');
    applyFilters();
  });
}

function quickTagSearch(tag) {
  UITracker.track('search','quick_tag',{keyword_length:tag.length,result_count:GAMES_DATA.filter(g=>(window.IGAMER_PAGE!=='home'||currentCategory==='全部'||g.category===currentCategory)&&[g.title,g.en_title,g.tags].some(x=>x.toLowerCase().includes(tag.toLowerCase()))).length});
  if (window.IGAMER_PAGE !== 'home') { window.location.href = '/?q=' + encodeURIComponent(tag); return; }
  const input = document.getElementById('searchInput');
  input.value = tag;
  document.getElementById('clearSearchBtn').classList.remove('hidden');
  showHomeView();
  applyFilters();
}

function filterCategory(cat, btnEl) {
  UITracker.track('filter_change','category_filter',{category:cat,result_count:GAMES_DATA.filter(g=>(cat==='全部'||g.category===cat)&&(window.IGAMER_PAGE!=='home'||[g.title,g.en_title,g.tags].some(x=>x.toLowerCase().includes(document.getElementById('searchInput').value.trim().toLowerCase())))).length});
  if (window.IGAMER_PAGE !== 'home') { window.location.href = '/?category=' + encodeURIComponent(cat); return; }
  currentCategory = cat;
  document.querySelectorAll('.nav-item').forEach(b => b.classList.remove('active'));
  btnEl.classList.add('active');
  document.getElementById('sectionTitle').textContent = cat === '全部' ? '精選推薦遊戲' : `${cat} 專區`;
  showHomeView();
  applyFilters();
}

// 4. 視覺化遊戲詳情與 1P/2P 鍵盤配置渲染
function openGameDetail(gameId) {
  UITracker.track('nav_click','game_detail',{game_id:gameId});
  window.location.href = `/games/${gameId}/`;
}
function renderGameDetail(gameId) {
  selectedGame = GAMES_DATA.find(g => g.id === gameId);
  if (!selectedGame) return;

  const rateClass = selectedGame.rating_level >= 18 ? 'rate-18' : (selectedGame.rating_level >= 12 ? 'rate-12' : 'rate-6');
  const controlsHTML = renderVisualControls(selectedGame.controls_type);
  const previewChip = selectedGame.game_url ? '' : '<span class="tag-chip preview-chip">🚧 展示頁・尚未開放遊玩</span>';
  const launchText = selectedGame.game_url ? '▶ 開始遊戲 (含分級提示)' : '👁️ 檢視展示畫面 (含分級提示)';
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
      <button class="btn-outline" onclick="showHomeView()">← 返回遊戲列表</button>
      <div class="detail-hero">
        <div class="detail-cover" style="background: ${safeCover}">${safeTitle}</div>
        <div>
          <div style="display:flex; gap:10px; align-items:center; flex-wrap:wrap; margin-bottom:10px;">
            <span class="rating-badge ${rateClass}">${safeRatingLabel}</span>
            <span class="tag-chip">👥 ${safePlayers}</span>
            <span class="tag-chip">📂 ${safeCategory}</span>
            ${previewChip}
          </div>
          <h2>${safeTitle} <small style="color:#9ca3af; font-weight:normal;">(${safeEnTitle})</small></h2>
          <p style="color:#d1d5db; margin: 12px 0 20px; max-width:650px;">${safeDesc}</p>
          <button class="btn-primary" style="font-size:16px; padding:12px 28px;" onclick="initiateGameLaunch(${Number(selectedGame.id)})">${launchText}</button>
        </div>
      </div>

      <div class="stats-strip">
        <div><div style="color:#9ca3af; font-size:13px;">綜合玩家評分</div><div style="font-size:20px; font-weight:bold; color:#fbbf24;">★ ${safeScore} / 5.0</div></div>
        <div><div style="color:#9ca3af; font-size:13px;">遊戲內容分級</div><div style="font-size:18px; font-weight:bold;">${safeRatingLabel}</div></div>
        <div><div style="color:#9ca3af; font-size:13px;">遊玩支援模式</div><div style="font-size:18px; font-weight:bold; color:#38bdf8;">${safePlayers}</div></div>
      </div>

      <h3 style="margin-top:24px;">⌨️ 視覺化操作指南 (Visual Controls Guide)</h3>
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
        <div class="control-card" style="border-color:#ef4444;">
          <h4 style="color:#f87171;">🔥 1P 玩家一 (左側鍵盤 WASD)</h4>
          <div class="kbd-group">
            <div class="kbd-row"><div class="kbd-key">W</div></div>
            <div class="kbd-row"><div class="kbd-key">A</div><div class="kbd-key">S</div><div class="kbd-key">D</div></div>
          </div>
          <p style="font-size:13px; color:#9ca3af;">[W][A][S][D] 移動與跳躍控制</p>
        </div>
        <div class="control-card" style="border-color:#38bdf8;">
          <h4 style="color:#38bdf8;">❄️ 2P 玩家二 (右側方向鍵)</h4>
          <div class="kbd-group">
            <div class="kbd-row"><div class="kbd-key">↑</div></div>
            <div class="kbd-row"><div class="kbd-key">←</div><div class="kbd-key">↓</div><div class="kbd-key">→</div></div>
          </div>
          <p style="font-size:13px; color:#9ca3af;">[↑][←][↓][→] 移動與跳躍控制</p>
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
          <p style="font-size:13px; color:#9ca3af;">使用方向鍵或 WASD 將相同數字方塊往同方向滑動合併</p>
        </div>
        <div class="control-card">
          <h4>🖱️ 畫面按鈕輔助操作</h4>
          <div style="font-size:42px; margin:16px 0;">🖱️</div>
          <p style="font-size:13px; color:#9ca3af;">也可直接點擊遊戲畫面下方的 ▲ ◀ ▼ ▶ 方向按鈕操作</p>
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
        <p style="font-size:13px; color:#9ca3af;">使用 WASD 或 方向鍵 控制移動與平衡</p>
      </div>
      <div class="control-card">
        <h4>🖱️ 滑鼠輔助操作</h4>
        <div style="font-size:42px; margin:16px 0;">🖱️</div>
        <p style="font-size:13px; color:#9ca3af;">左鍵點擊互動 / 移動準心視角</p>
      </div>
    </div>
  `;
}

// 顯示分級說明，實際通行權限由 Django 伺服器驗證。
function initiateGameLaunch(gameId) {
  UITracker.track('button_click','launch_game',{game_id:gameId});
  selectedGame = GAMES_DATA.find(g => g.id === gameId);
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
      const response = await fetch(`/api/games/${game.id}/access/`, {credentials: 'same-origin'});
      const isJson = (response.headers.get('Content-Type') || '').includes('application/json');
      const result = isJson ? await response.json() : {};
      if (!response.ok || !result.allowed) {
        errorText.textContent = result.error || '目前沒有遊玩權限';
        verifyBox.classList.remove('hidden');
        return;
      }
      UITracker.track('button_click','confirm_play',{game_id:game.id});
      dialog.close();
      window.location.href = `/games/${game.id}/play/`;
    } catch (e) {
      errorText.textContent = '無法連線至後端，請檢查 Django 是否正常運行。';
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
    ? `<iframe id="gameIframe" src="${safeGameUrl}" sandbox="allow-scripts" style="width:100%; height:500px; border:2px solid #38bdf8; border-radius:16px; background:#000;" allowfullscreen></iframe>`
    : `<div style="height:440px; border-radius:16px; background:${safeCover}; display:flex; flex-direction:column; align-items:center; justify-content:center; border:2px solid #38bdf8;">
         <div style="background:rgba(15,20,28,0.88); padding:28px 40px; border-radius:16px; text-align:center;">
           <h2 style="margin-bottom:8px;">🎮 ${safeTitle} — 展示預覽畫面</h2>
           <p style="color:#9ca3af;">此遊戲目前只有介紹畫面，尚未提供可遊玩的 HTML5 內容</p>
         </div>
       </div>`;

  const actionControlsHTML = isPlayable
    ? `<button class="btn-outline" onclick="reloadGameIframe()">↻ 重新開始</button>
       <button class="btn-outline" onclick="toggleFullscreenGame()">⛶ 全螢幕</button>
       <button class="btn-outline" onclick="openGameDetail(${Number(game.id)})">✕ 離開遊戲</button>`
    : `<button class="btn-outline" onclick="openGameDetail(${Number(game.id)})">✕ 返回詳情</button>`;

  playSection.innerHTML = `
    <div class="detail-container">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:16px;">
        <div>
          <span style="color:#9ca3af;">${isPlayable ? '正在遊玩：' : '展示預覽：'}</span>
          <strong style="font-size:20px;">${safeTitle}</strong>
          <span style="margin-left:12px; font-size:13px; color:#38bdf8;">(${safePlayers})</span>
        </div>
        <div style="display:flex; gap:10px; align-items:center;">
          <span class="rating-badge ${rateClass}">常駐分級標示：${safeRatingLabel}</span>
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
  UITracker.track('button_click','restart_game',{game_id:window.IGAMER_GAME_ID});
  const iframe = document.getElementById('gameIframe');
  if (iframe) {
    iframe.src = iframe.src;
    iframe.onload = () => focusGameIframe(iframe);
  }
}

function toggleFullscreenGame() {
  UITracker.track('button_click','fullscreen_game',{game_id:window.IGAMER_GAME_ID});
  const iframe = document.getElementById('gameIframe');
  if (iframe && iframe.requestFullscreen) {
    iframe.requestFullscreen();
  }
}

function showHomeView() {
  if (window.IGAMER_PAGE !== 'home') UITracker.track('nav_click','home');
  if (window.IGAMER_PAGE !== 'home') { window.location.href = '/'; return; }
  document.getElementById('detailView').classList.add('hidden');
  document.getElementById('playView').classList.add('hidden');
  document.getElementById('homeView').classList.remove('hidden');
}

// 正式會員功能：Django session 認證、CSRF 保護，不使用 localStorage 假登入。
function openAuthModal(mode) {
  UITracker.track('button_click','open_auth',{mode});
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
    method: 'POST', credentials: 'same-origin',
    headers: {'Content-Type': 'application/json', 'X-CSRFToken': decodeURIComponent(getCsrfToken())},
    body: JSON.stringify(body)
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
  if (!username || !password || (authMode==='register' && (!email || !birthdate))) {
    UITracker.track('form_invalid','auth_form',{field:'auth',mode:authMode});
    feedback.className = 'feedback-msg error';
    feedback.textContent = '請填寫必要欄位';
    return;
  }
  feedback.className = 'feedback-msg info';
  feedback.textContent = '處理中...';
  const btn = document.getElementById('authSubmitBtn');
  btn.disabled = true;
  try {
    const payload = authMode === 'login' ? {username, password} : {username, email, password, birthdate};
    const result = await postJson(`/api/auth/${authMode}/`, payload);
    UITracker.track('form_validated','auth_form',{field:'auth',mode:authMode});
    currentUser = result.user;
    updateUserUI();
    closeAuthModal();
  } catch (err) {
    UITracker.track('form_invalid','auth_form',{field:'auth',mode:authMode});
    feedback.className = 'feedback-msg error';
    feedback.textContent = err.message;
  } finally {
    btn.disabled = false;
  }
}
function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
}
function updateUserUI() {
  const panel = document.getElementById('userPanel');
  const safetyText = document.getElementById('safetyStatusText');
  if (currentUser) {
    const uname = escapeHtml(currentUser.username);
    panel.innerHTML = `<span style="font-size:14px;">👤 <strong>${uname}</strong> (${currentUser.age} 歲)</span>
      <button class="btn-outline" style="padding:6px 12px; font-size:13px;" onclick="logoutUser()">登出</button>`;
    safetyText.textContent = `已登入為 ${currentUser.username}（依註冊資料計算年齡：${currentUser.age} 歲）。分級功能為示範，出生日期尚未經身分驗證。`;
  } else {
    panel.innerHTML = `<button class="btn-outline" onclick="openAuthModal('login')">登入</button>
      <button class="btn-primary" onclick="openAuthModal('register')">會員註冊</button>`;
    safetyText.textContent = '目前為訪客模式。註冊/登入後系統將依您的生日檢核分級權限（僅作示範）。';
  }
}
async function logoutUser() {
  UITracker.track('button_click','logout');
  try {
    await postJson('/api/auth/logout/', {});
    currentUser = null;
    updateUserUI();
    window.location.href = '/';
  } catch (err) { alert(err.message); }
}
