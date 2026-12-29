"""Main entry point for LearnMate — AI-powered Personalized Voice Tutor.

Run this app with:
    streamlit run app.py
"""

import streamlit as st

from utils.session import init_session_state

# Configure browser tab title, icon, and layout once at the app entry point.
st.set_page_config(
    page_title="LearnMate | Personalized Voice Tutor",
    page_icon="🎓",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Set up default in-memory session state values.
init_session_state()

# Define app pages grouped into clear sidebar sections.
dashboard_page = st.Page("pages/dashboard.py", title="Dashboard", icon="🏠", default=True)

materials_page = st.Page("pages/materials.py", title="Study Materials", icon="📚")
ask_notes_page = st.Page("pages/ask_notes.py", title="Ask My Notes", icon="💬")
quick_revision_page = st.Page("pages/quick_revision.py", title="Quick Revision", icon="⚡")

voice_tutor_page = st.Page("pages/voice_tutor.py", title="Voice Tutor", icon="🎙️")
viva_practice_page = st.Page("pages/viva_practice.py", title="Viva Practice", icon="🧑‍🏫")
pyq_prep_page = st.Page("pages/pyq_prep.py", title="PYQ Preparation", icon="📝")
numerical_solver_page = st.Page("pages/numerical_solver.py", title="Numerical Solver", icon="🧮")

navigation = st.navigation(
    {
        "Overview": [dashboard_page],
        "Study Hub": [materials_page, ask_notes_page, quick_revision_page],
        "Practice & Tutoring": [
            voice_tutor_page,
            viva_practice_page,
            pyq_prep_page,
            numerical_solver_page,
        ],
    }
)

# Sidebar branding and prototype status.
with st.sidebar:
    st.divider()
    st.caption(f"**Student:** {st.session_state.student_name}")
    st.caption(f"**Tutor Style:** {st.session_state.tutor_style}")
    st.info("Prototype mode: placeholder data only (no API, DB, or live voice yet).")

navigation.run()
