from datetime import date, timedelta

from django.core.exceptions import ValidationError
from django.utils import timezone
import pytest

from games.models import Game, validate_birthdate
from tests.factories import make_event, make_feedback, make_game, make_proposal


@pytest.mark.django_db
@pytest.mark.security
def test_game_as_dict_sanitizes_malicious_gradient_and_non_allowlisted_file():
    bad = make_game(
        title='壞封面',
        cover_gradient='red" onclick="alert(1)',
        game_file='../secret.html',
    )
    data = bad.as_dict()
    assert data['cover_gradient'] == 'linear-gradient(135deg,#38bdf8,#1d4ed8)'
    assert data['game_url'] == ''


@pytest.mark.django_db
@pytest.mark.security
def test_game_clean_rejects_mismatched_rating_label_prefix():
    bad = Game(
        title='分級矛盾遊戲',
        category='休閒趣味',
        rating_level=0,
        rating_label='18+ 限制級',
        score=4.0,
        players='單人',
        description='desc',
        game_file='',
    )
    with pytest.raises(ValidationError):
        bad.full_clean()


@pytest.mark.django_db
@pytest.mark.security
def test_game_clean_rejects_invalid_rating_level():
    bad = Game(
        title='非法分級',
        category='休閒趣味',
        rating_level=13,
        rating_label='13+ 測試',
        score=4.0,
        players='單人',
        description='desc',
        game_file='',
    )
    with pytest.raises(ValidationError):
        bad.full_clean()


@pytest.mark.django_db
@pytest.mark.security
def test_game_clean_rejects_non_allowlisted_game_file():
    bad = Game(
        title='未列白名單遊戲',
        category='休閒趣味',
        rating_level=0,
        rating_label='0+ 普通級',
        score=4.0,
        players='單人',
        description='desc',
        game_file='evil.html',
    )
    with pytest.raises(ValidationError):
        bad.full_clean()


@pytest.mark.django_db
def test_game_clean_autofills_blank_rating_label_from_presets():
    game = Game(
        title='自動補全分級測試',
        category='休閒趣味',
        rating_level=12,
        rating_label='',
        score=4.5,
        players='單人',
        description='desc',
        game_file='',
    )
    game.full_clean()
    assert game.rating_label == '12+ 輔12級'


def test_validate_birthdate_rejects_before_1900_and_future():
    validate_birthdate(None)
    validate_birthdate(date(2000, 1, 1))
    with pytest.raises(ValidationError):
        validate_birthdate(date(1899, 12, 31))
    with pytest.raises(ValidationError):
        validate_birthdate(timezone.localdate() + timedelta(days=1))


@pytest.mark.django_db
def test_model_str_representations(game_manager, adult_member):
    game = make_game(title='測試名稱')
    ev = make_event(event_id='evt-str-1')
    fb = make_feedback(page_id='home', rating='like')
    prop = make_proposal(game, game_manager)
    assert str(game) == '測試名稱'
    assert str(ev) == 'evt-str-1'
    assert str(fb) == 'home: like'
    assert str(adult_member.profile) == adult_member.username
    assert '測試名稱' in str(prop)
