"""Shared Streamlit session state helpers.

Uploaded study materials are loaded from local storage via document_service,
while other prototype preferences remain in memory for the current session.
"""

import streamlit as st

from services.document_service import load_materials

TUTOR_STYLES = [
    "Friendly & Simple",
    "Exam-Focused",
    "Deep Conceptual",
]

TUTOR_LANGUAGES = [
    "English",
    "Hindi",
    "Hinglish",
]

DEFAULT_SAMPLE_MATERIALS = [
    {
        "name": "Engineering_Mathematics_Unit1.pdf",
        "subject": "Mathematics",
        "file_type": "PDF",
        "size_kb": 420,
        "is_sample": True,
    },
    {
        "name": "Physics_Thermodynamics_Notes.txt",
        "subject": "Physics",
        "file_type": "TXT",
        "size_kb": 85,
        "is_sample": True,
    },
    {
        "name": "Computer_Networks_Summary.md",
        "subject": "Computer Science",
        "file_type": "MD",
        "size_kb": 64,
        "is_sample": True,
    },
]


def sync_study_materials() -> None:
    """Refresh session study_materials from saved JSON metadata plus active samples."""
    saved_materials = load_materials()
    dismissed = set(st.session_state.get("dismissed_samples", []))
    active_samples = [
        item.copy() for item in DEFAULT_SAMPLE_MATERIALS if item["name"] not in dismissed
    ]
    st.session_state.study_materials = saved_materials + active_samples


def init_session_state() -> None:
    """Initialize default session state keys once per user session."""
    defaults = {
        "student_name": "Student",
        "tutor_style": TUTOR_STYLES[0],
        "tutor_language": TUTOR_LANGUAGES[0],
        "tutor_speed": 1.0,
        "tutor_material_id": None,
        "tts_auto_play": False,
        "tts_audio_bytes": None,
        "tts_audio_msg_idx": None,
        "tts_audio_meta": "",
        "stt_draft_text": "",
        "stt_last_audio_hash": "",
        "stt_input_version": 0,
        "stt_editor_version": 0,
        "stt_notice": None,
        "dismissed_samples": [],
        "confirm_delete_id": None,
        "notes_chat": [],
        "notes_chats": {},
        "tutor_chat": [],
        "viva_questions": [],
        "viva_index": 0,
        "viva_completed": 0,
        "viva_material_id": None,
        "viva_difficulty": "Medium",
        "viva_language": TUTOR_LANGUAGES[0],
        "viva_count": 4,
        "viva_active": False,
        "viva_session_material": None,
        "viva_session_meta": {},
        "viva_evaluations": {},
        "viva_question_cache": {},
        "viva_summary": None,
        "viva_counted_completed": False,
        "viva_answer_version": 0,
        "viva_notice": None,
        "reviewed_topics": [],
        "flashcard_index": 0,
        "flashcard_show_answer": False,
        "revision_material_id": None,
        "revision_last_material_id": None,
        "revision_language": TUTOR_LANGUAGES[0],
        "revision_cache": {},
        "revision_flashcard_index": 0,
        "revision_flashcard_show_answer": False,
        "revision_flashcard_count": 8,
        "revision_question_count": 6,
        "practiced_pyqs": [],
        "pyq_pending_drafts": [],
        "pyq_analysis_cache": {},
        "pyq_answers_cache": {},
        "pyq_confirm_delete_id": None,
        "pyq_notice": None,
        "pyq_answer_material_id": None,
        "pyq_language": TUTOR_LANGUAGES[0],
        "pyq_subject_filter": "All",
    }

    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value

    if "study_materials" not in st.session_state:
        sync_study_materials()
