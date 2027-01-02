"""Viva Practice — AI-powered oral examiner grounded in uploaded study materials."""

import streamlit as st

from services.rag_service import is_api_key_configured
from services.viva_service import (
    MAX_SCORE_PER_QUESTION,
    VALID_DIFFICULTIES,
    evaluate_viva_answer,
    generate_viva_questions,
    generate_viva_summary,
    make_viva_cache_key,
)
from utils.session import TUTOR_LANGUAGES, sync_study_materials


def _show_notice(status: str, message: str) -> None:
    """Display a status message with the matching Streamlit alert widget."""
    if status == "success":
        st.success(message)
    elif status == "warning":
        st.warning(message)
    else:
        st.error(message)


def _reset_viva_session() -> None:
    """Clear the active viva session and return to setup cleanly."""
    st.session_state.viva_active = False
    st.session_state.viva_questions = []
    st.session_state.viva_index = 0
    st.session_state.viva_session_material = None
    st.session_state.viva_session_meta = {}
    st.session_state.viva_evaluations = {}
    st.session_state.viva_summary = None
    st.session_state.viva_counted_completed = False
    st.session_state.viva_answer_version += 1


def _finalize_viva_session(material: dict, questions: list[dict], meta: dict) -> None:
    """Generate final score report and increment Dashboard counter exactly once."""
    with st.spinner("Calculating final score and preparing examiner summary..."):
        summary_result = generate_viva_summary(
            material=material,
            questions=questions,
            evaluations=st.session_state.viva_evaluations,
            difficulty=meta.get("difficulty", "Medium"),
            language=meta.get("language", "English"),
        )
    st.session_state.viva_summary = summary_result
    st.session_state.viva_active = False
    if not st.session_state.viva_counted_completed:
        st.session_state.viva_completed += 1
        st.session_state.viva_counted_completed = True
    st.rerun()


def _render_evaluation_card(evaluation: dict) -> None:
    """Display a structured evaluation result for a single viva answer."""
    score = evaluation["score"]
    verdict = evaluation["verdict"]
    summary_line = f"**Score: {score} / {MAX_SCORE_PER_QUESTION}** · *{verdict}*"

    if score >= 8:
        st.success(summary_line)
    elif score >= 6:
        st.info(summary_line)
    else:
        st.warning(summary_line)

    st.markdown(evaluation["feedback"])

    col_left, col_right = st.columns(2)
    with col_left:
        st.markdown("**Strengths**")
        if evaluation.get("strengths"):
            for point in evaluation["strengths"]:
                st.markdown(f"- {point}")
        else:
            st.caption("No strong points identified yet.")
    with col_right:
        st.markdown("**Missing / Needs Improvement**")
        if evaluation.get("missing_points"):
            for point in evaluation["missing_points"]:
                st.markdown(f"- {point}")
        else:
            st.caption("Nothing major missed!")

    if evaluation.get("ideal_answer"):
        with st.expander("View Ideal Answer"):
            st.markdown(evaluation["ideal_answer"])


st.title("🧑‍🏫 Viva Practice")
st.caption(
    "Practice an interactive AI oral exam grounded strictly in your uploaded study materials."
)

if not is_api_key_configured():
    st.warning(
        "**Gemini API key not configured.** Add `GEMINI_API_KEY` to your local `.env` file "
        "or Streamlit secrets to start a viva session."
    )

# Display any one-time notice preserved across reruns.
pending_notice = st.session_state.pop("viva_notice", None)
if pending_notice:
    _show_notice(pending_notice[0], pending_notice[1])

sync_study_materials()
uploaded_materials = [
    item for item in st.session_state.study_materials if not item.get("is_sample")
]

# ---------------------------------------------------------------------------
# View 1: Final Score & Summary Report
# ---------------------------------------------------------------------------
if st.session_state.viva_summary is not None:
    summary_result = st.session_state.viva_summary
    scores = summary_result["scores"]
    guidance = summary_result["guidance"]
    session_material = st.session_state.viva_session_material or {"name": "Study Material"}
    session_meta = st.session_state.viva_session_meta or {}
    questions = st.session_state.viva_questions
    evaluations = st.session_state.viva_evaluations

    st.subheader(f"Final Viva Report — {session_material['name']}")
    st.caption(
        f"Difficulty: {session_meta.get('difficulty', 'Medium')} · "
        f"Language: {session_meta.get('language', 'English')}"
    )

    if summary_result.get("status") == "warning":
        st.warning(summary_result.get("message", "Showing basic summary feedback."))

    metric_col1, metric_col2, metric_col3 = st.columns(3)
    with metric_col1:
        with st.container(border=True):
            st.metric("Total Score", f"{scores['earned_points']} / {scores['max_total_points']}")
    with metric_col2:
        with st.container(border=True):
            st.metric("Percentage", f"{scores['percentage']:.1f}%")
    with metric_col3:
        with st.container(border=True):
            st.metric("Questions Answered", f"{scores['answered_count']} / {scores['total_questions']}")

    with st.container(border=True):
        st.markdown("#### Examiner Summary")
        if scores["percentage"] >= 75:
            st.success(guidance["overall_comment"])
        elif scores["percentage"] >= 50:
            st.info(guidance["overall_comment"])
        else:
            st.warning(guidance["overall_comment"])

        s_col1, s_col2 = st.columns(2)
        with s_col1:
            st.markdown("**Weak Topics to Revise**")
            if guidance.get("weak_topics"):
                for topic in guidance["weak_topics"]:
                    st.markdown(f"- {topic}")
            else:
                st.caption("No weak topics flagged — great job!")
        with s_col2:
            st.markdown("**Improvement Suggestions**")
            if guidance.get("improvement_tips"):
                for tip in guidance["improvement_tips"]:
                    st.markdown(f"- {tip}")
            else:
                st.caption("Keep practicing consistently.")

        if guidance.get("next_step"):
            st.caption(f"**Recommended Next Step:** {guidance['next_step']}")

    st.subheader("Question-by-Question Review")
    for idx, q in enumerate(questions):
        record = evaluations.get(idx)
        if record:
            ev = record["evaluation"]
            header = f"Q{idx + 1}: {q['question']} — {ev['score']}/{MAX_SCORE_PER_QUESTION} ({ev['verdict']})"
        else:
            header = f"Q{idx + 1}: {q['question']} — Unanswered (0/{MAX_SCORE_PER_QUESTION})"

        with st.expander(header):
            if record:
                st.markdown("**Your Answer:**")
                st.markdown(f"> {record['student_answer']}")
                _render_evaluation_card(record["evaluation"])
            else:
                st.info("This question was not answered during the session (scored 0/10).")

    st.divider()
    act_col1, act_col2, act_col3 = st.columns(3)
    with act_col1:
        if st.button("Start New Viva", key="viva_start_new", type="primary", use_container_width=True):
            _reset_viva_session()
            st.rerun()
    with act_col2:
        st.page_link("pages/quick_revision.py", label="Open Quick Revision →")
    with act_col3:
        st.page_link("pages/voice_tutor.py", label="Discuss with Voice Tutor →")

# ---------------------------------------------------------------------------
# View 2: Active One-at-a-Time Viva Session
# ---------------------------------------------------------------------------
elif st.session_state.viva_active and st.session_state.viva_questions:
    questions = st.session_state.viva_questions
    evaluations = st.session_state.viva_evaluations
    session_material = st.session_state.viva_session_material
    session_meta = st.session_state.viva_session_meta
    idx = st.session_state.viva_index
    total = len(questions)
    answered_count = len(evaluations)

    st.caption(
        f"**Document:** {session_material['name']} · "
        f"Difficulty: {session_meta.get('difficulty', 'Medium')} · "
        f"Language: {session_meta.get('language', 'English')}"
    )

    if session_meta.get("was_truncated"):
        st.warning(
            f"This document is very large ({session_meta.get('source_chars', 0):,} characters). "
            "Questions were generated from evenly sampled sections of the file."
        )

    st.progress(
        answered_count / total if total else 0.0,
        text=f"Question {idx + 1} of {total} · Evaluated: {answered_count}/{total}",
    )

    current_q = questions[idx]
    existing_record = evaluations.get(idx)
    is_last_question = idx >= total - 1

    with st.container(border=True):
        if current_q.get("topic_hint"):
            st.caption(f"Topic focus: **{current_q['topic_hint']}**")
        st.markdown(f"### Q{idx + 1}: {current_q['question']}")

        if existing_record:
            st.markdown("**Your Submitted Answer**")
            st.markdown(f"> {existing_record['student_answer']}")
            st.divider()
            _render_evaluation_card(existing_record["evaluation"])
        else:
            answer_key = f"viva_answer_{st.session_state.viva_answer_version}_{idx}"
            student_answer = st.text_area(
                "Type your answer",
                key=answer_key,
                placeholder="Explain your answer clearly as if speaking to an examiner...",
                height=140,
            )

            if st.button("Evaluate Answer", key=f"viva_eval_btn_{idx}", type="primary"):
                if not student_answer.strip():
                    st.warning("Please type an answer before clicking **Evaluate Answer**.")
                else:
                    with st.spinner("Evaluating your answer against the study material..."):
                        eval_result = evaluate_viva_answer(
                            material=session_material,
                            question=current_q["question"],
                            expected_points=current_q.get("expected_points", []),
                            student_answer=student_answer,
                            difficulty=session_meta.get("difficulty", "Medium"),
                            language=session_meta.get("language", "English"),
                        )
                    if eval_result["status"] == "success":
                        st.session_state.viva_evaluations[idx] = {
                            "student_answer": student_answer.strip(),
                            "evaluation": eval_result["data"],
                        }
                        st.rerun()
                    else:
                        _show_notice(eval_result["status"], eval_result["message"])

    # Navigation controls.
    nav_col1, nav_col2, nav_col3 = st.columns(3)
    with nav_col1:
        if st.button("← Previous", key="viva_prev_btn", use_container_width=True, disabled=(idx == 0)):
            st.session_state.viva_index -= 1
            st.rerun()
    with nav_col2:
        if is_last_question:
            if st.button(
                "View Final Score & Summary",
                key="viva_finish_btn",
                type="primary" if existing_record else "secondary",
                use_container_width=True,
                disabled=(answered_count == 0),
            ):
                _finalize_viva_session(session_material, questions, session_meta)
        else:
            if st.button("Next Question →", key="viva_next_btn", use_container_width=True):
                st.session_state.viva_index += 1
                st.rerun()
    with nav_col3:
        end_label = "Finish Early & Score" if answered_count > 0 else "Cancel Viva"
        if st.button(end_label, key="viva_end_early_btn", use_container_width=True):
            if answered_count > 0:
                _finalize_viva_session(session_material, questions, session_meta)
            else:
                _reset_viva_session()
                st.session_state.viva_notice = ("warning", "Viva session cancelled (no answers evaluated).")
                st.rerun()

# ---------------------------------------------------------------------------
# View 3: Session Setup
# ---------------------------------------------------------------------------
else:
    if not uploaded_materials:
        st.info(
            "No uploaded study materials found yet. Upload a PDF, PPTX, DOCX, TXT, or MD "
            "file first to start a grounded viva session."
        )
        st.page_link("pages/materials.py", label="Go to Study Materials →")
        st.stop()

    materials_by_id = {item["id"]: item for item in uploaded_materials}
    material_ids = list(materials_by_id.keys())

    # Safely initialize/reset keyed widget values before creating selectboxes.
    if st.session_state.viva_material_id not in materials_by_id:
        st.session_state.viva_material_id = material_ids[0]
    if st.session_state.viva_difficulty not in VALID_DIFFICULTIES:
        st.session_state.viva_difficulty = "Medium"
    if st.session_state.viva_language not in TUTOR_LANGUAGES:
        st.session_state.viva_language = TUTOR_LANGUAGES[0]
    if st.session_state.viva_count not in [3, 4, 5]:
        st.session_state.viva_count = 4

    with st.container(border=True):
        st.subheader("Configure Mock Viva")
        selected_id = st.selectbox(
            "Study Material",
            options=material_ids,
            key="viva_material_id",
            format_func=lambda mid: (
                f"{materials_by_id[mid]['name']} "
                f"({materials_by_id[mid]['file_type']} · {materials_by_id[mid]['subject']})"
            ),
        )

        col1, col2, col3 = st.columns(3)
        with col1:
            difficulty = st.selectbox(
                "Difficulty",
                options=VALID_DIFFICULTIES,
                key="viva_difficulty",
            )
        with col2:
            language = st.selectbox(
                "Language",
                options=TUTOR_LANGUAGES,
                key="viva_language",
            )
        with col3:
            count = st.selectbox(
                "Questions",
                options=[3, 4, 5],
                key="viva_count",
            )

        selected_material = materials_by_id[selected_id]
        cache_key = make_viva_cache_key(selected_material, difficulty, count, language)
        has_cached = cache_key in st.session_state.viva_question_cache

        force_fresh = False
        if has_cached:
            force_fresh = st.checkbox(
                "Generate fresh questions (ignore cached set for this configuration)",
                value=False,
            )

        if st.button("Start Mock Viva", key="viva_start_btn", type="primary"):
            if has_cached and not force_fresh:
                result = st.session_state.viva_question_cache[cache_key]
            else:
                with st.spinner("Preparing grounded viva questions from your study material..."):
                    result = generate_viva_questions(
                        material=selected_material,
                        difficulty=difficulty,
                        count=count,
                        language=language,
                    )
                if result["status"] == "success":
                    st.session_state.viva_question_cache[cache_key] = result

            if result["status"] == "success" and result.get("data", {}).get("questions"):
                st.session_state.viva_questions = result["data"]["questions"]
                st.session_state.viva_index = 0
                st.session_state.viva_active = True
                st.session_state.viva_session_material = selected_material.copy()
                st.session_state.viva_session_meta = {
                    "difficulty": difficulty,
                    "language": language,
                    "count": count,
                    "was_truncated": result.get("was_truncated", False),
                    "source_chars": result.get("source_chars", 0),
                }
                st.session_state.viva_evaluations = {}
                st.session_state.viva_summary = None
                st.session_state.viva_counted_completed = False
                st.session_state.viva_answer_version += 1
                st.rerun()
            else:
                _show_notice(result["status"], result["message"])

    st.info(
        "Configure your session above and click **Start Mock Viva** to begin. "
        "Questions are asked one at a time, evaluated strictly against your notes, "
        "and summarized with a final score and improvement tips."
    )
