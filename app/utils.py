import os
import re
import uuid
import requests
import json
from chromadb.api.client import Client as ChromaClient
import chromadb
# from .telemetry import tracer, collector_healthcheck_endpoint
from app.telemetry import tracer
from app.database_chromadb import client, get_anime_collection, reset_anime_collection
from app.database_sqlite import (
    init_database,
    get_connection,
    load_anime_from_csv_to_sqlite,
    get_anime_by_id,
    search_anime_sqlite,
    get_all_anime,
    upsert_anime,
    reset_database,
)
from opentelemetry.trace import Status, StatusCode
import numpy as np
import html


# Number of records added to ChromaDB per add() call when loading from SQLite.
CHROMA_BATCH_SIZE = 500

# Cache the (expensive) sentence-transformers model at module level so it is
# only loaded once, no matter how many times generate_embedding() is called.
_EMBEDDING_MODEL = None


def load_anime_from_csv():
    """Load anime data from CSV file (legacy in-memory loader).

    Kept for backward compatibility. The new pipeline uses
    load_anime_from_csv_to_sqlite() -> load_anime_from_sqlite_to_chroma().
    """
    import csv

    anime_list = []

    try:
        with open('data/anime-dataset-2023.csv', 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                year_match = re.search(r'\b\d{4}\b', row.get('Aired', ''))
                year_aired = int(year_match.group(0)) if year_match else 0

                episodes_match = re.search(r'-?\d+(?:\.\d+)?', row.get('Episodes', ''))
                episodes = int(float(episodes_match.group())) if episodes_match else 0

                title = row.get('English name', '').strip()
                if title.lower() in ('', 'none', 'unknown', 'unnamed'):
                    title = row.get('Name', '').strip() or 'Unknown'

                anime_list.append({
                    'id': row['anime_id'],
                    'title': title,
                    'genres': [g.strip() for g in row.get('Genres', '').split(',') if g.strip()],
                    'description': row.get('Synopsis', 'unknown'),
                    'year': year_aired,
                    'rating': row.get('Score', 'unknown'),
                    'studio': row.get('Studios', 'unknown'),
                    'episodes': episodes,
                    'status': row.get('Type', row.get('Status', 'Unknown')),
                    'source': row.get('Source', 'unknown'),
                    'duration': row.get('Duration',  'unknown'),
                    'rank': row.get('Rank', 'unknown'),
                    'popularity': row.get('Popularity', 'unknown'),
                    'favorites': row.get('Favorites', 'unknown')
                })
    except FileNotFoundError:
        print("Warning: anime-dataset-2023.csv not found. Using default sample data.")

    return anime_list


def generate_embedding(text):
    """Generate embedding for text using sentence-transformers."""

    with tracer.start_as_current_span("embed_query_and_search") as span:
        global _EMBEDDING_MODEL
        try:
            if _EMBEDDING_MODEL is None:
                from sentence_transformers import SentenceTransformer
                _EMBEDDING_MODEL = SentenceTransformer('all-MiniLM-L6-v2')

            model = _EMBEDDING_MODEL
            embedding = model.encode(text)

            # Normalize the embedding to unit length
            norm_embedding = embedding / (np.linalg.norm(embedding) + 1e-8)

            # Convert to list
            embedding_list = norm_embedding.tolist()

            span.set_attribute("embedding.status", "success")
            span.set_attribute("embedding.text", text)
            span.set_attribute("embedding.list", embedding_list)

            return embedding_list[:384]

        except ImportError as e:
            span.set_attribute("embedding.status", "failed")
            span.set_attribute("embedding.error", str(e))
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))

            # Fallback to random embedding if sentence-transformers not available
            return [float(i) for i in range(384)]

        except Exception as e:
            span.set_attribute("embedding.status", "failed")
            span.set_attribute("embedding.error", str(e))
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))

            raise


def get_anime_document(anime):
    """Returns a string that will be the content to be embedded"""

    title = anime.get('title', '')
    description = anime.get('description', '')
    studio = anime.get('studio', 'unknown') or 'unknown'
    year = anime.get('year', 'unknown') or 'unknown'

    return f"""
    TITLE: {title}
    DESCRIPTION: {description}
    STUDIO: {studio}
    YEAR AIRED: {year}
    """.strip()


def _to_metadata(anime):
    """Build the ChromaDB metadata dict for an anime record (all values strings)."""
    def s(value):
        return str(value) if value not in (None, '') else ''

    return {
        'id': anime.get('id', ''),
        'title': s(anime.get('title')),
        'genres': anime.get('genres', ''),
        'year': s(anime.get('year')),
        'rating': s(anime.get('rating')),
        'studio': s(anime.get('studio')),
        'episodes': s(anime.get('episodes')),
        'status': s(anime.get('status')),
        'source': s(anime.get('source')),
        'duration': s(anime.get('duration')),
        'rank': s(anime.get('rank')),
        'popularity': s(anime.get('popularity')),
        'favorites': s(anime.get('favorites'))
    }


def _normalize_anime_record(anime_data):
    """Coerce an arbitrary anime dict (e.g. from the REST API) into the full
    14-field shape used by the SQLite schema.

    - genres: list -> comma-separated string
    - year/rating/episodes/rank/popularity/favorites: safe numeric parse
    - every column is always present so the parameterized INSERT always binds
    """
    def as_str(value):
        if value is None:
            return ''
        if isinstance(value, (list, tuple)):
            return ', '.join(str(v) for v in value if v not in (None, ''))
        text = str(value).strip()
        return '' if text.lower() in ('none', 'unknown', 'unnamed') else text

    def as_int(value):
        if value is None:
            return None
        if isinstance(value, bool):
            return None
        try:
            return int(float(value))
        except (TypeError, ValueError):
            match = re.search(r'-?\d+(?:\.\d+)?', str(value))
            return int(float(match.group())) if match else None

    def as_float(value):
        if value is None:
            return None
        if isinstance(value, bool):
            return None
        try:
            return float(value)
        except (TypeError, ValueError):
            match = re.search(r'-?\d+(?:\.\d+)?', str(value))
            return float(match.group()) if match else None

    return {
        'id': anime_data.get('id') or str(uuid.uuid4()),
        'title': as_str(anime_data.get('title')) or 'Unknown',
        'genres': as_str(anime_data.get('genres')),
        'description': as_str(anime_data.get('description')) or 'unknown',
        'year': as_int(anime_data.get('year')),
        'rating': as_float(anime_data.get('rating')),
        'studio': as_str(anime_data.get('studio')),
        'episodes': as_int(anime_data.get('episodes')),
        'status': as_str(anime_data.get('status')) or 'Unknown',
        'source': as_str(anime_data.get('source')),
        'duration': as_str(anime_data.get('duration')),
        'rank': as_float(anime_data.get('rank')),
        'popularity': as_int(anime_data.get('popularity')),
        'favorites': as_int(anime_data.get('favorites')),
    }


def add_anime_to_chroma(anime_data):
    """Add anime data to ChromaDB with embeddings.

    The record is normalized, stored in SQLite (assigned a UUID if it has no
    id) and the same UUID is used as the document id in ChromaDB, keeping both
    stores in sync.
    """
    anime_id = anime_data.get('id') or str(uuid.uuid4())
    record = _normalize_anime_record(anime_data)
    record['id'] = anime_id

    # Persist to SQLite (source of truth) using the same UUID
    upsert_anime(record)

    # Generate embedding for the description
    description = get_anime_document(record)
    embedding = generate_embedding(description)

    # Add to ChromaDB collection using the UUID as the document id
    anime_collection = get_anime_collection()
    anime_collection.add(
        embeddings=[embedding],
        documents=[description],
        ids=[anime_id],
        metadatas=[_to_metadata(record)],
    )

    return anime_id


def search_anime_in_vector_db(query, n_results=20):
    """Search for anime based on query using vector similarity."""

    with tracer.start_as_current_span("embed_query_and_search") as span:
        # Generate embedding for the query
        query_embedding = generate_embedding(query)

        anime_collection = get_anime_collection()

        span.set_attribute("search.query", query)
        span.set_attribute("search.embedding", query_embedding)
        span.set_attribute("search.n_results", n_results)
        span.set_attribute("search.collection", "anime")

        # Search with vector similarity
        results = anime_collection.query(
            query_embeddings=[query_embedding],
            n_results=n_results
        )

        span.set_attribute("search.results_count", len(results["ids"][0]))
        span.set_attribute("search.results", json.dumps(results))

    return _with_similarity_scores(results)


def get_anime_context(results):
    anime_contexts = []
    for i in range(results["ids"]):
        id = results["metadatas"][i]["id"]
        document_text = escape_context(results["documents"][i]["id"])

        anime_context = (
            f"<anime id=\"{id}\">\n"
            f"{document_text}\n"
            f"</anime>\n"
        )

        anime_contexts.append(anime_context)
    return "\n".join(anime_contexts)


def get_prompt_for_matching_anime(query):
    prompt = f"""
    Use the users query find matching anime and provide a list of 6 animes from the context provided
    Return a json list of anime in the format below.
    Return only the JSON filled out as a list of objects as specified below, 
    with each property filled out by property value specified, and nothing else.

    User Query:
    {query}

    Expected Response Format:
    [
        {{
            "anime_id": "guuid for the specific anime from the context"
            "reason": "The reason this anime was selected"
        }}
    ]
    """
    return prompt


def _with_similarity_scores(results):
    """Attach a 0..1 similarity score to each result's metadata.

    ChromaDB >= 1.x returns cosine *distances* in `results['distances']` and
    no longer puts a `score` in the metadata; the old endpoints read
    `metadata['score']`, so we normalize both shapes here.
    """
    try:
        distances = results['distances'][0]
        metadatas = results['metadatas'][0]
        for meta, dist in zip(metadatas, distances):
            if isinstance(meta, dict) and 'score' not in meta:
                meta['score'] = round(1.0 - dist, 6)
    except (KeyError, IndexError, TypeError):
        pass
    return results


def retrieve_context(query, n_results=3):
    """Retrieve relevant context for RAG using vector search."""
    results = search_anime_in_vector_db(query, n_results)

    context_items = []

    # chroma returns one list per query embedding; we always send one
    ids = results['ids'][0] if results.get('ids') else []
    documents = results['documents'][0] if results.get('documents') else []
    metadatas = results['metadatas'][0] if results.get('metadatas') else []

    for i in range(len(ids)):
        document = documents[i] if i < len(documents) else ""
        metadata = metadatas[i] if i < len(metadatas) else {}

        context_items.append({
            'id': metadata.get('id') or ids[i],  # UUID shared between SQLite and ChromaDB
            'title': metadata.get('title', 'Unknown'),
            'description': document,
            'year': metadata.get('year'),
            'rating': metadata.get('rating'),
            'studio': metadata.get('studio'),
            'episodes': metadata.get('episodes'),
            'status': metadata.get('status'),
            'source': metadata.get('source'),
            'duration': metadata.get('duration'),
            'rank': metadata.get('rank'),
            'popularity': metadata.get('popularity'),
            'favorites': metadata.get('favorites')
        })

    return context_items


def _embed_documents(documents):
    """Batch-embed a list of texts with the cached model (unit-normalized).

    One model.encode call for the whole list is far faster than one call per
    document. Falls back to per-document generate_embedding when the model
    cannot be used (e.g. sentence-transformers not installed).
    """
    global _EMBEDDING_MODEL
    try:
        if _EMBEDDING_MODEL is None:
            from sentence_transformers import SentenceTransformer
            _EMBEDDING_MODEL = SentenceTransformer('all-MiniLM-L6-v2')

        vectors = _EMBEDDING_MODEL.encode(
            documents,
            batch_size=64,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        return [v.tolist()[:384] for v in vectors]
    except Exception:
        return [generate_embedding(text) for text in documents]


def load_anime_from_sqlite_to_chroma(limit=None):
    """Populate the ChromaDB collection from the SQLite database.

    The UUID stored in SQLite is used as the document id in ChromaDB, so the
    two stores always share the same ids. The ChromaDB collection is reset
    first. With `limit`, only the top-ranked rows are loaded (handy for
    development); without it the whole table is loaded.
    """
    with tracer.start_as_current_span("load_sqlite_to_chroma") as span:
        try:
            anime_list = get_all_anime(limit=limit)

            span.set_attribute("load_sqlite.count", len(anime_list))

            # Reset ChromaDB collection before loading
            reset_anime_collection()
            anime_collection = get_anime_collection()

            if not anime_list:
                span.set_attribute("load_sqlite.chroma_count", 0)
                print("No anime entries in SQLite; ChromaDB collection was reset.")
                return True

            # Embed everything in one batched call (fast), then flush the
            # ChromaDB adds in chunks of CHROMA_BATCH_SIZE.
            documents = [get_anime_document(anime) for anime in anime_list]
            embeddings = _embed_documents(documents)

            loaded = 0
            for start in range(0, len(anime_list), CHROMA_BATCH_SIZE):
                chunk = slice(start, start + CHROMA_BATCH_SIZE)
                anime_collection.add(
                    embeddings=embeddings[chunk],
                    documents=documents[chunk],
                    ids=[anime['id'] for anime in anime_list[chunk]],
                    metadatas=[_to_metadata(anime) for anime in anime_list[chunk]],
                )
                loaded += len(anime_list[chunk])

            span.set_attribute("load_sqlite.chroma_count", loaded)
            print(f"Loaded {loaded} anime entries from SQLite to ChromaDB.")

            return True

        except Exception as e:
            span.set_attribute("load_sqlite.status", "failed")
            span.set_attribute("load_sqlite.error", str(e))
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            raise


def load_anime_collection(limit=None):
    """Load the anime list from the source data into the ChromaDB collection.

    Data flow: CSV -> SQLite (UUID ids) -> ChromaDB (same UUID ids).
    """
    with tracer.start_as_current_span("load_anime_collection") as span:
        try:
            # Make sure the SQLite database exists
            init_database()

            # Step 1: CSV data -> SQLite (each row gets a UUID)
            load_anime_from_csv_to_sqlite()

            # Step 2: SQLite -> ChromaDB (UUID used as document id)
            load_anime_from_sqlite_to_chroma(limit=limit)

            span.set_attribute("load_collection.status", "success")
            print("Anime collection loaded successfully (CSV -> SQLite -> ChromaDB).")

        except Exception as e:
            span.set_attribute("load_collection.status", "failed")
            span.set_attribute("load_collection.error", str(e))
            span.record_exception(e)
            span.set_status(Status(StatusCode.ERROR, str(e)))
            raise


def get_anime_by_uuid(uuid_id):
    """Get anime details by UUID id from the SQLite database."""
    conn = get_connection()
    try:
        return get_anime_by_id(conn, uuid_id)
    finally:
        conn.close()


def escape_context(context: str) -> str:
    return html.escape(context, quote=True)


def check_otel_collector():
    try:
        # response = requests.get(
        #     collector_healthcheck_endpoint,
        #     "health",
        #     timeout=2
        # )
        # return response.status_code == 200
        return True
    except requests.RequestException:
        return False
