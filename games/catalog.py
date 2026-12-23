import json
import logging
from pathlib import Path
import re

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_ASSETS_DIR = BASE_DIR / 'games_assets'

GAME_SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}\Z')
GAME_FILENAME_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}\.html\Z')
MAX_GAME_FILE_BYTES = 512 * 1024  # 512 KB

ALLOWED_ORIGINS = frozenset({'first_party', 'ai_generated', 'open_source_adapted'})
ALLOWED_OSS_LICENSES = frozenset({
    'MIT',
    'Apache-2.0',
    'CC0-1.0',
    'BSD-2-Clause',
    'BSD-3-Clause',
    'ISC',
    'Unlicense',
})

_HTML_COMMENT_RE = re.compile(r'<!--.*?-->', re.DOTALL)
_BASE_TAG_RE = re.compile(r'<\s*base\b', re.IGNORECASE)
_FORM_TAG_RE = re.compile(r'<\s*form\b', re.IGNORECASE)
_DOCTYPE_RE = re.compile(r'<!doctype\s+html\b', re.IGNORECASE)
_CHARSET_UTF8_RE = re.compile(r'<meta[^>]+charset\s*=\s*["\']?utf-8["\']?', re.IGNORECASE)
_VIEWPORT_RE = re.compile(r'<meta[^>]+name\s*=\s*["\']viewport["\']', re.IGNORECASE)
_EXT_ATTR_URL_RE = re.compile(
    r'''\b(?:src|href|action|poster)\s*=\s*["']\s*(?:https?:|//)''',
    re.IGNORECASE,
)
_EXT_CSS_URL_RE = re.compile(
    r'''(?:url\s*\(\s*["']?\s*(?:https?:|//)|@import\s+(?:url\s*\(\s*)?["']?\s*(?:https?:|//))''',
    re.IGNORECASE,
)
_HOST_COUPLE_PATTERNS = (
    (re.compile(r'<\s*base\b', re.IGNORECASE), '禁止使用 <base> 標籤'),
    (re.compile(r'\bwindow\.parent\b'), '禁止存取 window.parent'),
    (re.compile(r'\bwindow\.top\b'), '禁止存取 window.top'),
    (re.compile(r'\bparent\.location\b'), '禁止存取 parent.location'),
    (re.compile(r'\btop\.location\b'), '禁止存取 top.location'),
    (re.compile(r'\bdocument\.cookie\b'), '禁止存取 document.cookie'),
)
_FORBIDDEN_JS_PATTERNS = (
    (re.compile(r'\beval\s*\('), '禁止使用 eval()'),
    (re.compile(r'\bnew\s+Function\s*\('), '禁止使用 new Function()'),
    (re.compile(r'\bfetch\s*\('), '禁止呼叫 fetch()（違反 CSP connect-src none）'),
    (re.compile(r'\bXMLHttpRequest\b'), '禁止使用 XMLHttpRequest'),
    (re.compile(r'\bWebSocket\b'), '禁止使用 WebSocket'),
    (re.compile(r'\bnavigator\.sendBeacon\b'), '禁止使用 navigator.sendBeacon'),
    (re.compile(r'\bUITracker\b'), '禁止在遊戲內耦合主站 UITracker'),
)
_STORAGE_RE = re.compile(r'\b(?:localStorage|sessionStorage)\b')
_TRY_CATCH_RE = re.compile(r'\btry\s*\{.*?\bcatch\b', re.DOTALL)
_KEYDOWN_RE = re.compile(r'''(?:addEventListener\s*\(\s*['"]keydown['"]|\bonkeydown\b)''')
_KEYUP_RE = re.compile(r'''(?:addEventListener\s*\(\s*['"]keyup['"]|\bonkeyup\b)''')
_ARROW_OR_SPACE_RE = re.compile(r'''(?:ArrowUp|ArrowDown|ArrowLeft|ArrowRight|arrowup|arrowdown|arrowleft|arrowright|['"]Space['"]|['"] ['"])''')
_BLUR_RE = re.compile(r'''(?:addEventListener\s*\(\s*['"]blur['"]|\bonblur\b|visibilitychange)''')
_LIGHT_BODY_BG_RE = re.compile(
    r'body\s*\{[^}]*background(?:-color)?\s*:\s*(?:#faf8ef|#fff(?:fff)?\b|white\b)',
    re.IGNORECASE | re.DOTALL,
)

_NOTICE_BEGIN = '<!-- BEGIN_OSS_GAMES -->'
_NOTICE_END = '<!-- END_OSS_GAMES -->'


def validate_game_asset_file(filename: str, assets_dir: Path = DEFAULT_ASSETS_DIR) -> tuple[bool, str]:
    """5-layer startup security validator for game HTML assets."""
    # Layer 1: strict filename syntax
    if not isinstance(filename, str) or not GAME_FILENAME_RE.fullmatch(filename):
        return False, f'檔名不符安全規範（須符合 ^[a-z0-9][a-z0-9_-]{{0,63}}\\.html$）：{filename!r}'

    # Layer 2: directory & symlink guard
    assets_path = Path(assets_dir)
    if not assets_path.exists() or not assets_path.is_dir() or assets_path.is_symlink():
        return False, f'資源目錄無效或為符號連結：{assets_path}'
    candidate = assets_path / filename
    if candidate.is_symlink():
        return False, f'禁止使用符號連結遊戲檔案：{filename}'
    if not candidate.exists() or not candidate.is_file():
        return False, f'找不到遊戲檔案：{filename}'

    # Layer 3: canonical directory boundary enforcement
    try:
        resolved_dir = assets_path.resolve()
        resolved_file = candidate.resolve()
    except OSError as exc:
        return False, f'路徑解析失敗（{filename}）：{exc}'
    if resolved_file.parent != resolved_dir:
        return False, f'偵測到路徑穿越或目錄逃逸：{filename}'

    # Layer 4: size & UTF-8 integrity
    try:
        size = resolved_file.stat().st_size
    except OSError as exc:
        return False, f'無法讀取檔案大小（{filename}）：{exc}'
    if size < 1 or size > MAX_GAME_FILE_BYTES:
        return False, f'檔案大小超出允許範圍（1 B ~ {MAX_GAME_FILE_BYTES} B）：{filename} ({size} B)'
    try:
        html_text = resolved_file.read_bytes().decode('utf-8')
    except (OSError, UnicodeDecodeError) as exc:
        return False, f'檔案非合法 UTF-8 編碼（{filename}）：{exc}'

    # Layer 5: sandbox host-isolation gate
    stripped = _HTML_COMMENT_RE.sub('', html_text)
    for pattern, reason in _HOST_COUPLE_PATTERNS:
        if pattern.search(stripped):
            return False, f'安全閘門拒絕載入（{filename}）：{reason}'

    return True, ''


def load_catalog_data(assets_dir: Path = DEFAULT_ASSETS_DIR) -> dict:
    catalog_path = Path(assets_dir) / 'catalog.json'
    if not catalog_path.is_file():
        return {'schema_version': 1, 'games': []}
    with catalog_path.open('r', encoding='utf-8') as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or not isinstance(data.get('games'), list):
        raise ValueError('catalog.json 格式錯誤：必須包含 "games" 陣列。')
    return data


def load_catalog_entries(assets_dir: Path = DEFAULT_ASSETS_DIR) -> list[dict]:
    try:
        data = load_catalog_data(assets_dir)
    except Exception as exc:
        logger.warning('Failed to load game catalog from %s: %s', assets_dir, exc)
        return []
    return [entry for entry in data.get('games', []) if isinstance(entry, dict)]


def load_allowed_game_files(assets_dir: Path = DEFAULT_ASSETS_DIR) -> frozenset[str]:
    """Build immutable startup allowlist from Git-tracked catalog.json after 5-layer validation."""
    allowed = set()
    for entry in load_catalog_entries(assets_dir):
        fname = entry.get('game_file', '')
        if not fname:
            continue
        ok, reason = validate_game_asset_file(fname, assets_dir=assets_dir)
        if ok:
            allowed.add(fname)
        else:
            logger.warning('Rejected game asset from allowlist: %s', reason)
    return frozenset(allowed)


def inspect_game_html_contract(html_text: str, filename: str = '') -> dict[str, list[str]]:
    """Static contract linter for self-contained sandboxed HTML5 mini-games."""
    errors: list[str] = []
    warnings: list[str] = []
    prefix = f'{filename}: ' if filename else ''
    stripped = _HTML_COMMENT_RE.sub('', html_text)

    if not _DOCTYPE_RE.search(stripped):
        errors.append(f'{prefix}缺少 <!DOCTYPE html> 宣告。')
    if not _CHARSET_UTF8_RE.search(stripped):
        errors.append(f'{prefix}缺少 UTF-8 <meta charset="UTF-8"> 宣告。')
    if not _VIEWPORT_RE.search(stripped):
        errors.append(f'{prefix}缺少 <meta name="viewport"> 宣告。')
    if _EXT_ATTR_URL_RE.search(stripped) or _EXT_CSS_URL_RE.search(stripped):
        errors.append(f'{prefix}偵測到外部資源 URL（http/https///），違反零外部依賴與 CSP 規範。')
    if _FORM_TAG_RE.search(stripped):
        errors.append(f'{prefix}禁止使用 <form> 標籤（CSP form-action 為 none）。')

    for pattern, reason in (*_HOST_COUPLE_PATTERNS, *_FORBIDDEN_JS_PATTERNS):
        if pattern.search(stripped):
            errors.append(f'{prefix}{reason}。')

    if _STORAGE_RE.search(stripped) and not _TRY_CATCH_RE.search(stripped):
        errors.append(f'{prefix}使用 localStorage/sessionStorage 但未以 try/catch 保護（sandbox="allow-scripts" 下會拋出 SecurityError）。')

    if _KEYDOWN_RE.search(stripped) and _ARROW_OR_SPACE_RE.search(stripped):
        if '.preventDefault(' not in stripped:
            errors.append(f'{prefix}監聽方向鍵或空白鍵但未呼叫 e.preventDefault()，會導致外層頁面捲動。')

    if _KEYDOWN_RE.search(stripped) and _KEYUP_RE.search(stripped) and not _BLUR_RE.search(stripped):
        warnings.append(f'{prefix}使用 keydown/keyup 但缺少 blur 或 visibilitychange 監聽，切換焦點時可能卡鍵。')

    if _LIGHT_BODY_BG_RE.search(stripped):
        warnings.append(f'{prefix}偵測到淺色 body 背景，建議改用主站深色色票（#0f141c / #0b0f19）。')

    return {'errors': errors, 'warnings': warnings}


def validate_catalog(
    assets_dir: Path = DEFAULT_ASSETS_DIR,
    strict: bool = False,
    allow_legacy_theme: bool = True,
) -> dict[str, list[str]]:
    """Validate catalog.json metadata, 5-layer file security, OSS provenance, and HTML contract."""
    from .constants import CONTROLS_LABELS, GAME_CATEGORIES, GRADIENT_RE

    errors: list[str] = []
    warnings: list[str] = []
    assets_path = Path(assets_dir)
    catalog_path = assets_path / 'catalog.json'

    if not catalog_path.is_file():
        return {'errors': [f'找不到目錄清單：{catalog_path}'], 'warnings': []}

    try:
        data = load_catalog_data(assets_path)
    except Exception as exc:
        return {'errors': [f'catalog.json 解析失敗：{exc}'], 'warnings': []}

    if data.get('schema_version') != 1:
        errors.append(f"不支援的 schema_version：{data.get('schema_version')!r}（須為 1）。")

    games = data.get('games', [])
    seen_slugs: set[str] = set()
    seen_titles: set[str] = set()
    seen_files: set[str] = set()

    for idx, entry in enumerate(games, start=1):
        if not isinstance(entry, dict):
            errors.append(f'第 {idx} 筆遊戲項目格式非物件。')
            continue

        slug = entry.get('slug', '')
        label = slug or f'#{idx}'
        if not isinstance(slug, str) or not GAME_SLUG_RE.fullmatch(slug):
            errors.append(f'[{label}] slug 無效：{slug!r}（須符合 ^[a-z0-9][a-z0-9_-]{{0,63}}$）。')
        elif slug in seen_slugs:
            errors.append(f'[{label}] slug 重複：{slug}。')
        else:
            seen_slugs.add(slug)

        title = entry.get('title', '')
        if not isinstance(title, str) or not title.strip() or len(title) > 120:
            errors.append(f'[{label}] title 必填且不可超過 120 字。')
        elif title in seen_titles:
            errors.append(f'[{label}] title 重複：{title}。')
        else:
            seen_titles.add(title)

        category = entry.get('category', '')
        if category not in GAME_CATEGORIES:
            errors.append(f'[{label}] category 無效：{category!r}（允許值：{", ".join(GAME_CATEGORIES)}）。')

        controls_type = entry.get('controls_type', '')
        if controls_type not in CONTROLS_LABELS:
            errors.append(f'[{label}] controls_type 無效：{controls_type!r}（允許值：{", ".join(CONTROLS_LABELS)}）。')

        score = entry.get('score')
        if not isinstance(score, (int, float)) or isinstance(score, bool) or not (0 <= float(score) <= 5):
            errors.append(f'[{label}] score 必須介於 0.0～5.0：{score!r}。')

        rating_level = entry.get('rating_level')
        rating_label = entry.get('rating_label', '')
        if type(rating_level) is not int or rating_level not in RATING_PRESETS:
            errors.append(f'[{label}] rating_level 須為 {sorted(RATING_PRESETS)} 之一：{rating_level!r}。')
        elif not isinstance(rating_label, str) or not rating_label.startswith(f'{rating_level}+'):
            errors.append(f'[{label}] rating_label ({rating_label!r}) 必須以 "{rating_level}+" 開頭以確保分級一致。')

        gradient = entry.get('cover_gradient', '')
        if not isinstance(gradient, str) or len(gradient.strip()) > 200 or 'url(' in gradient.lower() or not GRADIENT_RE.match(gradient.strip()):
            hint = ''
            if isinstance(gradient, str) and ('rgba(' in gradient.lower() or 'hsl(' in gradient.lower()):
                hint = '（cover_gradient 僅支援 #HEX 色碼，不支援 rgba()/hsl() 內層括號）'
            errors.append(f'[{label}] cover_gradient 格式不合法：{gradient!r}{hint}。')

        for req_field in ('players', 'description'):
            val = entry.get(req_field, '')
            if not isinstance(val, str) or not val.strip():
                errors.append(f'[{label}] {req_field} 為必填文字欄位。')

        # Provenance & OSS license check
        prov = entry.get('provenance')
        if not isinstance(prov, dict):
            errors.append(f'[{label}] 缺少 provenance 物件。')
        else:
            origin = prov.get('origin', '')
            if origin not in ALLOWED_ORIGINS:
                errors.append(f'[{label}] provenance.origin 無效：{origin!r}（允許值：{sorted(ALLOWED_ORIGINS)}）。')
            if origin == 'open_source_adapted':
                lic = prov.get('license', '')
                src_url = prov.get('source_url', '')
                author = prov.get('author', '')
                if lic not in ALLOWED_OSS_LICENSES:
                    errors.append(
                        f'[{label}] 開源改寫遊戲 license ({lic!r}) 不在允許清單（{", ".join(sorted(ALLOWED_OSS_LICENSES))}）。'
                    )
                if not isinstance(src_url, str) or not src_url.startswith('https://'):
                    errors.append(f'[{label}] 開源改寫遊戲必須填寫 https:// 開頭的 provenance.source_url。')
                if not isinstance(author, str) or not author.strip():
                    errors.append(f'[{label}] 開源改寫遊戲必須填寫 provenance.author。')

        # Asset file 5-layer security + HTML contract check
        game_file = entry.get('game_file', '')
        if game_file:
            if game_file in seen_files:
                errors.append(f'[{label}] game_file 重複：{game_file}。')
            else:
                seen_files.add(game_file)
            ok, reason = validate_game_asset_file(game_file, assets_dir=assets_path)
            if not ok:
                errors.append(f'[{label}] {reason}')
            else:
                html_text = (assets_path / game_file).read_text(encoding='utf-8')
                report = inspect_game_html_contract(html_text, filename=game_file)
                errors.extend(report['errors'])
                for w in report['warnings']:
                    if strict and not (allow_legacy_theme and game_file == '2048.html' and '淺色 body 背景' in w):
                        errors.append(w)
                    else:
                        warnings.append(w)

    # Orphan HTML detection
    if assets_path.is_dir():
        for html_path in sorted(assets_path.glob('*.html')):
            if html_path.name not in seen_files:
                msg = f'偵測到未登錄於 catalog.json 的孤立檔案：{html_path.name}'
                if strict:
                    errors.append(msg)
                else:
                    warnings.append(msg)

    return {'errors': errors, 'warnings': warnings}


def sync_third_party_notices(assets_dir: Path = DEFAULT_ASSETS_DIR) -> Path:
    """Regenerate the OSS attribution block inside games_assets/THIRD_PARTY_NOTICES.md."""
    assets_path = Path(assets_dir)
    notices_path = assets_path / 'THIRD_PARTY_NOTICES.md'
    entries = [
        e for e in load_catalog_entries(assets_path)
        if isinstance(e.get('provenance'), dict) and e['provenance'].get('origin') == 'open_source_adapted'
    ]
    if entries:
        lines = [
            '| 遊戲名稱 | 檔案 | 原作者 | 授權條款 | 原始來源 | 改寫備註 |',
            '| :--- | :--- | :--- | :--- | :--- | :--- |',
        ]
        for e in entries:
            prov = e['provenance']
            title = str(e.get('title', '')).replace('|', '\\|')
            gfile = str(e.get('game_file', '') or '僅預覽').replace('|', '\\|')
            author = str(prov.get('author', '')).replace('|', '\\|')
            lic = str(prov.get('license', '')).replace('|', '\\|')
            src = str(prov.get('source_url', '')).replace('|', '\\|')
            notes = str(prov.get('notes', '') or '—').replace('|', '\\|')
            lines.append(f'| {title} | `{gfile}` | {author} | `{lic}` | {src} | {notes} |')
        block = '\n'.join(lines)
    else:
        block = '_目前尚無第三方開源改寫匯入之遊戲。_'

    if notices_path.is_file():
        existing = notices_path.read_text(encoding='utf-8')
        if _NOTICE_BEGIN in existing and _NOTICE_END in existing:
            before, rest = existing.split(_NOTICE_BEGIN, 1)
            _, after = rest.split(_NOTICE_END, 1)
            updated = f'{before}{_NOTICE_BEGIN}\n{block}\n{_NOTICE_END}{after}'
            notices_path.write_text(updated, encoding='utf-8')
            return notices_path

    content = (
        '# Third-Party Open-Source Game Notices\n\n'
        '本文件記錄 `games_assets/` 中由開源 HTML5 小遊戲改寫匯入之第三方著作權與授權聲明。\n\n'
        f'{_NOTICE_BEGIN}\n{block}\n{_NOTICE_END}\n'
    )
    notices_path.write_text(content, encoding='utf-8')
    return notices_path


# Re-export RATING_PRESETS from constants (SSOT) after load_allowed_game_files is defined
from .constants import RATING_PRESETS  # noqa: E402, F401
