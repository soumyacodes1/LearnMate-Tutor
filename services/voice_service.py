"""Voice interaction service for LearnMate (TTS via edge-tts, STT via Gemini)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import re

from services.rag_service import (
    get_gemini_model,
    get_genai_client,
    is_api_key_configured,
)
from services.tutor_service import strip_inline_citations

VOICE_MAP = {
    "English": "en-IN-NeerjaNeural",
    "Hindi": "hi-IN-SwaraNeural",
    "Hinglish": "en-IN-NeerjaNeural",
}

DEFAULT_VOICE = VOICE_MAP["English"]
MAX_AUDIO_BYTES = 15 * 1024 * 1024  # 15 MB inline safeguard for Gemini audio input
MIN_AUDIO_BYTES = 500  # Rejects empty/header-only WAV recordings
NO_SPEECH_TOKEN = "[NO_SPEECH]"


def is_tts_available() -> bool:
    """Return whether the edge-tts package is installed."""
    return importlib.util.find_spec("edge_tts") is not None


def is_stt_available() -> bool:
    """Return whether Gemini-based Speech-to-Text can run (API key configured)."""
    return is_api_key_configured()


def is_voice_available() -> bool:
    """Return whether at least one live voice capability (TTS or STT) is available."""
    return is_tts_available() or is_stt_available()


def get_voice_status_message() -> str:
    """Return a user-friendly status summary for TTS and STT."""
    tts_status = (
        "TTS ready (`edge-tts`)"
        if is_tts_available()
        else "TTS unavailable (install `edge-tts` via `pip install -r requirements.txt`)"
    )
    stt_status = (
        "STT ready (microphone + Gemini)"
        if is_stt_available()
        else "STT unavailable (set `GEMINI_API_KEY` in `.env`)"
    )
    return f"{tts_status} · {stt_status}."


def get_voice_for_language(language: str) -> str:
    """Return the neural voice name matching the selected language."""
    return VOICE_MAP.get(language, DEFAULT_VOICE)


def speed_to_rate(speed: float) -> str:
    """Convert a numeric speed multiplier (e.g., 1.25) to edge-tts rate (e.g., '+25%')."""
    clamped = max(0.5, min(2.0, float(speed)))
    percent = round((clamped - 1.0) * 100)
    return f"{percent:+d}%"


def clean_text_for_speech(text: str) -> str:
    """Remove Markdown formatting and citation tags so replies sound natural aloud."""
    if not text:
        return ""

    cleaned = text
    # Remove inline citation brackets/parens such as [Chunk 1] or [Chunk 3, Slide 3].
    cleaned = strip_inline_citations(cleaned)
    # Convert Markdown links [label](url) to just the label.
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    # Remove fenced code markers while keeping readable text.
    cleaned = re.sub(r"```[a-zA-Z0-9_-]*", "", cleaned)
    cleaned = cleaned.replace("```", "")
    # Remove inline formatting characters (keep Devanagari script intact).
    cleaned = re.sub(r"[*_`~#>]+", " ", cleaned)
    # Turn line-leading bullets into clean pauses.
    cleaned = re.sub(r"(?m)^\s*[-•]\s+", "", cleaned)
    # Collapse excessive blank lines and spaces.
    cleaned = re.sub(r"\n{2,}", ". ", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    cleaned = re.sub(r"\s+\.", ".", cleaned)
    return cleaned.strip()


async def _synthesize_async(text: str, voice: str, rate: str) -> bytes:
    """Stream MP3 audio bytes from edge-tts asynchronously."""
    import edge_tts

    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    audio_buffer = bytearray()

    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            audio_buffer.extend(chunk["data"])

    return bytes(audio_buffer)


def _run_coroutine(coro) -> bytes:
    """Run an async coroutine safely from synchronous Streamlit code."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    # Fallback when an event loop is already active on this thread.
    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(asyncio.run, coro).result()


def synthesize_speech(
    text: str, language: str = "English", speed: float = 1.0
) -> tuple[str, bytes | None, str]:
    """Generate MP3 audio bytes for tutor text using edge-tts.

    Returns a tuple of (status, audio_bytes, message) where status is
    'success', 'warning', or 'error'.
    """
    if not is_tts_available():
        return (
            "error",
            None,
            "Missing package 'edge-tts'. Install it with: pip install -r requirements.txt",
        )

    spoken_text = clean_text_for_speech(text)
    if not spoken_text:
        return ("warning", None, "There is no readable text to speak in this reply.")

    voice = get_voice_for_language(language)
    rate = speed_to_rate(speed)

    try:
        audio_bytes = _run_coroutine(_synthesize_async(spoken_text, voice, rate))
    except Exception:
        return (
            "error",
            None,
            "Could not generate speech right now. Please check your internet connection "
            "and try again.",
        )

    if not audio_bytes:
        return (
            "error",
            None,
            "No audio was returned by the speech service. Please try again in a moment.",
        )

    return ("success", audio_bytes, f"Audio ready ({language} · {speed}x).")


def _build_stt_instruction(language: str) -> str:
    """Return a transcription-only instruction tailored to the chosen language."""
    if language == "Hindi":
        script_rule = (
            "Transcribe the spoken audio accurately in Hindi (Devanagari script). "
            "Keep technical English words accurate where spoken."
        )
    elif language == "Hinglish":
        script_rule = (
            "Transcribe the spoken audio accurately in natural Hinglish "
            "(Hindi written in Roman/English letters mixed with English technical terms)."
        )
    else:
        script_rule = "Transcribe the spoken English audio accurately into clean English text."

    return (
        f"{script_rule}\n"
        "Return ONLY the exact transcript of what the speaker said.\n"
        "Do NOT answer the question, do NOT add explanations, and do NOT wrap in quotes.\n"
        f"If the audio is silent, noisy, or contains no recognizable speech, respond strictly with: {NO_SPEECH_TOKEN}"
    )


def _format_stt_error(exc: Exception) -> str:
    """Return a safe, user-friendly transcription error message without exposing secrets."""
    message = str(exc).lower()
    if "api_key" in message or "api key" in message or "unauthorized" in message or "401" in message:
        return "Gemini API authentication failed. Please double-check GEMINI_API_KEY in your `.env` file."
    if "quota" in message or "rate" in message or "429" in message or "resource_exhausted" in message:
        return "Gemini API quota or rate limit reached during transcription. Please wait a moment and try again."
    if "not found" in message and "model" in message:
        return "The configured Gemini model was not found. Please check GEMINI_MODEL in your `.env` file."
    return "Could not transcribe the recording right now. Please check your internet connection and try again."


def transcribe_audio(
    audio_bytes: bytes,
    mime_type: str = "audio/wav",
    language: str = "English",
) -> tuple[str, str, str]:
    """Transcribe recorded microphone audio bytes using the existing Gemini SDK.

    Returns a tuple of (status, transcript, message) where status is
    'success', 'warning', or 'error'.
    """
    if not audio_bytes or len(audio_bytes) < MIN_AUDIO_BYTES:
        return (
            "warning",
            "",
            "The recording appears to be empty. Please try speaking again and allow microphone access.",
        )

    if len(audio_bytes) > MAX_AUDIO_BYTES:
        return (
            "warning",
            "",
            "This recording is too long (over 15 MB). Please record a shorter question.",
        )

    model_name = get_gemini_model()
    try:
        client = get_genai_client()
    except (ValueError, RuntimeError) as exc:
        return ("error", "", str(exc))

    instruction = _build_stt_instruction(language)

    try:
        from google.genai import types

        response = client.models.generate_content(
            model=model_name,
            contents=[
                types.Part.from_bytes(
                    data=audio_bytes,
                    mime_type=mime_type or "audio/wav",
                ),
                instruction,
            ],
        )
        transcript = (response.text or "").strip()
    except Exception as exc:
        return ("error", "", _format_stt_error(exc))

    if not transcript or transcript.upper() == NO_SPEECH_TOKEN:
        return (
            "warning",
            "",
            "No clear speech was detected in your recording. Please try speaking closer to the microphone.",
        )

    return (
        "success",
        transcript,
        "Speech transcribed. Review or edit your question below before sending.",
    )
