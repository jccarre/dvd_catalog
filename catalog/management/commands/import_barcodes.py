"""Barcode-based DVD import pipeline.

DVD cases carry an EAN-13 / UPC-A barcode on the back. For each photo of a
back cover (or each code given with --codes):
1. Decode the product barcode with zxing-cpp.
2. Look the code up on UPCitemdb (free trial API, no key) to get a title.
3. Query OMDb with the cleaned title for the full movie metadata.
4. Show the match and create the Movie entry (barcode stored, poster
   downloaded).

Requires: pip install zxing-cpp (no system dependency).
Set the OMDB_API_KEY environment variable or pass --api-key.
"""

import os
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from catalog.barcodes import decode_barcodes
from catalog.imports import save_movie, search_candidates
from catalog.metadata import OmdbProvider, UpcItemDbProvider
from catalog.models import Movie

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


class Command(BaseCommand):
    help = (
        "Identify DVDs by the EAN/UPC barcode on the back cover: decode it from "
        "photos, look it up on UPCitemdb, then fetch metadata from OMDb."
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

    def handle(self, *args, **options):
        api_key = options["api_key"] or os.environ.get("OMDB_API_KEY")
        if not api_key:
            raise CommandError(
                "No OMDb API key. Get a free one at https://www.omdbapi.com/apikey.aspx "
                "and pass --api-key or set OMDB_API_KEY."
            )

        codes = [code.strip() for code in (options["codes"] or []) if code.strip()]
        photo_dir = options["photo_dir"]
        if not codes and photo_dir:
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
                    codes.extend(found)
                else:
                    self.stdout.write(
                        self.style.WARNING("No barcode decoded in this photo.")
                    )

        if not codes:
            raise CommandError(
                "No barcodes. Pass a photo folder or codes with --codes 3606316274217 ..."
            )

        omdb = OmdbProvider(api_key)
        upc = UpcItemDbProvider()
        created = matched = failed = 0
        seen = set()

        for code in codes:
            if code in seen:
                continue
            seen.add(code)
            self.stdout.write(self.style.MIGRATE_HEADING(f"\n=== EAN {code} ==="))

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
                failed += 1
                continue
            if product is None:
                self.stdout.write(
                    self.style.ERROR(
                        "EAN not found in UPCitemdb — skipped. Fallbacks: try "
                        "import_photos (title OCR), add the movie manually in the "
                        "admin, or use the CSV import."
                    )
                )
                failed += 1
                continue

            self.stdout.write(f"Product: {product['raw_title']!r}")
            candidates = [product["title"]]
            if product["brand"] and product["brand"].lower() not in product["title"].lower():
                candidates.append(f"{product['brand']} {product['title']}")

            found = search_candidates(
                omdb, candidates, auto_accept=options["yes"], log=self.stdout
            )
            if found is None:
                self.stdout.write(
                    self.style.ERROR("No OMDb match for this title — skipped.")
                )
                failed += 1
                continue

            if options["dry_run"]:
                self.stdout.write(self.style.WARNING("Dry run: nothing saved."))
                matched += 1
                continue

            _, was_created = save_movie(
                found,
                download=not options["no_poster"],
                barcode=code,
                log=self.stdout,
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
