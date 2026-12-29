"""Previous Year Question (PYQ) Preparation — placeholder UI."""

import streamlit as st

from services.tutor_service import get_sample_pyq_questions

st.title("📝 Previous Year Question (PYQ) Preparation")
st.caption("Filter sample exam questions and review model answer outlines.")

all_pyqs = get_sample_pyq_questions()

# Filters.
col1, col2, col3 = st.columns(3)
with col1:
    subject_filter = st.selectbox("Subject", ["All", "Physics", "Mathematics", "Computer Science"])
with col2:
    year_filter = st.selectbox("Year", ["All", "2024", "2023", "2022"])
with col3:
    type_filter = st.selectbox("Question Type", ["All", "Short Answer", "Long Answer", "MCQ"])

filtered = [
    q for q in all_pyqs
    if (subject_filter == "All" or q["subject"] == subject_filter)
    and (year_filter == "All" or q["year"] == year_filter)
    and (type_filter == "All" or q["type"] == type_filter)
]

st.divider()
st.subheader(f"Showing {len(filtered)} sample question(s)")

if not filtered:
    st.info("No sample questions match those filters. Try selecting **All**.")
else:
    for q in filtered:
        is_done = q["id"] in st.session_state.practiced_pyqs
        with st.container(border=True):
            top_left, top_right = st.columns([4, 1])
            with top_left:
                st.caption(f"{q['subject']} · {q['year']} · {q['type']} · {q['marks']} marks")
                st.markdown(f"**{q['question']}**")
            with top_right:
                button_label = "✅ Practiced" if is_done else "Mark Practiced"
                if st.button(button_label, key=f"pyq_toggle_{q['id']}", use_container_width=True):
                    if is_done:
                        st.session_state.practiced_pyqs.remove(q["id"])
                    else:
                        st.session_state.practiced_pyqs.append(q["id"])
                    st.rerun()

            with st.expander("View Placeholder Model Answer Outline"):
                st.markdown(q["outline"])
