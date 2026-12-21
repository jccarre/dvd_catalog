import csv
import os
import re

from django.core.management.base import BaseCommand, CommandError

from catalog.imports import CommandLogger, attach_titles, attach_trailer, get_or_create_tag
from catalog.metadata import OmdbProvider, TmdbProvider, movie_id_from_url
from catalog.models import Award, Genre, Language, Movie

COLUMNS = {
    "title": "required unless movie_url is given",
    "original_title": "optional",
    "year": "optional",
    "rating": "optional (G, PG, PG-13, R, NC-17, TV-MA, NR)",
    "runtime": "optional, minutes",
    "director": "optional",
    "genres": "optional, separated by | e.g. Action|Thriller",
    "awards": "optional, separated by | e.g. Oscar|César",
    "star_rating": "optional, 0 to 5 (filled from the IMDb rating when omitted)",
    "languages": "optional, separated by |",
    "subtitles": "optional, separated by |",
    "synopsis": "optional",
    "poster_url": "optional",
    "trailer_url": "optional, YouTube URL of the trailer",
    "movie_url": "optional, IMDb or TMDB movie URL - everything else is fetched from it with --enrich",
    "location": "optional",
    "barcode": "optional",
    "cote_etagere": "optional, shelf code of 3 to 6 characters",
}


def split_list(value):
    return [part.strip() for part in value.split("|") if part.strip()]


# Articles skipped when computing the first "meaningful" characters of a title.
LEADING_ARTICLES = sorted(
    {"the", "a", "an", "le", "la", "les", "un", "une", "des"},
    key=len,
    reverse=True,
)


def meaningful_prefix(title, length=3):
    """First `length` meaningful characters of a title: leading articles
    (the, a, le, la, les, un, une, des, l'...) are ignored."""
    text = (title or "").strip()
    lowered = text.lower()
    for article in LEADING_ARTICLES:
        if lowered.startswith(article + " "):
            text = text[len(article) + 1:].lstrip()
            break
    # French elision: L'agence -> agence.
    if len(text) >= 3 and text[0] in "Ll" and text[1] in "'’" and text[2].isalpha():
        text = text[2:].lstrip()
    # Keep the key uniform whether or not an article was stripped.
    if text:
        text = text[0].upper() + text[1:]
    return text[:length]


EXPORT_COLUMNS = [
    "title_fr3", "title_en3", "title_fr", "title_en",
    "year", "imdb_url", "youtube_url", "poster_url",
]


def export_row(movie):
    fr = (movie.title_fr or "").strip()
    en = (movie.title_en or "").strip()
    return {
        "title_fr3": meaningful_prefix(fr),
        "title_en3": meaningful_prefix(en),
        "title_fr": fr,
        "title_en": en,
        "year": movie.year or "",
        "imdb_url": f"https://www.imdb.com/title/{movie.imdb_id}/" if movie.imdb_id else "",
        "youtube_url": movie.trailer_url or "",
        "poster_url": movie.poster_url or "",
    }


def write_export(path, movies):
    with open(path, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=EXPORT_COLUMNS)
        writer.writeheader()
        for movie in movies:
            writer.writerow(export_row(movie))


class Command(BaseCommand):
    help = "Import movies from a CSV file (UTF-8). Columns: " + ", ".join(COLUMNS)

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        parser.add_argument(
            "--dry-run", action="store_true", help="Validate the file without saving"
        )
        parser.add_argument(
            "--enrich",
            action="store_true",
            help="Fill missing fields from OMDb (a CSV with just title and year works)",
        )
        parser.add_argument(
            "--api-key",
            default=None,
            help="OMDb API key (defaults to the OMDB_API_KEY environment variable)",
        )
        parser.add_argument(
            "--tmdb-key",
            default=None,
            help="TMDB API key for trailer and French/English titles lookup "
            "(defaults to TMDB_API_KEY env; optional)",
        )
        parser.add_argument(
            "--export",
            default=None,
            metavar="FILE",
            help="Write a CSV with the processed movies (French/English titles, "
            "year, IMDb/YouTube/poster links)",
        )

    def handle(self, *args, **options):
        path = options["csv_file"]
        provider = tmdb = None
        log = CommandLogger(self.stdout)

        def get_provider():
            nonlocal provider
            if provider is None:
                api_key = options["api_key"] or os.environ.get("OMDB_API_KEY")
                if not api_key:
                    raise CommandError(
                        "Fetching data (movie_url / --enrich) needs an OMDb API "
                        "key: pass --api-key or set OMDB_API_KEY."
                    )
                provider = OmdbProvider(api_key)
            return provider

        def get_tmdb():
            nonlocal tmdb
            if tmdb is None:
                tmdb_key = options["tmdb_key"] or os.environ.get("TMDB_API_KEY")
                tmdb = TmdbProvider(tmdb_key) if tmdb_key else None
            return tmdb

        if options["enrich"]:
            get_provider()  # fail fast on a missing key
        created_count = 0
        updated_count = 0
        enriched_count = 0
        skipped = []
        exported_movies = []

        try:
            with open(path, newline="", encoding="utf-8-sig") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames or (
                    "title" not in reader.fieldnames
                    and "movie_url" not in reader.fieldnames
                ):
                    raise CommandError(
                        "The CSV must have a header row including a 'title' or "
                        "'movie_url' column. "
                        f"Expected columns: {', '.join(COLUMNS)}"
                    )

                for line_number, row in enumerate(reader, start=2):
                    title = (row.get("title") or "").strip()

                    year = None
                    if (row.get("year") or "").strip():
                        try:
                            year = int(row["year"])
                        except ValueError:
                            skipped.append(line_number)
                            continue

                    runtime = None
                    if (row.get("runtime") or "").strip():
                        try:
                            runtime = int(row["runtime"])
                        except ValueError:
                            pass

                    values = {
                        "original_title": (row.get("original_title") or "").strip(),
                        "rating": (row.get("rating") or "").strip(),
                        "runtime": runtime,
                        "director": (row.get("director") or "").strip(),
                        "synopsis": (row.get("synopsis") or "").strip(),
                        "poster_url": (row.get("poster_url") or "").strip(),
                        "trailer_url": (row.get("trailer_url") or "").strip(),
                        "location": (row.get("location") or "").strip(),
                        "barcode": (row.get("barcode") or "").strip(),
                        "cote_etagere": (row.get("cote_etagere") or "").strip(),
                    }
                    movie_url = (row.get("movie_url") or "").strip()
                    if movie_url:
                        values["source_url"] = movie_url
                    ref = movie_id_from_url(movie_url)
                    if movie_url and ref is None:
                        log.warning(
                            f"Line {line_number}: could not read an IMDb/TMDB id "
                            f"from {movie_url!r}; using the title search instead."
                        )
                    if not title and ref is None:
                        skipped.append(line_number)
                        continue

                    star_rating = None
                    if (row.get("star_rating") or "").strip():
                        try:
                            star_rating = min(int(row["star_rating"]), 5)
                        except ValueError:
                            pass
                    values["star_rating"] = star_rating

                    csv_genres = split_list(row.get("genres") or "")
                    csv_languages = split_list(row.get("languages") or "")
                    csv_awards = split_list(row.get("awards") or "")
                    csv_subtitles = split_list(row.get("subtitles") or "")

                    found = None
                    if ref:
                        if options["enrich"] or not title:
                            found = self.fetch_by_ref(
                                ref, get_provider(), get_tmdb(), log
                            )
                        elif movie_url:
                            log.warning(
                                f"Line {line_number}: {title!r} has a movie_url but "
                                "--enrich is not set - add --enrich to fetch its data."
                            )
                    elif provider:
                        found = self.enrich_row(
                            title, year, values, csv_genres, csv_languages, csv_awards, provider, get_tmdb(), log
                        )

                    if not found and title:
                        # No online match: assume the typed title is French.
                        values.setdefault("title_fr", title)

                    if found and not title:
                        title = (found.get("title") or "").strip()
                        if not title:
                            log.warning(
                                f"Line {line_number}: no title in the fetched data; "
                                "row skipped."
                            )
                            skipped.append(line_number)
                            continue

                    if found:
                        if get_tmdb():
                            if not found.get("trailer_url") and not values.get("trailer_url"):
                                attach_trailer(found, get_tmdb(), log=log)
                            attach_titles(found, get_tmdb(), log=log)
                        self.fill_values(found, values)
                        values["title_en"] = values.get("title_en") or (found.get("title") or "")
                        if (
                            not values.get("title_fr")
                            and title
                            and title.lower() != (found.get("title") or "").lower()
                        ):
                            # The typed title is the local (French) one when it
                            # differs from the IMDb/English title.
                            values["title_fr"] = title
                        enriched_count += 1
                        if year is None and found.get("year"):
                            year = found["year"]
                        csv_genres = csv_genres or found["genres"]
                        csv_languages = csv_languages or found["languages"]
                        csv_awards = csv_awards or found["awards"]

                    if options["dry_run"]:
                        created_count += 1
                        continue

                    movie, created = Movie.objects.get_or_create(
                        title=title, year=year, defaults=values
                    )
                    exported_movies.append(movie)
                    if created:
                        created_count += 1
                    else:
                        for field, value in values.items():
                            if value:
                                setattr(movie, field, value)
                        updated_count += 1

                    movie.genres.set([get_or_create_tag(Genre, g) for g in csv_genres])
                    movie.languages.set(
                        [get_or_create_tag(Language, l) for l in csv_languages]
                    )
                    movie.awards.set([get_or_create_tag(Award, a) for a in csv_awards])
                    movie.subtitles.set(
                        [get_or_create_tag(Language, l) for l in csv_subtitles]
                    )
                    movie.save()
        except FileNotFoundError:
            raise CommandError(f"File not found: {path}")

        if options["export"]:
            if options["dry_run"]:
                log.warning("--export ignored with --dry-run.")
            else:
                write_export(options["export"], exported_movies)
                self.stdout.write(
                    self.style.SUCCESS(
                        f"Export written: {options['export']} "
                        f"({len(exported_movies)} movies)."
                    )
                )

        if skipped:
            self.stdout.write(
                self.style.WARNING(f"Skipped rows (missing title/year or bad year): lines {skipped}")
            )
        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS(f"Dry run OK: {created_count} rows would be imported."))
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Done: {created_count} movies created, {updated_count} updated, "
                    f"{enriched_count} enriched from OMDb, {len(skipped)} skipped."
                )
            )

    def fetch_by_ref(self, ref, provider, tmdb, log):
        kind, value = ref
        try:
            if kind == "imdb":
                found = provider.by_id(value)
            elif tmdb:
                found = tmdb.details(value)
            else:
                log.warning(
                    "TMDB URLs need a TMDB key (TMDB_API_KEY env or --tmdb-key); "
                    "using IMDb URLs instead gives full data with the OMDb key."
                )
                return None
        except RuntimeError as exc:
            log.error(str(exc))
            return None
        if found is None:
            log.warning(f"Nothing found for {kind} id {value}.")
            return None
        log.write(f"Loaded {found['title']} ({found['year']}) from {kind} id {value}.")
        return found

    def enrich_row(self, title, year, values, csv_genres, csv_languages, csv_awards, provider, tmdb, log):
        try:
            found = provider.search(title, year=year)
        except RuntimeError as exc:
            log.error(str(exc))
            return None
        if found is None:
            log.warning(f"No OMDb match for {title!r}; imported with CSV data only.")
            return None
        log.write(
            f"OMDb match for {title!r}: {found['title']} ({found['year']})"
        )
        return found

    def fill_values(self, found, values):
        from catalog.metadata import stars_from_imdb

        for field in (
            "original_title", "rating", "runtime", "director",
            "synopsis", "poster_url", "trailer_url",
            "title_fr", "title_en", "imdb_id", "imdb_rating",
        ):
            if not values.get(field) and found.get(field):
                values[field] = found[field]
        if not values.get("star_rating") and found.get("imdb_rating"):
            values["star_rating"] = stars_from_imdb(found["imdb_rating"])
