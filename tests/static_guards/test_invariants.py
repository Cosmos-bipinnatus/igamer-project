import ast
from pathlib import Path
import re
import subprocess

import pytest

from games.analytics import _ALLOWED_ENUM_DATA

BASE_DIR = Path(__file__).resolve().parent.parent.parent


def _strip_js_comments(source: str) -> str:
    # Strip /* ... */ and // ... comments without disturbing string literals
    pattern = re.compile(r'("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'|`(?:\\.|[^`\\])*`)|//[^\n]*|/\*[\s\S]*?\*/')
    return pattern.sub(lambda m: m.group(1) or '', source)


@pytest.mark.security
def test_admin_shell_js_has_zero_innerhtml_sinks():
    raw = (BASE_DIR / 'static' / 'admin_shell.js').read_text(encoding='utf-8')
    code = _strip_js_comments(raw)
    for forbidden in ('innerHTML', 'outerHTML', 'insertAdjacentHTML'):
        assert forbidden not in code, f'Forbidden DOM sink {forbidden!r} found in static/admin_shell.js'


@pytest.mark.security
def test_sandbox_attribute_and_no_allow_same_origin():
    for folder in (BASE_DIR / 'templates', BASE_DIR / 'static'):
        for path in folder.rglob('*'):
            if path.is_file():
                text = path.read_text(encoding='utf-8')
                assert 'allow-same-origin' not in text, f'Forbidden allow-same-origin found in {path}'

    main_js = (BASE_DIR / 'static' / 'main.js').read_text(encoding='utf-8')
    match = re.search(r'<iframe\b[^>]*id="gameIframe"[^>]*>', main_js)
    assert match is not None, '#gameIframe markup not found in static/main.js'
    sandbox_match = re.search(r'sandbox="([^"]*)"', match.group(0))
    assert sandbox_match is not None, 'sandbox attribute missing on #gameIframe'
    assert sandbox_match.group(1) == 'allow-scripts'


@pytest.mark.security
def test_frontend_index_script_load_order():
    html = (BASE_DIR / 'templates' / 'index.html').read_text(encoding='utf-8')
    idx_tracker = html.index("tracker.js'")
    idx_main = html.index("main.js'")
    idx_feedback = html.index("feedback.js'")
    assert idx_tracker < idx_main < idx_feedback


@pytest.mark.security
def test_base_site_guards_ai_widget_and_shell_js_behind_staff_and_not_popup():
    html = (BASE_DIR / 'templates' / 'admin' / 'base_site.html').read_text(encoding='utf-8')
    block_match = re.search(r'\{%\s*block\s+extrabody\s*%\}([\s\S]*?)\{%\s*endblock\s*%\}', html)
    assert block_match is not None
    extrabody = block_match.group(1)

    token_re = re.compile(r'\{%\s*(if\b[^%]*|endif)\s*%\}')
    guard_start = None
    guard_end = None
    depth = 0
    for m in token_re.finditer(extrabody):
        tag = m.group(1).strip()
        if tag.startswith('if '):
            if guard_start is None and 'is_popup' in tag and 'is_staff' in tag:
                guard_start = m.end()
                depth = 1
            elif guard_start is not None:
                depth += 1
        elif tag == 'endif' and guard_start is not None:
            depth -= 1
            if depth == 0:
                guard_end = m.start()
                break

    assert guard_start is not None and guard_end is not None, 'Missing staff/not-popup guard block in extrabody'
    guarded_section = extrabody[guard_start:guard_end]
    assert 'admin/includes/ig_ai_widget.html' in guarded_section
    assert "admin_shell.js'" in guarded_section


@pytest.mark.security
def test_admin_shell_css_protects_hidden_attribute():
    css = (BASE_DIR / 'static' / 'admin_shell.css').read_text(encoding='utf-8')
    assert re.search(r'\[hidden\][^{]*\{[^}]*display\s*:\s*none\s*!important', css, re.DOTALL)


@pytest.mark.security
def test_git_does_not_track_secrets_db_or_venv():
    proc = subprocess.run(
        ['git', 'ls-files'],
        cwd=BASE_DIR,
        capture_output=True,
        text=True,
        check=True,
    )
    tracked = set(proc.stdout.splitlines())
    assert '.env' not in tracked
    assert 'db.sqlite3' not in tracked
    assert not any(f.startswith('.venv/') or f == '.venv' for f in tracked)


@pytest.mark.security
def test_tracker_allowed_fields_matches_backend_allowlist():
    tracker_js = (BASE_DIR / 'static' / 'tracker.js').read_text(encoding='utf-8')
    m = re.search(r'const\s+ALLOWED_FIELDS\s*=\s*\[([\s\S]*?)\];', tracker_js)
    assert m is not None, 'ALLOWED_FIELDS not found in static/tracker.js'
    js_fields = set(re.findall(r"['\"]([a-zA-Z0-9_]+)['\"]", m.group(1)))

    # Parse integer data keys directly from games/analytics.py AST
    analytics_src = (BASE_DIR / 'games' / 'analytics.py').read_text(encoding='utf-8')
    tree = ast.parse(analytics_src)
    int_keys: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.For) and isinstance(node.target, ast.Name) and node.target.id == 'key':
            if isinstance(node.iter, ast.Tuple):
                vals = [elt.value for elt in node.iter.elts if isinstance(elt, ast.Constant) and isinstance(elt.value, str)]
                if 'visible_ms' in vals:
                    int_keys.update(vals)

    backend_fields = int_keys | set(_ALLOWED_ENUM_DATA.keys())
    assert js_fields == backend_fields


@pytest.mark.security
def test_admin_and_dashboard_static_assets_include_cache_bust_version():
    targets = [
        (BASE_DIR / 'templates' / 'admin' / 'base_site.html', ('admin_shell.css', 'admin_shell.js')),
        (BASE_DIR / 'templates' / 'admin' / 'dashboard.html', ('dashboard.css', 'dashboard.js')),
    ]
    for tpl_path, assets in targets:
        html = tpl_path.read_text(encoding='utf-8')
        for asset in assets:
            pattern = re.compile(rf"static\s+['\"]{re.escape(asset)}['\"]\s*%\}}\?v=[A-Za-z0-9._-]+")
            assert pattern.search(html), f'{asset} in {tpl_path.name} is missing ?v= cache-busting query param'


@pytest.mark.security
def test_no_django_native_sidebar_or_filter_ids_in_project_assets():
    forbidden_re = re.compile(r'(?:id\s*=\s*["\']|#)(?:nav-sidebar|toggle-nav-sidebar|nav-filter)\b')
    for folder in (BASE_DIR / 'templates', BASE_DIR / 'static'):
        for path in folder.rglob('*'):
            if path.is_file():
                text = path.read_text(encoding='utf-8')
                assert not forbidden_re.search(text), f'Forbidden Django native sidebar/filter ID found in {path}'
