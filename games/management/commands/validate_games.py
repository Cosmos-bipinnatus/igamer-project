from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from games.analytics_queries import get_game_health
from games.catalog import DEFAULT_ASSETS_DIR, load_catalog_entries, validate_catalog
from games.models import Game


class Command(BaseCommand):
    help = 'Validate games_assets/catalog.json, 5-layer file security, OSS licenses, and HTML5 Game Contract'

    def add_arguments(self, parser):
        parser.add_argument(
            '--strict',
            action='store_true',
            help='Treat contract warnings as errors (exempts legacy 2048.html light theme unless --strict-all is set).',
        )
        parser.add_argument(
            '--strict-all',
            action='store_true',
            help='Treat all warnings including legacy 2048.html theme warning as errors.',
        )
        parser.add_argument(
            '--check-db',
            action='store_true',
            help='Also verify existing Game rows in the database against the startup allowlist.',
        )
        parser.add_argument(
            '--assets-dir',
            default=str(DEFAULT_ASSETS_DIR),
            help='Optional custom assets directory containing catalog.json.',
        )

    def handle(self, *args, **options):
        assets_dir = Path(options.get('assets_dir') or DEFAULT_ASSETS_DIR)
        strict_all = bool(options.get('strict_all'))
        strict = bool(options.get('strict')) or strict_all

        report = validate_catalog(
            assets_dir=assets_dir,
            strict=strict,
            allow_legacy_theme=not strict_all,
        )
        errors = list(report['errors'])
        warnings = list(report['warnings'])

        if options.get('check_db'):
            for g in Game.objects.all().order_by('id'):
                status, label = get_game_health(g.game_file)
                if status == 'missing_asset':
                    errors.append(f'DB Game #{g.id} ({g.title}): {label} ({g.game_file})')

        for w in warnings:
            self.stdout.write(self.style.WARNING(f'[WARN] {w}'))
        for e in errors:
            self.stderr.write(self.style.ERROR(f'[ERROR] {e}'))

        entries = load_catalog_entries(assets_dir=assets_dir)
        playable = sum(1 for e in entries if e.get('game_file'))
        if errors:
            raise CommandError(
                f'Validation failed with {len(errors)} error(s) and {len(warnings)} warning(s).'
            )

        self.stdout.write(
            self.style.SUCCESS(
                f'Validated {len(entries)} catalog entries ({playable} playable HTML5 files, {len(warnings)} warning(s)).'
            )
        )
