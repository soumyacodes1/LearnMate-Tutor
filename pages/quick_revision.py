"""Quick Revision — summaries, key terms, and flashcards (placeholder)."""

import streamlit as st

from services.tutor_service import get_sample_revision_content

TOPICS = [
    "Thermodynamics Basics",
    "Linear Algebra & Eigenvalues",
    "OSI Networking Model",
    "Newton's Laws of Motion",
]

st.title("⚡ Quick Revision")
st.caption("Revise fast with summaries, key terms, and interactive flashcards.")

top_col1, top_col2 = st.columns([3, 1])
with top_col1:
    selected_topic = st.selectbox("Choose a Topic", TOPICS)
with top_col2:
    st.write("")
    already_reviewed = selected_topic in st.session_state.reviewed_topics
    btn_label = "✅ Reviewed" if already_reviewed else "Mark Reviewed"
    if st.button(btn_label, use_container_width=True):
        if already_reviewed:
            st.session_state.reviewed_topics.remove(selected_topic)
        else:
            st.session_state.reviewed_topics.append(selected_topic)
        st.rerun()

content = get_sample_revision_content(selected_topic)

summary_tab, terms_tab, flashcards_tab = st.tabs(["📄 Summary Notes", "🔑 Key Terms", "🗂️ Flashcards"])

with summary_tab:
    with st.container(border=True):
        st.subheader(f"Summary: {selected_topic}")
        for bullet in content["summary"]:
            st.markdown(f"- {bullet}")

with terms_tab:
    for entry in content["key_terms"]:
        with st.container(border=True):
            st.markdown(f"**{entry['term']}**")
            st.caption(entry["definition"])

with flashcards_tab:
    cards = content["flashcards"]
    card_idx = st.session_state.flashcard_index % len(cards)
    current_card = cards[card_idx]

    st.caption(f"Card {card_idx + 1} of {len(cards)}")
    with st.container(border=True):
        st.markdown(f"### {current_card['front']}")
        if st.session_state.flashcard_show_answer:
            st.info(current_card["back"])
        else:
            st.caption("Click **Show Answer** to flip this placeholder card.")

    nav1, nav2, nav3 = st.columns(3)
    with nav1:
        if st.button("← Previous", use_container_width=True):
            st.session_state.flashcard_index = (card_idx - 1) % len(cards)
            st.session_state.flashcard_show_answer = False
            st.rerun()
    with nav2:
        flip_label = "Hide Answer" if st.session_state.flashcard_show_answer else "Show Answer"
        if st.button(flip_label, type="primary", use_container_width=True):
            st.session_state.flashcard_show_answer = not st.session_state.flashcard_show_answer
            st.rerun()
    with nav3:
        if st.button("Next →", use_container_width=True):
            st.session_state.flashcard_index = (card_idx + 1) % len(cards)
            st.session_state.flashcard_show_answer = False
            st.rerun()
