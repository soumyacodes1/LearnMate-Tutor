"""Home dashboard page for LearnMate."""

import streamlit as st

from utils.session import TUTOR_STYLES

st.title(f"🎓 Welcome to LearnMate, {st.session_state.student_name}!")
st.caption(
    "Your AI-powered Personalized Voice Tutor — currently running as a clean UI prototype "
    "with placeholder content."
)

# High-level session metrics.
col1, col2, col3, col4 = st.columns(4)
with col1:
    with st.container(border=True):
        st.metric("Study Materials", len(st.session_state.study_materials))
with col2:
    with st.container(border=True):
        st.metric("Tutor Style", st.session_state.tutor_style)
with col3:
    with st.container(border=True):
        st.metric("Viva Sessions", st.session_state.viva_completed)
with col4:
    with st.container(border=True):
        st.metric("Topics Revised", len(st.session_state.reviewed_topics))

st.divider()

# Quick navigation cards for all planned features.
st.subheader("Explore Features")

features = [
    ("📚 Study Materials", "Upload and organize your PDFs, notes, and summaries.", "pages/materials.py"),
    ("💬 Ask My Notes", "Ask questions and get answers grounded in your notes.", "pages/ask_notes.py"),
    ("🎙️ Voice Tutor", "Preview personalized tutoring with future voice interaction.", "pages/voice_tutor.py"),
    ("🧑‍🏫 Viva Practice", "Practice oral exam questions with structured feedback.", "pages/viva_practice.py"),
    ("📝 PYQ Preparation", "Filter and practice Previous Year Questions by subject.", "pages/pyq_prep.py"),
    ("🧮 Numerical Solver", "View step-by-step Given, Formula, Steps, and Answer layouts.", "pages/numerical_solver.py"),
    ("⚡ Quick Revision", "Review summary bullets, key terms, and flashcards.", "pages/quick_revision.py"),
]

left_col, right_col = st.columns(2)
for index, (title, description, page_path) in enumerate(features):
    target_col = left_col if index % 2 == 0 else right_col
    with target_col:
        with st.container(border=True):
            st.markdown(f"**{title}**")
            st.caption(description)
            st.page_link(page_path, label="Open feature →")

st.divider()

# Simple in-memory personalization and recent materials preview.
settings_col, recent_col = st.columns([1, 1.3])

with settings_col:
    with st.container(border=True):
        st.subheader("Quick Personalization")
        name_input = st.text_input("Your Name", value=st.session_state.student_name)
        style_input = st.selectbox(
            "Preferred Tutor Style",
            options=TUTOR_STYLES,
            index=TUTOR_STYLES.index(st.session_state.tutor_style),
        )
        if st.button("Save Preferences (Session)", use_container_width=True):
            st.session_state.student_name = name_input.strip() or "Student"
            st.session_state.tutor_style = style_input
            st.session_state.prefs_saved = True
            st.rerun()
        if st.session_state.pop("prefs_saved", False):
            st.success("Preferences updated for this session.")

with recent_col:
    with st.container(border=True):
        st.subheader("Recent Study Materials")
        if not st.session_state.study_materials:
            st.info("No materials yet. Head to Study Materials to add one.")
        else:
            for item in st.session_state.study_materials[:4]:
                badge = " (sample)" if item.get("is_sample") else ""
                st.markdown(
                    f"- **{item['name']}**{badge} — {item['subject']} · "
                    f"{item['file_type']} · {item['size_kb']} KB"
                )
