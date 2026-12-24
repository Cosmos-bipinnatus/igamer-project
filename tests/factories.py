from datetime import timedelta
import hashlib
import json
import uuid

from django.utils import timezone

from games.models import AdminActionProposal, Feedback, Game, UIEvent


def make_game(**overrides) -> Game:
    defaults = {
        'title': '2048 數位挑戰',
        'en_title': '2048',
        'category': '動腦益智',
        'rating_level': 0,
        'rating_label': '0+ 普通級',
        'rating_desc': '全齡適用',
        'score': 4.8,
        'players': '單人',
        'tags': '益智,數字',
        'description': '經典 2048 遊戲',
        'controls_type': 'PUZZLE_SLIDE',
        'cover_gradient': 'linear-gradient(135deg,#38bdf8,#1d4ed8)',
        'game_file': '2048.html',
    }
    defaults.update(overrides)
    return Game.objects.create(**defaults)


def make_event(**overrides) -> UIEvent:
    defaults = {
        'event_id': f'evt-{uuid.uuid4().hex[:12]}',
        'session_id': f'sess-{uuid.uuid4().hex[:8]}',
        'seq': 1,
        'event_type': 'page_view',
        'page_id': 'home',
        'target_id': '',
        'occurred_at': timezone.now(),
        'ui_version': 'v2',
        'test_phase': 'live',
        'data': {},
    }
    defaults.update(overrides)
    return UIEvent.objects.create(**defaults)


def make_feedback(**overrides) -> Feedback:
    defaults = {
        'page_id': 'home',
        'rating': 'like',
        'comment': '整體介面順暢清楚',
        'test_phase': 'live',
        'game_id': None,
    }
    defaults.update(overrides)
    return Feedback.objects.create(**defaults)


def make_proposal(game: Game, proposed_by, **overrides) -> AdminActionProposal:
    before = overrides.pop('before_snapshot', {'tags': game.tags})
    after = overrides.pop('after_snapshot', {'tags': '益智,推薦'})
    changes = overrides.pop('proposed_changes', {'tags': '益智,推薦'})
    base_hash = overrides.pop(
        'base_hash',
        hashlib.sha256(json.dumps(before, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest(),
    )
    defaults = {
        'game': game,
        'game_title_snapshot': game.title,
        'proposed_by': proposed_by,
        'status': 'pending',
        'proposed_changes': changes,
        'before_snapshot': before,
        'after_snapshot': after,
        'base_hash': base_hash,
        'risk_level': 'standard',
        'reason': '測試提案',
        'ai_mode': 'local',
        'expires_at': timezone.now() + timedelta(minutes=15),
    }
    defaults.update(overrides)
    return AdminActionProposal.objects.create(**defaults)
