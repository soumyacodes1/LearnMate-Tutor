"""Quick Revision — AI-powered notes, flashcards, exam questions, and formulas."""

import streamlit as st

from services.rag_service import is_api_key_configured
from services.revision_service import (
    generate_exam_questions,
    generate_flashcards,
    generate_formula_and_definitions,
    generate_revision_notes,
    make_revision_cache_key,
)
from utils.session import TUTOR_LANGUAGES, sync_study_materials


def _show_result_alert(result: dict) -> None:
    """Display warning or error alerts cleanly without tracebacks."""
    status = result.get("status")
    message = result.get("message", "")
    if status == "warning":
        st.warning(message)
    elif status == "error":
        st.error(message)


def _show_truncation_notice(result: dict) -> None:
    """Notify students transparently when a very large document was sampled."""
    if result.get("was_truncated"):
        source_chars = result.get("source_chars", 0)
        st.warning(
            f"This document is very large ({source_chars:,} characters). "
            "Content was sampled evenly from the beginning, middle, and end so it fits safely."
        )


def _store_or_alert(cache_key: str, result: dict) -> None:
    """Cache successful results and preserve non-success alerts."""
    if result.get("status") == "success":
        st.session_state.revision_cache[cache_key] = result
    else:
        _show_result_alert(result)


st.title("⚡ Quick Revision")
st.caption(
    "Generate revision notes, flashcards, exam questions, and formula sheets grounded "
    "strictly in your uploaded study materials."
)

if not is_api_key_configured():
    st.warning(
        "**Gemini API key not configured.** Add `GEMINI_API_KEY` to your local `.env` file "
        "or Streamlit secrets to generate Quick Revision content."
    )

sync_study_materials()
uploaded_materials = [
    item for item in st.session_state.study_materials if not item.get("is_sample")
]

if not uploaded_materials:
    st.info(
        "No uploaded study materials found yet. Upload a PDF, PPTX, DOCX, TXT, or MD "
        "file first to generate AI-powered revision content."
    )
    st.page_link("pages/materials.py", label="Go to Study Materials →")
    st.stop()

materials_by_id = {item["id"]: item for item in uploaded_materials}
material_ids = list(materials_by_id.keys())

# Safely reset stale or invalid selections before instantiating keyed widgets.
if st.session_state.revision_material_id not in materials_by_id:
    st.session_state.revision_material_id = material_ids[0]
if st.session_state.revision_language not in TUTOR_LANGUAGES:
    st.session_state.revision_language = TUTOR_LANGUAGES[0]
if st.session_state.revision_flashcard_count not in [5, 8, 10, 12]:
    st.session_state.revision_flashcard_count = 8
if st.session_state.revision_question_count not in [4, 6, 8, 10]:
    st.session_state.revision_question_count = 6

# Top toolbar: select material, language, and Mark Reviewed toggle.
top_col1, top_col2, top_col3 = st.columns([3, 1.2, 1.2])
with top_col1:
    selected_id = st.selectbox(
        "Reference Study Material",
        options=material_ids,
        key="revision_material_id",
        format_func=lambda mid: (
            f"{materials_by_id[mid]['name']} "
            f"({materials_by_id[mid]['file_type']} · {materials_by_id[mid]['subject']})"
        ),
    )
with top_col2:
    selected_language = st.selectbox(
        "Language",
        options=TUTOR_LANGUAGES,
        key="revision_language",
    )

selected_material = materials_by_id[selected_id]

# Reset flashcard position cleanly when switching to a different document.
if st.session_state.revision_last_material_id != selected_id:
    st.session_state.revision_flashcard_index = 0
    st.session_state.revision_flashcard_show_answer = False
    st.session_state.revision_last_material_id = selected_id

review_label = selected_material["name"]
with top_col3:
    st.write("")
    already_reviewed = review_label in st.session_state.reviewed_topics
    btn_label = "✅ Reviewed" if already_reviewed else "Mark Reviewed"
    if st.button(btn_label, use_container_width=True):
        if already_reviewed:
            st.session_state.reviewed_topics.remove(review_label)
        else:
            st.session_state.reviewed_topics.append(review_label)
        st.rerun()

st.caption(
    f"**Selected:** {selected_material['name']} · Subject: {selected_material['subject']} · "
    f"Words: {selected_material.get('word_count', 0):,} · "
    "Generate each tab independently to save API quota."
)

notes_tab, flashcards_tab, questions_tab, formulas_tab = st.tabs(
    [
        "📄 Smart Revision Notes",
        "🗂️ Flashcards",
        "❓ Exam Questions",
        "📐 Formulas & Definitions",
    ]
)

# ---------------------------------------------------------------------------
# Tab 1: Smart Revision Notes
# ---------------------------------------------------------------------------
with notes_tab:
    notes_key = make_revision_cache_key(selected_material, "notes", selected_language)
    cached_notes = st.session_state.revision_cache.get(notes_key)

    notes_btn_label = "Regenerate Notes" if cached_notes else "Generate Revision Notes"
    if st.button(notes_btn_label, key="rev_gen_notes", type="primary"):
        with st.spinner("Generating Smart Revision Notes from your material..."):
            result = generate_revision_notes(selected_material, language=selected_language)
        _store_or_alert(notes_key, result)
        cached_notes = st.session_state.revision_cache.get(notes_key)

    if not cached_notes:
        st.info("Click **Generate Revision Notes** to create a grounded summary of this document.")
    else:
        st.caption("Showing cached notes from this session. Click **Regenerate Notes** to refresh.")
        _show_truncation_notice(cached_notes)
        notes_data = cached_notes["data"]

        if notes_data.get("overview"):
            with st.container(border=True):
                st.subheader("Overview")
                st.markdown(notes_data["overview"])

        for section in notes_data.get("sections", []):
            with st.container(border=True):
                st.markdown(f"#### {section['heading']}")
                for bullet in section.get("bullets", []):
                    st.markdown(f"- {bullet}")

        if notes_data.get("key_takeaways"):
            with st.container(border=True):
                st.markdown("#### Key Takeaways")
                for takeaway in notes_data["key_takeaways"]:
                    st.markdown(f"- {takeaway}")

# ---------------------------------------------------------------------------
# Tab 2: Flashcards
# ---------------------------------------------------------------------------
with flashcards_tab:
    fc_col1, fc_col2 = st.columns([1.2, 2])
    with fc_col1:
        flashcard_count = st.selectbox(
            "Number of Flashcards",
            options=[5, 8, 10, 12],
            key="revision_flashcard_count",
        )

    fc_key = make_revision_cache_key(
        selected_material, "flashcards", selected_language, count=flashcard_count
    )
    cached_fc = st.session_state.revision_cache.get(fc_key)

    with fc_col2:
        st.write("")
        fc_btn_label = "Regenerate Flashcards" if cached_fc else "Generate Flashcards"
        if st.button(fc_btn_label, key="rev_gen_fc", type="primary"):
            with st.spinner("Creating flashcards from your material..."):
                result = generate_flashcards(
                    selected_material,
                    count=flashcard_count,
                    language=selected_language,
                )
            _store_or_alert(fc_key, result)
            if result.get("status") == "success":
                st.session_state.revision_flashcard_index = 0
                st.session_state.revision_flashcard_show_answer = False
            cached_fc = st.session_state.revision_cache.get(fc_key)

    if not cached_fc:
        st.info("Click **Generate Flashcards** to create interactive flip cards from this document.")
    else:
        st.caption("Showing cached flashcards from this session. Click **Regenerate Flashcards** to refresh.")
        _show_truncation_notice(cached_fc)
        cards = cached_fc["data"].get("flashcards", [])

        if not cards:
            st.warning("No flashcards were available for this document.")
        else:
            card_idx = st.session_state.revision_flashcard_index % len(cards)
            current_card = cards[card_idx]

            st.caption(f"Card {card_idx + 1} of {len(cards)}")
            with st.container(border=True):
                st.markdown(f"### {current_card['front']}")
                if st.session_state.revision_flashcard_show_answer:
                    st.info(current_card["back"])
                else:
                    st.caption("Click **Show Answer** to reveal the answer.")

            nav1, nav2, nav3 = st.columns(3)
            with nav1:
                if st.button("← Previous", key="rev_fc_prev", use_container_width=True):
                    st.session_state.revision_flashcard_index = (card_idx - 1) % len(cards)
                    st.session_state.revision_flashcard_show_answer = False
                    st.rerun()
            with nav2:
                flip_label = (
                    "Hide Answer"
                    if st.session_state.revision_flashcard_show_answer
                    else "Show Answer"
                )
                if st.button(flip_label, key="rev_fc_flip", type="primary", use_container_width=True):
                    st.session_state.revision_flashcard_show_answer = (
                        not st.session_state.revision_flashcard_show_answer
                    )
                    st.rerun()
            with nav3:
                if st.button("Next →", key="rev_fc_next", use_container_width=True):
                    st.session_state.revision_flashcard_index = (card_idx + 1) % len(cards)
                    st.session_state.revision_flashcard_show_answer = False
                    st.rerun()

# ---------------------------------------------------------------------------
# Tab 3: Important Exam Questions with Answers
# ---------------------------------------------------------------------------
with questions_tab:
    q_col1, q_col2 = st.columns([1.2, 2])
    with q_col1:
        question_count = st.selectbox(
            "Number of Questions",
            options=[4, 6, 8, 10],
            key="revision_question_count",
        )

    q_key = make_revision_cache_key(
        selected_material, "exam_questions", selected_language, count=question_count
    )
    cached_q = st.session_state.revision_cache.get(q_key)

    with q_col2:
        st.write("")
        q_btn_label = "Regenerate Exam Questions" if cached_q else "Generate Exam Questions"
        if st.button(q_btn_label, key="rev_gen_q", type="primary"):
            with st.spinner("Generating important exam questions and answers..."):
                result = generate_exam_questions(
                    selected_material,
                    count=question_count,
                    language=selected_language,
                )
            _store_or_alert(q_key, result)
            cached_q = st.session_state.revision_cache.get(q_key)

    if not cached_q:
        st.info("Click **Generate Exam Questions** to create grounded questions with model answers.")
    else:
        st.caption("Showing cached exam questions from this session. Click **Regenerate Exam Questions** to refresh.")
        _show_truncation_notice(cached_q)
        questions = cached_q["data"].get("questions", [])

        if not questions:
            st.warning("No exam questions were available for this document.")
        else:
            for idx, entry in enumerate(questions, start=1):
                with st.container(border=True):
                    st.caption(f"Q{idx} · {entry['question_type']} · Suggested marks: {entry['marks']}")
                    st.markdown(f"**{entry['question']}**")
                    with st.expander("View Model Answer"):
                        st.markdown(entry["answer"])

# ---------------------------------------------------------------------------
# Tab 4: Formula Sheet & Key Definitions
# ---------------------------------------------------------------------------
with formulas_tab:
    fd_key = make_revision_cache_key(
        selected_material, "formulas_definitions", selected_language
    )
    cached_fd = st.session_state.revision_cache.get(fd_key)

    fd_btn_label = (
        "Regenerate Formula & Definitions Sheet"
        if cached_fd
        else "Generate Formula & Definitions Sheet"
    )
    if st.button(fd_btn_label, key="rev_gen_fd", type="primary"):
        with st.spinner("Extracting formulas and key definitions from your material..."):
            result = generate_formula_and_definitions(
                selected_material, language=selected_language
            )
        _store_or_alert(fd_key, result)
        cached_fd = st.session_state.revision_cache.get(fd_key)

    if not cached_fd:
        st.info(
            "Click **Generate Formula & Definitions Sheet** to extract only the formulas "
            "and definitions actually present in this document."
        )
    else:
        st.caption(
            "Showing cached sheet from this session. Click **Regenerate Formula & Definitions Sheet** to refresh."
        )
        _show_truncation_notice(cached_fd)
        fd_data = cached_fd["data"]
        formulas = fd_data.get("formulas", [])
        definitions = fd_data.get("definitions", [])

        st.subheader("Formula Sheet")
        if not formulas:
            st.info(
                "No explicit formulas or equations were found in this document. "
                "LearnMate does not invent formulas that are absent from your notes."
            )
        else:
            for item in formulas:
                with st.container(border=True):
                    st.markdown(f"**{item['name']}**")
                    if item.get("expression"):
                        st.code(item["expression"], language="text")
                    if item.get("meaning"):
                        st.caption(item["meaning"])

        st.divider()
        st.subheader("Key Definitions")
        if not definitions:
            st.info(
                "No explicit key definitions were found in this document. "
                "LearnMate does not invent definitions that are absent from your notes."
            )
        else:
            for item in definitions:
                with st.container(border=True):
                    st.markdown(f"**{item['term']}**")
                    st.markdown(item["definition"])
