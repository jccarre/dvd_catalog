# My DVDs — local movie catalog

A small Django website that works like a streaming platform, but only for the
DVDs you actually own. Browse your collection as a poster grid, and filter by
**genre**, **age rating**, **spoken language**, **subtitles**, or free-text
search; sort by title, year, or recently added.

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
   genres, languages, subtitles, synopsis, poster_url, location, barcode
   ```

   Multi-value fields (`genres`, `languages`, `subtitles`) use `|` as the
   separator, e.g. `Action|Thriller`. See `data/example_import.csv`.
   `rating` is one of `G, PG, PG-13, R, NC-17, TV-MA, NR`.

3. **Photo-based import (planned)** — `python manage.py import_photos <dir>`
   is the placeholder for the future pipeline: OCR/vision on DVD cover photos
   → title extraction → online-database lookup → movie creation. The data
   model already stores everything such a lookup would produce (including
   `barcode` for EAN/UPC matching, and a `poster` image field).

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
- Tests: `python manage.py test` (filters, search, detail page).
