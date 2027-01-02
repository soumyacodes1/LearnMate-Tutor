"""AI-powered Quick Revision service grounded in uploaded study materials.

Reuses LearnMate's existing document extraction, Gemini configuration,
citation stripping, and safe error-handling helpers.
"""

from __future__ import annotations

import json
import re

from services.document_service import extract_text
from services.rag_service import get_gemini_model, get_genai_client
from services.tutor_service import (
    _describe_language_instruction,
    _format_api_error,
    strip_inline_citations,
)

MAX_SOURCE_CHARS = 60000
_SAMPLE_SEGMENT_CHARS = 19500


def make_revision_cache_key(
    material: dict,
    section: str,
    language: str = "English",
    count: int | None = None,
) -> str:
    """Build a cache key tied to document ID, content hash, section, and options."""
    material_id = material.get("id", "unknown")
    content_hash = (material.get("content_hash") or "nohash")[:12]
    count_part = f"|{count}" if count is not None else ""
    return f"{material_id}|{content_hash}|{section}|{language}{count_part}"


def _prepare_document_text(material: dict) -> tuple[str, bool, int]:
    """Extract document text and sample evenly if it exceeds MAX_SOURCE_CHARS.

    Returns (prepared_text, was_truncated, original_char_count).
    """
    file_path = material.get("file_path", "")
    full_text = extract_text(file_path).strip()
    if not full_text:
        raise ValueError(
            f"No readable text could be extracted from '{material.get('name', 'this file')}'."
        )

    total_chars = len(full_text)
    if total_chars <= MAX_SOURCE_CHARS:
        return full_text, False, total_chars

    # Sample evenly across start, middle, and end so the whole document is represented.
    start_part = full_text[:_SAMPLE_SEGMENT_CHARS].rstrip()
    mid_center = total_chars // 2
    mid_start = max(_SAMPLE_SEGMENT_CHARS, mid_center - (_SAMPLE_SEGMENT_CHARS // 2))
    mid_part = full_text[mid_start : mid_start + _SAMPLE_SEGMENT_CHARS].strip()
    end_part = full_text[total_chars - _SAMPLE_SEGMENT_CHARS :].lstrip()

    sampled = (
        f"{start_part}\n\n"
        "[... intermediate section omitted for length ...]\n\n"
        f"{mid_part}\n\n"
        "[... intermediate section omitted for length ...]\n\n"
        f"{end_part}"
    )
    return sampled, True, total_chars


def _parse_json_response(raw_text: str) -> dict:
    """Parse a JSON object returned by Gemini, tolerating Markdown code fences."""
    cleaned = (raw_text or "").strip()
    if not cleaned:
        raise ValueError("The model returned an empty response.")

    # Strip optional ```json ... ``` fences.
    fence_match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", cleaned, flags=re.DOTALL | re.IGNORECASE)
    if fence_match:
        cleaned = fence_match.group(1).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError:
        # Try locating the outermost JSON object inside surrounding text.
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end <= start:
            raise ValueError("Could not parse structured JSON from the model response.")
        parsed = json.loads(cleaned[start : end + 1])

    if not isinstance(parsed, dict):
        raise ValueError("Expected a JSON object from the model response.")
    return parsed


def _clean_text(value: object) -> str:
    """Convert a parsed field to a clean string without inline chunk/slide citations."""
    if value is None:
        return ""
    return strip_inline_citations(str(value).strip())


def _clean_string_list(value: object) -> list[str]:
    """Normalize a JSON array into a list of non-empty cleaned strings."""
    if not isinstance(value, list):
        return []
    items = [_clean_text(entry) for entry in value]
    return [item for item in items if item]


def _normalize_revision_notes(data: dict) -> dict:
    """Validate and normalize structured Smart Revision Notes."""
    sections = []
    raw_sections = data.get("sections", [])
    if isinstance(raw_sections, list):
        for entry in raw_sections:
            if not isinstance(entry, dict):
                continue
            heading = _clean_text(entry.get("heading"))
            bullets = _clean_string_list(entry.get("bullets"))
            if heading or bullets:
                sections.append(
                    {
                        "heading": heading or "Key Points",
                        "bullets": bullets,
                    }
                )

    return {
        "overview": _clean_text(data.get("overview")),
        "sections": sections,
        "key_takeaways": _clean_string_list(data.get("key_takeaways")),
    }


def _normalize_flashcards(data: dict) -> dict:
    """Validate and normalize generated flashcards."""
    cards = []
    raw_cards = data.get("flashcards", [])
    if isinstance(raw_cards, list):
        for entry in raw_cards:
            if not isinstance(entry, dict):
                continue
            front = _clean_text(entry.get("front"))
            back = _clean_text(entry.get("back"))
            if front and back:
                cards.append({"front": front, "back": back})
    return {"flashcards": cards}


def _normalize_exam_questions(data: dict) -> dict:
    """Validate and normalize generated exam questions with answers."""
    questions = []
    raw_questions = data.get("questions", [])
    if isinstance(raw_questions, list):
        for entry in raw_questions:
            if not isinstance(entry, dict):
                continue
            question_text = _clean_text(entry.get("question"))
            answer_text = _clean_text(entry.get("answer"))
            if question_text and answer_text:
                questions.append(
                    {
                        "question": question_text,
                        "answer": answer_text,
                        "question_type": _clean_text(entry.get("type")) or "Conceptual",
                        "marks": _clean_text(entry.get("marks")) or "—",
                    }
                )
    return {"questions": questions}


def _normalize_formulas_and_definitions(data: dict) -> dict:
    """Validate and normalize formulas and key definitions."""
    formulas = []
    raw_formulas = data.get("formulas", [])
    if isinstance(raw_formulas, list):
        for entry in raw_formulas:
            if not isinstance(entry, dict):
                continue
            name = _clean_text(entry.get("name"))
            expression = _clean_text(entry.get("expression"))
            if name or expression:
                formulas.append(
                    {
                        "name": name or "Formula",
                        "expression": expression,
                        "meaning": _clean_text(entry.get("meaning")),
                    }
                )

    definitions = []
    raw_definitions = data.get("definitions", [])
    if isinstance(raw_definitions, list):
        for entry in raw_definitions:
            if not isinstance(entry, dict):
                continue
            term = _clean_text(entry.get("term"))
            definition = _clean_text(entry.get("definition"))
            if term and definition:
                definitions.append({"term": term, "definition": definition})

    return {"formulas": formulas, "definitions": definitions}


def _run_structured_generation(
    material: dict,
    system_instruction: str,
    task_prompt: str,
    normalizer,
) -> dict:
    """Shared Gemini JSON generation pipeline with safe error handling."""
    model_name = get_gemini_model()

    try:
        client = get_genai_client()
        source_text, was_truncated, source_chars = _prepare_document_text(material)
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        return {
            "status": "error",
            "data": None,
            "message": str(exc),
            "was_truncated": False,
            "source_chars": 0,
            "model": model_name,
        }
    except Exception as exc:
        return {
            "status": "error",
            "data": None,
            "message": _format_api_error(exc),
            "was_truncated": False,
            "source_chars": 0,
            "model": model_name,
        }

    full_prompt = (
        f"Study Material Title: {material.get('name', 'Uploaded Document')}\n\n"
        f"Study Material Content:\n{source_text}\n\n"
        "---\n\n"
        f"Task:\n{task_prompt}"
    )

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=model_name,
            contents=full_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
            ),
        )
        parsed = _parse_json_response(response.text or "")
        normalized = normalizer(parsed)
    except ValueError as exc:
        return {
            "status": "error",
            "data": None,
            "message": f"Could not format the revision output cleanly: {exc}",
            "was_truncated": was_truncated,
            "source_chars": source_chars,
            "model": model_name,
        }
    except Exception as exc:
        return {
            "status": "error",
            "data": None,
            "message": _format_api_error(exc),
            "was_truncated": was_truncated,
            "source_chars": source_chars,
            "model": model_name,
        }

    return {
        "status": "success",
        "data": normalized,
        "message": "Generated successfully.",
        "was_truncated": was_truncated,
        "source_chars": source_chars,
        "model": model_name,
    }


def _base_grounding_rules(language: str) -> str:
    """Shared strict grounding rules for all Quick Revision generators."""
    language_rule = _describe_language_instruction(language)
    return (
        "You are LearnMate, an accurate academic revision assistant.\n"
        f"Language: {language_rule}\n"
        "Strict grounding rules:\n"
        "1. Use ONLY facts, concepts, definitions, formulas, and examples explicitly supported by "
        "the provided Study Material Content.\n"
        "2. Do NOT use outside knowledge, assumptions, or fabricated details.\n"
        "3. Do NOT include any inline chunk, slide, or source citation labels (such as "
        "[Chunk 1], [Slide 2], or [Chunk 3, Slide 4]).\n"
        "4. Return valid JSON ONLY matching the exact requested schema."
    )


def generate_revision_notes(material: dict, language: str = "English") -> dict:
    """Generate structured Smart Revision Notes strictly from the uploaded document."""
    system_instruction = _base_grounding_rules(language)
    task_prompt = (
        "Create concise, high-yield Smart Revision Notes based strictly on the study material above.\n"
        "Return a JSON object with this exact schema:\n"
        "{\n"
        '  "overview": "A concise 2-3 sentence summary of what the material covers.",\n'
        '  "sections": [\n'
        '    {"heading": "Topic heading", "bullets": ["Key point 1", "Key point 2"]}\n'
        "  ],\n"
        '  "key_takeaways": ["Most important takeaway 1", "Most important takeaway 2"]\n'
        "}\n"
        "Keep every point accurate to the document. Do not invent topics or facts."
    )
    result = _run_structured_generation(
        material=material,
        system_instruction=system_instruction,
        task_prompt=task_prompt,
        normalizer=_normalize_revision_notes,
    )
    if result["status"] == "success":
        notes = result["data"]
        if not notes["overview"] and not notes["sections"] and not notes["key_takeaways"]:
            result["status"] = "warning"
            result["message"] = "Not enough readable content was found to build revision notes."
    return result


def generate_flashcards(
    material: dict, count: int = 8, language: str = "English"
) -> dict:
    """Generate study flashcards strictly from the uploaded document."""
    safe_count = max(1, min(20, int(count)))
    system_instruction = _base_grounding_rules(language)
    task_prompt = (
        f"Create up to {safe_count} clear question-and-answer flashcards based strictly on "
        "the study material above. If the document is short and supports fewer cards, return "
        "only the cards fully supported by the document.\n"
        "Return a JSON object with this exact schema:\n"
        "{\n"
        '  "flashcards": [\n'
        '    {"front": "Short, clear question or prompt", "back": "Concise, accurate answer from the notes"}\n'
        "  ]\n"
        "}"
    )
    result = _run_structured_generation(
        material=material,
        system_instruction=system_instruction,
        task_prompt=task_prompt,
        normalizer=_normalize_flashcards,
    )
    if result["status"] == "success" and not result["data"]["flashcards"]:
        result["status"] = "warning"
        result["message"] = "No grounded flashcards could be created from this document."
    return result


def generate_exam_questions(
    material: dict, count: int = 6, language: str = "English"
) -> dict:
    """Generate important exam questions with model answers grounded in the document."""
    safe_count = max(1, min(15, int(count)))
    system_instruction = _base_grounding_rules(language)
    task_prompt = (
        f"Create up to {safe_count} important exam questions with complete, well-structured "
        "model answers based strictly on the study material above. Include a mix of Short Answer, "
        "Long Answer, and Conceptual questions where the material supports them.\n"
        "If the material is short and supports fewer questions, return only supported ones.\n"
        "Return a JSON object with this exact schema:\n"
        "{\n"
        '  "questions": [\n'
        "    {\n"
        '      "question": "Exam-style question",\n'
        '      "answer": "Complete answer grounded strictly in the material",\n'
        '      "type": "Short Answer | Long Answer | Conceptual",\n'
        '      "marks": "2 | 5 | 10"\n'
        "    }\n"
        "  ]\n"
        "}"
    )
    result = _run_structured_generation(
        material=material,
        system_instruction=system_instruction,
        task_prompt=task_prompt,
        normalizer=_normalize_exam_questions,
    )
    if result["status"] == "success" and not result["data"]["questions"]:
        result["status"] = "warning"
        result["message"] = "No grounded exam questions could be created from this document."
    return result


def generate_formula_and_definitions(
    material: dict, language: str = "English"
) -> dict:
    """Extract formulas and key definitions strictly present in the uploaded document.

    Returns empty lists if formulas or definitions are absent rather than inventing them.
    """
    system_instruction = (
        _base_grounding_rules(language)
        + "\n5. CRITICAL: NEVER invent, assume, or pull formulas or definitions from outside "
        "knowledge. If the document contains NO explicit formulas/equations, return "
        '"formulas": []. If it contains NO clear key definitions, return "definitions": [].'
    )
    task_prompt = (
        "Extract ONLY the mathematical/scientific formulas (or equations) and key term "
        "definitions that actually appear in the study material above.\n"
        "Return a JSON object with this exact schema:\n"
        "{\n"
        '  "formulas": [\n'
        '    {"name": "Formula name", "expression": "Exact formula from notes", "meaning": "Meaning of symbols as stated in the notes (or empty string)"}\n'
        "  ],\n"
        '  "definitions": [\n'
        '    {"term": "Key term", "definition": "Definition grounded strictly in the notes"}\n'
        "  ]\n"
        "}\n"
        "If no formulas appear in the material, return an empty list for \"formulas\". "
        "If no definitions appear in the material, return an empty list for \"definitions\"."
    )
    return _run_structured_generation(
        material=material,
        system_instruction=system_instruction,
        task_prompt=task_prompt,
        normalizer=_normalize_formulas_and_definitions,
    )
