import re

ALLOWED_GAME_FILES = frozenset({'2048.html', 'ice_and_fire.html', 'rolling_ball.html'})

GAME_CATEGORIES = ('休閒趣味', '雙人同樂', '動腦益智', '射擊遊戲')
GAME_CATEGORY_CHOICES = [(c, c) for c in GAME_CATEGORIES]

CONTROLS_LABELS = {
    'SINGLE_WASD': '單人鍵盤 / WASD',
    'DUAL_KEYBOARD': '雙人共用鍵盤',
    'PUZZLE_SLIDE': '滑動 / 方向鍵拼圖',
}
CONTROLS_CHOICES = list(CONTROLS_LABELS.items())

TEST_PHASES = ('peer_test', 'self_test')

GRADIENT_RE = re.compile(r'^(?:linear|radial)-gradient\(\s*[A-Za-z0-9#%,.\s\-]+\s*\)\Z')


def sanitize_gradient(value: str) -> str:
    """Validate CSS gradient string against a safe allowlist pattern."""
    default = 'linear-gradient(135deg,#38bdf8,#1d4ed8)'
    if not isinstance(value, str):
        return default
    candidate = value.strip()
    if len(candidate) > 200 or 'url(' in candidate.lower():
        return default
    if GRADIENT_RE.match(candidate):
        return candidate
    return default
