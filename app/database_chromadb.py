import os
import chromadb

client = chromadb.HttpClient(
    host=os.getenv("CHROMA_HOST", "localhost"), 
    port=int(os.getenv("CHROMA_PORT", 8000))
)

ANIME_COLLECTION_NAME = "anime"

ANIME_COLLECTION_METADATA = {
    "description": "Anime database for RAG application",
    "embedding_dimension": 384
}


def create_anime_collection():
    return client.get_or_create_collection(
        name=ANIME_COLLECTION_NAME,
        metadata=ANIME_COLLECTION_METADATA
    )

def get_anime_collection():
    """Return a usable 'anime' collection handle, re-creating it if needed.

    The handle is validated on every call: if the collection was deleted and
    recreated in the meantime (e.g. reset_anime_collection() in a different
    gunicorn worker), the stale handle is replaced with a fresh one.
    """
    global anime_collection

    if anime_collection is not None:
        try:
            anime_collection.count()  # server round-trip; raises if deleted
            return anime_collection
        except Exception:
            pass

    anime_collection = create_anime_collection()
    return anime_collection


anime_collection = None


def reset_anime_collection():
    global anime_collection

    try:
        client.delete_collection(name=ANIME_COLLECTION_NAME)
    except Exception:
        pass  # collection did not exist yet

    anime_collection = create_anime_collection()

    return anime_collection