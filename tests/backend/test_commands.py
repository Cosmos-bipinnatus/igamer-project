import io
import json

from django.core.management import call_command
from django.core.management.base import CommandError
import pytest

from games.catalog import validate_catalog
from games.models import Game
from tests.factories import make_game


@pytest.mark.django_db
def test_seed_games_is_idempotent():
    call_command('seed_games', stdout=io.StringIO())
    first_count = Game.objects.count()
    assert first_count >= 5
    call_command('seed_games', stdout=io.StringIO())
    assert Game.objects.count() == first_count


@pytest.mark.django_db
def test_seed_games_preserves_admin_edited_rows_and_handles_occupied_pk():
    Game.objects.create(
        pk=1,
        title='管理員自訂遊戲',
        category='休閒趣味',
        rating_level=0,
        rating_label='0+ 普通級',
        score=4.2,
        players='單人',
        description='custom',
        game_file='',
    )
    Game.objects.create(
        pk=2,
        title='冰火姊妹（團隊自訂標題）',
        category='雙人同樂',
        rating_level=6,
        rating_label='6+ 保護級',
        score=5.0,
        players='2P',
        description='admin edited description',
        game_file='ice_and_fire.html',
    )

    call_command('seed_games', stdout=io.StringIO())
    edited = Game.objects.get(pk=2)
    assert edited.title == '冰火姊妹（團隊自訂標題）'
    assert edited.description == 'admin edited description'
    assert Game.objects.filter(title='翻滾小球').exists()

    count_after_first = Game.objects.count()
    call_command('seed_games', stdout=io.StringIO())
    assert Game.objects.count() == count_after_first


def test_scaffold_game_ai_mode_passes_strict_contract(tmp_path):
    call_command(
        'scaffold_game',
        slug='neon_runner',
        title='霓虹跑酷',
        en_title='Neon Runner',
        category='休閒趣味',
        controls='SINGLE_WASD',
        rating_level=0,
        cover_gradient='linear-gradient(135deg, #0ea5e9, #6366f1)',
        assets_dir=str(tmp_path),
        stdout=io.StringIO(),
    )
    rep = validate_catalog(assets_dir=tmp_path, strict=True, allow_legacy_theme=False)
    assert rep['errors'] == []
    assert rep['warnings'] == []


def test_scaffold_game_rejects_rgba_gradient_and_gpl_license(tmp_path):
    with pytest.raises(CommandError):
        call_command(
            'scaffold_game',
            slug='bad_grad',
            title='壞漸層',
            cover_gradient='linear-gradient(135deg, rgba(0,0,0,0.5), #fff)',
            assets_dir=str(tmp_path),
            stdout=io.StringIO(),
        )

    with pytest.raises(CommandError):
        call_command(
            'scaffold_game',
            slug='gpl_game',
            title='GPL 遊戲',
            origin='open_source_adapted',
            license='GPL-3.0',
            source_url='https://github.com/example/gpl',
            author='Dev',
            assets_dir=str(tmp_path),
            stdout=io.StringIO(),
        )


def test_scaffold_game_oss_import_registers_and_updates_notices(tmp_path):
    raw_oss = tmp_path / '_raw_import.txt'
    raw_oss.write_text(
        '<!DOCTYPE html><html lang="zh-TW"><head><meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0"></head>'
        '<body style="background:#0f141c"><canvas></canvas></body></html>',
        encoding='utf-8',
    )
    call_command(
        'scaffold_game',
        slug='oss_puzzle',
        title='開源拼圖',
        origin='open_source_adapted',
        license='MIT',
        source_url='https://github.com/example/oss-puzzle',
        author='Jane Doe',
        import_html=str(raw_oss),
        assets_dir=str(tmp_path),
        stdout=io.StringIO(),
    )
    raw_oss.unlink()
    notices = (tmp_path / 'THIRD_PARTY_NOTICES.md').read_text(encoding='utf-8')
    assert '開源拼圖' in notices
    assert 'Jane Doe' in notices
    assert 'https://github.com/example/oss-puzzle' in notices


@pytest.mark.django_db
def test_validate_games_command_passes_strict_and_check_db():
    call_command('seed_games', stdout=io.StringIO())
    out = io.StringIO()
    call_command('validate_games', '--strict', '--check-db', stdout=out)
    assert 'catalog' in out.getvalue().lower() or 'ok' in out.getvalue().lower() or out.getvalue() != ''


@pytest.mark.django_db
def test_validate_games_command_fails_on_invalid_catalog_or_bad_db_file(tmp_path):
    (tmp_path / 'catalog.json').write_text(json.dumps({'schema_version': 99, 'games': []}), encoding='utf-8')
    with pytest.raises(CommandError):
        call_command('validate_games', assets_dir=str(tmp_path), stdout=io.StringIO(), stderr=io.StringIO())

    make_game(title='非白名單DB', game_file='not_in_allowlist.html')
    with pytest.raises(CommandError):
        call_command('validate_games', '--check-db', stdout=io.StringIO(), stderr=io.StringIO())


@pytest.mark.django_db
def test_zero_unapplied_migrations():
    call_command('makemigrations', '--check', '--dry-run', verbosity=0)
