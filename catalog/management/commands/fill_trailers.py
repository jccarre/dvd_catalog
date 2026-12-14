"""Backfill YouTube trailer URLs from TMDB for movies that have none.

Set the TMDB_API_KEY environment variable (free key from
https://www.themoviedb.org/settings/api) or pass --api-key.
"""

import os

from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q

from catalog.imports import CommandLogger, ensure_trailer
from catalog.models import Movie


class Command(BaseCommand):
    help = (
        "Fetch the YouTube trailer of every movie that has no trailer_url "
        "yet (via TMDB, which needs a free API key)."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--api-key",
            default=None,
            help="TMDB API key (defaults to the TMDB_API_KEY environment variable)",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Only show which movies would be updated, do not save",
        )

    def handle(self, *args, **options):
        from django.conf import settings

        api_key = (
            options["api_key"]
            or os.environ.get("TMDB_API_KEY")
            or getattr(settings, "TMDB_API_KEY", "")
        )
        if not api_key:
            raise CommandError(
                "No TMDB API key. Get a free one at "
                "https://www.themoviedb.org/settings/api and pass --api-key "
                "or set TMDB_API_KEY."
            )

        movies = Movie.objects.filter(Q(trailer_url="") | Q(trailer_url__isnull=True))
        total = movies.count()
        if total == 0:
            self.stdout.write(self.style.SUCCESS("Every movie already has a trailer."))
            return

        log = CommandLogger(self.stdout)
        self.stdout.write(f"{total} movies without trailer.")
        found = failed = 0

        for movie in movies:
            if options["dry_run"]:
                self.stdout.write(f"Would fetch trailer for: {movie.title}")
                continue
            before = movie.trailer_url
            url = ensure_trailer(movie, api_key, log=log)
            if url and not before:
                found += 1
                self.stdout.write(self.style.SUCCESS(f"Trailer: {movie.title}"))
            elif url is None:
                failed += 1
                self.stdout.write(
                    self.style.WARNING(f"No trailer found: {movie.title}")
                )

        if options["dry_run"]:
            self.stdout.write(
                self.style.SUCCESS(f"Dry run OK: {total} movies would be processed.")
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"\nDone: {found} trailers added, {failed} without match."
                )
            )
