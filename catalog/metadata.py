"""Online metadata providers used by the import commands.

Currently implemented: OMDb (https://www.omdbapi.com, IMDb data, free API key).
The provider takes an injectable ``fetcher`` so tests can run without network.
"""

import difflib
import json
import re
import urllib.parse
import urllib.request

RATING_MAP = {
    "G": "G",
    "PG": "PG",
    "PG-13": "PG-13",
    "R": "R",
    "NC-17": "NC-17",
    "TV-MA": "TV-MA",
    "UNRATED": "NR",
    "N/A": "NR",
}


def map_rating(value):
    value = (value or "").strip().upper()
    return RATING_MAP.get(value, "NR")


def parse_runtime(value):
    match = re.search(r"\d+", value or "")
    return int(match.group()) if match else None


def split_csv(value):
    return [part.strip() for part in (value or "").split(",") if part.strip()]


class OmdbProvider:
    name = "omdb"
    base_url = "https://www.omdbapi.com/"

    def __init__(self, api_key, fetcher=None):
        self.api_key = api_key
        self.fetcher = fetcher or self._default_fetcher

    @staticmethod
    def _default_fetcher(url, timeout):
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return response.read()

    def search(self, title, year=None, timeout=15):
        params = {"apikey": self.api_key, "t": title, "type": "movie"}
        if year:
            params["y"] = str(year)
        found = self._request(params, timeout=timeout, label=title)
        if found is not None:
            return found
        return self._search_fallback(title, year, timeout=timeout)

    def by_id(self, imdb_id, timeout=15):
        """Exact lookup by IMDb identifier (e.g. from an imdb.com URL)."""
        return self._request(
            {"apikey": self.api_key, "i": imdb_id}, timeout=timeout, label=imdb_id
        )

    def _request(self, params, timeout=15, label=""):
        url = self.base_url + "?" + urllib.parse.urlencode(params)
        try:
            raw = self.fetcher(url, timeout)
        except Exception as exc:
            raise RuntimeError(f"OMDb request failed for {label!r}: {exc}") from exc
        data = json.loads(raw.decode("utf-8"))
        if data.get("Response") != "True":
            return None
        return self.normalize(data)

    def _search_fallback(self, title, year=None, timeout=15):
        """OMDb's fuzzy search endpoint, for titles the exact lookup misses."""
        params = {"apikey": self.api_key, "s": title, "type": "movie"}
        url = self.base_url + "?" + urllib.parse.urlencode(params)
        try:
            raw = self.fetcher(url, timeout)
        except Exception as exc:
            raise RuntimeError(f"OMDb request failed for {title!r}: {exc}") from exc
        data = json.loads(raw.decode("utf-8"))
        results = data.get("Search") or []
        if not results:
            return None
        best = max(
            results,
            key=lambda item: (
                difflib.SequenceMatcher(
                    None, title.lower(), str(item.get("Title", "")).lower()
                ).ratio(),
                year and str(item.get("Year", "")).startswith(str(year)),
            ),
        )
        return self.by_id(best.get("imdbID"), timeout=timeout)

    @staticmethod
    def normalize(data):
        year = None
        match = re.match(r"(\d{4})", str(data.get("Year", "")))
        if match:
            year = int(match.group(1))
        imdb_rating = parse_imdb_rating(data.get("imdbRating"))
        if imdb_rating is None:
            for source in data.get("Ratings") or []:
                if source.get("Source") == "Internet Movie Database":
                    imdb_rating = parse_imdb_rating(source.get("Value"))
                    break
        return {
            "title": data.get("Title", "").strip(),
            "year": year,
            "rating": map_rating(data.get("Rated")),
            "imdb_rating": imdb_rating,
            "imdb_id": (data.get("imdbID") or "").strip(),
            "runtime": parse_runtime(data.get("Runtime")),
            "director": data.get("Director", "").strip(),
            "synopsis": data.get("Plot", "").strip(),
            "genres": split_csv(data.get("Genre")),
            "languages": split_csv(data.get("Language")),
            "awards": extract_awards(data.get("Awards")),
            "poster_url": data.get("Poster", "").strip(),
        }


class UpcItemDbProvider:
    """EAN/UPC -> product title lookup via the free UPCitemdb trial API
    (https://www.upcitemdb.com, 100 requests/day, no key)."""

    name = "upcitemdb"
    lookup_url = "https://api.upcitemdb.com/prod/trial/lookup"

    def __init__(self, fetcher=None):
        self.fetcher = fetcher or OmdbProvider._default_fetcher

    def lookup(self, code, timeout=15):
        url = self.lookup_url + "?" + urllib.parse.urlencode({"upc": code})
        try:
            raw = self.fetcher(url, timeout)
        except Exception as exc:
            raise RuntimeError(f"UPCitemdb request failed for {code}: {exc}") from exc
        data = json.loads(raw.decode("utf-8"))
        items = data.get("items") or []
        if not items:
            return None
        item = items[0]
        title = clean_product_title(item.get("title", ""))
        if not title:
            return None
        return {
            "barcode": code,
            "title": title,
            "raw_title": item.get("title", ""),
            "brand": (item.get("brand") or "").strip(),
        }


PAREN_SEGMENT = re.compile(r"\([^)]*\)|\[[^\]]*\]")
PRODUCT_NOISE = re.compile(
    r"\b(dvds?|blu[- ]?rays?|dvd video|edition|collector|coffret|import"
    r"|pal|region\s*\d+|ws|remaster(ed)?)\b[\s,\-:]*",
    re.IGNORECASE,
)


def clean_product_title(raw):
    title = cut_reseller_junk(raw)
    title = PAREN_SEGMENT.sub(" ", title)
    title = PRODUCT_NOISE.sub(" ", title)
    title = re.sub(r"\s*[-–—|]\s*(?:$|^)", " ", title)
    title = re.sub(r"\s+", " ", title).strip(" -–—|,:")
    return title


RESELLER_JUNK_MARKERS = (
    "value guaranteed",
    "ebay",
    "biggest seller",
    "fast dispatch",
    "same day dispatch",
    "free postage",
    "free shipping",
    "trusted seller",
    "disc only",
)


def cut_reseller_junk(raw):
    lowered = (raw or "").lower()
    cut = len(lowered)
    for marker in RESELLER_JUNK_MARKERS:
        index = lowered.find(marker)
        if 0 < index < cut:
            cut = index
    return (raw or "")[:cut]


IMDB_ID_PATTERN = re.compile(r"tt\d{5,}", re.IGNORECASE)
# IMDb URLs may include a language segment: imdb.com/fr/title/tt… or
# imdb.com/title/tt… (also handles e.g. /de-de/title/).
IMDB_URL_PATTERN = re.compile(
    r"imdb\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?title/(tt\d{5,})", re.IGNORECASE
)
TMDB_URL_PATTERN = re.compile(r"themoviedb\.org/movie/(\d+)", re.IGNORECASE)


def movie_id_from_url(url):
    """Extract (source, id) from an IMDb/TMDB movie URL (or bare tt-id)."""
    url = (url or "").strip()
    match = IMDB_URL_PATTERN.search(url)
    if match:
        return ("imdb", match.group(1).lower())
    match = TMDB_URL_PATTERN.search(url)
    if match:
        return ("tmdb", match.group(1))
    match = IMDB_ID_PATTERN.fullmatch(url)
    if match:
        return ("imdb", url.lower())
    return None


class TmdbProvider:
    """Trailer lookup via TMDB (https://www.themoviedb.org, free API key)."""

    name = "tmdb"
    base_url = "https://api.themoviedb.org/3"

    def __init__(self, api_key, fetcher=None, language="fr-FR"):
        self.api_key = api_key
        self.language = language
        self.fetcher = fetcher or OmdbProvider._default_fetcher

    def _get(self, path, params, timeout=15):
        params = dict(params, api_key=self.api_key)
        url = self.base_url + path + "?" + urllib.parse.urlencode(params)
        raw = self.fetcher(url, timeout)
        return json.loads(raw.decode("utf-8"))

    def details(self, tmdb_id, timeout=15):
        """Full movie data by TMDB id (e.g. from a themoviedb.org URL)."""
        data = self._get(
            f"/movie/{tmdb_id}",
            {
                "language": self.language,
                "append_to_response": "credits,videos",
            },
            timeout=timeout,
        )
        year = None
        match = re.match(r"(\d{4})", str(data.get("release_date", "")))
        if match:
            year = int(match.group(1))
        director = ""
        for member in (data.get("credits", {}) or {}).get("crew") or []:
            if member.get("job") == "Director":
                director = member.get("name", "")
                break
        # Genres are fetched in English so they match the names OMDb uses
        # (French names like "Science-Fiction" would duplicate genres and
        # collide with the unique slug of "Science Fiction").
        genres = [g.get("name", "") for g in data.get("genres") or []]
        if self.language.lower() != "en-us":
            en_data = self._get(
                f"/movie/{tmdb_id}", {"language": "en-US"}, timeout=timeout
            )
            genres = [g.get("name", "") for g in en_data.get("genres") or []] or genres
        trailer_url = ""
        for language in (self.language, "en-US"):
            videos_data = self._get(
                f"/movie/{tmdb_id}/videos", {"language": language}, timeout=timeout
            )
            videos = [
                v for v in (videos_data.get("results") or [])
                if v.get("site") == "YouTube"
            ]
            trailers = [
                v for v in videos
                if v.get("type") == "Trailer" or "trailer" in v.get("name", "").lower()
            ]
            for pool in (trailers, videos):
                if pool:
                    trailer_url = "https://www.youtube.com/watch?v=" + pool[0]["key"]
                    break
            if trailer_url:
                break
        poster_path = (data.get("poster_path") or "").strip()
        return {
            "title": data.get("title", "").strip(),
            "original_title": data.get("original_title", "").strip(),
            "year": year,
            "rating": "NR",
            "runtime": data.get("runtime") or None,
            "director": director,
            "synopsis": (data.get("overview") or "").strip(),
            "genres": genres,
            "languages": [
                l.get("english_name", "") or l.get("name", "")
                for l in data.get("spoken_languages") or []
            ],
            "awards": [],
            "poster_url": (
                "https://image.tmdb.org/t/p/w500" + poster_path if poster_path else ""
            ),
            "trailer_url": trailer_url,
        }

    def titles(self, title=None, year=None, imdb_id=None, timeout=15):
        """Return {"title_fr", "title_en"} for a movie (TMDB localized titles)."""
        movie_id = None
        if imdb_id:
            data = self._get(
                f"/find/{imdb_id}",
                {"external_source": "imdb_id"},
                timeout=timeout,
            )
            results = data.get("movie_results") or []
            if results:
                movie_id = results[0]["id"]
        if movie_id is None and title:
            params = {"query": title}
            if year:
                params["year"] = str(year)
            data = self._get("/search/movie", params, timeout=timeout)
            results = data.get("results") or []
            if results:
                movie_id = results[0]["id"]
        if movie_id is None:
            return None
        titles = {}
        for language, key in ((self.language, "title_fr"), ("en-US", "title_en")):
            data = self._get(f"/movie/{movie_id}", {"language": language}, timeout=timeout)
            titles[key] = (data.get("title") or "").strip()
        return titles

    def trailer(self, title, year=None):
        params = {"query": title}
        if year:
            params["year"] = str(year)
        data = self._get("/search/movie", params)
        results = data.get("results") or []
        if not results:
            return None
        movie_id = results[0]["id"]

        for language in (self.language, "en-US"):
            data = self._get(f"/movie/{movie_id}/videos", {"language": language})
            videos = [v for v in (data.get("results") or []) if v.get("site") == "YouTube"]
            trailers = [
                v for v in videos
                if v.get("type") == "Trailer" or "trailer" in v.get("name", "").lower()
            ]
            for pool in (trailers, videos):
                if pool:
                    return "https://www.youtube.com/watch?v=" + pool[0]["key"]
        return None


KNOWN_AWARDS = (
    "Oscar",
    "Palme d'Or",
    "Grand Prix",
    "Prix du Jury",
    "César",
    "Golden Globe",
    "Golden Lion",
    "Golden Bear",
    "BAFTA",
    "Emmy",
    "Goya",
    "Lumières",
)


def parse_imdb_rating(value):
    """Parse an IMDb rating like 8.1, "8.1/10" or "N/A" into a float."""
    if value in (None, "", "N/A"):
        return None
    try:
        return float(str(value).split("/")[0])
    except ValueError:
        return None


def stars_from_imdb(rating):
    """Convert an IMDb /10 rating to the 0-5 star scale used in the catalog."""
    if not rating:
        return None
    return max(0, min(5, int(round(float(rating) / 2))))


def extract_awards(awards_string):
    """Find known award names in an OMDb 'Awards' string (or any text)."""
    text = (awards_string or "").lower()
    found = []
    for award in KNOWN_AWARDS:
        if award.lower() in text and award not in found:
            found.append(award)
    return found
