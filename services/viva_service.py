"""AI-powered Viva Practice examiner service grounded in uploaded study materials.

Reuses LearnMate's existing document preparation, JSON parsing, Gemini config,
language instructions, citation stripping, and safe error-handling helpers.
"""

from __future__ import annotations

import re

from services.rag_service import get_gemini_model, get_genai_client
from services.revision_service import (
    _clean_string_list,
    _clean_text,
    _parse_json_response,
    _prepare_document_text,
)
from services.tutor_service import _describe_language_instruction, _format_api_error

VALID_DIFFICULTIES = ["Easy", "Medium", "Hard"]
MAX_SCORE_PER_QUESTION = 10


def make_viva_cache_key(
    material: dict,
    difficulty: str,
    count: int,
    language: str = "English",
) -> str:
    """Build a cache key tied to document ID, content hash, and viva settings."""
    material_id = material.get("id", "unknown")
    content_hash = (material.get("content_hash") or "nohash")[:12]
    return f"{material_id}|{content_hash}|{difficulty}|{count}|{language}"


def _clamp_score(raw_value: object) -> int:
    """Safely parse and clamp a numeric score into the 0..10 range."""
    if raw_value is None:
        return 0
    if isinstance(raw_value, bool):
        return 0
    if isinstance(raw_value, (int, float)):
        return max(0, min(MAX_SCORE_PER_QUESTION, round(float(raw_value))))

    text = str(raw_value).strip()
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return 0
    try:
        return max(0, min(MAX_SCORE_PER_QUESTION, round(float(match.group(0)))))
    except ValueError:
        return 0


def _verdict_for_score(score: int) -> str:
    """Return a consistent, beginner-friendly verdict label for a 0..10 score."""
    if score >= 8:
        return "Strong"
    if score >= 6:
        return "Good"
    if score >= 4:
        return "Needs Improvement"
    return "Incorrect / Incomplete"


def _difficulty_guidance(difficulty: str) -> str:
    """Describe question depth for each difficulty level."""
    if difficulty == "Easy":
        return "Focus on clear recall, definitions, and fundamental concepts directly stated in the material."
    if difficulty == "Hard":
        return (
            "Ask probing, analytical oral-exam questions involving trade-offs, comparisons, "
            "reasoning, or applying concepts strictly supported by the material."
        )
    return (
        "Ask conceptual understanding questions asking the student to explain ideas, "
        "relationships, or examples mentioned in the material."
    )


def _normalize_questions(data: dict) -> list[dict]:
    """Validate and normalize generated viva questions."""
    questions = []
    raw_questions = data.get("questions", [])
    if isinstance(raw_questions, list):
        for entry in raw_questions:
            if not isinstance(entry, dict):
                continue
            question_text = _clean_text(entry.get("question"))
            if not question_text:
                continue
            questions.append(
                {
                    "question": question_text,
                    "expected_points": _clean_string_list(entry.get("expected_points")),
                    "topic_hint": _clean_text(entry.get("topic_hint")),
                }
            )
    return questions


def _normalize_evaluation(data: dict) -> dict:
    """Validate and normalize a single viva answer evaluation."""
    score = _clamp_score(data.get("score"))
    verdict = _clean_text(data.get("verdict")) or _verdict_for_score(score)
    return {
        "score": score,
        "verdict": verdict,
        "strengths": _clean_string_list(data.get("strengths")),
        "missing_points": _clean_string_list(data.get("missing_points")),
        "feedback": _clean_text(data.get("feedback"))
        or "Review the expected key points and try explaining the concept clearly.",
        "ideal_answer": _clean_text(data.get("ideal_answer")),
    }


def _normalize_summary(data: dict) -> dict:
    """Validate and normalize final viva improvement guidance."""
    return {
        "overall_comment": _clean_text(data.get("overall_comment")),
        "weak_topics": _clean_string_list(data.get("weak_topics")),
        "improvement_tips": _clean_string_list(data.get("improvement_tips")),
        "next_step": _clean_text(data.get("next_step")),
    }


def generate_viva_questions(
    material: dict,
    difficulty: str = "Medium",
    count: int = 4,
    language: str = "English",
) -> dict:
    """Generate grounded oral-exam viva questions from the selected study material."""
    safe_difficulty = difficulty if difficulty in VALID_DIFFICULTIES else "Medium"
    safe_count = max(1, min(10, int(count)))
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

    language_rule = _describe_language_instruction(language)
    system_instruction = (
        "You are LearnMate, a fair and encouraging oral viva examiner.\n"
        f"Language: {language_rule}\n"
        f"Difficulty: {safe_difficulty}. {_difficulty_guidance(safe_difficulty)}\n"
        "Strict grounding rules:\n"
        "1. Every question and expected point MUST be strictly supported by the provided "
        "Study Material Content.\n"
        "2. Do NOT use outside knowledge or invent topics not in the document.\n"
        "3. Do NOT include inline chunk, slide, or source citation labels (such as "
        "[Chunk 1] or [Slide 2]).\n"
        "4. Phrase questions naturally as an examiner would ask aloud in a viva.\n"
        "5. Return valid JSON ONLY matching the exact requested schema."
    )

    task_prompt = (
        f"Study Material Title: {material.get('name', 'Uploaded Document')}\n\n"
        f"Study Material Content:\n{source_text}\n\n"
        "---\n\n"
        f"Generate up to {safe_count} distinct viva questions grounded strictly in the material above. "
        "If the document is very short and supports fewer questions, return only supported ones.\n"
        "Return a JSON object with this exact schema:\n"
        "{\n"
        '  "questions": [\n'
        "    {\n"
        '      "question": "Clear oral-exam question",\n'
        '      "expected_points": ["Key point 1 from notes", "Key point 2 from notes"],\n'
        '      "topic_hint": "Short 2-5 word topic name"\n'
        "    }\n"
        "  ]\n"
        "}"
    )

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=model_name,
            contents=task_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
            ),
        )
        parsed = _parse_json_response(response.text or "")
        questions = _normalize_questions(parsed)
    except ValueError as exc:
        return {
            "status": "error",
            "data": None,
            "message": f"Could not format the generated viva questions cleanly: {exc}",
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

    if not questions:
        return {
            "status": "warning",
            "data": None,
            "message": "Not enough grounded content was found to create viva questions from this document.",
            "was_truncated": was_truncated,
            "source_chars": source_chars,
            "model": model_name,
        }

    return {
        "status": "success",
        "data": {"questions": questions},
        "message": f"Loaded {len(questions)} viva question(s).",
        "was_truncated": was_truncated,
        "source_chars": source_chars,
        "model": model_name,
    }


def evaluate_viva_answer(
    material: dict,
    question: str,
    expected_points: list[str],
    student_answer: str,
    difficulty: str = "Medium",
    language: str = "English",
) -> dict:
    """Evaluate one student answer strictly against the uploaded study material."""
    cleaned_answer = (student_answer or "").strip()
    if not cleaned_answer:
        return {
            "status": "warning",
            "data": None,
            "message": "Please type an answer before clicking Evaluate Answer.",
            "model": get_gemini_model(),
        }

    safe_difficulty = difficulty if difficulty in VALID_DIFFICULTIES else "Medium"
    model_name = get_gemini_model()

    try:
        client = get_genai_client()
        source_text, _, _ = _prepare_document_text(material)
    except (ValueError, RuntimeError, FileNotFoundError) as exc:
        return {
            "status": "error",
            "data": None,
            "message": str(exc),
            "model": model_name,
        }
    except Exception as exc:
        return {
            "status": "error",
            "data": None,
            "message": _format_api_error(exc),
            "model": model_name,
        }

    language_rule = _describe_language_instruction(language)
    expected_text = (
        "\n".join(f"- {point}" for point in expected_points)
        if expected_points
        else "- Evaluate strictly based on relevant facts present in the Study Material Content."
    )

    system_instruction = (
        "You are LearnMate, a fair, constructive oral viva examiner.\n"
        f"Language: {language_rule}\n"
        f"Difficulty: {safe_difficulty}.\n"
        "Strict grounding & grading rules:\n"
        "1. Grade the student's answer ONLY against the Study Material Content and Expected Points.\n"
        "2. Do NOT use outside knowledge or invent facts not in the document.\n"
        "3. Score fairly as an integer from 0 to 10 (0 = blank/wrong/off-topic, 10 = accurate and complete).\n"
        "4. Be encouraging, honest, and specific about what was right and what was missed.\n"
        "5. Do NOT include inline chunk, slide, or source citation labels (such as [Chunk 1] or [Slide 2]).\n"
        "6. Return valid JSON ONLY matching the exact requested schema."
    )

    task_prompt = (
        f"Study Material Title: {material.get('name', 'Uploaded Document')}\n\n"
        f"Study Material Content:\n{source_text}\n\n"
        "---\n\n"
        f"Viva Question: {question}\n\n"
        f"Expected Key Points:\n{expected_text}\n\n"
        f"Student Answer:\n{cleaned_answer}\n\n"
        "Return a JSON object with this exact schema:\n"
        "{\n"
        '  "score": 0,\n'
        '  "verdict": "Strong | Good | Needs Improvement | Incorrect / Incomplete",\n'
        '  "strengths": ["What the student got right"],\n'
        '  "missing_points": ["Important expected point that was missed or inaccurate"],\n'
        '  "feedback": "2-3 sentences of constructive examiner feedback",\n'
        '  "ideal_answer": "A concise model answer grounded strictly in the study material"\n'
        "}"
    )

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=model_name,
            contents=task_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
            ),
        )
        parsed = _parse_json_response(response.text or "")
        evaluation = _normalize_evaluation(parsed)
    except ValueError as exc:
        return {
            "status": "error",
            "data": None,
            "message": f"Could not parse the evaluation feedback cleanly: {exc}",
            "model": model_name,
        }
    except Exception as exc:
        return {
            "status": "error",
            "data": None,
            "message": _format_api_error(exc),
            "model": model_name,
        }

    return {
        "status": "success",
        "data": evaluation,
        "message": "Answer evaluated.",
        "model": model_name,
    }


def compute_viva_scores(questions: list[dict], evaluations: dict) -> dict:
    """Accurately calculate total, average, and percentage scores in pure Python.

    Unanswered questions count as 0 toward the session's total score.
    """
    total_questions = len(questions)
    answered_count = 0
    earned_points = 0

    for idx in range(total_questions):
        record = evaluations.get(idx)
        if record and isinstance(record.get("evaluation"), dict):
            answered_count += 1
            earned_points += _clamp_score(record["evaluation"].get("score"))

    max_total_points = total_questions * MAX_SCORE_PER_QUESTION
    max_answered_points = answered_count * MAX_SCORE_PER_QUESTION
    percentage = (
        round((earned_points / max_total_points) * 100, 1)
        if max_total_points > 0
        else 0.0
    )
    average_score = (
        round(earned_points / total_questions, 1) if total_questions > 0 else 0.0
    )

    return {
        "answered_count": answered_count,
        "total_questions": total_questions,
        "earned_points": earned_points,
        "max_answered_points": max_answered_points,
        "max_total_points": max_total_points,
        "average_score": average_score,
        "percentage": percentage,
    }


def _build_fallback_summary(
    questions: list[dict], evaluations: dict, scores: dict
) -> dict:
    """Build a reliable deterministic summary if the summary API call fails."""
    weak_topics: list[str] = []
    improvement_tips: list[str] = []

    for idx, q in enumerate(questions):
        record = evaluations.get(idx)
        topic = q.get("topic_hint") or f"Question {idx + 1}"
        if not record:
            weak_topics.append(f"{topic} (unanswered)")
            continue
        ev = record.get("evaluation", {})
        if _clamp_score(ev.get("score")) < 7:
            weak_topics.append(topic)
            for missed in ev.get("missing_points", [])[:2]:
                if missed not in improvement_tips:
                    improvement_tips.append(missed)

    pct = scores["percentage"]
    if pct >= 75:
        comment = "Great job overall! You demonstrated strong understanding of your study material."
    elif pct >= 50:
        comment = "Solid effort. Reviewing the missed points below will help push your score higher."
    else:
        comment = "Keep practicing — revisit the core sections in your notes before attempting another viva."

    if not improvement_tips:
        improvement_tips = [
            "Practice explaining each key concept clearly in your own words without checking notes.",
            "Try attempting a higher difficulty level once you feel confident.",
        ]

    return {
        "overall_comment": comment,
        "weak_topics": weak_topics[:5],
        "improvement_tips": improvement_tips[:5],
        "next_step": "Review the weak areas in Quick Revision or practice clarifying them with Voice Tutor.",
    }


def generate_viva_summary(
    material: dict,
    questions: list[dict],
    evaluations: dict,
    difficulty: str = "Medium",
    language: str = "English",
) -> dict:
    """Compute exact final scores and generate constructive improvement suggestions."""
    scores = compute_viva_scores(questions, evaluations)
    fallback = _build_fallback_summary(questions, evaluations, scores)
    model_name = get_gemini_model()

    # Build a compact session report without resending the full document.
    report_lines = []
    for idx, q in enumerate(questions, start=1):
        record = evaluations.get(idx - 1)
        topic = q.get("topic_hint") or f"Question {idx}"
        if not record:
            report_lines.append(f"Q{idx} ({topic}): {q['question']}\nStatus: Unanswered (0/10)")
            continue
        ev = record.get("evaluation", {})
        missed = ", ".join(ev.get("missing_points", [])) or "None"
        report_lines.append(
            f"Q{idx} ({topic}): {q['question']}\n"
            f"Score: {_clamp_score(ev.get('score'))}/10 ({ev.get('verdict', '')})\n"
            f"Missing Points: {missed}"
        )

    try:
        client = get_genai_client()
        from google.genai import types

        language_rule = _describe_language_instruction(language)
        system_instruction = (
            "You are LearnMate, a supportive oral viva examiner summarizing a completed practice session.\n"
            f"Language: {language_rule}\n"
            "Rules:\n"
            "1. Base your feedback ONLY on the session results provided.\n"
            "2. Do NOT invent new scores or unrelated topics.\n"
            "3. Keep suggestions practical, concise, and encouraging.\n"
            "4. Do NOT include inline chunk or slide citation labels.\n"
            "5. Return valid JSON ONLY matching the exact requested schema."
        )
        task_prompt = (
            f"Study Material: {material.get('name', 'Uploaded Document')}\n"
            f"Difficulty: {difficulty}\n"
            f"Final Score: {scores['earned_points']}/{scores['max_total_points']} "
            f"({scores['percentage']}%, {scores['answered_count']}/{scores['total_questions']} answered)\n\n"
            "Question-by-Question Results:\n"
            + "\n\n".join(report_lines)
            + "\n\nReturn a JSON object with this exact schema:\n"
            "{\n"
            '  "overall_comment": "2-3 sentence summary of the student performance",\n'
            '  "weak_topics": ["Topics that need more revision (empty list if none)"],\n'
            '  "improvement_tips": ["Actionable tip 1", "Actionable tip 2", "Actionable tip 3"],\n'
            '  "next_step": "One short encouraging next step"\n'
            "}"
        )

        response = client.models.generate_content(
            model=model_name,
            contents=task_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                response_mime_type="application/json",
            ),
        )
        parsed = _parse_json_response(response.text or "")
        guidance = _normalize_summary(parsed)
        if not guidance["overall_comment"]:
            guidance = fallback
    except Exception:
        return {
            "status": "warning",
            "scores": scores,
            "guidance": fallback,
            "message": "Final score calculated. Used basic summary feedback because AI summary was unavailable.",
            "model": model_name,
        }

    return {
        "status": "success",
        "scores": scores,
        "guidance": guidance,
        "message": "Final viva summary ready.",
        "model": model_name,
    }
