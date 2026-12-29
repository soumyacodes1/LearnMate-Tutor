"""Retrieval-Augmented Generation (RAG) service for Ask My Notes.

Chunks uploaded study materials, creates Gemini embeddings, caches them locally
under data/rag_index/, and retrieves the most relevant chunks using pure-Python
cosine similarity. Embeddings are regenerated only when the document content or
embedding configuration changes.
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import re

from services.document_service import DATA_DIR, PROJECT_ROOT, extract_text

ENV_FILE = PROJECT_ROOT / ".env"
RAG_INDEX_DIR = DATA_DIR / "rag_index"

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
DEFAULT_EMBEDDING_MODEL = "gemini-embedding-001"
EMBEDDING_DIMENSIONS = 768
EMBED_BATCH_SIZE = 50

CHUNK_SIZE = 1200
CHUNK_OVERLAP = 200
DEFAULT_TOP_K = 5
MIN_SIMILARITY = 0.35

_SLIDE_HEADER_PATTERN = re.compile(r"(?=^--- Slide \d+ ---$)", re.MULTILINE)


def load_env_variables() -> None:
    """Load environment variables from the project-root .env file if present."""
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    if ENV_FILE.exists():
        load_dotenv(dotenv_path=ENV_FILE, override=False)


def _get_secret_value(key: str) -> str:
    """Safely read a config value from Streamlit secrets when available."""
    try:
        import streamlit as st

        value = st.secrets.get(key)
        if value is not None:
            return str(value).strip()
    except Exception:
        # No secrets.toml locally, or running outside a Streamlit runtime.
        return ""
    return ""


def _get_config_value(key: str, default: str = "") -> str:
    """Read a setting from st.secrets first, then local .env/environment variables."""
    secret_value = _get_secret_value(key)
    if secret_value:
        return secret_value

    load_env_variables()
    env_value = os.getenv(key, "").strip()
    if env_value:
        return env_value

    return default


def get_gemini_api_key() -> str:
    """Return GEMINI_API_KEY from st.secrets or environment variables without exposing it."""
    return _get_config_value("GEMINI_API_KEY")


def is_api_key_configured() -> bool:
    """Check whether a non-empty GEMINI_API_KEY is available."""
    return bool(get_gemini_api_key())


def get_gemini_model() -> str:
    """Return the configured Gemini Flash generation model name."""
    return _get_config_value("GEMINI_MODEL", DEFAULT_GEMINI_MODEL) or DEFAULT_GEMINI_MODEL


def get_embedding_model() -> str:
    """Return the configured Gemini embedding model name."""
    return (
        _get_config_value("GEMINI_EMBEDDING_MODEL", DEFAULT_EMBEDDING_MODEL)
        or DEFAULT_EMBEDDING_MODEL
    )


def get_genai_client():
    """Initialize and return the official Google Gen AI SDK client."""
    api_key = get_gemini_api_key()
    if not api_key:
        raise ValueError(
            "GEMINI_API_KEY is not set. Add it to Streamlit secrets (for cloud deployment) "
            "or to your local `.env` file (copied from `.env.example`), then restart LearnMate."
        )

    try:
        from google import genai
    except ImportError as exc:
        raise RuntimeError(
            "Missing package 'google-genai'. Install updated dependencies with: "
            "pip install -r requirements.txt"
        ) from exc

    return genai.Client(api_key=api_key)


def _split_long_block(text: str, chunk_size: int, chunk_overlap: int) -> list[str]:
    """Split a block longer than chunk_size into overlapping windows."""
    chunks: list[str] = []
    start = 0
    step = max(1, chunk_size - chunk_overlap)
    while start < len(text):
        piece = text[start : start + chunk_size].strip()
        if piece:
            chunks.append(piece)
        if start + chunk_size >= len(text):
            break
        start += step
    return chunks


def _pack_paragraphs(
    text: str, chunk_size: int = CHUNK_SIZE, chunk_overlap: int = CHUNK_OVERLAP
) -> list[str]:
    """Group paragraphs into overlapping chunks close to chunk_size characters."""
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paragraphs:
        return []

    chunks: list[str] = []
    current = ""

    for paragraph in paragraphs:
        if len(paragraph) > chunk_size:
            if current:
                chunks.append(current)
                current = ""
            chunks.extend(_split_long_block(paragraph, chunk_size, chunk_overlap))
            continue

        candidate = f"{current}\n\n{paragraph}" if current else paragraph
        if len(candidate) <= chunk_size:
            current = candidate
        else:
            chunks.append(current)
            overlap_tail = current[-chunk_overlap:].strip() if chunk_overlap > 0 else ""
            combined = f"{overlap_tail}\n\n{paragraph}" if overlap_tail else paragraph
            if len(combined) <= chunk_size:
                current = combined
            else:
                current = paragraph

    if current:
        chunks.append(current)

    return chunks


def chunk_document_text(
    text: str,
    material_name: str,
    chunk_size: int = CHUNK_SIZE,
    chunk_overlap: int = CHUNK_OVERLAP,
) -> list[dict]:
    """Split extracted document text into labeled, overlapping chunks.

    Preserves PPTX slide boundaries (`--- Slide N ---`) when present.
    """
    cleaned = text.strip()
    if not cleaned:
        return []

    raw_sections = _SLIDE_HEADER_PATTERN.split(cleaned)
    sections_with_labels: list[tuple[str, str]] = []

    for section in raw_sections:
        part = section.strip()
        if not part:
            continue
        header_match = re.match(r"^--- (Slide \d+) ---\s*(.*)$", part, re.DOTALL)
        if header_match:
            label = header_match.group(1)
            body = header_match.group(2).strip()
            if body:
                sections_with_labels.append((label, body))
        else:
            sections_with_labels.append(("", part))

    chunks: list[dict] = []
    chunk_index = 0

    for section_label, body in sections_with_labels:
        for piece in _pack_paragraphs(body, chunk_size, chunk_overlap):
            chunks.append(
                {
                    "chunk_index": chunk_index,
                    "chunk_id": f"Chunk {chunk_index + 1}",
                    "material_name": material_name,
                    "section": section_label,
                    "text": piece,
                }
            )
            chunk_index += 1

    return chunks


def _cosine_similarity(vec_a: list[float], vec_b: list[float]) -> float:
    """Compute cosine similarity between two numeric vectors in pure Python."""
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec_a, vec_b))
    norm_a = math.sqrt(sum(a * a for a in vec_a))
    norm_b = math.sqrt(sum(b * b for b in vec_b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot_product / (norm_a * norm_b)


def _index_file_path(material_id: str, content_hash: str) -> Path:
    """Build the local JSON cache path for a material's embeddings."""
    short_hash = (content_hash or "nohash")[:12]
    return RAG_INDEX_DIR / f"{material_id}_{short_hash}.json"


def delete_material_index(material_id: str) -> None:
    """Remove any cached embedding index files belonging to material_id."""
    if not material_id or not RAG_INDEX_DIR.exists():
        return
    for path in RAG_INDEX_DIR.glob(f"{material_id}_*.json"):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            continue


def _load_valid_cache(
    material_id: str, content_hash: str, embedding_model: str
) -> list[dict] | None:
    """Return cached chunk embeddings if they match the current document and config."""
    cache_path = _index_file_path(material_id, content_hash)
    if not cache_path.exists():
        return None
    try:
        payload = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None

    is_valid = (
        isinstance(payload, dict)
        and payload.get("material_id") == material_id
        and payload.get("content_hash") == content_hash
        and payload.get("embedding_model") == embedding_model
        and payload.get("output_dimensionality") == EMBEDDING_DIMENSIONS
        and payload.get("chunk_size") == CHUNK_SIZE
        and payload.get("chunk_overlap") == CHUNK_OVERLAP
        and isinstance(payload.get("chunks"), list)
        and len(payload["chunks"]) > 0
    )
    return payload["chunks"] if is_valid else None


def _save_cache(
    material: dict, embedding_model: str, indexed_chunks: list[dict]
) -> None:
    """Save chunk embeddings to data/rag_index/, replacing older versions."""
    material_id = material["id"]
    content_hash = material.get("content_hash", "")
    RAG_INDEX_DIR.mkdir(parents=True, exist_ok=True)
    delete_material_index(material_id)

    payload = {
        "material_id": material_id,
        "material_name": material["name"],
        "content_hash": content_hash,
        "embedding_model": embedding_model,
        "output_dimensionality": EMBEDDING_DIMENSIONS,
        "chunk_size": CHUNK_SIZE,
        "chunk_overlap": CHUNK_OVERLAP,
        "chunks": indexed_chunks,
    }
    cache_path = _index_file_path(material_id, content_hash)
    cache_path.write_text(
        json.dumps(payload, ensure_ascii=False),
        encoding="utf-8",
    )


def _embed_texts(
    client, texts: list[str], embedding_model: str, task_type: str
) -> list[list[float]]:
    """Generate Gemini embeddings in batches for a list of strings."""
    from google.genai import types

    vectors: list[list[float]] = []
    for start in range(0, len(texts), EMBED_BATCH_SIZE):
        batch = texts[start : start + EMBED_BATCH_SIZE]
        response = client.models.embed_content(
            model=embedding_model,
            contents=batch,
            config=types.EmbedContentConfig(
                task_type=task_type,
                output_dimensionality=EMBEDDING_DIMENSIONS,
            ),
        )
        for embedding in response.embeddings:
            vectors.append(list(embedding.values))

    if len(vectors) != len(texts):
        raise RuntimeError("Embedding count mismatch returned by Gemini API.")
    return vectors


def get_or_build_document_index(material: dict, client) -> tuple[list[dict], bool]:
    """Load cached embeddings for a document, or generate and cache them if changed.

    Returns (indexed_chunks, cache_reused).
    """
    material_id = material["id"]
    content_hash = material.get("content_hash", "")
    embedding_model = get_embedding_model()

    cached_chunks = _load_valid_cache(material_id, content_hash, embedding_model)
    if cached_chunks is not None:
        return cached_chunks, True

    full_text = extract_text(material["file_path"])
    chunks = chunk_document_text(full_text, material_name=material["name"])
    if not chunks:
        raise ValueError(
            f"No readable text could be extracted from '{material['name']}'."
        )

    texts = [chunk["text"] for chunk in chunks]
    vectors = _embed_texts(
        client=client,
        texts=texts,
        embedding_model=embedding_model,
        task_type="RETRIEVAL_DOCUMENT",
    )

    indexed_chunks = []
    for chunk, vector in zip(chunks, vectors):
        indexed_chunk = chunk.copy()
        indexed_chunk["embedding"] = vector
        indexed_chunks.append(indexed_chunk)

    _save_cache(material, embedding_model, indexed_chunks)
    return indexed_chunks, False


def retrieve_relevant_chunks(
    material: dict,
    question: str,
    client,
    top_k: int = DEFAULT_TOP_K,
    min_similarity: float = MIN_SIMILARITY,
) -> tuple[list[dict], bool]:
    """Retrieve the top-K relevant chunks for a question from one document.

    Returns (matching_chunks_in_document_order, cache_reused).
    """
    indexed_chunks, cache_reused = get_or_build_document_index(material, client)
    embedding_model = get_embedding_model()

    query_vector = _embed_texts(
        client=client,
        texts=[question],
        embedding_model=embedding_model,
        task_type="RETRIEVAL_QUERY",
    )[0]

    scored: list[dict] = []
    for chunk in indexed_chunks:
        score = _cosine_similarity(query_vector, chunk.get("embedding", []))
        if score >= min_similarity:
            scored.append(
                {
                    "chunk_index": chunk["chunk_index"],
                    "chunk_id": chunk["chunk_id"],
                    "material_name": chunk.get("material_name", material["name"]),
                    "section": chunk.get("section", ""),
                    "text": chunk["text"],
                    "score": round(score, 4),
                }
            )

    scored.sort(key=lambda item: item["score"], reverse=True)
    top_matches = scored[:top_k]
    # Re-sort chosen excerpts in document order so the model reads smoothly.
    top_matches.sort(key=lambda item: item["chunk_index"])
    return top_matches, cache_reused
