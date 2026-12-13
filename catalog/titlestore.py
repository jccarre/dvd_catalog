"""Local movie-title index used to correct OCR output before online lookups.

Works on a SQLite file with this schema (e.g. an IMDb titles export):

    CREATE TABLE titles (
        tconst TEXT PRIMARY KEY,
        title TEXT NOT NULL,
        normalized_title TEXT NOT NULL,
        year INTEGER,
        title_type TEXT NOT NULL,
        source TEXT NOT NULL
    );
    CREATE INDEX idx_titles_normalized ON titles(normalized_title);
    CREATE INDEX idx_titles_year ON titles(year);

The file is expected at ``data/imdb_titles.sqlite`` (or the TITLE_DB_PATH
setting). A one-time FTS5 index is built inside the file on first use so
each fuzzy lookup runs in milliseconds instead of scanning 12M+ rows.
"""

import os
import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher

MIN_QUERY_LENGTH = 4
DEFAULT_MIN_SCORE = 0.6
SKIP_TITLE_TYPES = ("tvEpisode",)


def normalize_title(text):
    """Uppercase, strip accents and punctuation, collapse whitespace."""
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = re.sub(r"[^0-9A-Za-z]+", " ", text).upper()
    return re.sub(r"\s+", " ", text).strip()


class TitleStore:
    def __init__(self, path):
        self.path = str(path)
        if not os.path.exists(self.path):
            raise FileNotFoundError(f"Title database not found: {self.path}")
        self._conn = sqlite3.connect(self.path, timeout=60)
        self._conn.row_factory = sqlite3.Row
        self._conn.isolation_level = None
        self._fts = True

    def ensure_index(self, log=None, rebuild=False):
        """Create the FTS5 index if needed (one-time, a few minutes on 12M rows)."""
        try:
            self._conn.execute("SELECT 1 FROM titles_fts LIMIT 1")
            if not rebuild:
                return
        except sqlite3.OperationalError:
            pass
        try:
            if log:
                log.warning(
                    "Building the title search index (one-time, can take a few "
                    "minutes on a large titles file)..."
                )
            self._conn.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS titles_fts USING fts5("
                "normalized_title, content='titles', content_rowid='rowid')"
            )
            self._conn.execute("INSERT INTO titles_fts(titles_fts) VALUES('rebuild')")
            if log:
                log.write("Title search index ready.")
        except sqlite3.OperationalError as exc:
            self._fts = False
            if log:
                log.warning(
                    f"Full-text index unavailable ({exc}); falling back to a "
                    "slower LIKE-based search."
                )

    def close(self):
        self._conn.close()

    def _candidate_rows(self, query, max_rows=400):
        tokens = [token for token in query.split() if len(token) >= 3][:6] or [query[:6]]
        seen = set()
        rows = []
        if self._fts:
            match = " OR ".join(token + "*" for token in tokens)
            sql = (
                "SELECT t.tconst, t.title, t.year, t.title_type FROM titles_fts f "
                "JOIN titles t ON t.rowid = f.rowid "
                "WHERE titles_fts MATCH ? AND t.title_type NOT IN "
                "(%s) ORDER BY f.rank LIMIT ?" % ",".join("?" * len(SKIP_TITLE_TYPES))
            )
            try:
                for row in self._conn.execute(sql, (match, *SKIP_TITLE_TYPES, max_rows)):
                    if row["tconst"] not in seen:
                        seen.add(row["tconst"])
                        rows.append(row)
            except sqlite3.OperationalError:
                self._fts = False
                rows = []
        if not rows and not self._fts:
            for token in sorted(tokens, key=len, reverse=True)[:3]:
                sql = (
                    "SELECT tconst, title, year, title_type FROM titles "
                    "WHERE normalized_title LIKE ? AND title_type NOT IN "
                    "(%s) LIMIT ?" % ",".join("?" * len(SKIP_TITLE_TYPES))
                )
                for row in self._conn.execute(
                    sql, (f"%{token}%", *SKIP_TITLE_TYPES, max_rows)
                ):
                    if row["tconst"] not in seen:
                        seen.add(row["tconst"])
                        rows.append(row)
        return rows

    def lookup(self, text, year=None, limit=5, min_score=DEFAULT_MIN_SCORE):
        """Return the closest titles: [{tconst, title, year, score}, ...]."""
        query = normalize_title(text)
        if len(query) < MIN_QUERY_LENGTH:
            return []
        query_compact = query.replace(" ", "")
        scored = []
        for row in self._candidate_rows(query):
            candidate = normalize_title(row["title"])
            candidate_compact = candidate.replace(" ", "")
            score = SequenceMatcher(None, query, candidate).ratio()
            if query_compact != query:
                score = max(
                    score,
                    SequenceMatcher(None, query_compact, candidate_compact).ratio(),
                )
            if year and row["year"]:
                if int(row["year"]) == int(year):
                    score = min(1.0, score + 0.02)
                elif abs(int(row["year"]) - int(year)) > 2:
                    score -= 0.08
            if score >= min_score:
                scored.append(
                    {
                        "tconst": row["tconst"],
                        "title": row["title"],
                        "year": row["year"],
                        "score": round(min(score, 1.0), 3),
                    }
                )
        scored.sort(key=lambda match: (-match["score"], len(match["title"])))
        return scored[:limit]
