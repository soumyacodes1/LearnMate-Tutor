"""Previous Year Question (PYQ) Preparation — multi-paper analysis & grounded answers."""

import hashlib

import streamlit as st

from services.pyq_service import (
    VALID_QUESTION_TYPES,
    analyze_pyq_patterns,
    delete_pyq_paper,
    extract_pyq_draft,
    generate_pyq_answer,
    get_all_saved_questions,
    load_pyq_papers,
    make_analysis_cache_key,
    save_pyq_draft,
    update_paper_questions,
)
from services.rag_service import is_api_key_configured
from services.tutor_service import get_sample_pyq_questions
from utils.session import TUTOR_LANGUAGES, sync_study_materials

DEFAULT_SUBJECTS = ["Mathematics", "Physics", "Computer Science", "Chemistry", "General"]
DEFAULT_YEARS = ["2026", "2025", "2024", "2023", "2022", "2021", "2020", "2019"]


def _show_notice(status: str, message: str) -> None:
    if status == "success":
        st.success(message)
    elif status == "warning":
        st.warning(message)
    else:
        st.error(message)


def _format_marks_badge(marks: int | None, source: str) -> str:
    if marks is None:
        return "Marks: Not specified"
    tag = "Edited" if source == "user_edited" else "Extracted"
    return f"Marks: {marks} ({tag})"


def _format_topic_badge(topic: str, source: str) -> str:
    tag = "Confirmed/Edited" if source == "user_edited" else "AI-inferred"
    return f"Topic: {topic} ({tag})"


def _answer_cache_key(q_id: str, q_text: str, material: dict, language: str) -> str:
    q_hash = hashlib.sha256(q_text.encode("utf-8")).hexdigest()[:10]
    m_hash = (material.get("content_hash") or "nohash")[:10]
    return f"{q_id}|{q_hash}|{material['id']}|{m_hash}|{language}"


def _rows_for_editor(questions: list[dict]) -> list[dict]:
    """Convert question records into compact editable rows for st.data_editor."""
    rows = []
    for q in questions:
        rows.append(
            {
                "include": True,
                "id": q.get("id", ""),
                "section": q.get("section", ""),
                "question": q.get("question", ""),
                "topic": q.get("topic", "General"),
                "marks": q.get("marks"),
                "question_type": q.get("question_type", "Short Answer"),
                "topic_source": q.get("topic_source", "ai_inferred"),
                "marks_source": q.get("marks_source", "not_specified"),
                "question_source": q.get("question_source", "extracted"),
            }
        )
    return rows


def _render_question_editor(editor_key: str, questions: list[dict]) -> list[dict]:
    """Render an editable table for question text, topic, marks, and type."""
    edited = st.data_editor(
        _rows_for_editor(questions),
        key=editor_key,
        num_rows="dynamic",
        use_container_width=True,
        hide_index=True,
        column_order=["include", "section", "question", "topic", "marks", "question_type"],
        column_config={
            "include": st.column_config.CheckboxColumn("Keep", default=True),
            "section": st.column_config.TextColumn("No.", width="small"),
            "question": st.column_config.TextColumn("Question Text", width="large", required=True),
            "topic": st.column_config.TextColumn("Topic (edit to confirm)", width="medium"),
            "marks": st.column_config.NumberColumn("Marks", min_value=1, max_value=100, step=1),
            "question_type": st.column_config.SelectboxColumn(
                "Type",
                options=VALID_QUESTION_TYPES,
                default="Short Answer",
            ),
        },
    )
    if hasattr(edited, "to_dict"):
        return edited.to_dict("records")
    return list(edited)


def _render_grounded_answer_box(
    q_id: str,
    q_text: str,
    marks: int | None,
    selected_material: dict | None,
    language: str,
    key_prefix: str,
) -> None:
    """Reusable button + cached display for study-material-grounded PYQ answers."""
    if selected_material is None:
        st.caption("Upload a study material in **Study Materials** to generate grounded answers.")
        return

    cache_key = _answer_cache_key(q_id, q_text, selected_material, language)
    cached = st.session_state.pyq_answers_cache.get(cache_key)

    btn_label = "Regenerate Answer" if cached else "Generate Answer from Notes"
    if st.button(btn_label, key=f"{key_prefix}_gen_{q_id}"):
        with st.spinner("Generating grounded answer from your selected study material..."):
            res = generate_pyq_answer(
                question_text=q_text,
                material=selected_material,
                marks=marks,
                language=language,
            )
        if res["status"] in ("success", "warning"):
            st.session_state.pyq_answers_cache[cache_key] = res
            cached = res
        else:
            _show_notice(res["status"], res["answer"])

    if cached:
        with st.expander("View Grounded Answer from Your Notes", expanded=True):
            if cached["status"] == "warning":
                st.warning(cached["answer"])
            else:
                st.markdown(cached["answer"])
            if cached.get("sources"):
                st.caption(
                    f"Grounded in **{selected_material['name']}** ({len(cached['sources'])} excerpt(s))."
                )


st.title("📝 Previous Year Question (PYQ) Preparation")
st.caption(
    "Upload multiple question papers, edit extracted questions/topics/marks, detect "
    "repetitions across distinct papers, and generate answers strictly from your Study Materials."
)

if not is_api_key_configured():
    st.warning(
        "**Gemini API key not configured.** Add `GEMINI_API_KEY` to your local `.env` file "
        "or Streamlit secrets to extract questions and generate grounded answers."
    )

pending_notice = st.session_state.pop("pyq_notice", None)
if pending_notice:
    _show_notice(pending_notice[0], pending_notice[1])

sync_study_materials()
study_materials = [
    item for item in st.session_state.study_materials if not item.get("is_sample")
]
study_by_id = {item["id"]: item for item in study_materials}

if st.session_state.pyq_answer_material_id not in study_by_id:
    st.session_state.pyq_answer_material_id = study_materials[0]["id"] if study_materials else None
if st.session_state.pyq_language not in TUTOR_LANGUAGES:
    st.session_state.pyq_language = TUTOR_LANGUAGES[0]

saved_papers = load_pyq_papers()
all_questions = get_all_saved_questions(saved_papers)

upload_tab, trends_tab, repeated_tab, all_tab = st.tabs(
    [
        "📤 Upload & Papers",
        "📊 Trends & Priority",
        "🔁 Repeated Questions",
        "📚 All Questions",
    ]
)

# ---------------------------------------------------------------------------
# Tab 1: Upload Multiple PYQs, Review/Edit Before Saving, Manage Saved Papers
# ---------------------------------------------------------------------------
with upload_tab:
    st.info(
        "PYQ papers are stored separately inside `data/pyqs/` (`data/pyq_metadata.json`). "
        "Your **Study Materials** are never altered or deleted when managing PYQ papers."
    )

    with st.container(border=True):
        st.subheader("Upload Previous-Year Question Papers (PDF)")
        uploaded_pdfs = st.file_uploader(
            "Select one or more PYQ PDF files",
            type=["pdf"],
            accept_multiple_files=True,
            help="Scanned/image-only PDFs are rejected until OCR is added.",
        )

        u_col1, u_col2 = st.columns(2)
        with u_col1:
            default_subject = st.selectbox("Default Subject", DEFAULT_SUBJECTS, key="pyq_upload_subject")
        with u_col2:
            default_year = st.selectbox("Default Exam Year", DEFAULT_YEARS, index=1, key="pyq_upload_year")

        if st.button("Extract Questions for Review", key="pyq_extract_btn", type="primary"):
            if not uploaded_pdfs:
                st.warning("Please choose at least one PDF file first.")
            else:
                existing_draft_hashes = {d["content_hash"] for d in st.session_state.pyq_pending_drafts}
                for pdf_file in uploaded_pdfs:
                    pdf_bytes = pdf_file.getvalue()
                    file_hash = hashlib.sha256(pdf_bytes).hexdigest()
                    if file_hash in existing_draft_hashes:
                        st.warning(f"'{pdf_file.name}' is already waiting in Review below.")
                        continue
                    with st.spinner(f"Extracting questions from '{pdf_file.name}'..."):
                        extract_result = extract_pyq_draft(
                            filename=pdf_file.name,
                            file_bytes=pdf_bytes,
                            subject=default_subject,
                            year=default_year,
                        )
                    if extract_result["status"] == "success" and extract_result["draft"]:
                        st.session_state.pyq_pending_drafts.append(extract_result["draft"])
                        existing_draft_hashes.add(file_hash)
                        st.success(extract_result["message"])
                    else:
                        _show_notice(extract_result["status"], extract_result["message"])

    # Draft review & editing section before saving permanently.
    if st.session_state.pyq_pending_drafts:
        st.divider()
        st.subheader(f"Review & Edit Before Saving ({len(st.session_state.pyq_pending_drafts)} draft)")
        st.caption(
            "Verify extracted question text, **marks**, and **AI-inferred topics** before saving. "
            "Uncheck **Keep** to remove headers or mistakes."
        )

        for draft in list(st.session_state.pyq_pending_drafts):
            draft_id = draft["draft_id"]
            with st.container(border=True):
                st.markdown(f"**Draft:** `{draft['name']}` ({draft['size_kb']} KB)")
                if draft.get("was_truncated"):
                    st.warning(
                        f"Large paper ({draft['source_chars']:,} chars): sampled evenly from "
                        "beginning, middle, and end."
                    )

                d_col1, d_col2 = st.columns(2)
                with d_col1:
                    d_subject = st.text_input(
                        "Subject",
                        value=draft["subject"],
                        key=f"draft_subj_{draft_id}",
                    )
                with d_col2:
                    d_year = st.text_input(
                        "Exam Year",
                        value=str(draft["year"]),
                        key=f"draft_year_{draft_id}",
                    )

                edited_rows = _render_question_editor(f"draft_editor_{draft_id}", draft["questions"])

                btn_col1, btn_col2, _ = st.columns([1.6, 1, 3])
                with btn_col1:
                    if st.button("Save Paper to PYQ Library", key=f"draft_save_{draft_id}", type="primary", use_container_width=True):
                        status, msg, _ = save_pyq_draft(
                            draft=draft,
                            edited_rows=edited_rows,
                            subject=d_subject,
                            year=d_year,
                        )
                        if status == "success":
                            st.session_state.pyq_pending_drafts = [
                                d for d in st.session_state.pyq_pending_drafts if d["draft_id"] != draft_id
                            ]
                            st.session_state.pyq_notice = (status, msg)
                            st.rerun()
                        else:
                            _show_notice(status, msg)
                with btn_col2:
                    if st.button("Discard Draft", key=f"draft_discard_{draft_id}", use_container_width=True):
                        st.session_state.pyq_pending_drafts = [
                            d for d in st.session_state.pyq_pending_drafts if d["draft_id"] != draft_id
                        ]
                        st.rerun()

    st.divider()
    st.subheader(f"Saved PYQ Papers ({len(saved_papers)})")

    if not saved_papers:
        st.info("No PYQ papers saved yet. Upload one or more PDFs above to get started.")
        with st.expander("Preview Sample Demo PYQs (not saved)"):
            for sample in get_sample_pyq_questions():
                st.markdown(f"- **{sample['subject']} ({sample['year']}, {sample['marks']} marks):** {sample['question']}")
    else:
        for paper in saved_papers:
            pid = paper["id"]
            with st.container(border=True):
                info_col, action_col = st.columns([4, 1.4])
                with info_col:
                    st.markdown(f"**{paper['name']}**")
                    st.caption(
                        f"Subject: {paper['subject']} | Year: {paper['year']} | "
                        f"Questions: {len(paper.get('questions', []))} | Size: {paper['size_kb']} KB"
                    )
                    st.caption(
                        f"Uploaded: {paper.get('upload_date', 'Unknown')} | Stored path: `{paper.get('file_path', '')}`"
                    )
                with action_col:
                    if st.session_state.pyq_confirm_delete_id == pid:
                        c1, c2 = st.columns(2)
                        with c1:
                            if st.button("Confirm", key=f"pyq_confirm_del_{pid}", type="primary", use_container_width=True):
                                status, msg = delete_pyq_paper(pid)
                                st.session_state.pyq_confirm_delete_id = None
                                st.session_state.pyq_notice = (status, msg)
                                st.rerun()
                        with c2:
                            if st.button("Cancel", key=f"pyq_cancel_del_{pid}", use_container_width=True):
                                st.session_state.pyq_confirm_delete_id = None
                                st.rerun()
                    else:
                        if st.button("Remove", key=f"pyq_remove_{pid}", use_container_width=True):
                            st.session_state.pyq_confirm_delete_id = pid
                            st.rerun()

                with st.expander("View / Edit Extracted Questions"):
                    st.caption(
                        "Editing a topic or marks updates its label from AI-inferred/Extracted to Confirmed/Edited."
                    )
                    ep_col1, ep_col2 = st.columns(2)
                    with ep_col1:
                        edit_subj = st.text_input("Paper Subject", value=paper["subject"], key=f"edit_subj_{pid}")
                    with ep_col2:
                        edit_year = st.text_input("Paper Year", value=str(paper["year"]), key=f"edit_year_{pid}")
                    edited_saved = _render_question_editor(
                        f"saved_editor_{pid}", paper.get("questions", [])
                    )
                    if st.button("Save Changes", key=f"save_edits_{pid}"):
                        status, msg = update_paper_questions(pid, edited_saved, edit_subj, edit_year)
                        st.session_state.pyq_notice = (status, msg)
                        st.rerun()


# Shared analysis helper across Trends & Repeated tabs.
def _get_analysis_for_subject(subject_choice: str) -> tuple[list[dict], dict | None]:
    filtered_qs = [
        q for q in all_questions if subject_choice == "All" or q["subject"] == subject_choice
    ]
    if not filtered_qs:
        return [], None
    cache_key = make_analysis_cache_key(filtered_qs)
    cached = st.session_state.pyq_analysis_cache.get(cache_key)
    return filtered_qs, cached


available_subjects = ["All"] + sorted({p["subject"] for p in saved_papers})
if st.session_state.pyq_subject_filter not in available_subjects:
    st.session_state.pyq_subject_filter = "All"

# ---------------------------------------------------------------------------
# Tab 2: Topic Frequency & Revision Priority List
# ---------------------------------------------------------------------------
with trends_tab:
    if not all_questions:
        st.info("Upload and save at least one PYQ paper in **Upload & Papers** to view trends.")
    else:
        t_col1, t_col2 = st.columns([2, 1.5])
        with t_col1:
            selected_subject = st.selectbox(
                "Filter Subject for Analysis",
                options=available_subjects,
                key="pyq_subject_filter",
            )
        scoped_questions, cached_analysis = _get_analysis_for_subject(selected_subject)
        analysis_cache_key = make_analysis_cache_key(scoped_questions) if scoped_questions else ""

        with t_col2:
            st.write("")
            btn_text = "Re-run Pattern Analysis" if cached_analysis else "Analyze Patterns & Topics"
            if st.button(btn_text, key="pyq_analyze_btn", type="primary", use_container_width=True):
                with st.spinner("Grouping similar questions and calculating topic frequency..."):
                    analysis_res = analyze_pyq_patterns(scoped_questions)
                if analysis_res.get("data") is not None:
                    st.session_state.pyq_analysis_cache[analysis_cache_key] = analysis_res
                    cached_analysis = analysis_res
                else:
                    _show_notice(analysis_res["status"], analysis_res["message"])

        if not cached_analysis:
            st.info(
                "Click **Analyze Patterns & Topics** to group similar questions across distinct "
                "papers and build your exam revision priority list."
            )
        else:
            if cached_analysis.get("used_fallback"):
                st.warning(cached_analysis["message"])
            else:
                st.caption("Showing cached analysis (automatically refreshes if questions/topics change).")

            metrics = cached_analysis["data"]
            m1, m2, m3, m4 = st.columns(4)
            with m1:
                with st.container(border=True):
                    st.metric("Distinct Papers", metrics["total_papers"])
            with m2:
                with st.container(border=True):
                    st.metric("Extracted Questions", metrics["total_questions"])
            with m3:
                with st.container(border=True):
                    st.metric("Repeated Across Papers", metrics["repeated_count"])
            with m4:
                top_topic = metrics["topic_stats"][0]["topic"] if metrics["topic_stats"] else "—"
                with st.container(border=True):
                    st.metric("Top Topic", top_topic)

            st.subheader("Topic-Wise Frequency (Distinct Papers)")
            topic_stats = metrics["topic_stats"]
            if topic_stats:
                chart_data = {item["topic"]: item["paper_count"] for item in topic_stats}
                st.bar_chart(chart_data)

                st.subheader("Exam Revision Priority List")
                for item in topic_stats:
                    with st.container(border=True):
                        p_badge = (
                            "🔴 High Priority"
                            if item["priority"] == "High"
                            else ("🟡 Medium Priority" if item["priority"] == "Medium" else "🟢 Low Priority")
                        )
                        source_label = "Confirmed/Edited" if item["topic_source"] == "user_edited" else "AI-inferred"
                        marks_text = (
                            f"Total marks: {item['total_marks']}"
                            if item["total_marks"] is not None
                            else "Marks: Not specified"
                        )
                        st.markdown(f"**{item['topic']}** · *{p_badge}*")
                        st.caption(
                            f"Topic label: {source_label} | Appeared in **{item['paper_count']}** distinct paper(s) "
                            f"({item['question_count']} question(s)) | {marks_text} | Years: {', '.join(item['years'])}"
                        )

# ---------------------------------------------------------------------------
# Tab 3: Repeated & Similar Questions Across Distinct Papers
# ---------------------------------------------------------------------------
with repeated_tab:
    if not all_questions:
        st.info("Upload and save PYQ papers first to detect repeated questions.")
    else:
        scoped_questions, cached_analysis = _get_analysis_for_subject(
            st.session_state.pyq_subject_filter
        )
        if not cached_analysis:
            st.info(
                "Run **Analyze Patterns & Topics** in the **Trends & Priority** tab to detect "
                "repeated questions across distinct papers."
            )
        else:
            repeated = cached_analysis["data"]["repeated_clusters"]
            if not repeated:
                st.info(
                    "No questions were found repeating across 2 or more distinct papers yet. "
                    "(Duplicates inside the same paper are never counted as repeats.)"
                )
            else:
                # Grounded answer material selector.
                mat_col, lang_col = st.columns([3, 1.2])
                with mat_col:
                    if study_materials:
                        rep_mat_id = st.selectbox(
                            "Study Material for Grounded Answers",
                            options=list(study_by_id.keys()),
                            key="pyq_answer_material_id",
                            format_func=lambda mid: f"{study_by_id[mid]['name']} ({study_by_id[mid]['subject']})",
                        )
                        rep_material = study_by_id.get(rep_mat_id)
                    else:
                        rep_material = None
                        st.info("Upload notes in **Study Materials** to generate grounded answers.")
                with lang_col:
                    rep_lang = st.selectbox("Answer Language", options=TUTOR_LANGUAGES, key="pyq_language")

                st.subheader(f"Repeated Questions ({len(repeated)} group(s))")
                for idx, cluster in enumerate(repeated, start=1):
                    with st.container(border=True):
                        marks_txt = (
                            f"Combined marks: {cluster['total_marks']}"
                            if cluster["total_marks"] is not None
                            else "Marks: Not specified"
                        )
                        st.caption(
                            f"Repeated in **{cluster['paper_count']}** distinct paper(s) · "
                            f"Years: {', '.join(cluster['years_seen'])} · {marks_txt} · "
                            f"{_format_topic_badge(cluster['topic'], cluster['topic_source'])}"
                        )
                        st.markdown(f"**{idx}. {cluster['canonical_question']}**")
                        with st.expander(f"See all {cluster['question_count']} phrasing variation(s)"):
                            for member in cluster["members"]:
                                st.markdown(
                                    f"- **{member['paper_name']} ({member['year']})** — "
                                    f"{_format_marks_badge(member.get('marks'), member.get('marks_source', 'not_specified'))}: "
                                    f"{member['question']}"
                                )
                        _render_grounded_answer_box(
                            q_id=cluster["representative_id"],
                            q_text=cluster["canonical_question"],
                            marks=cluster["members"][0].get("marks"),
                            selected_material=rep_material,
                            language=rep_lang,
                            key_prefix=f"rep_{idx}",
                        )

# ---------------------------------------------------------------------------
# Tab 4: All Questions & Grounded Answers
# ---------------------------------------------------------------------------
with all_tab:
    if not all_questions:
        st.info("Upload and save PYQ papers in **Upload & Papers** to browse all extracted questions.")
    else:
        f1, f2, f3, f4 = st.columns(4)
        with f1:
            subj_f = st.selectbox("Subject", ["All"] + sorted({q["subject"] for q in all_questions}), key="pyq_all_subj")
        with f2:
            year_f = st.selectbox("Year", ["All"] + sorted({q["year"] for q in all_questions}, reverse=True), key="pyq_all_year")
        with f3:
            topic_f = st.selectbox("Topic", ["All"] + sorted({q["topic"] for q in all_questions}), key="pyq_all_topic")
        with f4:
            type_f = st.selectbox(
                "Type",
                ["All"] + sorted({q.get("question_type", "Short Answer") for q in all_questions}),
                key="pyq_all_type",
            )

        ans_material = study_by_id.get(st.session_state.pyq_answer_material_id) if study_materials else None
        if study_materials:
            a_col1, a_col2 = st.columns([3, 1.2])
            with a_col1:
                chosen_mid = st.selectbox(
                    "Reference Study Material for Answers",
                    options=list(study_by_id.keys()),
                    index=list(study_by_id.keys()).index(st.session_state.pyq_answer_material_id),
                    format_func=lambda mid: f"{study_by_id[mid]['name']} ({study_by_id[mid]['subject']})",
                    key="pyq_all_ans_mat",
                )
                ans_material = study_by_id.get(chosen_mid)
            with a_col2:
                ans_lang = st.selectbox(
                    "Language",
                    options=TUTOR_LANGUAGES,
                    index=TUTOR_LANGUAGES.index(st.session_state.pyq_language),
                    key="pyq_all_lang",
                )
        else:
            ans_lang = st.session_state.pyq_language
            st.caption("Upload files in **Study Materials** to generate grounded answers for PYQs.")

        filtered = [
            q
            for q in all_questions
            if (subj_f == "All" or q["subject"] == subj_f)
            and (year_f == "All" or q["year"] == year_f)
            and (topic_f == "All" or q["topic"] == topic_f)
            and (type_f == "All" or q.get("question_type", "Short Answer") == type_f)
        ]

        st.divider()
        st.subheader(f"Showing {len(filtered)} question(s)")

        if not filtered:
            st.info("No questions match those filters.")
        else:
            for q in filtered:
                qid = q["id"]
                is_done = qid in st.session_state.practiced_pyqs
                with st.container(border=True):
                    top_left, top_right = st.columns([4, 1.2])
                    with top_left:
                        sec_label = f" · {q['section']}" if q.get("section") else ""
                        st.caption(
                            f"{q['paper_name']} ({q['year']}){sec_label} · {q.get('question_type', 'Short Answer')} · "
                            f"{_format_marks_badge(q.get('marks'), q.get('marks_source', 'not_specified'))} · "
                            f"{_format_topic_badge(q['topic'], q.get('topic_source', 'ai_inferred'))}"
                        )
                        st.markdown(f"**{q['question']}**")
                    with top_right:
                        toggle_label = "✅ Practiced" if is_done else "Mark Practiced"
                        if st.button(toggle_label, key=f"pyq_toggle_{qid}", use_container_width=True):
                            if is_done:
                                st.session_state.practiced_pyqs.remove(qid)
                            else:
                                st.session_state.practiced_pyqs.append(qid)
                            st.rerun()

                    _render_grounded_answer_box(
                        q_id=qid,
                        q_text=q["question"],
                        marks=q.get("marks"),
                        selected_material=ans_material,
                        language=ans_lang,
                        key_prefix="all",
                    )
