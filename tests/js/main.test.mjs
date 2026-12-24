import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createDomEnv } from './helpers.mjs';

const SAMPLE_GAMES = [
  {
    id: 1,
    title: '2048 數位挑戰',
    en_title: '2048',
    category: '動腦益智',
    rating_level: 0,
    rating_label: '0+ 普通級',
    rating_desc: '全齡',
    score: 4.9,
    players: '單人',
    tags: '數字,滑塊',
    description: '經典數字合併益智遊戲。',
    controls_type: 'PUZZLE_SLIDE',
    cover_gradient: 'linear-gradient(135deg,#38bdf8,#1d4ed8)',
    game_url: '/games/1/frame/',
  },
  {
    id: 2,
    title: '特種交鋒',
    en_title: 'Crossfire',
    category: '射擊遊戲',
    rating_level: 18,
    rating_label: '18+ 限制級',
    rating_desc: '限制級',
    score: 4.2,
    players: '單人',
    tags: '射擊,動作',
    description: '高強度射擊體驗。',
    controls_type: 'SINGLE_WASD',
    cover_gradient: 'linear-gradient(135deg,#f59e0b,#dc2626)',
    game_url: '',
  },
  {
    id: 3,
    title: '貪食蛇經典',
    en_title: 'Snake',
    category: '休閒趣味',
    rating_level: 6,
    rating_label: '6+ 保護級',
    rating_desc: '保護級',
    score: 4.6,
    players: '單人',
    tags: '街機,經典',
    description: '經典貪食蛇。',
    controls_type: 'SINGLE_WASD',
    cover_gradient: 'linear-gradient(135deg,#10b981,#047857)',
    game_url: '/games/3/frame/',
  },
];

function createMainFixtureHtml(games = SAMPLE_GAMES, viewer = null) {
  return `<!DOCTYPE html><html><body>
    <script id="games-data" type="application/json">${JSON.stringify(games)}</script>
    <script id="viewer-data" type="application/json">${JSON.stringify(viewer)}</script>
    <div id="userPanel"></div>
    <p id="safetyStatusText"></p>
    <h2 id="sectionTitle">精選推薦遊戲</h2>
    <div class="search-container">
      <input id="searchInput" value="" />
      <button id="clearSearchBtn" class="hidden"></button>
      <div id="searchDropdown" class="hidden"></div>
    </div>
    <select id="sortSelect">
      <option value="score">score</option>
      <option value="rating">rating</option>
    </select>
    <button class="nav-item active" data-category="全部"><span data-count-for="全部"></span></button>
    <button class="nav-item" data-category="射擊遊戲"><span data-count-for="射擊遊戲"></span></button>
    <div id="gameGrid"></div>
  </body></html>`;
}

test('escapeHtml neutralizes HTML special characters', () => {
  const env = createDomEnv({ html: createMainFixtureHtml(), globals: { IGAMER_PAGE: 'home' } });
  try {
    env.loadScript('static/main.js');
    assert.equal(
      env.window.escapeHtml('<img src="x" onerror=\'alert(1)\'> & text'),
      '&lt;img src=&quot;x&quot; onerror=&#39;alert(1)&#39;&gt; &amp; text'
    );
  } finally {
    env.cleanup();
  }
});

test('applyFilters filters by search query and sorts by score or rating_level', async () => {
  const env = createDomEnv({ html: createMainFixtureHtml(), globals: { IGAMER_PAGE: 'home' } });
  try {
    env.loadScript('static/main.js');
    await env.waitDomReady();

    // Default sort by score desc: 2048 (4.9), Snake (4.6), Crossfire (4.2)
    let titles = [...env.window.document.querySelectorAll('.card-cover-title')].map((el) => el.textContent);
    assert.deepEqual(titles, ['2048 數位挑戰', '貪食蛇經典', '特種交鋒']);

    // Sort by rating_level asc: 0+, 6+, 18+
    env.window.document.getElementById('sortSelect').value = 'rating';
    env.window.applyFilters();
    titles = [...env.window.document.querySelectorAll('.card-cover-title')].map((el) => el.textContent);
    assert.deepEqual(titles, ['2048 數位挑戰', '貪食蛇經典', '特種交鋒']);

    // Search query filters by en_title/tags
    env.window.document.getElementById('searchInput').value = 'Crossfire';
    env.window.applyFilters();
    titles = [...env.window.document.querySelectorAll('.card-cover-title')].map((el) => el.textContent);
    assert.deepEqual(titles, ['特種交鋒']);

    // Unmatched query renders empty state
    env.window.document.getElementById('searchInput').value = '不存在的關鍵字';
    env.window.applyFilters();
    assert.ok(env.window.document.querySelector('#gameGrid .empty-state'));
  } finally {
    env.cleanup();
  }
});
