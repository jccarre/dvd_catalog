"""Photo-based DVD import pipeline.

For each photo of a DVD cover in a folder:
1. Extract candidate titles with OCR (Tesseract via pytesseract). If Tesseract
   is not available, fall back to the photo file name (e.g. "mad_max_2001.jpg").
2. Query OMDb for each candidate until a movie matches.
3. Show the match and create the Movie entry (with poster download).

Requires: pip install pytesseract Pillow, plus the Tesseract binary
(Debian/Ubuntu: apt install tesseract-ocr, macOS: brew install tesseract).
Set the OMDB_API_KEY environment variable or pass --api-key.
"""

import os
import re
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from catalog.imports import (
    CommandLogger,
    attach_trailer,
    expand_candidates,
    save_movie,
    search_candidates,
)
from catalog.metadata import OmdbProvider, TmdbProvider
from catalog.models import Movie
from catalog.titlestore import TitleStore

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
OCR_NOISE_PATTERN = re.compile(
    r"dvd|blu[- ]?ray|widescreen|fullscreen|edition|collector|special"
    r"|subtitl|dolby|digital|region|pal|ntsc|remaster|unrated|director'?s cut"
    r"|aspect ratio|\bws\b|\d{1,2}:\d{2}",
    re.IGNORECASE,
)
YEAR_IN_NAME = re.compile(r"[\(\[]?((?:19|20)\d{2})[\)\]]?")


def ocr_available():
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
        return True
    except Exception:
        return False


def extract_candidates(ocr_text):
    lines = []
    for raw_line in ocr_text.splitlines():
        line = re.sub(r"[^0-9A-Za-zÀ-ÿ'&:!,'’\- ]", " ", raw_line).strip()
        line = re.sub(r"\s+", " ", line)
        if len(line) < 3 or OCR_NOISE_PATTERN.search(line):
            continue
        if line not in lines:
            lines.append(line)
    longest = max(lines, key=len, default=None)
    candidates = lines[:4]
    if longest and longest not in candidates:
        candidates.append(longest)
    return candidates[:5]


def candidate_score(candidate):
    words = [word for word in re.split(r"\s+", candidate) if word]
    return (min(len(words), 2), len(candidate))


def merge_candidates(candidate_lists, limit=5):
    merged = []
    for candidates in candidate_lists:
        for candidate in candidates:
            if candidate not in merged:
                merged.append(candidate)
    merged.sort(key=candidate_score, reverse=True)
    return merged[:limit]


def preprocess_image(path):
    from PIL import Image, ImageOps

    image = Image.open(path)
    variants = []
    gray = ImageOps.autocontrast(ImageOps.grayscale(image.convert("RGB")))
    if gray.width < 1000:
        scale = 1000 // gray.width + 1
        gray = gray.resize((gray.width * scale, gray.height * scale))
    variants.append(gray)
    top = gray.crop((0, 0, gray.width, max(gray.height // 3, 1)))
    if top.height > 20:
        variants.append(top)
    variants.append(gray.rotate(90, expand=True))
    variants.append(gray.rotate(-90, expand=True))
    variants.append(gray.rotate(180, expand=True))
    return variants


def ocr_candidates(path):
    import pytesseract

    candidate_lists = []
    for variant in preprocess_image(path):
        for psm in (3, 6, 11):
            try:
                text = pytesseract.image_to_string(variant, config=f"--psm {psm}")
            except Exception:
                continue
            if text.strip():
                candidate_lists.append(extract_candidates(text))
    return merge_candidates(candidate_lists)


def title_from_filename(path):
    stem = Path(path).stem
    stem = re.sub(r"^\d+[\s_-]+", "", stem)
    stem = re.sub(r"[_\-]+", " ", stem).strip()
    year_match = YEAR_IN_NAME.search(stem)
    title = YEAR_IN_NAME.sub("", stem).strip()
    return title, int(year_match.group(1)) if year_match else None


class Command(BaseCommand):
    help = (
        "Read DVD cover photos from a folder, identify each movie with OCR + "
        "OMDb, and add it to the catalog."
    )

    def add_arguments(self, parser):
        parser.add_argument("photo_dir")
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
            "--yes",
            action="store_true",
            help="Accept the first match for every photo without asking",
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

        use_ocr = ocr_available()
        if not use_ocr:
            self.stdout.write(
                self.style.WARNING(
                    "Tesseract not found: falling back to photo file names for titles. "
                    "Install it (e.g. 'apt install tesseract-ocr') for cover OCR."
                )
            )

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
        created = matched = failed = 0

        for photo in photos:
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n=== {photo.name} ==="))
            movie_data = self.identify(photo, provider, use_ocr, options, store)

            if movie_data is None:
                failed += 1
                self.stdout.write(self.style.ERROR("No match — skipped."))
                continue

            if tmdb:
                attach_trailer(movie_data, tmdb, log=CommandLogger(self.stdout))

            if options["dry_run"]:
                self.stdout.write(self.style.WARNING("Dry run: nothing saved."))
                matched += 1
                continue

            _, was_created = save_movie(
                movie_data, download=not options["no_poster"], log=CommandLogger(self.stdout)
            )
            if was_created:
                created += 1
                self.stdout.write(self.style.SUCCESS(f"Added: {movie_data['title']}"))
            else:
                matched += 1
                self.stdout.write(
                    self.style.NOTICE(f"Already in catalog, updated: {movie_data['title']}")
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"\nDone: {created} added, {matched} updated, {failed} unidentified "
                f"({Movie.objects.count()} movies total)."
            )
        )

    def identify(self, photo, provider, use_ocr, options, store=None):
        candidates = ocr_candidates(photo) if use_ocr else []

        name_title, _ = title_from_filename(photo)
        if name_title and name_title not in candidates:
            candidates.append(name_title)

        if not candidates:
            self.stdout.write("No title candidate found.")
            return None

        self.stdout.write(f"Candidates: {candidates}")
        candidates = expand_candidates(candidates, store, log=CommandLogger(self.stdout))
        return search_candidates(
            provider, candidates, auto_accept=options["yes"], log=CommandLogger(self.stdout)
        )
