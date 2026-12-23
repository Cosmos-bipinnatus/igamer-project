import re

from django import template

from games.ai_gateway import get_ai_ui_config
from games.analytics_queries import EVENT_LABELS, LABELS, PHASE_LABELS
from games.constants import RATING_PRESETS

register = template.Library()

_FILTER_TITLE_MAP = {
    'event type': '事件類型',
    'event_type': '事件類型',
    'page id': '頁面',
    'page_id': '頁面',
    'occurred at': '發生時間',
    'occurred_at': '發生時間',
    'test phase': '測試階段',
    'test_phase': '測試階段',
    '測試階段': '測試階段',
    'rating': '評價',
    'created at': '提交時間',
    'created_at': '提交時間',
    '建立時間': '建立時間',
    'category': '分類',
    '分類': '分類',
    'rating level': '年齡分級',
    'rating_level': '年齡分級',
    '年齡下限': '年齡分級',
    '遊玩狀態': '遊玩狀態',
    'status': '狀態',
    '狀態': '狀態',
    'risk level': '風險等級',
    'risk_level': '風險等級',
    '風險等級': '風險等級',
}

_RATING_LEVEL_LABELS = {str(lvl): label for lvl, (label, _) in RATING_PRESETS.items()}

_VALUE_LABEL_MAP = {
    **LABELS,
    **EVENT_LABELS,
    **PHASE_LABELS,
}

_COUNT_SUFFIX_RE = re.compile(r'^(.*?)(\s*\(\d+\))\s*$')


def _translate_choice_display(title_key: str, raw_display: str) -> str:
    text = str(raw_display or '').strip()
    m = _COUNT_SUFFIX_RE.match(text)
    if m:
        core, suffix = m.group(1).strip(), m.group(2)
    else:
        core, suffix = text, ''
    if core in ('', '-', '—', '(None)', '(空白)', '未知'):
        if title_key in ('test phase', 'test_phase', '測試階段') and core in ('', '-', '—', '(None)', '(空白)'):
            return f'未標記{suffix}'
        return f'{core}{suffix}'
    if title_key in ('rating level', 'rating_level', '年齡下限'):
        mapped = _RATING_LEVEL_LABELS.get(core, core)
        return f'{mapped}{suffix}'
    if title_key in ('event type', 'event_type', 'page id', 'page_id', 'test phase', 'test_phase', '測試階段'):
        mapped = _VALUE_LABEL_MAP.get(core, core)
        return f'{mapped}{suffix}'
    return f'{core}{suffix}'


@register.simple_tag
def inline_filter_dropdowns(cl):
    """Return structured dropdown filter definitions for inline ModelAdmin filter bars."""
    items = []
    for spec in cl.filter_specs:
        raw_title = str(spec.title or '').strip()
        title_key = raw_title.lower()
        label = _FILTER_TITLE_MAP.get(title_key, raw_title)
        choices = []
        for choice in spec.choices(cl):
            choices.append({
                'display': _translate_choice_display(title_key, choice.get('display', '')),
                'query_string': choice.get('query_string', ''),
                'selected': bool(choice.get('selected')),
            })
        if choices:
            items.append({
                'title': label,
                'choices': choices,
            })
    return items


@register.simple_tag
def ig_ai_ui_config():
    """Return safe AI UI configuration flag without exposing API keys."""
    return get_ai_ui_config()
