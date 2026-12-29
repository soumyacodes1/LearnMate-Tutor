"""Ask My Notes — Gemini-powered RAG Q&A grounded in uploaded study materials."""

import streamlit as st

from services.rag_service import is_api_key_configured
from services.tutor_service import answer_question_from_notes
from utils.session import sync_study_materials

st.title("💬 Ask My Notes")
st.caption("Ask questions answered strictly from your selected uploaded study material.")

sync_study_materials()
uploaded_materials = [
    item for item in st.session_state.study_materials if not item.get("is_sample")
]

# Show a safe setup notice if GEMINI_API_KEY is not configured yet.
if not is_api_key_configured():
    st.warning(
        "**Gemini API key not configured.** Copy `.env.example` to `.env`, add your "
        "`GEMINI_API_KEY`, and restart LearnMate to ask questions from your notes."
    )

# Stop cleanly when no real files have been uploaded yet.
if not uploaded_materials:
    st.info(
        "No uploaded study materials found yet. Upload a PDF, PPTX, DOCX, TXT, or MD "
        "file first (demo sample items cannot be queried with AI)."
    )
    st.page_link("pages/materials.py", label="Go to Study Materials →")
    st.stop()

# Map material IDs to entries so each document keeps its own isolated chat history.
materials_by_id = {item["id"]: item for item in uploaded_materials}
material_ids = list(materials_by_id.keys())

tool_col1, tool_col2 = st.columns([3, 1])
with tool_col1:
    selected_id = st.selectbox(
        "Reference Material",
        options=material_ids,
        format_func=lambda mid: (
            f"{materials_by_id[mid]['name']} "
            f"({materials_by_id[mid]['file_type']} · {materials_by_id[mid]['subject']})"
        ),
    )
selected_material = materials_by_id[selected_id]

with tool_col2:
    st.write("")
    if st.button("Clear Chat", use_container_width=True):
        st.session_state.notes_chats[selected_id] = []
        st.rerun()

# Retrieve or initialize chat history for the selected document.
doc_chat = st.session_state.notes_chats.setdefault(selected_id, [])

# Quick sample prompts so beginners can test the flow in one click.
st.caption("Try a sample question:")
prompt_cols = st.columns(3)
sample_prompts = [
    "Summarize the main concepts in this note.",
    "List 3 important exam questions from this topic.",
    "Explain the hardest definition simply.",
]
clicked_prompt = None
for col, text in zip(prompt_cols, sample_prompts):
    with col:
        if st.button(text, use_container_width=True):
            clicked_prompt = text

st.divider()

# Display welcome prompt or conversation history.
if not doc_chat:
    with st.chat_message("assistant"):
        st.markdown(
            f"Hi {st.session_state.student_name}! Ask me anything about "
            f"**{selected_material['name']}**. I will answer using only the content "
            "inside this file and show the exact excerpts used."
        )

for message in doc_chat:
    with st.chat_message(message["role"]):
        st.markdown(message["content"])
        if message["role"] == "assistant":
            sources = message.get("sources") or []
            cache_note = message.get("cache_note")
            if cache_note:
                st.caption(cache_note)
            if sources:
                with st.expander(f"Sources Used from Your Notes ({len(sources)} excerpts)"):
                    for src in sources:
                        label = src["chunk_id"]
                        if src.get("section"):
                            label = f"{label} · {src['section']}"
                        st.markdown(f"**{label}** — Relevance: `{src['score']:.2f}`")
                        st.text(src["text"])

# Accept input from either chat box or sample prompt button.
user_question = st.chat_input("Ask a question about the selected document...")
active_question = clicked_prompt or user_question

if active_question:
    # Keep a snapshot of prior messages before appending the new question.
    prior_history = doc_chat.copy()
    doc_chat.append({"role": "user", "content": active_question})

    with st.spinner("Searching your notes and generating a grounded answer..."):
        result = answer_question_from_notes(
            question=active_question,
            material=selected_material,
            tutor_style=st.session_state.tutor_style,
            chat_history=prior_history,
        )

    cache_note = ""
    if result["status"] in ("success", "warning"):
        cache_note = (
            "Embeddings reused from local cache."
            if result["cache_reused"]
            else "Embeddings generated and cached locally for future questions."
        )

    if result["status"] == "error":
        reply_content = f"⚠️ {result['answer']}"
    else:
        reply_content = result["answer"]

    doc_chat.append(
        {
            "role": "assistant",
            "content": reply_content,
            "sources": result["sources"],
            "cache_note": cache_note,
        }
    )
    st.rerun()
