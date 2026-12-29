"""Tutoring service for Ask My Notes (Gemini + RAG) and placeholder modules.

Ask My Notes uses the official Google Gen AI SDK with strict document grounding.
Other features (Voice Tutor, Viva, PYQ, Numerical Solver, Quick Revision) remain
placeholders for future milestones.
"""

import re

from services.rag_service import (
    DEFAULT_TOP_K,
    get_gemini_model,
    get_genai_client,
    retrieve_relevant_chunks,
)

_CITATION_ITEM = r"(?:Chunk|Slide)\s+\d+(?:\s*[,;/]\s*(?:Chunk|Slide)\s+\d+)*"
_INLINE_CITATION_PATTERN = re.compile(
    rf"[ \t]*(?:\[\s*{_CITATION_ITEM}\s*\]|\(\s*{_CITATION_ITEM}\s*\))",
    flags=re.IGNORECASE,
)


def strip_inline_citations(text: str) -> str:
    """Remove inline [Chunk X, Slide Y] citation tags while preserving Markdown."""
    if not text:
        return ""

    cleaned = _INLINE_CITATION_PATTERN.sub("", text)
    # Remove stray spaces left right before punctuation, preserving line breaks.
    cleaned = re.sub(r"[ \t]+([.,;:!?])", r"\1", cleaned)
    # Collapse duplicate spaces inside each line without disturbing indentation.
    lines = []
    for line in cleaned.splitlines():
        leading = len(line) - len(line.lstrip(" "))
        body = re.sub(r"[ \t]{2,}", " ", line[leading:]).rstrip()
        lines.append((" " * leading) + body)
    return "\n".join(lines).strip()

NOT_FOUND_MESSAGE = (
    "I could not find that information in the selected study material. "
    "Please try rephrasing your question or select a different uploaded document."
)


def _format_api_error(exc: Exception) -> str:
    """Turn SDK/network errors into safe, user-friendly messages without leaking secrets."""
    message = str(exc).lower()
    if "api_key" in message or "api key" in message or "unauthorized" in message or "401" in message:
        return "Gemini API authentication failed. Please double-check GEMINI_API_KEY in your `.env` file."
    if "quota" in message or "rate" in message or "429" in message or "resource_exhausted" in message:
        return "Gemini API rate limit or quota reached. Please wait a moment and try again."
    if "not found" in message and "model" in message:
        return (
            "The configured Gemini model was not found. Check GEMINI_MODEL and "
            "GEMINI_EMBEDDING_MODEL in your `.env` file."
        )
    return "Could not reach the Gemini API right now. Please check your internet connection and try again."


def _format_context_blocks(chunks: list[dict]) -> str:
    """Format retrieved chunks with clear citation headers for Gemini."""
    blocks = []
    for chunk in chunks:
        label = chunk["chunk_id"]
        if chunk.get("section"):
            label = f"{label}, {chunk['section']}"
        blocks.append(f"[{label}]\n{chunk['text']}")
    return "\n\n".join(blocks)


def _format_recent_history(chat_history: list[dict] | None, max_messages: int = 4) -> str:
    """Include a short recent turn window from the same document's chat."""
    if not chat_history:
        return ""
    lines = []
    for msg in chat_history[-max_messages:]:
        role = "Student" if msg.get("role") == "user" else "Tutor"
        content = msg.get("content", "").strip()
        if content:
            lines.append(f"{role}: {content}")
    return "\n".join(lines)


def answer_question_from_notes(
    question: str,
    material: dict,
    tutor_style: str,
    chat_history: list[dict] | None = None,
    top_k: int = DEFAULT_TOP_K,
) -> dict:
    """Answer a question strictly using retrieved excerpts from the selected document.

    Returns a dict with keys: status, answer, sources, cache_reused, model.
    """
    model_name = get_gemini_model()

    try:
        client = get_genai_client()
        sources, cache_reused = retrieve_relevant_chunks(
            material=material,
            question=question,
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

    # Stop immediately if no chunks met the minimum relevance threshold.
    if not sources:
        return {
            "status": "warning",
            "answer": NOT_FOUND_MESSAGE,
            "sources": [],
            "cache_reused": cache_reused,
            "model": model_name,
        }

    context_text = _format_context_blocks(sources)
    history_text = _format_recent_history(chat_history)

    system_instruction = (
        "You are LearnMate, a careful study tutor.\n"
        "Strict grounding rules:\n"
        "1. Answer the student's question ONLY using the provided Study Material Excerpts.\n"
        "2. Do NOT use outside knowledge, assumptions, or unstated facts.\n"
        "3. Do NOT invent definitions, formulas, examples, or numbers not present in the excerpts.\n"
        "4. If the excerpts do not contain enough information to answer the question, respond strictly with:\n"
        f'   "{NOT_FOUND_MESSAGE}"\n'
        "5. Do NOT include any inline chunk, slide, or source citation labels (such as "
        "[Chunk 1], [Slide 2], or [Chunk 3, Slide 4]) in your answer. Source excerpts are "
        "displayed separately in the UI.\n"
        f"6. Adapt your explanation tone to this tutor style while staying strictly factual: {tutor_style}."
    )

    prompt_parts = [
        f"Selected Document: {material['name']}",
        f"Study Material Excerpts:\n{context_text}",
    ]
    if history_text:
        prompt_parts.append(
            "Recent Conversation (for understanding follow-up pronouns only; "
            f"still answer strictly from the excerpts above):\n{history_text}"
        )
    prompt_parts.append(f"Student Question: {question}")
    prompt = "\n\n---\n\n".join(prompt_parts)

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
            ),
        )
        answer_text = strip_inline_citations((response.text or "").strip()) or NOT_FOUND_MESSAGE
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


def _describe_language_instruction(language: str) -> str:
    """Return a clear response-language instruction for the tutor."""
    if language == "Hindi":
        return "Respond in clear, simple Hindi (Devanagari script). Keep technical terms or formulas accurate."
    if language == "Hinglish":
        return (
            "Respond in natural Hinglish (Hindi written in English/Roman letters mixed with "
            "clear English technical terms), like a friendly Indian tutor."
        )
    return "Respond in clear, simple English."


def _describe_pacing_instruction(speaking_speed: float) -> str:
    """Translate the speaking-speed slider into explanation pacing guidance."""
    if speaking_speed <= 0.75:
        return "Use a slow, gentle pace with short sentences and clear step-by-step explanations."
    if speaking_speed >= 1.25:
        return "Use a brisk, concise pace—get straight to the key points without unnecessary filler."
    return "Use a balanced, comfortable pace with clear structure and easy-to-follow sentences."


def answer_tutor_message(
    prompt: str,
    tutor_style: str,
    language: str = "English",
    speaking_speed: float = 1.0,
    material: dict | None = None,
    chat_history: list[dict] | None = None,
    top_k: int = DEFAULT_TOP_K,
) -> dict:
    """Generate a personalized AI tutor reply in General or Notes-Grounded mode.

    Uses the existing Gemini integration and optional RAG retrieval without
    modifying Ask My Notes. Returns a dict with keys:
    status, answer, sources, cache_reused, mode, model.
    """
    model_name = get_gemini_model()
    mode = "notes" if material is not None else "general"

    try:
        client = get_genai_client()
    except (ValueError, RuntimeError) as exc:
        return {
            "status": "error",
            "answer": str(exc),
            "sources": [],
            "cache_reused": False,
            "mode": mode,
            "model": model_name,
        }

    sources: list[dict] = []
    cache_reused = False

    if material is not None:
        try:
            sources, cache_reused = retrieve_relevant_chunks(
                material=material,
                question=prompt,
                client=client,
                top_k=top_k,
            )
        except (ValueError, RuntimeError, FileNotFoundError) as exc:
            return {
                "status": "error",
                "answer": str(exc),
                "sources": [],
                "cache_reused": False,
                "mode": mode,
                "model": model_name,
            }
        except Exception as exc:
            return {
                "status": "error",
                "answer": _format_api_error(exc),
                "sources": [],
                "cache_reused": False,
                "mode": mode,
                "model": model_name,
            }

        if not sources:
            return {
                "status": "warning",
                "answer": (
                    "I could not find relevant information for that question in "
                    f"**{material['name']}**. Try rephrasing your question, selecting "
                    "another uploaded file, or switching to **General Tutor Mode**."
                ),
                "sources": [],
                "cache_reused": cache_reused,
                "mode": mode,
                "model": model_name,
            }

    language_rule = _describe_language_instruction(language)
    pacing_rule = _describe_pacing_instruction(speaking_speed)
    history_text = _format_recent_history(chat_history, max_messages=6)

    if material is not None:
        system_instruction = (
            "You are LearnMate, a patient, encouraging personalized study tutor.\n"
            f"Teaching style: {tutor_style}.\n"
            f"Language: {language_rule}\n"
            f"Pacing: {pacing_rule}\n"
            "Mode: Notes-Grounded Tutoring.\n"
            "Rules:\n"
            "1. Base your explanation strictly on the provided Study Material Excerpts.\n"
            "2. Do NOT invent facts, formulas, or examples not supported by the excerpts.\n"
            "3. If the excerpts do not contain enough information, say so clearly and suggest "
            "switching to General Tutor Mode or checking another file.\n"
            "4. Do NOT include any inline chunk, slide, or source citation labels (such as "
            "[Chunk 1], [Slide 2], or [Chunk 3, Slide 4]) in your answer. Source excerpts are "
            "displayed separately in the UI.\n"
            "5. Write cleanly so the reply is easy to read now and natural to listen to later."
        )
        context_text = _format_context_blocks(sources)
        prompt_parts = [
            f"Selected Study Material: {material['name']}",
            f"Study Material Excerpts:\n{context_text}",
        ]
        if history_text:
            prompt_parts.append(
                "Recent Conversation (for follow-up context only; still base facts strictly "
                f"on the excerpts above):\n{history_text}"
            )
        prompt_parts.append(f"Student Message: {prompt}")
    else:
        system_instruction = (
            "You are LearnMate, a patient, encouraging personalized study tutor.\n"
            f"Teaching style: {tutor_style}.\n"
            f"Language: {language_rule}\n"
            f"Pacing: {pacing_rule}\n"
            "Mode: General Tutor Mode.\n"
            "Rules:\n"
            "1. Explain concepts clearly, accurately, and step by step.\n"
            "2. Use helpful analogies or simple examples when appropriate.\n"
            "3. When answering follow-up questions, build naturally on the recent conversation.\n"
            "4. If the student asks to be quizzed, give clear short questions without immediately "
            "revealing all answers unless asked.\n"
            "5. Write cleanly so the reply is easy to read now and natural to listen to later."
        )
        prompt_parts = []
        if history_text:
            prompt_parts.append(f"Recent Conversation:\n{history_text}")
        prompt_parts.append(f"Student Message: {prompt}")

    full_prompt = "\n\n---\n\n".join(prompt_parts)

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=model_name,
            contents=full_prompt,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
            ),
        )
        answer_text = strip_inline_citations((response.text or "").strip()) or (
            "I could not generate a response right now. Please try rephrasing your question."
        )
    except Exception as exc:
        return {
            "status": "error",
            "answer": _format_api_error(exc),
            "sources": sources,
            "cache_reused": cache_reused,
            "mode": mode,
            "model": model_name,
        }

    return {
        "status": "success",
        "answer": answer_text,
        "sources": sources,
        "cache_reused": cache_reused,
        "mode": mode,
        "model": model_name,
    }


def get_placeholder_notes_answer(
    question: str, material_name: str, tutor_style: str
) -> str:
    """Generate a simple placeholder reply for Ask My Notes."""
    return (
        f"**[Placeholder Answer — {tutor_style}]**\n\n"
        f"You asked about **{material_name}**:\n"
        f"> *{question}*\n\n"
        "In a future version, LearnMate will search your uploaded notes and "
        "provide a personalized explanation with exact references."
    )


def get_placeholder_tutor_reply(prompt: str, tutor_style: str) -> str:
    """Generate a simple placeholder reply for the Voice Tutor page."""
    return (
        f"**[Placeholder Tutor — {tutor_style}]**\n\n"
        f"I heard your prompt: *\"{prompt}\"*\n\n"
        "Once AI and voice services are connected, I will explain this step by "
        "step, adapt to your pace, and read the explanation aloud."
    )


def get_sample_viva_questions(topic: str, difficulty: str, count: int) -> list[str]:
    """Return sample viva questions for UI preview."""
    pool = [
        f"In your own words, how would you define the core idea behind {topic}?",
        f"What is a common real-world application of {topic}?",
        f"Which assumption or limitation is most important to remember in {topic}?",
        f"How would you explain a common mistake students make when studying {topic}?",
        f"Can you compare two key concepts from {topic} at a {difficulty.lower()} level?",
    ]
    return pool[:count]


def get_sample_pyq_questions() -> list[dict]:
    """Return sample Previous Year Questions for UI preview."""
    return [
        {
            "id": "pyq-1",
            "subject": "Physics",
            "year": "2024",
            "type": "Short Answer",
            "marks": 4,
            "question": "State the First Law of Thermodynamics and write its mathematical form.",
            "outline": (
                "1. State conservation of energy for a thermodynamic system.\n"
                "2. Define heat added (Q), change in internal energy (ΔU), and work done (W).\n"
                "3. Give one brief example (e.g., heating gas in a piston)."
            ),
        },
        {
            "id": "pyq-2",
            "subject": "Mathematics",
            "year": "2023",
            "type": "Long Answer",
            "marks": 10,
            "question": "Explain eigenvalues and eigenvectors with a simple 2×2 matrix example.",
            "outline": (
                "1. Write the defining equation A·v = λ·v.\n"
                "2. Show the characteristic equation det(A - λI) = 0.\n"
                "3. Solve for λ and substitute back to find each eigenvector."
            ),
        },
        {
            "id": "pyq-3",
            "subject": "Computer Science",
            "year": "2024",
            "type": "MCQ",
            "marks": 2,
            "question": "Which OSI layer is primarily responsible for logical addressing and routing?",
            "outline": "Correct answer: Network Layer (Layer 3). Example protocol: IP.",
        },
        {
            "id": "pyq-4",
            "subject": "Computer Science",
            "year": "2022",
            "type": "Short Answer",
            "marks": 5,
            "question": "Differentiate briefly between TCP and UDP with one use case each.",
            "outline": (
                "- TCP: Connection-oriented, reliable, ordered (e.g., web browsing / HTTPS).\n"
                "- UDP: Connectionless, faster, lower overhead (e.g., live video streaming / DNS)."
            ),
        },
    ]


def get_sample_numerical_solution(problem: str, subject: str) -> dict:
    """Return a structured placeholder numerical solution."""
    return {
        "subject": subject,
        "problem": problem,
        "given": [
            "Sample value 1: Extracted parameters will appear here.",
            "Sample value 2: Units and constants will be listed clearly.",
        ],
        "formula": "Final Formula = (Placeholder Relation)  # Replaced by real solver later",
        "steps": [
            "Identify the known quantities and convert all units to SI form.",
            "Choose the matching formula for this topic.",
            "Substitute the given values and simplify step by step.",
            "Check unit consistency and reasonableness of the result.",
        ],
        "answer": "[Placeholder] Computed numerical answer with units will appear here.",
    }


def get_sample_revision_content(topic: str) -> dict:
    """Return sample summary notes, key terms, and flashcards."""
    return {
        "summary": [
            f"Placeholder summary point 1: Core definition and purpose of **{topic}**.",
            f"Placeholder summary point 2: The most commonly tested formula or rule in **{topic}**.",
            f"Placeholder summary point 3: Typical exam pitfalls and quick sanity checks.",
        ],
        "key_terms": [
            {"term": "Core Concept", "definition": f"Primary idea behind {topic} (placeholder)."},
            {"term": "Key Principle", "definition": "Main rule used to solve standard problems (placeholder)."},
            {"term": "Common Application", "definition": "Where this idea appears in exams or practice (placeholder)."},
        ],
        "flashcards": [
            {
                "front": f"What is the main goal of {topic}?",
                "back": f"[Placeholder] Summarize the central principle of {topic} in one sentence.",
            },
            {
                "front": f"Name one formula or law tied to {topic}.",
                "back": "[Placeholder] Your key formula or rule extracted from notes will appear here.",
            },
            {
                "front": f"What is one exam tip for {topic}?",
                "back": "[Placeholder] Always double-check definitions, units, and edge cases.",
            },
        ],
    }
