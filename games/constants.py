import re

RATING_PRESETS = {
    0: ('0+ 普通級', '經典休閒遊戲，適合所有年齡層遊玩。'),
    6: ('6+ 保護級', '本遊戲無不良內容，適合 6 歲以上兒童與全齡玩家遊玩，建議注意遊玩時間。'),
    12: ('12+ 輔12級', '本遊戲包含部分緊張光影或競技元素，12 歲以下兒童建議由家長陪同遊玩。'),
    15: ('15+ 輔15級', '本遊戲包含中度戰鬥或競技情節，未滿 15 歲不建議遊玩。'),
    18: ('18+ 限制級', '警告：本遊戲包含限制級表現內容，未滿 18 歲之未成年人禁止遊玩。'),
}

GAME_CATEGORIES = ('休閒趣味', '雙人同樂', '動腦益智', '射擊遊戲')
GAME_CATEGORY_CHOICES = [(c, c) for c in GAME_CATEGORIES]

CONTROLS_LABELS = {
    'SINGLE_WASD': '單人鍵盤 / WASD',
    'DUAL_KEYBOARD': '雙人共用鍵盤',
    'PUZZLE_SLIDE': '滑動 / 方向鍵拼圖',
}
CONTROLS_CHOICES = list(CONTROLS_LABELS.items())

TEST_PHASES = ('live', 'peer_test', 'self_test')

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


from .catalog import load_allowed_game_files  # noqa: E402

ALLOWED_GAME_FILES = load_allowed_game_files()
