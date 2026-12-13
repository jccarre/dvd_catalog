import csv

from django.core.management.base import BaseCommand, CommandError

from catalog.models import Award, Genre, Language, Movie

COLUMNS = {
    "title": "required",
    "original_title": "optional",
    "year": "optional",
    "rating": "optional (G, PG, PG-13, R, NC-17, TV-MA, NR)",
    "runtime": "optional, minutes",
    "director": "optional",
    "genres": "optional, separated by | e.g. Action|Thriller",
    "awards": "optional, separated by | e.g. Oscar|César",
    "personal_rating": "optional, 0 to 5",
    "languages": "optional, separated by |",
    "subtitles": "optional, separated by |",
    "synopsis": "optional",
    "poster_url": "optional",
    "trailer_url": "optional, YouTube URL of the trailer",
    "location": "optional",
    "barcode": "optional",
}


def split_list(value):
    return [part.strip() for part in value.split("|") if part.strip()]


class Command(BaseCommand):
    help = "Import movies from a CSV file (UTF-8). Columns: " + ", ".join(COLUMNS)

    def add_arguments(self, parser):
        parser.add_argument("csv_file")
        parser.add_argument(
            "--dry-run", action="store_true", help="Validate the file without saving"
        )

    def handle(self, *args, **options):
        path = options["csv_file"]
        created_count = 0
        updated_count = 0
        skipped = []

        try:
            with open(path, newline="", encoding="utf-8-sig") as handle:
                reader = csv.DictReader(handle)
                if not reader.fieldnames or "title" not in reader.fieldnames:
                    raise CommandError(
                        "The CSV must have a header row including a 'title' column. "
                        f"Expected columns: {', '.join(COLUMNS)}"
                    )

                for line_number, row in enumerate(reader, start=2):
                    title = (row.get("title") or "").strip()
                    if not title:
                        skipped.append(line_number)
                        continue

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
                    }

                    personal_rating = None
                    if (row.get("personal_rating") or "").strip():
                        try:
                            personal_rating = min(int(row["personal_rating"]), 5)
                        except ValueError:
                            pass
                    values["personal_rating"] = personal_rating

                    if options["dry_run"]:
                        created_count += 1
                        continue

                    movie, created = Movie.objects.get_or_create(
                        title=title, year=year, defaults=values
                    )
                    if created:
                        created_count += 1
                    else:
                        for field, value in values.items():
                            if value:
                                setattr(movie, field, value)
                        updated_count += 1

                    movie.genres.set(
                        [Genre.objects.get_or_create(name=g)[0] for g in split_list(row.get("genres") or "")]
                    )
                    movie.languages.set(
                        [Language.objects.get_or_create(name=l)[0] for l in split_list(row.get("languages") or "")]
                    )
                    movie.awards.set(
                        [Award.objects.get_or_create(name=a)[0] for a in split_list(row.get("awards") or "")]
                    )
                    movie.subtitles.set(
                        [Language.objects.get_or_create(name=l)[0] for l in split_list(row.get("subtitles") or "")]
                    )
                    movie.save()
        except FileNotFoundError:
            raise CommandError(f"File not found: {path}")

        if skipped:
            self.stdout.write(
                self.style.WARNING(f"Skipped rows (missing title/year or bad year): lines {skipped}")
            )
        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS(f"Dry run OK: {created_count} rows would be imported."))
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    f"Done: {created_count} movies created, {updated_count} updated, {len(skipped)} skipped."
                )
            )
