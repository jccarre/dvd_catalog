"""Shared helpers for the import commands (photos, barcodes, CSV)."""

from django.core.files.base import ContentFile

from catalog.metadata import stars_from_imdb
from catalog.models import Genre, Language, Movie


def get_or_create_tag(model, name):
    """Find a Genre/Language/Award by slug first, so that e.g. the French
    "Science-Fiction" and the English "Science Fiction" share one entry
    instead of colliding on the unique slug."""
    from django.utils.text import slugify

    slug = slugify(name)
    existing = model.objects.filter(slug=slug).first()
    if existing:
        return existing
    return model.objects.get_or_create(name=name)[0]


class CommandLogger:
    """Adapter so helper functions can log styled output through
    a command's ``self.stdout`` (or anything with .write)."""

    def __init__(self, stdout):
        self.stdout = stdout

    def write(self, message):
        self.stdout.write(message)

    def warning(self, message):
        style = getattr(self.stdout, "style", None)
        self.stdout.write(style.WARNING(message) if style else message)

    def error(self, message):
        style = getattr(self.stdout, "style", None)
        self.stdout.write(style.ERROR(message) if style else message)


def download_poster(url, timeout=20):
    import urllib.request

    request = urllib.request.Request(url, headers={"User-Agent": "dvd-catalog/1.0"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        content_type = response.headers.get("Content-Type", "")
        if not content_type.startswith("image/"):
            raise RuntimeError(f"not an image response ({content_type})")
        return response.read(), content_type.split("/")[-1].split(";")[0]


def confirm(found):
    try:
        answer = input("Keep this match? [Y/n] ").strip().lower()
    except EOFError:
        return False
    return answer in ("", "y", "yes")


def search_candidates(provider, candidates, auto_accept=False, log=None):
    """Query the provider with each candidate until a match is accepted."""
    for candidate in candidates:
        if len(candidate) < 4 and len(candidates) > 1 and auto_accept:
            if log:
                log.warning(
                    f"Skipping risky short candidate {candidate!r} in --yes mode."
                )
            continue

        try:
            found = provider.search(candidate)
        except RuntimeError as exc:
            if log:
                log.error(str(exc))
            return None
        if found is None:
            continue

        if log:
            log.write(
                f"Match: {found['title']} ({found['year']}) — {', '.join(found['genres'])} "
                f"— rated {found['rating']}"
            )
        if auto_accept or confirm(found):
            return found
        return None
    return None


def save_movie(data, download=True, barcode="", log=None):
    stars = stars_from_imdb(data.get("imdb_rating"))
    defaults = {
        "rating": data["rating"],
        "runtime": data["runtime"],
        "director": data["director"],
        "synopsis": data["synopsis"],
        "poster_url": data["poster_url"],
        "trailer_url": data.get("trailer_url", ""),
        "title_en": data.get("title_en") or data.get("title", ""),
        "title_fr": data.get("title_fr", ""),
        "imdb_id": data.get("imdb_id", ""),
    }
    if stars is not None:
        defaults["star_rating"] = stars
    if data.get("imdb_rating") is not None:
        defaults["imdb_rating"] = data["imdb_rating"]
    movie, created = Movie.objects.get_or_create(
        title=data["title"],
        year=data["year"],
        defaults=defaults,
    )
    if not created:
        for field in (
            "rating", "runtime", "director", "synopsis", "poster_url",
            "trailer_url", "title_fr", "title_en", "imdb_id", "imdb_rating",
        ):
            if data.get(field) and not getattr(movie, field):
                setattr(movie, field, data[field])
        if stars is not None and not movie.star_rating:
            movie.star_rating = stars

    movie.genres.set([get_or_create_tag(Genre, name) for name in data["genres"]])
    from catalog.models import Award

    movie.awards.set(
        [get_or_create_tag(Award, name) for name in data.get("awards", [])]
    )
    movie.languages.set(
        [get_or_create_tag(Language, name) for name in data["languages"]]
    )
    if barcode and not movie.barcode:
        movie.barcode = barcode

    if download and data.get("poster_url") and not movie.poster:
        try:
            content, extension = download_poster(data["poster_url"])
            movie.poster.save(f"{movie.pk}.{extension}", ContentFile(content), save=False)
        except Exception as exc:
            if log:
                log.warning(f"Poster download failed: {exc}")

    movie.save()
    return movie, created


def expand_candidates(candidates, store, log=None, limit=None, per_candidate=3):
    """Correct OCR candidates against the local title database.

    Returns a merged, de-duplicated list of query titles. Strong store
    matches replace the raw candidate; weaker ones keep it as a fallback
    so OMDb still gets a chance at the original text.
    """
    if store is None:
        return list(candidates)
    expanded = []
    for candidate in candidates:
        try:
            matches = store.lookup(candidate)
        except Exception as exc:
            if log:
                log.warning(f"Title database lookup failed for {candidate!r}: {exc}")
            matches = []
        if not matches:
            if candidate not in expanded:
                expanded.append(candidate)
            continue
        if log:
            top = matches[0]
            log.write(
                f"OCR {candidate!r} \u2192 {top['title']} ({top['year']}, "
                f"{top['score']:.0%} match)"
            )
        for match in matches[:per_candidate]:
            if match["title"] not in expanded:
                expanded.append(match["title"])
        if matches[0]["score"] < 0.95 and candidate not in expanded:
            expanded.append(candidate)
        if limit and len(expanded) >= limit:
            break
    return expanded[:limit] if limit else expanded


def attach_titles(data, tmdb, log=None):
    """Fill title_fr / title_en from TMDB localized data (needs a TMDB key)."""
    if not tmdb:
        return
    try:
        titles = tmdb.titles(
            title=data.get("title"),
            year=data.get("year"),
            imdb_id=data.get("imdb_id") or None,
        )
    except Exception as exc:
        if log:
            log.warning(f"TMDB title lookup failed: {exc}")
        return
    if not titles:
        return
    for field in ("title_fr", "title_en"):
        if titles.get(field):
            data[field] = titles[field]
    if log and (titles.get("title_fr") or titles.get("title_en")):
        log.write(
            f"Titles: FR {titles.get('title_fr')!r} / EN {titles.get('title_en')!r}"
        )


def attach_trailer(data, tmdb, log=None):
    """Fetch a YouTube trailer URL from TMDB and add it to the movie data."""
    try:
        url = tmdb.trailer(data["title"], data.get("year"))
    except Exception as exc:
        if log:
            log.warning(f"Trailer lookup failed: {exc}")
        return
    if url:
        data["trailer_url"] = url
        if log:
            log.write(f"Trailer: {url}")


def ensure_trailer(movie, api_key, log=None):
    """Fetch and persist the trailer for a movie if it has none.

    Returns the YouTube embed URL when successful, else None.
    """
    if movie.trailer_url:
        return movie.youtube_embed_url
    try:
        from catalog.metadata import TmdbProvider

        url = TmdbProvider(api_key).trailer(movie.title, movie.year)
    except Exception as exc:
        if log:
            log.warning(f"Trailer lookup failed for {movie.title!r}: {exc}")
        return None
    if not url:
        return None
    movie.trailer_url = url
    movie.save(update_fields=["trailer_url", "updated_at"])
    if log:
        log.write(f"Trailer found for {movie.title!r}: {url}")
    return movie.youtube_embed_url
