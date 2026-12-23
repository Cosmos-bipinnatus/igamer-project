import json
from pathlib import Path

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from games.catalog import (
    ALLOWED_ORIGINS,
    ALLOWED_OSS_LICENSES,
    DEFAULT_ASSETS_DIR,
    GAME_SLUG_RE,
    MAX_GAME_FILE_BYTES,
    RATING_PRESETS,
    inspect_game_html_contract,
    load_catalog_data,
    sync_third_party_notices,
)
from games.constants import CONTROLS_LABELS, GAME_CATEGORIES, GRADIENT_RE

_DEFAULT_PLAYERS = {
    'SINGLE_WASD': '單人挑戰',
    'DUAL_KEYBOARD': '2P 雙人合作 (單機共用鍵盤)',
    'PUZZLE_SLIDE': '單人益智',
}

_DEFAULT_GRADIENT = 'linear-gradient(135deg, #38bdf8, #1d4ed8)'


def _render_game_skeleton(title: str, slug: str, controls_type: str, provenance: dict) -> str:
    safe_title = (
        title.replace('&', '&amp;')
        .replace('<', '&lt;')
        .replace('>', '&gt;')
        .replace('"', '&quot;')
    )
    if controls_type == 'DUAL_KEYBOARD':
        hint = '1P：[W][A][S][D] ｜ 2P：[↑][←][↓][→] ｜ [R] 重新開始'
    elif controls_type == 'PUZZLE_SLIDE':
        hint = '方向鍵 / WASD 操作 ｜ 點擊互動 ｜ [R] 重新開始'
    else:
        hint = 'WASD / 方向鍵移動 ｜ [空白鍵] 開始/動作 ｜ [R] 重新開始'

    license_comment = ''
    if provenance.get('origin') == 'open_source_adapted':
        license_comment = (
            f"<!-- Open-Source Adapted: {provenance.get('author', '')} | "
            f"License: {provenance.get('license', '')} | "
            f"Source: {provenance.get('source_url', '')} -->\n"
        )

    return f"""<!DOCTYPE html>
{license_comment}<html lang="zh-TW">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{safe_title}</title>
<style>
  :root {{
    --bg: #0f141c;
    --surface: #18202c;
    --border: #374151;
    --accent: #38bdf8;
    --text: #f3f4f6;
    --muted: #9ca3af;
    --good: #34d399;
    --warn: #fbbf24;
    --danger: #ef4444;
  }}
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%;
    height: 100%;
    background: var(--bg);
    color: var(--text);
    font-family: 'Segoe UI', 'PingFang TC', 'Microsoft JhengHei', sans-serif;
    overflow: hidden;
    user-select: none;
  }}
  .shell {{
    width: 100%;
    height: 100%;
    display: flex;
    flex-direction: column;
    padding: 8px 12px;
    gap: 8px;
  }}
  .hud {{
    min-height: 40px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    flex-wrap: wrap;
    gap: 10px;
    padding: 6px 12px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 10px;
    font-size: 13px;
  }}
  .hud-stats {{ display: flex; gap: 14px; font-weight: 700; color: var(--accent); }}
  .hud-hint {{ color: var(--muted); font-size: 12px; }}
  .hud-btn {{
    background: #1f2937;
    color: var(--text);
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 12px;
    cursor: pointer;
  }}
  .hud-btn:hover {{ border-color: var(--accent); color: var(--accent); }}
  .stage {{
    flex: 1;
    min-height: 0;
    position: relative;
    display: flex;
    align-items: center;
    justify-content: center;
  }}
  canvas {{
    max-width: 100%;
    max-height: 100%;
    width: auto;
    height: auto;
    aspect-ratio: 800 / 440;
    background: #111827;
    border: 2px solid var(--accent);
    border-radius: 12px;
    display: block;
  }}
  .overlay {{
    position: absolute;
    inset: 0;
    background: rgba(15, 20, 28, 0.82);
    display: flex;
    align-items: center;
    justify-content: center;
    border-radius: 12px;
  }}
  .overlay.hidden {{ display: none; }}
  .dialog {{
    text-align: center;
    padding: 24px 32px;
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: 14px;
    max-width: 380px;
  }}
  .dialog h2 {{ font-size: 24px; margin-bottom: 8px; color: var(--accent); }}
  .dialog p {{ font-size: 14px; color: var(--muted); margin-bottom: 16px; }}
  .btn-primary {{
    background: var(--accent);
    color: #0f141c;
    border: none;
    border-radius: 10px;
    padding: 10px 22px;
    font-weight: 700;
    font-size: 14px;
    cursor: pointer;
  }}
</style>
</head>
<body>
<div class="shell">
  <header class="hud">
    <div class="hud-stats">
      <span>分數：<strong id="scoreVal">0</strong></span>
      <span>最高：<strong id="bestVal">0</strong></span>
    </div>
    <span class="hud-hint">{hint}</span>
    <button type="button" class="hud-btn" id="restartBtn">↻ 重新開始</button>
  </header>
  <main class="stage">
    <canvas id="gameCanvas" width="800" height="440"></canvas>
    <div id="overlay" class="overlay">
      <div class="dialog">
        <h2 id="overlayTitle">{safe_title}</h2>
        <p id="overlayDesc">點擊下方按鈕或按 [空白鍵] 開始遊戲。</p>
        <button type="button" class="btn-primary" id="startBtn">開始遊戲</button>
      </div>
    </div>
  </main>
</div>

<script>
(() => {{
  // Sandbox-safe storage wrapper (falls back to in-memory under sandbox="allow-scripts")
  const memStore = Object.create(null);
  const STORAGE_KEY = 'igamer_game_{slug}_best';
  function safeGet(key, fallback = '0') {{
    try {{ return localStorage.getItem(key) ?? fallback; }} catch (_) {{ return memStore[key] ?? fallback; }}
  }}
  function safeSet(key, val) {{
    memStore[key] = String(val);
    try {{ localStorage.setItem(key, String(val)); }} catch (_) {{}}
  }}

  const canvas = document.getElementById('gameCanvas');
  const ctx = canvas.getContext('2d');
  const scoreEl = document.getElementById('scoreVal');
  const bestEl = document.getElementById('bestVal');
  const overlayEl = document.getElementById('overlay');
  const overlayTitleEl = document.getElementById('overlayTitle');
  const overlayDescEl = document.getElementById('overlayDesc');
  const startBtn = document.getElementById('startBtn');
  const restartBtn = document.getElementById('restartBtn');

  const pressedKeys = new Set();
  const PREVENT_KEYS = new Set(['ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'Space', ' ']);

  let mode = 'ready'; // 'ready' | 'playing' | 'paused' | 'gameover'
  let score = 0;
  let best = Number(safeGet(STORAGE_KEY, '0')) || 0;
  let lastTime = 0;
  const player = {{ x: 400, y: 220, r: 18, speed: 280 }};

  bestEl.textContent = best;

  function setOverlay(visible, title = '', desc = '', btnText = '開始遊戲') {{
    overlayEl.classList.toggle('hidden', !visible);
    if (title) overlayTitleEl.textContent = title;
    if (desc) overlayDescEl.textContent = desc;
    if (btnText) startBtn.textContent = btnText;
  }}

  function resetGame() {{
    score = 0;
    scoreEl.textContent = score;
    player.x = canvas.width / 2;
    player.y = canvas.height / 2;
    pressedKeys.clear();
    mode = 'playing';
    setOverlay(false);
    window.focus();
  }}

  function pauseForBlur() {{
    pressedKeys.clear();
    if (mode === 'playing') {{
      mode = 'paused';
      setOverlay(true, '遊戲已暫停', '點擊畫面或按鈕繼續遊戲。', '繼續遊戲');
    }}
  }}

  window.addEventListener('pointerdown', () => window.focus());
  window.addEventListener('blur', pauseForBlur);
  document.addEventListener('visibilitychange', () => {{
    if (document.hidden) pauseForBlur();
  }});

  window.addEventListener('keydown', (e) => {{
    if (PREVENT_KEYS.has(e.key) || PREVENT_KEYS.has(e.code)) {{
      e.preventDefault();
    }}
    const code = e.code || e.key;
    pressedKeys.add(code);
    if (code === 'KeyR') {{
      resetGame();
    }} else if (code === 'Space' && mode !== 'playing') {{
      if (mode === 'paused') {{
        mode = 'playing';
        setOverlay(false);
      }} else {{
        resetGame();
      }}
    }}
  }});

  window.addEventListener('keyup', (e) => {{
    pressedKeys.delete(e.code || e.key);
  }});

  startBtn.addEventListener('click', () => {{
    if (mode === 'paused') {{
      mode = 'playing';
      setOverlay(false);
      window.focus();
    }} else {{
      resetGame();
    }}
  }});
  restartBtn.addEventListener('click', resetGame);

  function update(dt) {{
    if (mode !== 'playing') return;
    let dx = 0;
    let dy = 0;
    if (pressedKeys.has('ArrowLeft') || pressedKeys.has('KeyA')) dx -= 1;
    if (pressedKeys.has('ArrowRight') || pressedKeys.has('KeyD')) dx += 1;
    if (pressedKeys.has('ArrowUp') || pressedKeys.has('KeyW')) dy -= 1;
    if (pressedKeys.has('ArrowDown') || pressedKeys.has('KeyS')) dy += 1;
    if (dx !== 0 || dy !== 0) {{
      const len = Math.hypot(dx, dy);
      player.x = Math.max(player.r, Math.min(canvas.width - player.r, player.x + (dx / len) * player.speed * dt));
      player.y = Math.max(player.r, Math.min(canvas.height - player.r, player.y + (dy / len) * player.speed * dt));
    }}
    if (score > best) {{
      best = score;
      bestEl.textContent = best;
      safeSet(STORAGE_KEY, best);
    }}
  }}

  function draw() {{
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.strokeStyle = 'rgba(56, 189, 248, 0.12)';
    for (let x = 80; x < canvas.width; x += 80) {{
      ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, canvas.height); ctx.stroke();
    }}
    ctx.beginPath();
    ctx.arc(player.x, player.y, player.r, 0, Math.PI * 2);
    ctx.fillStyle = '#38bdf8';
    ctx.fill();
  }}

  function loop(ts) {{
    const dt = lastTime ? Math.min(0.05, (ts - lastTime) / 1000) : 0;
    lastTime = ts;
    update(dt);
    draw();
    requestAnimationFrame(loop);
  }}

  requestAnimationFrame(loop);
}})();
</script>
</body>
</html>
"""


class Command(BaseCommand):
    help = 'Scaffold a Contract-compliant HTML5 game (AI generation or OSS MIT/Apache/CC0 import) and register it in catalog.json'

    def add_arguments(self, parser):
        parser.add_argument('--slug', required=True, help='Unique lowercase slug (^[a-z0-9][a-z0-9_-]{0,63}$)')
        parser.add_argument('--title', required=True, help='Display title (Chinese/primary)')
        parser.add_argument('--en-title', default='', help='Optional English title')
        parser.add_argument('--category', default='休閒趣味', choices=list(GAME_CATEGORIES))
        parser.add_argument('--controls', default='SINGLE_WASD', choices=list(CONTROLS_LABELS.keys()))
        parser.add_argument('--rating-level', type=int, default=0, choices=sorted(RATING_PRESETS.keys()))
        parser.add_argument('--rating-label', default='')
        parser.add_argument('--rating-desc', default='')
        parser.add_argument('--players', default='')
        parser.add_argument('--tags', default='')
        parser.add_argument('--description', default='')
        parser.add_argument('--score', type=float, default=4.5)
        parser.add_argument('--cover-gradient', default=_DEFAULT_GRADIENT)
        parser.add_argument('--origin', default='ai_generated', choices=sorted(ALLOWED_ORIGINS))
        parser.add_argument('--license', default='')
        parser.add_argument('--source-url', default='')
        parser.add_argument('--author', default='')
        parser.add_argument('--notes', default='')
        parser.add_argument('--import-html', default='', help='Optional path to an existing single-file HTML5 game to import.')
        parser.add_argument('--preview-only', action='store_true', help='Register metadata without creating an HTML file.')
        parser.add_argument('--sync-db', action='store_true', help='Run seed_games after scaffolding.')
        parser.add_argument('--assets-dir', default=str(DEFAULT_ASSETS_DIR))

    def handle(self, *args, **options):
        slug = options['slug'].strip()
        title = options['title'].strip()
        en_title = options['en_title'].strip()
        category = options['category']
        controls_type = options['controls']
        rating_level = options['rating_level']
        default_rlabel, default_rdesc = RATING_PRESETS[rating_level]
        rating_label = options['rating_label'].strip() or default_rlabel
        rating_desc = options['rating_desc'].strip() or default_rdesc
        players = options['players'].strip() or _DEFAULT_PLAYERS[controls_type]
        tags = options['tags'].strip() or category
        description = options['description'].strip() or f'{title} — HTML5 網頁小遊戲。'
        score = round(float(options['score']), 1)
        cover_gradient = options['cover_gradient'].strip()
        origin = options['origin']
        lic = options['license'].strip() or ('MIT' if origin == 'ai_generated' else ('Project Internal' if origin == 'first_party' else ''))
        source_url = options['source_url'].strip()
        author = options['author'].strip() or ('i-Gamer AI Studio' if origin == 'ai_generated' else ('i-Gamer Team' if origin == 'first_party' else ''))
        notes = options['notes'].strip()
        import_html = options['import_html'].strip()
        preview_only = bool(options['preview_only'])
        assets_dir = Path(options['assets_dir'])

        if not GAME_SLUG_RE.fullmatch(slug):
            raise CommandError(f'無效 slug：{slug!r}（僅允許小寫英數與底線／連字號）')
        if not title or len(title) > 120:
            raise CommandError('title 必填且不可超過 120 字。')
        if not (0.0 <= score <= 5.0):
            raise CommandError('score 必須介於 0.0～5.0。')
        if not rating_label.startswith(f'{rating_level}+'):
            raise CommandError(f'rating_label ({rating_label!r}) 必須以 "{rating_level}+" 開頭。')
        if len(cover_gradient) > 200 or 'url(' in cover_gradient.lower() or not GRADIENT_RE.match(cover_gradient):
            hint = '（不支援 rgba()/hsl()，請使用 #HEX 色碼）' if ('rgba(' in cover_gradient.lower() or 'hsl(' in cover_gradient.lower()) else ''
            raise CommandError(f'cover_gradient 不合法：{cover_gradient!r}{hint}')

        if origin == 'open_source_adapted':
            if lic not in ALLOWED_OSS_LICENSES:
                raise CommandError(
                    f'開源改寫遊戲必須指定允許之 SPDX 授權（{", ".join(sorted(ALLOWED_OSS_LICENSES))}），目前收到：{lic!r}'
                )
            if not source_url.startswith('https://'):
                raise CommandError('開源改寫遊戲必須提供 https:// 開頭的 --source-url。')
            if not author:
                raise CommandError('開源改寫遊戲必須提供原作者 --author。')

        assets_dir.mkdir(parents=True, exist_ok=True)
        catalog_path = assets_dir / 'catalog.json'
        data = load_catalog_data(assets_dir) if catalog_path.is_file() else {'schema_version': 1, 'games': []}

        game_file = '' if preview_only else f'{slug}.html'
        for existing in data['games']:
            if existing.get('slug') == slug:
                raise CommandError(f'slug 已存在於 catalog.json：{slug}')
            if existing.get('title') == title:
                raise CommandError(f'title 已存在於 catalog.json：{title}')
            if game_file and existing.get('game_file') == game_file:
                raise CommandError(f'game_file 已存在於 catalog.json：{game_file}')

        provenance = {
            'origin': origin,
            'license': lic,
            'source_url': source_url,
            'author': author,
            'notes': notes,
        }

        if not preview_only:
            target_html = assets_dir / game_file
            if target_html.exists():
                raise CommandError(f'目標遊戲檔案已存在：{target_html}')
            if import_html:
                src_path = Path(import_html)
                if not src_path.is_file():
                    raise CommandError(f'找不到匯入來源檔：{src_path}')
                raw_bytes = src_path.read_bytes()
                if len(raw_bytes) < 1 or len(raw_bytes) > MAX_GAME_FILE_BYTES:
                    raise CommandError(f'匯入檔案大小須介於 1 B ~ {MAX_GAME_FILE_BYTES} B。')
                try:
                    html_text = raw_bytes.decode('utf-8')
                except UnicodeDecodeError as exc:
                    raise CommandError(f'匯入檔案必須為 UTF-8 編碼：{exc}') from exc
                target_html.write_text(html_text, encoding='utf-8')
                report = inspect_game_html_contract(html_text, filename=game_file)
                if report['errors'] or report['warnings']:
                    self.stdout.write(self.style.WARNING('匯入檔案尚需依 GAME_CONTRACT.md 調整以下項目：'))
                    for err in report['errors']:
                        self.stdout.write(self.style.ERROR(f'  [MUST FIX] {err}'))
                    for warn in report['warnings']:
                        self.stdout.write(self.style.WARNING(f'  [RECOMMEND] {warn}'))
            else:
                target_html.write_text(
                    _render_game_skeleton(title, slug, controls_type, provenance),
                    encoding='utf-8',
                )

        new_entry = {
            'slug': slug,
            'title': title,
            'en_title': en_title,
            'category': category,
            'rating_level': rating_level,
            'rating_label': rating_label,
            'rating_desc': rating_desc,
            'score': score,
            'players': players,
            'tags': tags,
            'description': description,
            'controls_type': controls_type,
            'cover_gradient': cover_gradient,
            'game_file': game_file,
            'provenance': provenance,
        }
        data['games'].append(new_entry)
        catalog_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        sync_third_party_notices(assets_dir=assets_dir)

        if options.get('sync_db'):
            call_command('seed_games', assets_dir=str(assets_dir))

        self.stdout.write(
            self.style.SUCCESS(
                f'Scaffolded game "{title}" (slug={slug}, file={game_file or "preview-only"}) in {assets_dir}'
            )
        )
