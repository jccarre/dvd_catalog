"""
Placeholder for the future photo-based import pipeline.

Planned workflow (to be implemented later):
1. Take a photo of each DVD cover.
2. Extract the title with OCR (e.g. pytesseract) or a vision model.
3. Match the title against an online database (OMDb / TMDB) to fetch
   genre, rating, languages, synopsis and a poster image.
4. Feed the results to `catalog.models.Movie` — the same structure used
   by `import_csv` and the admin, so no schema change should be needed.
"""

from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "Scan a folder of DVD cover photos and create Movie entries (not implemented yet)"

    def add_arguments(self, parser):
        parser.add_argument("photo_dir")

    def handle(self, *args, **options):
        raise NotImplementedError(
            "Photo import is not implemented yet. "
            "Use `import_csv` or the admin site to add movies in the meantime."
        )
