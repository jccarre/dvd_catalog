"""Barcode-based DVD import pipeline.

DVD cases carry an EAN-13 / UPC-A barcode on the back. For each photo of a
back cover (or each code given with --codes):
1. Decode the product barcode with zxing-cpp.
2. Look the code up on UPCitemdb (free trial API, no key) to get a title.
   Some EANs (notably French-market ones) are missing from UPCitemdb: in that
   case, fall back to title OCR on the same photo.
3. Query OMDb with the cleaned title for the full movie metadata.
4. Show the match and create the Movie entry (barcode stored, poster and
   trailer fetched when keys allow).

Requires: pip install zxing-cpp (no system dependency).
Set the OMDB_API_KEY environment variable or pass --api-key.
"""

import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from catalog.barcodes import decode_barcodes
from catalog.imports import CommandLogger, attach_trailer, save_movie, search_candidates
from catalog.imports import CommandLogger, expand_candidates
from catalog.metadata import OmdbProvider, TmdbProvider, UpcItemDbProvider
from catalog.models import Movie

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


class Command(BaseCommand):
    help = (
        "Identify DVDs by the EAN/UPC barcode on the back cover: decode it from "
        "photos, look it up on UPCitemdb (with title-OCR fallback), then fetch "
        "metadata from OMDb."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "photo_dir",
            nargs="?",
            default=None,
            help="Folder with photos of the BACK of the DVD cases",
        )
        parser.add_argument(
            "--codes",
            nargs="*",
            default=None,
            help="EAN/UPC codes to import directly (e.g. from a phone scanner app)",
        )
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
            help="Accept the first match for every code without asking",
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
            help="SQLite titles file for local fuzzy matching of OCR fallback "
            "(defaults to TITLE_DB_PATH / data/imdb_titles.sqlite)",
        )
        parser.add_argument(
            "--no-title-db",
            action="store_true",
            help="Skip the local title database",
        )

    def handle(self, *args, **options):
        api_key = options["api_key"] or os.environ.get("OMDB_API_KEY")
        if not api_key:
            raise CommandError(
                "No OMDb API key. Get a free one at https://www.omdbapi.com/apikey.aspx "
                "and pass --api-key or set OMDB_API_KEY."
            )

        omdb = OmdbProvider(api_key)
        tmdb_key = options["tmdb_key"] or os.environ.get("TMDB_API_KEY")
        tmdb = TmdbProvider(tmdb_key) if tmdb_key else None
        upc = UpcItemDbProvider()
        store = self.load_title_store(options)

        items = []
        for code in options["codes"] or []:
            code = code.strip()
            if code:
                items.append((code, None))

        photo_dir = options["photo_dir"]
        if photo_dir:
            path = Path(photo_dir)
            if not path.is_dir():
                raise CommandError(f"Not a folder: {path}")
            photos = sorted(
                p for p in path.iterdir() if p.suffix.lower() in IMAGE_EXTENSIONS
            )
            if not photos:
                raise CommandError(f"No image found in {path}")
            for photo in photos:
                self.stdout.write(self.style.MIGRATE_HEADING(f"\n=== {photo.name} ==="))
                found = decode_barcodes(photo)
                if found:
                    self.stdout.write(f"Barcode: {', '.join(found)}")
                    items.extend((code, photo) for code in found)
                else:
                    self.stdout.write(
                        self.style.WARNING(
                            "No barcode decoded in this photo (try import_photos "
                            "for title OCR instead)."
                        )
                    )

        if not items:
            raise CommandError(
                "No barcodes. Pass a photo folder or codes with --codes 3606316274217 ..."
            )

        created = matched = failed = 0
        seen = set()

        for code, photo in items:
            if code in seen:
                continue
            seen.add(code)
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n=== EAN {code} ==="))

            found = self.resolve(code, photo, omdb, upc, options, store)
            if found is None:
                failed += 1
                continue

            if tmdb:
                attach_trailer(found, tmdb, log=CommandLogger(self.stdout))

            if options["dry_run"]:
                self.stdout.write(self.style.WARNING("Dry run: nothing saved."))
                matched += 1
                continue

            _, was_created = save_movie(
                found,
                download=not options["no_poster"],
                barcode=code,
                log=CommandLogger(self.stdout),
            )
            if was_created:
                created += 1
                self.stdout.write(
                    self.style.SUCCESS(f"Added: {found['title']} (EAN {code})")
                )
            else:
                matched += 1
                self.stdout.write(
                    self.style.NOTICE(f"Already in catalog, updated: {found['title']}")
                )

        self.stdout.write(
            self.style.SUCCESS(
                f"\nDone: {created} added, {matched} updated, {failed} unidentified "
                f"({Movie.objects.count()} movies total)."
            )
        )

    def load_title_store(self, options):
        if options["no_title_db"]:
            return None
        from django.conf import settings

        from catalog.titlestore import TitleStore

        db_path = options["title_db"] or settings.TITLE_DB_PATH
        if not os.path.exists(db_path):
            return None
        store = TitleStore(db_path)
        store.ensure_index(CommandLogger(self.stdout))
        return store

    def resolve(self, code, photo, omdb, upc, options, store=None):
        candidates = []

        try:
            product = upc.lookup(code)
        except RuntimeError as exc:
            self.stdout.write(self.style.ERROR(str(exc)))
            self.stdout.write(
                self.style.WARNING(
                    "(Free trial API: 100 lookups/day — if you hit the limit, "
                    "continue tomorrow or use import_csv / --codes.)"
                )
            )
            return None

        if product:
            self.stdout.write(f"Product: {product['raw_title']!r}")
            candidates.append(product["title"])
            if product["brand"] and product["brand"].lower() not in product["title"].lower():
                candidates.append(f"{product['brand']} {product['title']}")
        else:
            self.stdout.write(
                self.style.WARNING(
                    "EAN not found in UPCitemdb (some French-market EANs are missing) "
                    "— trying title OCR on the photo."
                )
            )

        if photo:
            try:
                from catalog.management.commands.import_photos import ocr_candidates

                ocr_list = ocr_candidates(photo)
            except Exception as exc:
                ocr_list = []
                self.stdout.write(self.style.WARNING(f"OCR unavailable: {exc}"))
            fresh = [c for c in ocr_list if c not in candidates]
            if fresh:
                self.stdout.write(f"OCR candidates: {fresh}")
                fresh = expand_candidates(
                    fresh, store, log=CommandLogger(self.stdout)
                )
                candidates.extend(c for c in fresh if c not in candidates)

        if not candidates:
            self.stdout.write(
                self.style.ERROR(
                    "No title candidate for this EAN — skipped. Fallbacks: take a "
                    "wider back-cover photo (title + barcode in frame), add the "
                    "movie manually in the admin, or use the CSV import."
                )
            )
            return None

        return search_candidates(
            omdb, candidates, auto_accept=options["yes"], log=CommandLogger(self.stdout)
        )
