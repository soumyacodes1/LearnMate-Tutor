"""PYQ Preparation service for LearnMate.

Stores Previous Year Question (PYQ) PDFs separately from Study Materials under
data/pyqs/ and data/pyq_metadata.json, extracts questions/marks via Gemini,
deduplicates and clusters repeated questions across DISTINCT papers, calculates
topic frequencies and revision priority purely in Python, and generates answers
grounded strictly in uploaded Study Materials via existing RAG helpers.
"""

from __future__ import annotations

from datetime import datetime
from difflib import SequenceMatcher
import hashlib
import json
import math
from pathlib import Path
import re
import uuid

from services.document_service import (
    DATA_DIR,
    PROJECT_ROOT,
    _compute_sha256,
    _extract_pdf_text,
    _sanitize_filename,
)
from services.rag_service import (
    DEFAULT_TOP_K,
    get_gemini_model,
    get_genai_client,
    retrieve_relevant_chunks,
)
from services.revision_service import _clean_text, _parse_json_response
from services.tutor_service import (
    _describe_language_instruction,
    _format_api_error,
    _format_context_blocks,
    strip_inline_citations,
)

PYQS_DIR = DATA_DIR / "pyqs"
PYQ_METADATA_FILE = DATA_DIR / "pyq_metadata.json"

MAX_PYQ_CHARS = 60000
_SAMPLE_SEGMENT_CHARS = 19500
VALID_QUESTION_TYPES = [
    "Short Answer",
    "Long Answer",
    "MCQ",
    "Numerical",
    "Conceptual",
]
_LEADING_NUMBER_RE = re.compile(
    r"^(?:q(?:uestion)?\s*\d+[a-z]?(?:\s*\([a-z0-9ivx]+\))?|\d+\s*(?:\([a-z0-9ivx]+\))?|[a-z]\))\s*[.):\-–—]\s*",
    flags=re.IGNORECASE,
)
_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "into", "about",
    "what", "which", "when", "where", "how", "why", "are", "was", "were",
    "is", "in", "of", "to", "a", "an", "on", "by", "as", "at", "or", "be",
}
_NOT_FOUND_TEXT = (
    "I could not find enough information for this question in the selected study material. "
    "Try selecting a different uploaded document or checking your notes."
)


def _ensure_pyq_dirs() -> None:
    """Ensure the separate PYQ storage folder exists."""
    PYQS_DIR.mkdir(parents=True, exist_ok=True)


def _resolve_pyq_path(relative_path: str) -> Path | None:
    """Resolve a PYQ file path and verify it stays strictly inside data/pyqs/."""
    if not relative_path:
        return None
    pyqs_root = PYQS_DIR.resolve()
    candidate = (PROJECT_ROOT / relative_path).resolve()
    try:
        candidate.relative_to(pyqs_root)
    except ValueError:
        return None
    if candidate == pyqs_root:
        return None
    return candidate


def load_pyq_papers() -> list[dict]:
    """Load saved PYQ paper records and extracted questions from data/pyq_metadata.json."""
    if not PYQ_METADATA_FILE.exists():
        return []
    try:
        raw_text = PYQ_METADATA_FILE.read_text(encoding="utf-8").strip()
        if not raw_text:
            return []
        data = json.loads(raw_text)
        return data if isinstance(data, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def save_pyq_papers(papers: list[dict]) -> None:
    """Persist PYQ paper metadata and extracted questions."""
    _ensure_pyq_dirs()
    PYQ_METADATA_FILE.write_text(
        json.dumps(papers, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def get_all_saved_questions(papers: list[dict] | None = None) -> list[dict]:
    """Flatten all saved questions across papers with parent paper metadata."""
    source_papers = papers if papers is not None else load_pyq_papers()
    flattened: list[dict] = []
    for paper in source_papers:
        for question in paper.get("questions", []):
            item = question.copy()
            item["paper_id"] = paper.get("id", "")
            item["paper_name"] = paper.get("name", "")
            item["subject"] = paper.get("subject", "General")
            item["year"] = str(paper.get("year", "Unknown"))
            flattened.append(item)
    return flattened


def normalize_question_text(text: str) -> str:
    """Normalize a question string for duplicate and similarity matching."""
    cleaned = strip_inline_citations(text or "").strip()
    cleaned = _LEADING_NUMBER_RE.sub("", cleaned)
    cleaned = cleaned.lower()
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned.strip()


def _parse_optional_marks(value: object) -> int | None:
    """Parse marks into a positive integer when present; return None if unspecified."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        fval = float(value)
        if math.isnan(fval) or math.isinf(fval):
            return None
        parsed = int(round(fval))
        return parsed if parsed > 0 else None
    text = str(value).strip()
    if not text or text.lower() == "nan":
        return None
    match = re.search(r"\d+", text)
    if not match:
        return None
    parsed = int(match.group(0))
    return parsed if parsed > 0 else None


def _safe_editor_text(value: object) -> str:
    """Convert a data_editor cell value safely, turning None/NaN into empty string."""
    if value is None:
        return ""
    if isinstance(value, float) and math.isnan(value):
        return ""
    text = str(value).strip()
    return "" if text.lower() == "nan" else _clean_text(text)


def _prepare_pyq_text(raw_text: str) -> tuple[str, bool, int]:
    """Sample evenly if an extracted question paper exceeds MAX_PYQ_CHARS."""
    total_chars = len(raw_text)
    if total_chars <= MAX_PYQ_CHARS:
        return raw_text, False, total_chars

    start_part = raw_text[:_SAMPLE_SEGMENT_CHARS].rstrip()
    mid_center = total_chars // 2
    mid_start = max(_SAMPLE_SEGMENT_CHARS, mid_center - (_SAMPLE_SEGMENT_CHARS // 2))
    mid_part = raw_text[mid_start : mid_start + _SAMPLE_SEGMENT_CHARS].strip()
    end_part = raw_text[total_chars - _SAMPLE_SEGMENT_CHARS :].lstrip()
    sampled = (
        f"{start_part}\n\n[... middle section omitted for length ...]\n\n"
        f"{mid_part}\n\n[... middle section omitted for length ...]\n\n{end_part}"
    )
    return sampled, True, total_chars


def _normalize_extracted_questions(raw_questions: object) -> list[dict]:
    """Clean, tag provenance, and deduplicate questions extracted from one paper."""
    if not isinstance(raw_questions, list):
        return []

    seen_normalized: set[str] = set()
    cleaned_list: list[dict] = []

    for entry in raw_questions:
        if not isinstance(entry, dict):
            continue
        question_text = _clean_text(entry.get("question"))
        question_text = _LEADING_NUMBER_RE.sub("", question_text).strip()
        if not question_text:
            continue

        norm = normalize_question_text(question_text)
        if not norm or norm in seen_normalized:
            continue
        seen_normalized.add(norm)

        marks = _parse_optional_marks(entry.get("marks"))
        raw_type = _clean_text(entry.get("type") or entry.get("question_type"))
        question_type = raw_type if raw_type in VALID_QUESTION_TYPES else "Short Answer"
        topic = _clean_text(entry.get("topic")) or "General"
        section = _clean_text(entry.get("section"))

        cleaned_list.append(
            {
                "id": f"draft_{len(cleaned_list) + 1}",
                "question": question_text,
                "normalized_text": norm,
                "marks": marks,
                "marks_source": "extracted" if marks is not None else "not_specified",
                "question_type": question_type,
                "topic": topic,
                "topic_source": "ai_inferred",
                "question_source": "extracted",
                "section": section,
                "include": True,
            }
        )

    return cleaned_list


def extract_pyq_draft(
    filename: str,
    file_bytes: bytes,
    subject: str,
    year: str,
) -> dict:
    """Validate a PYQ PDF and extract editable questions + metadata before saving."""
    original_name = Path(filename).name.strip()
    ext = Path(original_name).suffix.lower().lstrip(".")

    if ext != "pdf":
        return {
            "status": "error",
            "draft": None,
            "message": f"'{original_name}' is not a PDF. Only `.pdf` question papers are supported right now.",
        }

    if not file_bytes:
        return {
            "status": "warning",
            "draft": None,
            "message": f"'{original_name}' is empty (0 bytes) and was skipped.",
        }

    existing_papers = load_pyq_papers()
    content_hash = _compute_sha256(file_bytes)
    for paper in existing_papers:
        if paper.get("name", "").lower() == original_name.lower():
            return {
                "status": "warning",
                "draft": None,
                "message": f"A question paper named '{original_name}' is already saved in PYQ Library.",
            }
        if paper.get("content_hash") == content_hash:
            return {
                "status": "warning",
                "draft": None,
                "message": (
                    f"Duplicate content detected: '{original_name}' matches already saved "
                    f"'{paper.get('name', 'another paper')}'."
                ),
            }

    try:
        raw_text = _extract_pdf_text(file_bytes).strip()
    except RuntimeError as exc:
        return {"status": "error", "draft": None, "message": str(exc)}
    except Exception as exc:
        return {
            "status": "error",
            "draft": None,
            "message": f"Could not read '{original_name}'. It may be corrupted or encrypted. ({exc})",
        }

    if not raw_text:
        return {
            "status": "warning",
            "draft": None,
            "message": (
                f"'{original_name}' appears to be a scanned or image-only PDF with no readable text. "
                "Scanned PDFs are not supported yet (OCR will be added later)."
            ),
        }

    prepared_text, was_truncated, source_chars = _prepare_pyq_text(raw_text)
    model_name = get_gemini_model()

    try:
        client = get_genai_client()
        from google.genai import types

        system_instruction = (
            "You are LearnMate, an accurate academic exam-paper parser.\n"
            "Rules:\n"
            "1. Extract ONLY actual exam questions printed in the question paper text.\n"
            "2. Do NOT include general instructions, college headers, roll-number boxes, or page numbers.\n"
            "3. Copy question text faithfully (omit leading numbering like 'Q1.' or '1(a)').\n"
            "4. Set `marks` ONLY if explicitly stated for that question; otherwise set `marks` to null.\n"
            "5. Infer a concise 2-5 word `topic` label for each question (for topic grouping).\n"
            "6. Do NOT invent answers or questions absent from the paper.\n"
            "7. Return valid JSON ONLY matching the requested schema."
        )
        prompt = (
            f"Question Paper Filename: {original_name}\n"
            f"Subject: {subject} | Year: {year}\n\n"
            f"Extracted Paper Text:\n{prepared_text}\n\n"
            "---\n\n"
            "Return a JSON object with this exact schema:\n"
            "{\n"
            '  "questions": [\n'
            "    {\n"
            '      "section": "Q1(a) or empty string",\n'
            '      "question": "Cleaned question text",\n'
            '      "marks": 5,\n'
            '      "type": "Short Answer | Long Answer | MCQ | Numerical | Conceptual",\n'
            '      "topic": "Short inferred topic label"\n'
            "    }\n"
            "  ]\n"
            "}\n"
            "Use `null` for `marks` when marks are not explicitly shown."
        )
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
            ),
        )
        parsed = _parse_json_response(response.text or "")
        extracted_questions = _normalize_extracted_questions(parsed.get("questions", []))
    except (ValueError, RuntimeError) as exc:
        return {"status": "error", "draft": None, "message": str(exc)}
    except Exception as exc:
        return {"status": "error", "draft": None, "message": _format_api_error(exc)}

    if not extracted_questions:
        return {
            "status": "warning",
            "draft": None,
            "message": f"No exam questions could be identified inside '{original_name}'.",
        }

    draft_id = uuid.uuid4().hex[:12]
    draft = {
        "draft_id": draft_id,
        "name": original_name,
        "subject": subject,
        "year": str(year),
        "file_bytes": file_bytes,
        "size_kb": max(1, round(len(file_bytes) / 1024)),
        "content_hash": content_hash,
        "was_truncated": was_truncated,
        "source_chars": source_chars,
        "questions": extracted_questions,
    }
    return {
        "status": "success",
        "draft": draft,
        "message": (
            f"Extracted {len(extracted_questions)} question(s) from '{original_name}'. "
            "Review or edit before saving."
        ),
    }


def _finalize_question_records(
    paper_id: str,
    edited_rows: list[dict],
    original_rows: list[dict] | None = None,
) -> list[dict]:
    """Validate, track confirmed/edited provenance, and deduplicate saved questions."""
    orig_by_id = {
        row["id"]: row for row in (original_rows or []) if isinstance(row, dict) and row.get("id")
    }
    seen_normalized: set[str] = set()
    finalized: list[dict] = []

    for idx, row in enumerate(edited_rows, start=1):
        if row.get("include") is False:
            continue
        question_text = _safe_editor_text(row.get("question"))
        question_text = _LEADING_NUMBER_RE.sub("", question_text).strip()
        if not question_text:
            continue

        norm = normalize_question_text(question_text)
        if not norm or norm in seen_normalized:
            continue
        seen_normalized.add(norm)

        marks = _parse_optional_marks(row.get("marks"))
        topic = _safe_editor_text(row.get("topic")) or "General"
        q_type = _safe_editor_text(row.get("question_type"))
        if q_type not in VALID_QUESTION_TYPES:
            q_type = "Short Answer"
        section = _safe_editor_text(row.get("section"))

        existing_id = row.get("id") or ""
        orig = orig_by_id.get(existing_id)

        if orig is not None:
            q_source = (
                "user_edited"
                if question_text != orig.get("question", "")
                else orig.get("question_source", "extracted")
            )
            t_source = (
                "user_edited"
                if topic != orig.get("topic", "")
                else orig.get("topic_source", "ai_inferred")
            )
            if marks != orig.get("marks"):
                m_source = "user_edited" if marks is not None else "not_specified"
            else:
                m_source = orig.get("marks_source", "extracted" if marks is not None else "not_specified")
        else:
            q_source = row.get("question_source", "extracted")
            t_source = row.get("topic_source", "ai_inferred")
            m_source = (
                "not_specified"
                if marks is None
                else row.get("marks_source", "extracted")
            )

        q_id = (
            f"{paper_id}_q{idx}"
            if (not existing_id or existing_id.startswith("draft_"))
            else existing_id
        )
        finalized.append(
            {
                "id": q_id,
                "section": section,
                "question": question_text,
                "normalized_text": norm,
                "marks": marks,
                "marks_source": m_source,
                "question_type": q_type,
                "topic": topic,
                "topic_source": t_source,
                "question_source": q_source,
            }
        )

    return finalized


def save_pyq_draft(
    draft: dict,
    edited_rows: list[dict],
    subject: str | None = None,
    year: str | None = None,
) -> tuple[str, str, dict | None]:
    """Save a reviewed PYQ draft PDF into data/pyqs/ and metadata JSON."""
    final_subject = (subject or draft.get("subject") or "General").strip() or "General"
    final_year = str(year or draft.get("year") or "Unknown").strip() or "Unknown"
    original_name = draft["name"]
    file_bytes = draft["file_bytes"]
    content_hash = draft["content_hash"]

    papers = load_pyq_papers()
    for paper in papers:
        if paper.get("name", "").lower() == original_name.lower():
            return ("warning", f"'{original_name}' is already saved in PYQ Library.", None)
        if paper.get("content_hash") == content_hash:
            return ("warning", f"Duplicate content: '{original_name}' is already saved.", None)

    paper_id = draft.get("draft_id") or uuid.uuid4().hex[:12]
    questions = _finalize_question_records(paper_id, edited_rows, original_rows=draft.get("questions", []))
    if not questions:
        return ("warning", "Keep at least one valid question before saving this paper.", None)

    _ensure_pyq_dirs()
    stored_filename = f"{paper_id}_{_sanitize_filename(original_name)}"
    stored_path = PYQS_DIR / stored_filename
    relative_path = stored_path.relative_to(PROJECT_ROOT).as_posix()

    try:
        stored_path.write_bytes(file_bytes)
    except OSError as exc:
        return ("error", f"Failed to save '{original_name}': {exc}", None)

    record = {
        "id": paper_id,
        "name": original_name,
        "stored_name": stored_filename,
        "subject": final_subject,
        "year": final_year,
        "size_kb": max(1, round(len(file_bytes) / 1024)),
        "upload_date": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "file_path": relative_path,
        "content_hash": content_hash,
        "was_truncated": bool(draft.get("was_truncated", False)),
        "source_chars": int(draft.get("source_chars", 0)),
        "questions": questions,
    }

    papers.insert(0, record)
    try:
        save_pyq_papers(papers)
    except OSError as exc:
        stored_path.unlink(missing_ok=True)
        return ("error", f"Failed to save PYQ metadata: {exc}", None)

    return ("success", f"Saved '{original_name}' with {len(questions)} question(s).", record)


def update_paper_questions(
    paper_id: str,
    edited_rows: list[dict],
    subject: str | None = None,
    year: str | None = None,
) -> tuple[str, str]:
    """Update saved questions, topics, marks, or paper metadata for an existing PYQ."""
    papers = load_pyq_papers()
    target = next((p for p in papers if p.get("id") == paper_id), None)
    if target is None:
        return ("warning", "That question paper could not be found.")

    updated_questions = _finalize_question_records(
        paper_id, edited_rows, original_rows=target.get("questions", [])
    )
    if not updated_questions:
        return ("warning", "Keep at least one valid question when updating a paper.")

    target["questions"] = updated_questions
    if subject:
        target["subject"] = subject.strip() or target.get("subject", "General")
    if year:
        target["year"] = str(year).strip() or target.get("year", "Unknown")

    try:
        save_pyq_papers(papers)
    except OSError as exc:
        return ("error", f"Could not save updated questions: {exc}")

    return ("success", f"Updated '{target['name']}' ({len(updated_questions)} question(s)).")


def delete_pyq_paper(paper_id: str) -> tuple[str, str]:
    """Safely delete a PYQ paper file inside data/pyqs/ and its metadata record.

    Never touches Study Materials under data/uploads/ or data/materials_metadata.json.
    """
    papers = load_pyq_papers()
    target = next((p for p in papers if p.get("id") == paper_id), None)
    if target is None:
        return ("warning", "That question paper could not be found.")

    file_path = _resolve_pyq_path(target.get("file_path", ""))
    if file_path is None:
        return ("error", "Refused to delete: stored path is outside data/pyqs/.")

    file_missing = False
    if file_path.exists():
        try:
            file_path.unlink()
        except OSError as exc:
            return ("error", f"Could not delete PYQ file '{target.get('name')}': {exc}")
    else:
        file_missing = True

    remaining = [p for p in papers if p.get("id") != paper_id]
    try:
        save_pyq_papers(remaining)
    except OSError as exc:
        return ("error", f"Could not update PYQ metadata: {exc}")

    if file_missing:
        return ("warning", f"Removed '{target.get('name')}' from PYQ metadata (file was already missing).")
    return ("success", f"Deleted PYQ paper '{target.get('name')}' (Study Materials untouched).")


def make_analysis_cache_key(questions: list[dict]) -> str:
    """Create a deterministic cache key sensitive to edits in questions, topics, or marks."""
    signature_items = sorted(
        (
            q.get("id", ""),
            q.get("paper_id", ""),
            q.get("normalized_text", ""),
            q.get("topic", ""),
            str(q.get("marks")),
            q.get("year", ""),
        )
        for q in questions
    )
    raw = json.dumps(signature_items, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def _token_set(norm_text: str) -> set[str]:
    """Return meaningful lowercase tokens for simple overlap similarity."""
    return {tok for tok in norm_text.split() if len(tok) > 2 and tok not in _STOPWORDS}


def _are_questions_similar(norm_a: str, norm_b: str, threshold: float = 0.58) -> bool:
    """Determine if two normalized questions are likely the same/rephrased."""
    if not norm_a or not norm_b:
        return False
    if norm_a == norm_b:
        return True
    seq_ratio = SequenceMatcher(None, norm_a, norm_b).ratio()
    if seq_ratio >= 0.72:
        return True
    tokens_a = _token_set(norm_a)
    tokens_b = _token_set(norm_b)
    if not tokens_a or not tokens_b:
        return False
    shared = len(tokens_a & tokens_b)
    jaccard = shared / len(tokens_a | tokens_b)
    if min(len(tokens_a), len(tokens_b)) >= 2 and (shared / min(len(tokens_a), len(tokens_b))) >= 0.66:
        return True
    return (0.5 * seq_ratio + 0.5 * jaccard) >= threshold


def _fallback_cluster_questions(questions: list[dict]) -> list[dict]:
    """Pure-Python deterministic clustering using SequenceMatcher and token overlap."""
    groups: list[list[dict]] = []
    for q in questions:
        norm = q.get("normalized_text") or normalize_question_text(q.get("question", ""))
        placed = False
        for group in groups:
            rep = group[0]
            rep_norm = rep.get("normalized_text") or normalize_question_text(rep.get("question", ""))
            if _are_questions_similar(norm, rep_norm):
                group.append(q)
                placed = True
                break
        if not placed:
            groups.append([q])

    return [
        {
            "canonical_question": group[0]["question"],
            "topic": group[0].get("topic", "General"),
            "topic_source": group[0].get("topic_source", "ai_inferred"),
            "member_ids": [item["id"] for item in group],
        }
        for group in groups
    ]


def compute_analysis_metrics(
    questions: list[dict],
    raw_clusters: list[dict],
    topic_aliases: dict[str, str] | None = None,
) -> dict:
    """Validate clusters (no double-counting!) and compute distinct-paper stats in Python."""
    by_id = {q["id"]: q for q in questions}
    assigned_ids: set[str] = set()
    validated_clusters: list[dict] = []

    alias_map = {
        k.strip().lower(): _clean_text(v)
        for k, v in (topic_aliases or {}).items()
        if isinstance(k, str) and isinstance(v, str) and _clean_text(v)
    }

    def resolve_topic(q: dict, suggested_topic: str = "") -> tuple[str, str]:
        # User-confirmed/edited topics ALWAYS take precedence over AI-inferred merges.
        if q.get("topic_source") == "user_edited":
            return q.get("topic", "General"), "user_edited"
        base_topic = suggested_topic or q.get("topic", "General")
        merged = alias_map.get(base_topic.strip().lower(), base_topic)
        return merged or "General", "ai_inferred"

    for entry in raw_clusters:
        member_ids = []
        for qid in entry.get("member_ids", []):
            if qid in by_id and qid not in assigned_ids:
                assigned_ids.add(qid)
                member_ids.append(qid)
        if not member_ids:
            continue

        members = [by_id[qid] for qid in member_ids]
        distinct_papers = sorted({m["paper_id"] for m in members if m.get("paper_id")})
        years_seen = sorted({str(m.get("year", "Unknown")) for m in members}, reverse=True)
        paper_names = sorted({m.get("paper_name", "") for m in members if m.get("paper_name")})

        # Sum marks counting at most one maximum mark entry per distinct paper.
        marks_per_paper: dict[str, int] = {}
        for m in members:
            if m.get("marks") is not None:
                pid = m.get("paper_id", m["id"])
                marks_per_paper[pid] = max(marks_per_paper.get(pid, 0), int(m["marks"]))
        total_marks = sum(marks_per_paper.values()) if marks_per_paper else None

        user_edited_member = next((m for m in members if m.get("topic_source") == "user_edited"), None)
        if user_edited_member:
            cluster_topic, cluster_topic_source = user_edited_member["topic"], "user_edited"
        else:
            suggested = _clean_text(entry.get("topic"))
            cluster_topic, cluster_topic_source = resolve_topic(members[0], suggested)

        validated_clusters.append(
            {
                "canonical_question": _clean_text(entry.get("canonical_question")) or members[0]["question"],
                "topic": cluster_topic,
                "topic_source": cluster_topic_source,
                "members": members,
                "question_count": len(members),
                "paper_count": len(distinct_papers),
                "is_repeated": len(distinct_papers) >= 2,
                "years_seen": years_seen,
                "paper_names": paper_names,
                "total_marks": total_marks,
                "representative_id": members[0]["id"],
            }
        )

    # Ensure every unassigned question remains represented once.
    for q in questions:
        if q["id"] in assigned_ids:
            continue
        assigned_ids.add(q["id"])
        cluster_topic, cluster_topic_source = resolve_topic(q)
        validated_clusters.append(
            {
                "canonical_question": q["question"],
                "topic": cluster_topic,
                "topic_source": cluster_topic_source,
                "members": [q],
                "question_count": 1,
                "paper_count": 1 if q.get("paper_id") else 0,
                "is_repeated": False,
                "years_seen": [str(q.get("year", "Unknown"))],
                "paper_names": [q.get("paper_name", "")] if q.get("paper_name") else [],
                "total_marks": q.get("marks"),
                "representative_id": q["id"],
            }
        )

    repeated_clusters = [c for c in validated_clusters if c["is_repeated"]]
    repeated_clusters.sort(
        key=lambda c: (c["paper_count"], c["total_marks"] or 0, c["question_count"]),
        reverse=True,
    )

    # Topic-wise frequency using DISTINCT papers (and tracking question counts separately).
    topic_buckets: dict[str, dict] = {}
    for cluster in validated_clusters:
        topic_name = cluster["topic"]
        bucket = topic_buckets.setdefault(
            topic_name,
            {
                "topic": topic_name,
                "paper_ids": set(),
                "question_ids": set(),
                "years": set(),
                "total_marks": 0,
                "has_marks": False,
                "has_user_topic": False,
                "repeated_clusters": 0,
            },
        )
        if cluster["topic_source"] == "user_edited":
            bucket["has_user_topic"] = True
        if cluster["is_repeated"]:
            bucket["repeated_clusters"] += 1
        for m in cluster["members"]:
            bucket["paper_ids"].add(m["paper_id"])
            bucket["question_ids"].add(m["id"])
            bucket["years"].add(str(m.get("year", "Unknown")))
            if m.get("marks") is not None:
                bucket["total_marks"] += int(m["marks"])
                bucket["has_marks"] = True

    total_papers = len({q["paper_id"] for q in questions if q.get("paper_id")})
    topic_stats: list[dict] = []
    for bucket in topic_buckets.values():
        distinct_paper_count = len(bucket["paper_ids"])
        q_count = len(bucket["question_ids"])
        marks_sum = bucket["total_marks"] if bucket["has_marks"] else None
        priority_score = (
            (distinct_paper_count * 10)
            + (bucket["repeated_clusters"] * 5)
            + q_count
            + ((marks_sum or 0) * 0.25)
        )
        if total_papers >= 2 and (distinct_paper_count >= 2 or bucket["repeated_clusters"] >= 1):
            priority = "High"
        elif q_count >= 2 or (marks_sum or 0) >= 10:
            priority = "Medium"
        else:
            priority = "Low"

        topic_stats.append(
            {
                "topic": bucket["topic"],
                "topic_source": "user_edited" if bucket["has_user_topic"] else "ai_inferred",
                "paper_count": distinct_paper_count,
                "question_count": q_count,
                "repeated_clusters": bucket["repeated_clusters"],
                "total_marks": marks_sum,
                "years": sorted(bucket["years"], reverse=True),
                "priority": priority,
                "priority_score": round(priority_score, 2),
            }
        )

    topic_stats.sort(
        key=lambda t: (t["priority_score"], t["paper_count"], t["question_count"]),
        reverse=True,
    )

    return {
        "total_papers": total_papers,
        "total_questions": len(questions),
        "unique_clusters": len(validated_clusters),
        "repeated_count": len(repeated_clusters),
        "clusters": validated_clusters,
        "repeated_clusters": repeated_clusters,
        "topic_stats": topic_stats,
    }


def analyze_pyq_patterns(questions: list[dict]) -> dict:
    """Cluster repeated/similar questions across papers and compute frequency & priority."""
    if not questions:
        return {
            "status": "warning",
            "data": None,
            "message": "No questions available to analyze.",
            "used_fallback": False,
        }

    compact_items = [
        {
            "id": q["id"],
            "paper_id": q.get("paper_id", ""),
            "topic": q.get("topic", "General"),
            "topic_source": q.get("topic_source", "ai_inferred"),
            "question": q.get("question", ""),
        }
        for q in questions
    ]

    try:
        client = get_genai_client()
        model_name = get_gemini_model()
        from google.genai import types

        system_instruction = (
            "You are LearnMate, an exam-pattern analyst.\n"
            "Rules:\n"
            "1. Group semantically similar or rephrased questions into clusters.\n"
            "2. Assign every question ID to AT MOST ONE cluster (no duplicates).\n"
            "3. Suggest topic aliases to merge synonymous AI-inferred topics "
            "(for example, 'Supervised ML' -> 'Supervised Learning').\n"
            "4. Do NOT invent new question IDs or alter facts.\n"
            "5. Return valid JSON ONLY matching the requested schema."
        )
        prompt = (
            f"Questions JSON:\n{json.dumps(compact_items, ensure_ascii=False)}\n\n"
            "Return a JSON object with this exact schema:\n"
            "{\n"
            '  "clusters": [\n'
            '    {"canonical_question": "Clean representative phrasing", "topic": "Unified topic", "member_ids": ["id1", "id2"]}\n'
            "  ],\n"
            '  "topic_aliases": {"variant topic": "Unified topic"}\n'
            "}"
        )
        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
            ),
        )
        parsed = _parse_json_response(response.text or "")
        raw_clusters = parsed.get("clusters", []) if isinstance(parsed.get("clusters"), list) else []
        aliases = parsed.get("topic_aliases", {}) if isinstance(parsed.get("topic_aliases"), dict) else {}
        metrics = compute_analysis_metrics(questions, raw_clusters, aliases)
        return {
            "status": "success",
            "data": metrics,
            "message": "Pattern analysis complete.",
            "used_fallback": False,
        }
    except Exception:
        fallback_clusters = _fallback_cluster_questions(questions)
        metrics = compute_analysis_metrics(questions, fallback_clusters, {})
        return {
            "status": "warning",
            "data": metrics,
            "message": (
                "AI semantic analysis was unavailable; used deterministic text-similarity "
                "grouping instead. All distinct-paper counts are exact."
            ),
            "used_fallback": True,
        }


def generate_pyq_answer(
    question_text: str,
    material: dict,
    marks: int | None = None,
    language: str = "English",
    top_k: int = DEFAULT_TOP_K,
) -> dict:
    """Generate a PYQ answer grounded strictly in the selected uploaded Study Material."""
    model_name = get_gemini_model()

    try:
        client = get_genai_client()
        sources, cache_reused = retrieve_relevant_chunks(
            material=material,
            question=question_text,
            client=client,
            top_k=top_k,
        )
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        return {
            "status": "error",
            "answer": str(exc),
            "sources": [],
            "cache_reused": False,
            "model": model_name,
        }
    except Exception as exc:
        return {
            "status": "error",
            "answer": _format_api_error(exc),
            "sources": [],
            "cache_reused": False,
            "model": model_name,
        }

    if not sources:
        return {
            "status": "warning",
            "answer": _NOT_FOUND_TEXT,
            "sources": [],
            "cache_reused": cache_reused,
            "model": model_name,
        }

    context_text = _format_context_blocks(sources)
    language_rule = _describe_language_instruction(language)
    marks_guidance = (
        f"Target depth suitable for a {marks}-mark exam answer."
        if marks is not None
        else "Provide a clear, exam-ready answer proportional to the question."
    )

    system_instruction = (
        "You are LearnMate, a careful exam-preparation assistant.\n"
        f"Language: {language_rule}\n"
        f"{marks_guidance}\n"
        "Strict grounding rules:\n"
        "1. Answer ONLY using the provided Study Material Excerpts.\n"
        "2. Do NOT use outside knowledge or invent definitions, formulas, or examples.\n"
        f'3. If the excerpts do not contain enough information, respond strictly with:\n   "{_NOT_FOUND_TEXT}"\n'
        "4. Do NOT include any inline chunk, slide, or source citation labels (such as "
        "[Chunk 1] or [Slide 2]) in your answer."
    )

    prompt = (
        f"Selected Study Material: {material.get('name', 'Study Material')}\n\n"
        f"Study Material Excerpts:\n{context_text}\n\n"
        "---\n\n"
        f"Previous Year Exam Question: {question_text}"
    )

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
            ),
        )
        answer_text = strip_inline_citations((response.text or "").strip()) or _NOT_FOUND_TEXT
    except Exception as exc:
        return {
            "status": "error",
            "answer": _format_api_error(exc),
            "sources": sources,
            "cache_reused": cache_reused,
            "model": model_name,
        }

    return {
        "status": "success",
        "answer": answer_text,
        "sources": sources,
        "cache_reused": cache_reused,
        "model": model_name,
    }
