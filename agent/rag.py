"""
rag.py - RAG over the travel knowledge: guide text, place descriptions and place history from travel.db.

Pipeline (each step is a lecture topic)
  1. LOAD      read the 'guides' table (Wikivoyage text), long place descriptions from 'attractions' and Wikipedia text from 'place_history'
  2. SPLIT     cut the text into chunks of about 600 characters with a little overlap
  3. EMBED     turn every chunk into a vector (a list of numbers that captures its meaning)
  4. STORE     keep the vectors in a Chroma vector database (folder chroma_db/)
  5. RETRIEVE  for a question, find the chunks whose vectors are closest; return them WITH their source

Run from the project folder.
Build the index once (and again after the data changes):   python -m agent.rag
Ask a question to test it:                                  python -m agent.rag "best time to visit Jaisalmer"

Embeddings: by default a small free model that runs on your own computer (HuggingFace, no API key).
To use Gemini embeddings instead, put  EMBEDDINGS_BACKEND=gemini  in the .env file.
"""
import os
import sys

from config import CHROMA_DIR
from database.connection import get_connection

from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

COLLECTION = "travel_knowledge"
CHUNK_SIZE, CHUNK_OVERLAP = 600, 80
MIN_PLACE_TEXT = 80                      # shorter place descriptions are not worth a chunk


def get_embeddings():
    backend = os.getenv("EMBEDDINGS_BACKEND", "huggingface").lower()
    if backend == "gemini":
        from langchain_google_genai import GoogleGenerativeAIEmbeddings
        return GoogleGenerativeAIEmbeddings(model=os.getenv("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001"))
    from langchain_huggingface import HuggingFaceEmbeddings
    return HuggingFaceEmbeddings(model_name=os.getenv("HF_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"))


# ---------------------------------
# 1-2. LOAD AND SPLIT
# ---------------------------------

def load_documents():
    conn = get_connection()
    splitter = RecursiveCharacterTextSplitter(chunk_size=CHUNK_SIZE, chunk_overlap=CHUNK_OVERLAP)
    docs = []
    for city, section, text, source in conn.execute("SELECT city, section, text, source FROM guides"):
        for i, chunk in enumerate(splitter.split_text(text or "")):
            docs.append(Document(page_content=f"{city} - {section}: {chunk}",
                                 metadata={"city": city, "section": section, "kind": "guide",
                                           "source": source or "Wikivoyage", "chunk": i}))
    for city, name, category, description, source in conn.execute(
            "SELECT city, name, category, description, source FROM attractions "
            "WHERE description IS NOT NULL AND length(description) >= ?", (MIN_PLACE_TEXT,)):
        docs.append(Document(page_content=f"{name} ({city}, {category}): {description}",
                             metadata={"city": city, "section": name, "kind": "place",
                                       "source": source or "Wikivoyage", "chunk": 0}))
    try:
        history_rows = conn.execute("SELECT city, name, COALESCE(history, summary), source_url, license FROM place_history "
                                    "WHERE COALESCE(history, summary) IS NOT NULL").fetchall()
    except Exception:                                # table not created yet: run python database/init_db.py
        history_rows = []
    for city, name, text, url, lic in history_rows:
        for i, chunk in enumerate(splitter.split_text(text)):
            docs.append(Document(page_content=f"History of {name} ({city}): {chunk}",
                                 metadata={"city": city, "section": name, "kind": "history",
                                           "source": f"Wikipedia ({lic or 'CC BY-SA'}) {url or ''}".strip(), "chunk": i}))
    conn.close()
    return docs


# ---------------------------------
# 3-4. EMBED AND STORE
# ---------------------------------

def open_store(embeddings=None):
    return Chroma(collection_name=COLLECTION, embedding_function=embeddings or get_embeddings(),
                  persist_directory=str(CHROMA_DIR))


def build_index(embeddings=None):
    """(Re)build the vector database from travel.db. Returns the number of chunks stored."""
    store = open_store(embeddings)
    try:
        store.delete_collection()                    # start clean so old chunks never linger
    except Exception:
        pass
    store = open_store(embeddings)
    docs = load_documents()
    for start in range(0, len(docs), 64):            # in batches
        store.add_documents(docs[start:start + 64])
    return len(docs)


# ---------------------------------
# 5. RETRIEVE
# ---------------------------------

def search_knowledge(query, city=None, k=4, embeddings=None):
    """Return the k most relevant passages for the question (optionally only for one city)."""
    store = open_store(embeddings)
    kwargs = {"filter": {"city": city}} if city else {}
    hits = store.similarity_search_with_score(query, k=k, **kwargs)
    return [{"text": doc.page_content, "city": doc.metadata.get("city"), "section": doc.metadata.get("section"),
             "kind": doc.metadata.get("kind"), "source": doc.metadata.get("source"),
             "distance": round(float(score), 3)} for doc, score in hits]


if __name__ == "__main__":
    if len(sys.argv) > 1:
        for hit in search_knowledge(" ".join(sys.argv[1:])):
            print(f"\n[{hit['city']} / {hit['section']} / {hit['kind']}]  (distance {hit['distance']})\n{hit['text'][:400]}")
    else:
        count = build_index()
        print(f"Indexed {count} chunks into {CHROMA_DIR.name}/")
        print('Try:  python -m agent.rag "best time to visit Jaisalmer"')