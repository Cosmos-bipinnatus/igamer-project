import json

import pytest

from games.catalog import (
    MAX_GAME_FILE_BYTES,
    inspect_game_html_contract,
    load_allowed_game_files,
    load_catalog_data,
    load_catalog_entries,
    sync_third_party_notices,
    validate_catalog,
    validate_game_asset_file,
)


def _valid_html(extra_body=''):
    return (
        '<!DOCTYPE html><html lang="zh-TW"><head>'
        '<meta charset="UTF-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">'
        '</head><body style="background:#0f141c"><canvas></canvas>'
        f'{extra_body}</body></html>'
    )


def _valid_entry(**overrides):
    entry = {
        'slug': 'sample_game',
        'title': '範例遊戲',
        'en_title': 'Sample Game',
        'category': '休閒趣味',
        'controls_type': 'SINGLE_WASD',
        'score': 4.5,
        'rating_level': 0,
        'rating_label': '0+ 普通級',
        'rating_desc': '全齡適用',
        'players': '單人',
        'description': '範例描述',
        'cover_gradient': 'linear-gradient(135deg, #0ea5e9, #6366f1)',
        'game_file': 'sample_game.html',
        'provenance': {'origin': 'first_party'},
    }
    entry.update(overrides)
    return entry


@pytest.mark.security
@pytest.mark.parametrize('bad_name', ['../secret.html', 'sub/game.html', 'Game.html', 'bad name.html', 'a.js', '', None])
def test_asset_layer1_rejects_invalid_filenames(tmp_path, bad_name):
    ok, _ = validate_game_asset_file(bad_name, assets_dir=tmp_path)
    assert ok is False


@pytest.mark.security
def test_asset_layer2_rejects_missing_file_and_invalid_dir(tmp_path):
    ok_missing, _ = validate_game_asset_file('missing.html', assets_dir=tmp_path)
    assert ok_missing is False

    ok_dir, _ = validate_game_asset_file('a.html', assets_dir=tmp_path / 'does_not_exist')
    assert ok_dir is False


@pytest.mark.security
def test_asset_layer4_rejects_empty_oversized_and_invalid_utf8(tmp_path):
    (tmp_path / 'empty.html').write_bytes(b'')
    assert validate_game_asset_file('empty.html', assets_dir=tmp_path)[0] is False

    (tmp_path / 'too_big.html').write_bytes(b'a' * (MAX_GAME_FILE_BYTES + 1))
    assert validate_game_asset_file('too_big.html', assets_dir=tmp_path)[0] is False

    (tmp_path / 'bad_utf8.html').write_bytes(b'\xff\xfe\x00\x01')
    assert validate_game_asset_file('bad_utf8.html', assets_dir=tmp_path)[0] is False


@pytest.mark.security
@pytest.mark.parametrize(
    'snippet',
    [
        '<!DOCTYPE html><meta charset="UTF-8"><base href="https://evil.test/">',
        '<!DOCTYPE html><script>window.parent.alert(1)</script>',
        '<!DOCTYPE html><script>window.top.location="https://evil.test"</script>',
        '<!DOCTYPE html><script>console.log(document.cookie)</script>',
    ],
)
def test_asset_layer5_blocks_host_coupling_and_base_tag(tmp_path, snippet):
    (tmp_path / 'bad_host.html').write_text(snippet, encoding='utf-8')
    assert validate_game_asset_file('bad_host.html', assets_dir=tmp_path)[0] is False


@pytest.mark.security
def test_asset_valid_self_contained_html_passes(tmp_path):
    (tmp_path / 'good_game.html').write_text(_valid_html(), encoding='utf-8')
    ok, reason = validate_game_asset_file('good_game.html', assets_dir=tmp_path)
    assert ok is True, reason


@pytest.mark.security
def test_html_contract_catches_missing_meta_external_urls_storage_and_keys():
    bad_html = (
        '<style>body { background: #ffffff; background-image: url(https://evil.test/a.png); }</style>'
        '<form><img src="https://evil.test/x.png"></form>'
        '<script>'
        'localStorage.setItem("k","v");'
        'eval("1");'
        'fetch("/api/events/");'
        'window.addEventListener("keydown", e => { if (e.key === "ArrowDown") {} });'
        'window.addEventListener("keyup", () => {});'
        '</script>'
    )
    report = inspect_game_html_contract(bad_html, filename='bad.html')
    joined_err = '\n'.join(report['errors'])
    joined_warn = '\n'.join(report['warnings'])
    assert 'DOCTYPE' in joined_err
    assert 'charset' in joined_err
    assert 'viewport' in joined_err
    assert '外部資源' in joined_err
    assert '<form>' in joined_err
    assert 'eval()' in joined_err
    assert 'fetch()' in joined_err
    assert 'try/catch' in joined_err
    assert 'preventDefault' in joined_err
    assert 'blur' in joined_warn
    assert '淺色 body 背景' in joined_warn


@pytest.mark.security
def test_repo_catalog_passes_strict_validation():
    report = validate_catalog(strict=True, allow_legacy_theme=True)
    assert report['errors'] == []


def test_load_catalog_helpers_handle_missing_malformed_and_invalid_assets(tmp_path):
    # Missing catalog.json returns empty structure
    assert load_catalog_data(tmp_path) == {'schema_version': 1, 'games': []}
    assert load_catalog_entries(tmp_path) == []

    # Malformed JSON returns empty entries via load_catalog_entries
    (tmp_path / 'catalog.json').write_text('{bad json', encoding='utf-8')
    assert load_catalog_entries(tmp_path) == []
    assert validate_catalog(assets_dir=tmp_path)['errors']

    # Invalid top-level shape raises ValueError
    (tmp_path / 'catalog.json').write_text('{"games": "not-list"}', encoding='utf-8')
    with pytest.raises(ValueError):
        load_catalog_data(tmp_path)

    # load_allowed_game_files includes valid and skips invalid/preview
    (tmp_path / 'ok.html').write_text(_valid_html(), encoding='utf-8')
    (tmp_path / 'catalog.json').write_text(
        json.dumps({
            'schema_version': 1,
            'games': [
                {'game_file': 'ok.html'},
                {'game_file': ''},
                {'game_file': '../evil.html'},
            ],
        }),
        encoding='utf-8',
    )
    assert load_allowed_game_files(tmp_path) == frozenset({'ok.html'})


@pytest.mark.security
def test_validate_catalog_reports_schema_metadata_provenance_and_orphan_errors(tmp_path):
    # Missing catalog.json
    assert validate_catalog(assets_dir=tmp_path)['errors']

    (tmp_path / 'sample_game.html').write_text(
        '<!DOCTYPE html><html><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width">'
        '<style>body { background: #ffffff; }</style></head><body></body></html>',
        encoding='utf-8',
    )
    (tmp_path / 'orphan.html').write_text(_valid_html(), encoding='utf-8')

    bad_entries = [
        'not-a-dict',
        _valid_entry(),
        # Duplicates + invalid fields
        _valid_entry(
            slug='sample_game',
            title='範例遊戲',
            category='無效分類',
            controls_type='INVALID_CTRL',
            score=9.9,
            rating_level=13,
            cover_gradient='linear-gradient(135deg, rgba(0,0,0,0.5), #fff)',
            players='',
            description='',
            provenance='bad',
            game_file='sample_game.html',
        ),
        # Rating label prefix mismatch + bad OSS provenance + missing asset file
        _valid_entry(
            slug='BAD SLUG!',
            title='',
            rating_level=12,
            rating_label='0+ 普通級',
            game_file='nonexistent.html',
            provenance={'origin': 'open_source_adapted', 'license': 'GPL-3.0', 'source_url': 'http://insecure', 'author': ''},
        ),
        _valid_entry(
            slug='bad_origin',
            title='壞來源',
            game_file='',
            provenance={'origin': 'stolen'},
        ),
    ]
    (tmp_path / 'catalog.json').write_text(
        json.dumps({'schema_version': 2, 'games': bad_entries}, ensure_ascii=False),
        encoding='utf-8',
    )

    rep_relaxed = validate_catalog(assets_dir=tmp_path, strict=False)
    rep_strict = validate_catalog(assets_dir=tmp_path, strict=True, allow_legacy_theme=False)
    joined = '\n'.join(rep_relaxed['errors'])
    assert 'schema_version' in joined
    assert '非物件' in joined
    assert 'slug 重複' in joined
    assert 'title 重複' in joined
    assert 'category 無效' in joined
    assert 'controls_type 無效' in joined
    assert 'score 必須介於' in joined
    assert 'rating_level 須為' in joined
    assert 'rating_label' in joined
    assert 'rgba()/hsl()' in joined
    assert 'provenance.origin 無效' in joined
    assert 'GPL-3.0' in joined
    assert 'https://' in joined
    assert 'game_file 重複' in joined
    assert any('孤立檔案' in w for w in rep_relaxed['warnings'])
    assert any('孤立檔案' in e for e in rep_strict['errors'])


def test_sync_third_party_notices_creates_and_updates_block(tmp_path):
    # Empty OSS list writes placeholder
    (tmp_path / 'catalog.json').write_text(json.dumps({'schema_version': 1, 'games': [_valid_entry()]}), encoding='utf-8')
    notices_path = sync_third_party_notices(tmp_path)
    assert '目前尚無第三方開源改寫' in notices_path.read_text(encoding='utf-8')

    # Adding OSS entry replaces only the marker block in existing file
    oss_entry = _valid_entry(
        slug='oss_demo',
        title='開源範例',
        game_file='oss_demo.html',
        provenance={
            'origin': 'open_source_adapted',
            'license': 'MIT',
            'author': 'Alice',
            'source_url': 'https://github.com/example/oss-demo',
            'notes': '改寫暗色主題',
        },
    )
    (tmp_path / 'catalog.json').write_text(json.dumps({'schema_version': 1, 'games': [oss_entry]}), encoding='utf-8')
    sync_third_party_notices(tmp_path)
    content = notices_path.read_text(encoding='utf-8')
    assert '開源範例' in content
    assert 'Alice' in content
    assert 'MIT' in content
