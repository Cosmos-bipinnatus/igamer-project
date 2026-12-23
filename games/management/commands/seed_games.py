from pathlib import Path

from django.core.management.base import BaseCommand
from django.core.management.color import no_style
from django.db import connection

from games.catalog import DEFAULT_ASSETS_DIR, load_catalog_entries
from games.models import Game

_GAME_MODEL_FIELDS = (
    'title',
    'en_title',
    'category',
    'rating_level',
    'rating_label',
    'rating_desc',
    'score',
    'players',
    'tags',
    'description',
    'controls_type',
    'cover_gradient',
    'game_file',
)


def _entry_to_model_fields(entry: dict) -> dict:
    return {field: entry.get(field, '') for field in _GAME_MODEL_FIELDS}


def _build_default_games() -> list[dict]:
    items = []
    for entry in load_catalog_entries():
        row = _entry_to_model_fields(entry)
        if 'legacy_pk' in entry:
            row['id'] = entry['legacy_pk']
        items.append(row)
    return items


DEFAULT_GAMES = _build_default_games()


def _reset_game_sequence():
    sequence_sql = connection.ops.sequence_reset_sql(no_style(), [Game])
    if sequence_sql:
        with connection.cursor() as cursor:
            for sql in sequence_sql:
                cursor.execute(sql)


class Command(BaseCommand):
    help = 'Idempotently sync games from games_assets/catalog.json without overwriting admin edits by default'

    def add_arguments(self, parser):
        parser.add_argument(
            '--update-existing',
            action='store_true',
            help='Also update metadata fields on matched existing Game records.',
        )
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Preview changes without writing to the database.',
        )
        parser.add_argument(
            '--assets-dir',
            default=str(DEFAULT_ASSETS_DIR),
            help='Optional custom assets directory containing catalog.json.',
        )

    def handle(self, *args, **options):
        update_existing = bool(options.get('update_existing'))
        dry_run = bool(options.get('dry_run'))
        assets_dir = Path(options.get('assets_dir') or DEFAULT_ASSETS_DIR)
        entries = load_catalog_entries(assets_dir=assets_dir)

        created = 0
        updated = 0
        skipped = 0
        pass2_queue: list[dict] = []

        # Pass 1: Match existing rows or claim free legacy_pk slots without colliding
        for entry in entries:
            fields = _entry_to_model_fields(entry)
            legacy_pk = entry.get('legacy_pk')

            match = Game.objects.filter(title=fields['title']).first()

            if match is None and legacy_pk is not None:
                at_pk = Game.objects.filter(pk=legacy_pk).first()
                if at_pk is None:
                    if not dry_run:
                        Game.objects.create(pk=legacy_pk, **fields)
                    created += 1
                    continue
                same_legacy_file = bool(fields['game_file']) and at_pk.game_file == fields['game_file']
                same_legacy_preview = (
                    not fields['game_file']
                    and not at_pk.game_file
                    and at_pk.category == fields['category']
                )
                if same_legacy_file or same_legacy_preview:
                    match = at_pk
                else:
                    # legacy_pk is occupied by an unrelated record (e.g., admin-added row or test fixture)
                    pass2_queue.append(fields)
                    continue

            if match is None and legacy_pk is None:
                if fields['game_file']:
                    match = Game.objects.filter(game_file=fields['game_file']).first()
                if match is None:
                    pass2_queue.append(fields)
                    continue

            if match is not None:
                if update_existing:
                    if not dry_run:
                        for k, v in fields.items():
                            setattr(match, k, v)
                        match.save()
                    updated += 1
                else:
                    skipped += 1

        if not dry_run:
            _reset_game_sequence()

        # Pass 2: Auto-PK inserts for new games and any displaced legacy rows
        for fields in pass2_queue:
            if not dry_run:
                Game.objects.create(**fields)
            created += 1

        if not dry_run and pass2_queue:
            _reset_game_sequence()

        prefix = '[DRY-RUN] ' if dry_run else ''
        self.stdout.write(
            self.style.SUCCESS(
                f'{prefix}Loaded {created} new games (updated {updated}, skipped {skipped})'
            )
        )
