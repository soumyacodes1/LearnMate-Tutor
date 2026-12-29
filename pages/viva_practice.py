"""Viva Practice — mock oral exam UI with placeholder questions."""

import streamlit as st

from services.tutor_service import get_sample_viva_questions

st.title("🧑‍🏫 Viva Practice")
st.caption("Prepare for oral exams with guided practice questions and feedback.")

# Setup section.
with st.container(border=True):
    st.subheader("Configure Mock Viva")
    col1, col2, col3, col4 = st.columns([1.5, 2, 1, 1])

    with col1:
        subject = st.selectbox("Subject", ["Physics", "Mathematics", "Computer Science", "Chemistry"])
    with col2:
        topic = st.text_input("Topic", value="Thermodynamics")
    with col3:
        difficulty = st.selectbox("Difficulty", ["Easy", "Medium", "Hard"])
    with col4:
        count = st.selectbox("Questions", [3, 4, 5])

    if st.button("Start Mock Viva", type="primary"):
        clean_topic = topic.strip() or subject
        st.session_state.viva_questions = get_sample_viva_questions(clean_topic, difficulty, count)
        st.session_state.viva_index = 0
        st.success(f"Loaded {count} sample viva questions for '{clean_topic}'.")

st.divider()

if st.session_state.pop("viva_finished_notice", False):
    st.success("Mock viva marked complete for this session!")

# Active mock viva section.
questions = st.session_state.viva_questions
if not questions:
    st.info("Configure your session above and click **Start Mock Viva** to begin.")
else:
    idx = st.session_state.viva_index
    total = len(questions)
    st.progress((idx + 1) / total, text=f"Question {idx + 1} of {total}")

    with st.container(border=True):
        st.markdown(f"### Q{idx + 1}: {questions[idx]}")
        st.caption("Voice answer recording will be added in a future update.")
        answer = st.text_area(
            "Type your practice answer",
            key=f"viva_answer_{idx}",
            placeholder="Explain your answer clearly as if speaking to an examiner...",
            height=130,
        )

        action_col1, action_col2, action_col3 = st.columns(3)
        with action_col1:
            if st.button("Check Answer (Demo)", use_container_width=True):
                if answer.strip():
                    st.success(
                        "**[Placeholder Feedback]** Good attempt! In the full version, LearnMate "
                        "will evaluate clarity, key concepts, and follow-up questions."
                    )
                else:
                    st.warning("Type a short answer first to preview feedback.")
        with action_col2:
            if st.button("Next Question →", use_container_width=True, disabled=(idx >= total - 1)):
                st.session_state.viva_index += 1
                st.rerun()
        with action_col3:
            if st.button("Finish Session", use_container_width=True):
                st.session_state.viva_completed += 1
                st.session_state.viva_questions = []
                st.session_state.viva_index = 0
                st.session_state.viva_finished_notice = True
                st.rerun()
