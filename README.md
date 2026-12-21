# My DVDs — local movie catalog

A small Django website that works like a streaming platform, but only for the
DVDs you actually own. Browse your collection as a poster grid, and filter by
**genre**, **age rating**, **spoken language**, **subtitles**, **award**
(Oscar, Palme d'Or, César…), or **star rating**, plus free-text
search; sort by title, year, or recently added.

The IMDb rating is stored in full (e.g. 7.3/10) and shown on each page,
alongside a 0–5 star version (8.1/10 → ★★★★☆). Awards are detected
automatically too (Oscar, Palme d'Or, César, Golden Globes, BAFTA, Golden
Lion, Golden Bear…). Both stay editable per movie in the admin (or the CSV
columns `star_rating` and `awards`, the latter with `|` separators).

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

python manage.py migrate
python manage.py seed_demo       # loads 10 example movies + an 'admin' user
python manage.py runserver
```

Then open <http://127.0.0.1:8000/>.

- Browse/filter/search: <http://127.0.0.1:8000/>
- Admin (add/edit movies manually): <http://127.0.0.1:8000/admin/>
  (login `admin` / `changeme123` after `seed_demo` — change it!)

## Adding your real DVDs

Three ways, all feeding the same database:

1. **Admin site** — the most flexible: poster upload, all fields.
2. **CSV import** — `python manage.py import_csv my_movies.csv`
   (try `--dry-run` first). Expected columns (header row required):

   ```
   title, original_title, year, rating, runtime, director,
   genres, languages, subtitles, awards, star_rating,
   synopsis, poster_url, trailer_url, movie_url, location,
   barcode, cote_etagere
   ```

   Multi-value fields (`genres`, `languages`, `subtitles`, `awards`) use `|`
   as the separator, e.g. `Action|Thriller` or `Oscar|César`. See
   `data/example_import.csv`. `rating` is one of `G, PG, PG-13, R, NC-17,
   TV-MA, NR`. `star_rating` is 0 to 5 (from the IMDb rating when omitted).
   `cote_etagere` is the physical shelf code of the disc, 3 to 6 characters
   (also editable on the movie's public edit page).

   **The URL column alone is enough**: fill only `movie_url` and the title,
   year, genres, director, synopsis, poster, IMDb star rating and awards are
   all fetched from the IMDb/TMDB page. Add `--enrich` (with your OMDb key)
   and title+year-only rows work too. CSV values are never overwritten:

   ```bash
   export OMDB_API_KEY="your-free-key"
   python manage.py import_csv my_movies.csv --enrich
   ```

   ```csv
   movie_url,star_rating,location
   https://www.imdb.com/title/tt1392214/,5,Shelf A
   https://www.imdb.com/title/tt2543164/,,Shelf A
   ```

   **Most reliable of all: paste the movie URL.** Add a `movie_url` column
   with the IMDb or TMDB page of each movie (found in seconds by hand —
   search is where automatic title lookup fails) and `--enrich` loads the
   data *by identifier*, with zero ambiguity:

   ```csv
   title,movie_url
   Les Misérables,https://www.imdb.com/title/tt10199590/
   Arrival,https://www.themoviedb.org/movie/329865-arrival
   ```

   - **IMDb URLs** (via the OMDb key you already have) give the fullest data:
     genres, rating, runtime, director, synopsis, poster and awards.
   - **TMDB URLs** give French titles/synopses/posters and the trailer
     (needs `TMDB_API_KEY`, free) but no awards or age rating.

   **Export after import**: add `--export out.csv` and you get a CSV of the
   movies processed in that run, with French and English titles (both filled
   when a TMDB key is set; otherwise the typed title is kept as the French
   one and the IMDb title as the English one):

   ```bash
   python manage.py import_csv my_movies.csv --enrich --export out.csv
   ```

   Columns, in order: first 3 meaningful characters of the French title,
   first 3 of the English title, full French title, full English title,
   year, IMDb link, YouTube trailer link, poster link. "Meaningful"
   characters skip the leading article (`the`, `a`, `le`, `la`, `les`,
   `un`, `une`, `des`, `l'`): "Les Misérables" gives the key `Mis`,
   "The Matrix" gives `Mat` — exactly how you sort DVDs on a shelf.

   A bare IMDb id (`tt10199590`) works too. The title search itself was also
   made more forgiving: OMDb's fuzzy search endpoint is now used as a
   fallback when the exact lookup misses.

3. **Photo-based import** — photograph each DVD cover, put the photos in a
   folder, then run:

   ```bash
   export OMDB_API_KEY="your-free-key"   # get one at https://www.omdbapi.com/apikey.aspx
   python manage.py import_photos ~/Pictures/dvd_covers --yes
   ```

   For every photo the command will:
   1. Extract candidate titles with OCR (Tesseract), falling back to the file
      name (e.g. `mad_max_fury_road_2015.jpg`) when Tesseract is unavailable;
   2. Query OMDb (IMDb data) with each candidate until a movie matches;
   3. Show the match and create the entry — genres, rating, languages,
      synopsis are filled in and the cover image is downloaded automatically.

   Useful flags: `--dry-run` (no save), `--yes` (accept first match without
   asking), `--no-poster`, `--api-key ...`, `--no-title-db`. Without `--yes`
   it asks before saving each match. Adding the year to the file name
   strongly improves matching, especially for remakes.

   OCR needs the Tesseract binary: `apt install tesseract-ocr` (Debian/Ubuntu),
   `brew install tesseract` (macOS), or the UB Mannheim installer (Windows).
   Tip: shoot the covers straight-on, in good light, with the title filling
   most of the frame.

   Stylized title fonts are OCR's weak spot: the command already runs several
   passes (full cover, contrast-enhanced, upscaled, top-third crop, sparse
   text mode) and merges the candidates, but very graphical logos may still
   be missed — use the barcode method below instead, it is much more reliable.

## Local title database (strongly recommended)

OCR sometimes reads "MADMAX FURY ROAD" or misses characters. To fix that
*before* burning OMDb requests, put a local titles file at
`data/imdb_titles.sqlite` (or set the `TITLE_DB_PATH` environment variable).
Your file must be a SQLite database with a `titles` table:

```sql
CREATE TABLE titles (
    tconst TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    normalized_title TEXT NOT NULL,
    year INTEGER,
    title_type TEXT NOT NULL,
    source TEXT NOT NULL
);
```

`import_photos` and `import_barcodes` then fuzzy-match every OCR candidate
against it (case/accents/space-insensitive, ~2 ms per lookup): bad candidates
are filtered out and mangled ones are corrected — you see
`OCR 'MADMAX FURY ROAD' → Mad Max: Fury Road (2015, 100% match)` and only the
corrected titles reach OMDb. TV episodes are ignored.

The first run builds a full-text search index inside the file (one-time, a
couple of minutes for 12M+ rows; the file must be writable). Use
`--no-title-db` to disable, `--title-db path.sqlite` to use another file.

## Editing movies

Every movie page has an **✎ Edit** button — no login needed. Anyone with
access to the site can correct the title, year, director, synopsis, shelf
location, ratings, poster/trailer links, genres, languages, subtitles and
awards through a simple form.

## Barcode import (recommended)

Every DVD case has an EAN-13/UPC-A barcode on the back — that is the most
reliable identifier, and decoding it needs no OCR at all:

```bash
# Photograph the BACK covers (barcode visible), then:
export OMDB_API_KEY="your-free-key"
python manage.py import_barcodes ~/Pictures/dvd_backs --yes

# Or type/scan codes directly (any phone barcode scanner app works):
python manage.py import_barcodes --codes 3606316274217 5051889530965 --yes
```

Per code it: decodes the EAN (zxing-cpp, pure pip install, no system
dependency) → looks it up on UPCitemdb (free, no key, 100 lookups/day) to get
the product title → cleans it (strips "(DVD)", "Édition Collector", reseller
phrases…) → asks OMDb for the full metadata → saves the movie with the barcode
stored. Same flags as import_photos: `--dry-run`, `--no-poster`, `--api-key`,
`--yes`.

### Why some EANs give no result

There is no public central EAN registry: GS1 only records who owns a number,
not the product. UPCitemdb aggregates reseller listings (mostly US/UK), so
French-market EANs (`33…`, `36…` prefixes) are often missing. When that
happens the command automatically falls back to reading the title from the
same photo (OCR) — so shoot back covers with **both the barcode and the
printed title in frame**. Paid databases (Barcodelookup, Go-UPC) have wider
coverage if you ever need it.

## Trailers

The movie detail page embeds the YouTube trailer **directly in the page** when
`trailer_url` is set, and shows a "Search the trailer on YouTube" link
otherwise.

To fill trailers automatically, set a free TMDB key
(<https://www.themoviedb.org/settings/api>):

```bash
export TMDB_API_KEY="your-tmdb-key"    # or pass --tmdb-key
```

With the key set, trailers are filled three ways:

- at **import time** (both import commands fetch the official trailer,
  trying fr-FR first then en-US),
- in **bulk** for everything already in the catalog:

  ```bash
  python manage.py fill_trailers            # add --dry-run to preview
  ```

- at **browsing time**: the first time you open the page of a movie that has
  no trailer yet, the site fetches it from TMDB, saves it, and shows the
  player immediately — no re-import needed. The lookup happens once per
  movie (the URL is then stored in the database).

You can also set or edit `trailer_url` manually in the admin or via the CSV
column of the same name. Without a TMDB key, only the manual/search-link
paths are available.

Note: YouTube error 153 ("configuration du lecteur") means the uploader of
that particular video disallowed embedding (or a browser extension blocks
it). The page detects this automatically and replaces the player with a
clickable video thumbnail; pasting a different trailer URL usually fixes it
permanently.

Tips:
- Photograph the back covers straight-on with the barcode sharp and unglare-y;
  zxing-cpp handles moderate angles and low light well.
- Batch in groups of ~90 (UPCitemdb trial limit is 100 lookups/day) or use
  the free `--codes` mode, which does not consume the photo-lookup quota.

## Project layout

```
config/          Django project (settings, urls)
catalog/         The app: models, views, admin, management commands
templates/       Base layout, list page (grid + filter sidebar), detail page
static/css/      Styling (dark "streaming platform" theme)
data/            Sample CSV for import_csv
```

## Notes

- SQLite database at `db.sqlite3`; uploaded posters go to `media/posters/`.
- `seed_demo` only inserts movies that don't exist yet, so it is safe to re-run.
- Tests: `python manage.py test` (filters, search, detail page, CSV and photo
  import — the OMDb client is mocked, no network needed).
- To swap OMDb for another provider later, implement the same
  `search(title, year)` interface as `catalog.metadata.OmdbProvider`.
- Shared import plumbing (match confirmation, saving, poster download) lives
  in `catalog/imports.py`; barcode decoding in `catalog/barcodes.py`.
