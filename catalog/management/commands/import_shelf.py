"""Shelf-scan DVD import pipeline.

Take ONE photo of a row of DVDs seen by the spine (a dozen fits in frame):
1. OCR the photo in several orientations (spine text runs up or down).
2. Extract many title candidates, ranked (multi-word first).
3. Query OMDb for each candidate and propose every match, one by one.
4. Save the accepted movies (poster/trailer fetched when keys allow).

Uses the same Tesseract stack as import_photos (install tesseract-ocr).
Set the OMDB_API_KEY environment variable or pass --api-key.
"""

import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from catalog.imports import CommandLogger, attach_trailer, expand_candidates, save_movie
from catalog.management.commands.import_photos import (
    OCR_NOISE_PATTERN,
    merge_candidates,
    preprocess_image,
)
from catalog.metadata import OmdbProvider, TmdbProvider
from catalog.models import Movie
from catalog.titlestore import TitleStore

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def shelf_candidates_from_text(ocr_text):
    """Clean every OCR line of a shelf photo into a title candidate."""
    lines = []
    for raw_line in ocr_text.splitlines():
        line = raw_line.strip()
        if len(line) < 4:
            continue
        letters = sum(1 for char in line if char.isalpha())
        if letters < 4 or letters < len(line) / 2:
            continue
        if OCR_NOISE_PATTERN.search(line):
            continue
        if line not in lines:
            lines.append(line)
    return lines


def shelf_candidates(path, limit=25):
    import pytesseract

    candidate_lists = []
    for variant in preprocess_image(path):
        for psm in (3, 6, 11):
            try:
                text = pytesseract.image_to_string(variant, config=f"--psm {psm}")
            except Exception:
                continue
            if text.strip():
                candidate_lists.append(shelf_candidates_from_text(text))
    return merge_candidates(candidate_lists, limit=limit)


class Command(BaseCommand):
    help = (
        "Scan photos of DVD spines (a whole shelf row per photo) and propose "
        "every recognised title for import."
    )

    def add_arguments(self, parser):
        parser.add_argument("photo_dir", help="Folder with shelf-spine photos")
        parser.add_argument(
            "--api-key",
            default=None,
            help="OMDb API key (defaults to the OMDB_API_KEY environment variable)",
        )
        parser.add_argument(
            "--tmdb-key",
            default=None,
            help="TMDB API key for trailer lookup (defaults to TMDB_API_KEY env; optional)",
        )
        parser.add_argument(
            "--max-candidates",
            type=int,
            default=25,
            help="Maximum number of title candidates per photo (default 25)",
        )
        parser.add_argument(
            "--yes",
            action="store_true",
            help="Import every match without asking",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only show what would be imported, do not save anything",
        )
        parser.add_argument(
            "--no-poster", action="store_true", help="Do not download cover images"
        )
        parser.add_argument(
            "--title-db",
            default=None,
            help="SQLite titles file for local fuzzy matching "
            "(defaults to TITLE_DB_PATH / data/imdb_titles.sqlite)",
        )
        parser.add_argument(
            "--no-title-db",
            action="store_true",
            help="Skip the local title database and query OMDb with raw OCR text",
        )

    def handle(self, *args, **options):
        import pytesseract  # fail fast with a clear error if missing

        api_key = options["api_key"] or os.environ.get("OMDB_API_KEY")
        if not api_key:
            raise CommandError(
                "No OMDb API key. Get a free one at https://www.omdbapi.com/apikey.aspx "
                "and pass --api-key or set OMDB_API_KEY."
            )

        photo_dir = Path(options["photo_dir"])
        if not photo_dir.is_dir():
            raise CommandError(f"Not a folder: {photo_dir}")
        photos = sorted(
            path
            for path in photo_dir.iterdir()
            if path.suffix.lower() in IMAGE_EXTENSIONS
        )
        if not photos:
            raise CommandError(f"No image found in {photo_dir}")

        provider = OmdbProvider(api_key)
        tmdb_key = options["tmdb_key"] or os.environ.get("TMDB_API_KEY")
        tmdb = TmdbProvider(tmdb_key) if tmdb_key else None
        log = CommandLogger(self.stdout)
        store = None
        if not options["no_title_db"]:
            from django.conf import settings

            db_path = options["title_db"] or settings.TITLE_DB_PATH
            if os.path.exists(db_path):
                store = TitleStore(db_path)
                store.ensure_index(log)
            else:
                log.warning(
                    f"Title database not found at {db_path} \u2014 OCR candidates "
                    "will be sent to OMDb unchanged. See README (local title database)."
                )

        imported = matched = no_match = 0

        for photo in photos:
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n=== {photo.name} ==="))
            try:
                candidates = shelf_candidates(photo, limit=options["max_candidates"])
            except pytesseract.TesseractNotFoundError:
                raise CommandError(
                    "Tesseract is not installed. Install it (e.g. 'apt install "
                    "tesseract-ocr') to use the shelf scanner."
                )

            self.stdout.write(f"{len(candidates)} title candidates found.")
            queries = expand_candidates(
                candidates, store, log=log, limit=options["max_candidates"] * 2
            )
            if store:
                self.stdout.write(
                    f"{len(queries)} search queries after local title matching."
                )
            for candidate in queries:
                self.stdout.write(self.style.MIGRATE_HEADING(f"\n--- {candidate!r}"))
                try:
                    found = provider.search(candidate)
                except RuntimeError as exc:
                    log.error(str(exc))
                    break
                if found is None:
                    self.stdout.write("No OMDb match.")
                    no_match += 1
                    continue

                log.write(
                    f"Match: {found['title']} ({found['year']}) — "
                    f"{', '.join(found['genres'])} — rated {found['rating']}"
                )
                if not options["yes"]:
                    answer = input("Import this movie? [y/N] ").strip().lower()
                    if answer not in ("y", "yes"):
                        no_match += 1
                        continue

                if tmdb:
                    attach_trailer(found, tmdb, log=log)

                if options["dry_run"]:
                    self.stdout.write(self.style.WARNING("Dry run: nothing saved."))
                    matched += 1
                    continue

                _, was_created = save_movie(
                    found, download=not options["no_poster"], log=log
                )
                if was_created:
                    imported += 1
                    self.stdout.write(self.style.SUCCESS(f"Added: {found['title']}"))
                else:
                    matched += 1
                    self.stdout.write(
                        self.style.NOTICE(f"Already in catalog: {found['title']}")
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"\nDone: {imported} added, {matched} already known, {no_match} "
                f"candidates without match ({Movie.objects.count()} movies total)."
            )
        )
