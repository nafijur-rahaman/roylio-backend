import time
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from products.models import ProductImage


class Command(BaseCommand):
    help = ('List (default) or delete (--apply) files under MEDIA_ROOT/products that no ProductImage row references. '
            'Files newer than --min-age-hours are never touched, so in-flight uploads are safe.')

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Actually delete; without it this is a dry run.')
        parser.add_argument('--min-age-hours', type=float, default=24)

    def handle(self, *args, **opts):
        root = Path(settings.MEDIA_ROOT)
        base = root / 'products'
        if not base.exists():
            self.stdout.write('No products media directory; nothing to do.')
            return
        referenced = {str(Path(n)) for n in ProductImage.objects.values_list('image', flat=True) if n}
        cutoff = time.time() - opts['min_age_hours'] * 3600
        found = removed = 0
        for path in base.rglob('*'):
            if not path.is_file():
                continue
            rel = str(path.relative_to(root))
            if rel in referenced or path.stat().st_mtime > cutoff:
                continue
            found += 1
            self.stdout.write(f"{'DELETE' if opts['apply'] else 'orphan'}: {rel}")
            if opts['apply']:
                path.unlink()
                removed += 1
        self.stdout.write(f"{found} orphan file(s); {removed} deleted{'' if opts['apply'] else ' (dry run; use --apply)'}.")
