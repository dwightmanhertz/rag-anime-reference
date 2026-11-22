"""SQLite storage layer for anime data.

This module provides the relational store that sits between the CSV dataset
and the ChromaDB vector collection:

    CSV  ->  SQLite (this module, UUID primary keys)  ->  ChromaDB

Every anime row is assigned a randomly generated UUID (uuid4) that is used as
the primary key here AND as the document ID in the ChromaDB collection, so the
two stores always reference the same anime via the same id.

The database file defaults to ./data/anime_data.db (override with the
ANIME_DB_PATH environment variable).
"""

import os
import re
import uuid
import sqlite3

DB_PATH = os.getenv("ANIME_DB_PATH", os.path.join("data", "anime_data.db"))

# Columns stored for each anime (uuid id + the app's data model)
COLUMNS = [
    "id", "title", "genres", "description", "year", "rating", "studio",
    "episodes", "status", "source", "duration", "rank", "popularity",
    "favorites",
]

SELECT_ALL = (
    "SELECT " + ", ".join(COLUMNS) + " FROM anime"
)


def _db_dir():
    """Ensure the directory holding the database file exists."""
    directory = os.path.dirname(os.path.abspath(DB_PATH))
    if directory:
        os.makedirs(directory, exist_ok=True)


def init_database():
    """Create the anime table if it does not exist yet."""
    _db_dir()
    conn = sqlite3.connect(DB_PATH)
    try:
        cursor = conn.cursor()
        cursor.execute(
            '''
            CREATE TABLE IF NOT EXISTS anime (
                id          TEXT PRIMARY KEY,
                title       TEXT NOT NULL,
                genres      TEXT,
                description TEXT,
                year        TEXT,
                rating      TEXT,
                studio      TEXT,
                episodes    TEXT,
                status      TEXT,
                source      TEXT,
                duration    TEXT,
                rank        TEXT,
                popularity  TEXT,
                favorites   TEXT
            )
            '''
        )
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_anime_title ON anime(title)")
        conn.commit()
    finally:
        conn.close()


def get_connection():
    """Open a new connection to the database (initializes it if needed)."""
    if not os.path.exists(DB_PATH):
        init_database()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _clean_str(value):
    """Normalize a CSV cell to a clean string ('' when missing/placeholder)."""
    if value is None:
        return ""
    text = str(value).strip()
    return "" if text.lower() in ("", "none", "unknown", "unnamed") else text


def _to_float(value):
    """Parse a CSV cell as float, returning None when it is not numeric."""
    if value is None:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group()) if match else None


def _to_int(value):
    """Parse a CSV cell as int, returning None when it is not numeric."""
    if value is None:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return int(float(match.group())) if match else None


def _parse_year(aired_text):
    """Extract the 4-digit year from the 'Aired' cell (e.g. 'Apr 1998 - ...')."""
    if not aired_text:
        return None
    match = re.search(r"\b(19|20)\d{2}\b", str(aired_text))
    return int(match.group(0)) if match else None


def _parse_rank(value):
    """Parse the Rank cell. MAL writes 0.0 for unranked anime -> None."""
    rank = _to_float(value)
    return None if rank is not None and rank <= 0 else rank


def _csv_row_to_anime(row):
    """Map one CSV dict row onto the anime record shape (with a fresh UUID)."""
    return {
        "id": str(uuid.uuid4()),
        "title": _clean_str(row.get("English name")) or _clean_str(row.get("Name")) or "Unknown",
        "genres": ",".join(g.strip() for g in _clean_str(row.get("Genres")).split(",") if g.strip()),
        "description": _clean_str(row.get("Synopsis")) or "unknown",
        "year": _parse_year(row.get("Aired")),
        "rating": _to_float(row.get("Score")),
        "studio": _clean_str(row.get("Studios")),
        "episodes": _to_int(row.get("Episodes")),
        "status": _clean_str(row.get("Type")) or _clean_str(row.get("Status")) or "Unknown",
        "source": _clean_str(row.get("Source")),
        "duration": _clean_str(row.get("Duration")),
        "rank": _parse_rank(row.get("Rank")),
        "popularity": _to_int(row.get("Popularity")),
        "favorites": _to_int(row.get("Favorites")),
    }


def load_anime_from_csv_to_sqlite(csv_path="data/anime-dataset-2023.csv"):
    """Load the CSV dataset into SQLite, assigning a UUID to each row.

    Replaces all existing anime rows (full dataset reload).

    Returns the number of anime rows written.
    """
    import csv

    anime_list = []
    try:
        with open(csv_path, "r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                anime_list.append(_csv_row_to_anime(row))
    except FileNotFoundError:
        print(f"Warning: {csv_path} not found. Nothing loaded.")
        return 0

    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("BEGIN")
        cursor.execute("DELETE FROM anime")
        cursor.executemany(
            """
            INSERT INTO anime
                (id, title, genres, description, year, rating, studio,
                 episodes, status, source, duration, rank, popularity, favorites)
            VALUES
                (:id, :title, :genres, :description, :year, :rating, :studio,
                 :episodes, :status, :source, :duration, :rank, :popularity, :favorites)
            """,
            anime_list,
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    print(f"Loaded {len(anime_list)} anime entries into SQLite ({DB_PATH}).")
    return len(anime_list)


def get_anime_by_id(conn, anime_id):
    """Fetch one anime row by its UUID id (None when not found)."""
    cursor = conn.cursor()
    cursor.execute(SELECT_ALL + " WHERE id = ?", (anime_id,))
    row = cursor.fetchone()
    return dict(row) if row else None


def search_anime_sqlite(query, n_results=10):
    """Keyword search over title/description/studio, best matches first.

    Match quality wins first (title hits before description hits), then the
    overall ranking (lower rank number = better; unranked last).
    """
    conn = get_connection()
    try:
        cursor = conn.cursor()
        pattern = f"%{query}%"
        cursor.execute(
            f"""
            SELECT {", ".join(COLUMNS)}
            FROM anime
            WHERE title LIKE ? COLLATE NOCASE
               OR description LIKE ? COLLATE NOCASE
               OR studio LIKE ? COLLATE NOCASE
            ORDER BY
                CASE WHEN title LIKE ? COLLATE NOCASE THEN 0 ELSE 1 END,
                CASE WHEN rank IS NULL THEN 1 ELSE 0 END,
                COALESCE(rank, 0) ASC,
                COALESCE(popularity, 0) DESC
            LIMIT ?
            """,
            (pattern, pattern, pattern, pattern, n_results),
        )
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


# Best-first ordering: lower rank number = more popular; unranked records last,
# then by popularity/favorites.
RANK_ORDER = (
    "CASE WHEN rank IS NULL THEN 1 ELSE 0 END, "
    "COALESCE(rank, 0) ASC, "
    "COALESCE(popularity, 0) DESC, "
    "COALESCE(favorites, 0) DESC"
)


def get_all_anime(limit=None):
    """Fetch anime rows, best ranked first. Optionally capped by `limit`."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        sql = SELECT_ALL + " ORDER BY " + RANK_ORDER
        if limit is not None:
            sql += " LIMIT ?"
            cursor.execute(sql, (limit,))
        else:
            cursor.execute(sql)
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def get_all_titles(limit=None):
    """Fetch anime rows, best ranked first. Optionally capped by `limit`."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        sql = "SELECT id, title FROM anime ORDER BY title"
        if limit is not None:
            sql += " LIMIT ?"
            cursor.execute(sql, (limit,))
        else:
            cursor.execute(sql)
        return [dict(row) for row in cursor.fetchall()]
    finally:
        conn.close()


def upsert_anime(anime):
    """Insert or replace a single anime record (by its UUID id).

    Returns the record as stored.
    """
    conn = get_connection()
    try:
        if not anime.get("id"):
            anime["id"] = str(uuid.uuid4())
        cursor = conn.cursor()
        cursor.execute(
            """
            INSERT INTO anime
                (id, title, genres, description, year, rating, studio,
                 episodes, status, source, duration, rank, popularity, favorites)
            VALUES
                (:id, :title, :genres, :description, :year, :rating, :studio,
                 :episodes, :status, :source, :duration, :rank, :popularity, :favorites)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title, genres=excluded.genres,
                description=excluded.description, year=excluded.year,
                rating=excluded.rating, studio=excluded.studio,
                episodes=excluded.episodes, status=excluded.status,
                source=excluded.source, duration=excluded.duration,
                rank=excluded.rank, popularity=excluded.popularity,
                favorites=excluded.favorites
            """,
            anime,
        )
        conn.commit()
        return get_anime_by_id(conn, anime["id"])
    finally:
        conn.close()


def reset_database():
    """Delete all anime rows from the database."""
    conn = get_connection()
    try:
        cursor = conn.cursor()
        cursor.execute("DELETE FROM anime")
        conn.commit()
        print("SQLite database reset (all anime rows deleted).")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    init_database()
    count = load_anime_from_csv_to_sqlite()
    print(f"\nTotal anime rows: {count}")
    print("\nTop 3 by rank:")
    for anime in get_all_anime(limit=3):
        print(f"  {anime['id']}  {anime['title']}  rank={anime['rank']}")
    print("\nSearch 'space':")
    for anime in search_anime_sqlite("space", 5):
        print(f"  {anime['id']}  {anime['title']}")
