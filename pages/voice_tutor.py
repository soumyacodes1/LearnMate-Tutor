"""Personalized AI Voice Tutor — Phase 3 (Gemini tutor + optional RAG + TTS + STT)."""

import hashlib
import inspect

import streamlit as st
import streamlit.components.v1 as components

from services.rag_service import is_api_key_configured
from services.tutor_service import answer_tutor_message
from services.voice_service import (
    get_voice_status_message,
    is_stt_available,
    is_tts_available,
    synthesize_speech,
    transcribe_audio,
)
from utils.session import TUTOR_LANGUAGES, TUTOR_STYLES, sync_study_materials


def _make_tts_cache_key(text: str, language: str, speed: float) -> str:
    """Create a short key matching a reply's text, language, and speed."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return f"{digest}|{language}|{speed}"


def _clear_active_audio() -> None:
    """Reset the active audio player state."""
    st.session_state.tts_audio_bytes = None
    st.session_state.tts_audio_msg_idx = None
    st.session_state.tts_audio_meta = ""


def _clear_stt_draft() -> None:
    """Clear any recognized voice draft and advance editor key safely."""
    st.session_state.stt_draft_text = ""
    st.session_state.stt_editor_version += 1


def _show_alert(status: str, message: str) -> None:
    """Display a status tuple using the matching Streamlit alert widget."""
    if status == "success":
        st.success(message)
    elif status == "warning":
        st.warning(message)
    else:
        st.error(message)


def _generate_and_play(msg_idx: int, text: str, language: str, speed: float) -> None:
    """Synthesize MP3 speech (or reuse matching bytes) and mark it active."""
    expected_key = _make_tts_cache_key(text, language, speed)
    if (
        st.session_state.tts_audio_bytes is not None
        and st.session_state.tts_audio_meta == expected_key
    ):
        st.session_state.tts_audio_msg_idx = msg_idx
        return

    with st.spinner("Generating spoken reply..."):
        status, audio_bytes, message = synthesize_speech(
            text=text,
            language=language,
            speed=speed,
        )

    if status == "success" and audio_bytes:
        st.session_state.tts_audio_bytes = audio_bytes
        st.session_state.tts_audio_msg_idx = msg_idx
        st.session_state.tts_audio_meta = expected_key
    else:
        _clear_active_audio()
        st.session_state.tts_notice = (status, message)


st.title("🎙️ Personalized Voice Tutor")
st.caption(
    "Interactive AI tutor with voice input (STT), spoken replies (TTS), General Tutor Mode, "
    "and optional study-material grounding."
)

# Voice capability status banner.
tts_ready = is_tts_available()
stt_widget_supported = hasattr(st, "audio_input")
stt_ready = stt_widget_supported and is_stt_available()

if tts_ready and stt_ready:
    st.info(f"🎙️ **Voice Status:** {get_voice_status_message()}")
else:
    st.warning(f"🔇 **Voice Status:** {get_voice_status_message()}")

if not stt_widget_supported:
    st.warning(
        "Your installed Streamlit version does not include `st.audio_input`. "
        "Upgrade dependencies with `pip install -r requirements.txt` to enable voice recording."
    )

if not is_api_key_configured():
    st.warning(
        "**Gemini API key not configured.** Copy `.env.example` to `.env`, add your "
        "`GEMINI_API_KEY`, and restart LearnMate to use tutoring and speech-to-text."
    )

# Show any one-time notices preserved across a rerun.
tts_notice = st.session_state.pop("tts_notice", None)
if tts_notice:
    _show_alert(tts_notice[0], tts_notice[1])

stt_notice = st.session_state.pop("stt_notice", None)
if stt_notice:
    _show_alert(stt_notice[0], stt_notice[1])

# Load real uploaded materials for optional Notes-Grounded Mode.
sync_study_materials()
uploaded_materials = [
    item for item in st.session_state.study_materials if not item.get("is_sample")
]
materials_by_id = {item["id"]: item for item in uploaded_materials}

# Reset stale material selection if a previously selected file was deleted.
if (
    st.session_state.tutor_material_id is not None
    and st.session_state.tutor_material_id not in materials_by_id
):
    st.session_state.tutor_material_id = None

material_options = [None] + list(materials_by_id.keys())

# Tutor settings panel.
with st.container(border=True):
    st.subheader("Tutor Settings")
    col1, col2, col3 = st.columns(3)

    with col1:
        selected_style = st.selectbox(
            "Teaching Style",
            options=TUTOR_STYLES,
            index=TUTOR_STYLES.index(st.session_state.tutor_style),
        )
    with col2:
        selected_language = st.selectbox(
            "Language",
            options=TUTOR_LANGUAGES,
            index=TUTOR_LANGUAGES.index(st.session_state.tutor_language),
        )
    with col3:
        selected_speed = st.slider(
            "Speaking Speed",
            min_value=0.75,
            max_value=1.5,
            value=float(st.session_state.tutor_speed),
            step=0.25,
            help="Controls both explanation pacing and spoken audio playback speed.",
        )

    selected_material_id = st.selectbox(
        "Study Material (Optional — for Notes-Grounded Mode)",
        options=material_options,
        index=material_options.index(st.session_state.tutor_material_id),
        format_func=lambda mid: (
            "None — General Tutor Mode"
            if mid is None
            else (
                f"{materials_by_id[mid]['name']} "
                f"({materials_by_id[mid]['file_type']} · {materials_by_id[mid]['subject']})"
            )
        ),
    )

    auto_speak = st.toggle(
        "Auto-speak new replies",
        value=bool(st.session_state.tts_auto_play),
        disabled=not tts_ready,
        help="When enabled, new tutor replies are automatically converted to speech and played.",
    )

    st.session_state.tutor_language = selected_language
    st.session_state.tutor_speed = selected_speed
    st.session_state.tutor_material_id = selected_material_id
    st.session_state.tts_auto_play = auto_speak

    if selected_style != st.session_state.tutor_style:
        st.session_state.tutor_style = selected_style
        st.rerun()

    if not uploaded_materials:
        st.caption(
            "Upload PDF, PPTX, DOCX, TXT, or MD files in **Study Materials** to enable "
            "Notes-Grounded Mode."
        )

    if st.button("Clear Tutor Conversation", use_container_width=True):
        st.session_state.tutor_chat = []
        _clear_active_audio()
        _clear_stt_draft()
        st.rerun()

selected_material = (
    materials_by_id.get(selected_material_id) if selected_material_id else None
)

# Beginner-friendly starter prompts adapt to the active mode.
st.caption("Try a starter prompt:")
prompt_cols = st.columns(3)
if selected_material is not None:
    starter_prompts = [
        "Explain the main concept from these notes simply.",
        "Give me an example mentioned in these notes.",
        "Quiz me with 2 short questions from these notes.",
    ]
else:
    starter_prompts = [
        "Explain Ohm's Law like I'm a beginner.",
        "Give me a real-life analogy for recursion.",
        "Quiz me with 2 quick questions on thermodynamics.",
    ]

clicked_prompt = None
for col, prompt_text in zip(prompt_cols, starter_prompts):
    with col:
        if st.button(prompt_text, use_container_width=True):
            clicked_prompt = prompt_text

st.divider()

# Active mode indicator.
if selected_material is not None:
    st.caption(
        f"**Active Mode:** Notes-Grounded ({selected_material['name']}) · "
        f"Style: {st.session_state.tutor_style} · Language: {st.session_state.tutor_language} · "
        f"Speed: {st.session_state.tutor_speed}x"
    )
else:
    st.caption(
        f"**Active Mode:** General Tutor · "
        f"Style: {st.session_state.tutor_style} · Language: {st.session_state.tutor_language} · "
        f"Speed: {st.session_state.tutor_speed}x"
    )

# Conversation history.
if not st.session_state.tutor_chat:
    with st.chat_message("assistant"):
        if selected_material is not None:
            st.markdown(
                f"Hello {st.session_state.student_name}! I am ready to tutor you from "
                f"**{selected_material['name']}** in **{st.session_state.tutor_style}** style "
                f"(**{st.session_state.tutor_language}**). Type or record a question below!"
            )
        else:
            st.markdown(
                f"Hello {st.session_state.student_name}! I am in **General Tutor Mode** using "
                f"**{st.session_state.tutor_style}** style (**{st.session_state.tutor_language}**). "
                "Type or record a question below, or choose an uploaded study material above for grounded tutoring."
            )

for msg_idx, msg in enumerate(st.session_state.tutor_chat):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant":
            meta_note = msg.get("meta_note")
            if meta_note:
                st.caption(meta_note)

            is_error_msg = bool(msg.get("is_error")) or msg["content"].startswith("⚠️")
            if not is_error_msg:
                is_playing_this = (
                    st.session_state.tts_audio_msg_idx == msg_idx
                    and st.session_state.tts_audio_bytes is not None
                )
                ctrl_col1, ctrl_col2, _ = st.columns([1, 1, 4])
                with ctrl_col1:
                    if st.button(
                        "▶ Play",
                        key=f"tts_play_{msg_idx}",
                        use_container_width=True,
                        disabled=not tts_ready,
                    ):
                        _generate_and_play(
                            msg_idx=msg_idx,
                            text=msg["content"],
                            language=st.session_state.tutor_language,
                            speed=st.session_state.tutor_speed,
                        )
                        st.rerun()
                with ctrl_col2:
                    if st.button(
                        "⏹ Stop",
                        key=f"tts_stop_{msg_idx}",
                        use_container_width=True,
                        disabled=not is_playing_this,
                    ):
                        _clear_active_audio()
                        st.rerun()

                if is_playing_this:
                    st.audio(
                        st.session_state.tts_audio_bytes,
                        format="audio/mp3",
                        autoplay=True,
                    )

            sources = msg.get("sources") or []
            if sources:
                with st.expander(f"Sources Used from Your Notes ({len(sources)} excerpts)"):
                    for src in sources:
                        label = src["chunk_id"]
                        if src.get("section"):
                            label = f"{label} · {src['section']}"
                        st.markdown(f"**{label}** — Relevance: `{src['score']:.2f}`")
                        st.text(src["text"])

# Voice input (Speech-to-Text) + editable review box before sending.
submitted_voice_prompt = None

with st.container(border=True):
    st.caption(
        "**Voice Input (Optional):** Record your question below. Recognized speech appears "
        "in an editable box so you can review it before sending."
    )
    if stt_widget_supported:
        recorded_audio = st.audio_input(
            "Speak your question",
            key=f"tutor_audio_input_{st.session_state.stt_input_version}",
            disabled=not is_stt_available(),
            help="Allow microphone access in your browser if prompted. Works best with English and Hindi.",
        )

        if recorded_audio is None:
            # Allow re-recording the exact same phrase after clearing or resetting the widget.
            st.session_state.stt_last_audio_hash = ""
        else:
            audio_bytes = recorded_audio.getvalue()
            audio_hash = hashlib.sha256(audio_bytes).hexdigest()[:16]

            # Prevent duplicate transcription across Streamlit reruns.
            if audio_hash != st.session_state.stt_last_audio_hash:
                st.session_state.stt_last_audio_hash = audio_hash
                with st.spinner("Transcribing your voice question..."):
                    stt_status, transcript, stt_message = transcribe_audio(
                        audio_bytes=audio_bytes,
                        mime_type=recorded_audio.type or "audio/wav",
                        language=st.session_state.tutor_language,
                    )
                if stt_status == "success" and transcript:
                    st.session_state.stt_draft_text = transcript
                    st.session_state.stt_editor_version += 1
                st.session_state.stt_notice = (stt_status, stt_message)
                # Reset st.audio_input with a fresh key so it doesn't stay stuck in an error/stale state.
                st.session_state.stt_input_version += 1
                st.rerun()

        st.caption(
            "Tip: While recording, press **Enter** to stop and transcribe (it will not submit "
            "text from the chat or review boxes). If your browser blocks the microphone, click "
            "the lock icon in the address bar and allow Microphone access."
        )
    else:
        st.caption("Upgrade to Streamlit 1.40+ to use built-in microphone recording.")

    if st.session_state.stt_draft_text:
        st.markdown("**Review & Edit Your Voice Question**")
        edited_voice_text = st.text_area(
            "Recognized speech",
            value=st.session_state.stt_draft_text,
            height=90,
            key=f"stt_draft_editor_{st.session_state.stt_editor_version}",
            label_visibility="collapsed",
        )
        st.session_state.stt_draft_text = edited_voice_text

        voice_btn_col1, voice_btn_col2, _ = st.columns([1.2, 1, 3])
        with voice_btn_col1:
            if st.button("Send Question", key="stt_send_btn", type="primary", use_container_width=True):
                cleaned_voice_prompt = edited_voice_text.strip()
                if cleaned_voice_prompt:
                    submitted_voice_prompt = cleaned_voice_prompt
                    _clear_stt_draft()
                else:
                    st.warning("Your voice question is empty. Type or record a question first.")
        with voice_btn_col2:
            if st.button("Discard", key="stt_discard_btn", use_container_width=True):
                _clear_stt_draft()
                st.rerun()

user_prompt = st.chat_input("Ask your AI tutor to explain a concept or answer a question...")
active_prompt = clicked_prompt or submitted_voice_prompt or user_prompt

if active_prompt:
    prior_history = st.session_state.tutor_chat.copy()
    st.session_state.tutor_chat.append({"role": "user", "content": active_prompt})

    with st.spinner("Thinking through your explanation..."):
        result = answer_tutor_message(
            prompt=active_prompt,
            tutor_style=st.session_state.tutor_style,
            language=st.session_state.tutor_language,
            speaking_speed=st.session_state.tutor_speed,
            material=selected_material,
            chat_history=prior_history,
        )

    is_error = result["status"] == "error"
    if is_error:
        reply_content = f"⚠️ {result['answer']}"
        meta_note = ""
    else:
        reply_content = result["answer"]
        if result["mode"] == "notes" and selected_material is not None:
            cache_text = (
                "Embeddings reused from local cache."
                if result["cache_reused"]
                else "Embeddings generated and cached locally."
            )
            meta_note = f"Notes-Grounded ({selected_material['name']}) · {cache_text}"
        else:
            meta_note = (
                f"General Tutor Mode · {st.session_state.tutor_language} · "
                f"{st.session_state.tutor_speed}x speed"
            )

    st.session_state.tutor_chat.append(
        {
            "role": "assistant",
            "content": reply_content,
            "sources": result["sources"],
            "meta_note": meta_note,
            "is_error": is_error,
        }
    )

    if not is_error and st.session_state.tts_auto_play and tts_ready:
        new_msg_idx = len(st.session_state.tutor_chat) - 1
        _generate_and_play(
            msg_idx=new_msg_idx,
            text=reply_content,
            language=st.session_state.tutor_language,
            speed=st.session_state.tutor_speed,
        )

    st.rerun()

# Minimal keyboard listener: pressing Enter stops an active recording only.
# Uses st.html(..., unsafe_allow_javascript=True) when available (Streamlit 1.52+)
# so it runs in the app's own document without a cross-origin iframe on Streamlit Cloud.
# Note: relies on Streamlit's internal st.audio_input attributes (data-testid / aria-label),
# which could change in future Streamlit versions.
if stt_widget_supported:
    _ENTER_TO_STOP_JS = """
        <script>
        (function () {
          try {
            const targetDoc =
              typeof window.__learnMateUseParentDoc === "boolean" && window.__learnMateUseParentDoc
                ? window.parent.document
                : document;
            if (!targetDoc || targetDoc.__learnMateEnterToStopBound) {
              return;
            }
            targetDoc.__learnMateEnterToStopBound = true;

            function isTypingElement(el) {
              if (!el || typeof el.tagName !== "string") {
                return false;
              }
              const tag = el.tagName.toUpperCase();
              if (
                tag === "TEXTAREA" ||
                tag === "INPUT" ||
                tag === "SELECT" ||
                el.isContentEditable
              ) {
                return true;
              }
              return Boolean(
                typeof el.closest === "function" &&
                  el.closest('[data-testid="stChatInput"]')
              );
            }

            targetDoc.addEventListener(
              "keydown",
              function (event) {
                if (
                  event.key !== "Enter" ||
                  event.shiftKey ||
                  event.ctrlKey ||
                  event.altKey ||
                  event.metaKey ||
                  event.isComposing
                ) {
                  return;
                }

                // Never intercept Enter while typing in chat input, review box, or form fields.
                if (
                  isTypingElement(targetDoc.activeElement) ||
                  isTypingElement(event.target)
                ) {
                  return;
                }

                // Target Streamlit's active Stop recording button only.
                const audioContainer = targetDoc.querySelector('[data-testid="stAudioInput"]');
                if (!audioContainer) {
                  return;
                }
                const stopBtn =
                  audioContainer.querySelector('button[aria-label="Stop recording"]') ||
                  audioContainer.querySelector('button[aria-label*="Stop recording" i]');

                if (!stopBtn || stopBtn.disabled) {
                  return;
                }

                event.preventDefault();
                event.stopPropagation();
                stopBtn.click();
              },
              true
            );
          } catch (err) {
            // Fail silently if the browser restricts document access.
          }
        })();
        </script>
    """

    if "unsafe_allow_javascript" in inspect.signature(st.html).parameters:
        st.html(_ENTER_TO_STOP_JS, unsafe_allow_javascript=True)
    else:
        # Fallback for Streamlit versions older than 1.52.0 (works when iframe is same-origin).
        components.html(
            "<script>window.__learnMateUseParentDoc = true;</script>" + _ENTER_TO_STOP_JS,
            height=0,
            width=0,
        )
