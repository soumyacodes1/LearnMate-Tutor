# LearnMate — AI-Powered Personalized Voice Tutor

LearnMate is a beginner-friendly, modular Python + Streamlit application designed to help students organize study materials, ask questions from their notes, practice viva exams, prepare Previous Year Questions (PYQs), solve numericals step by step, and revise quickly.

> **Current Status:** Initial UI prototype with placeholder content only. No API integrations, database connections, or voice functionality are connected yet.

## Planned Features

- **Dashboard:** Overview of study activity, tutor preferences, and quick navigation.
- **Study Materials:** Upload and organize personal study files.
- **Ask My Notes:** Chat-based Q&A grounded in uploaded notes.
- **Voice Tutor:** Personalized AI tutor with voice interaction.
- **Viva Practice:** Mock oral exam practice with structured feedback.
- **PYQ Preparation:** Filter and practice Previous Year Questions with model outlines.
- **Numerical Solver:** Step-by-step problem breakdowns (Given, Formula, Steps, Answer).
- **Quick Revision:** Summary notes, key terms, and interactive flashcards.

## Project Structure

```text
LearnMate/
├── app.py                        # Main entry point (page config & sidebar navigation)
├── requirements.txt              # Python dependencies (minimal for now)
├── README.md                     # Overview, folder guide, and setup/run instructions
├── .gitignore                    # Ignores venv, __pycache__, secrets, local uploads
│
├── pages/                        # One clean Streamlit module per feature
│   ├── dashboard.py              # Home dashboard & overview
│   ├── materials.py              # Upload and manage study materials
│   ├── ask_notes.py              # Ask My Notes
│   ├── voice_tutor.py            # Personalized AI tutor with voice interaction
│   ├── viva_practice.py          # Viva Practice
│   ├── pyq_prep.py               # Previous Year Question (PYQ) Preparation
│   ├── numerical_solver.py       # Numerical Solver
│   └── quick_revision.py         # Quick Revision
│
├── services/                     # Business logic separated from UI (placeholders)
│   ├── __init__.py
│   ├── document_service.py       # Future: reading & managing uploaded files
│   ├── tutor_service.py          # Future: AI tutoring, Q&A, viva, PYQ & solver logic
│   └── voice_service.py          # Future: speech-to-text & text-to-speech
│
├── utils/                        # Small shared helpers
│   ├── __init__.py
│   └── session.py                # Initializes shared st.session_state values
│
└── data/                         # Local workspace for study files (no DB yet)
    └── uploads/
        └── .gitkeep              # Keeps the empty folder tracked in Git
```

## How to Run Locally

### 1. Create and activate a virtual environment

**Windows (PowerShell):**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
```

**macOS / Linux:**

```bash
python3 -m venv .venv
source .venv/bin/activate
```

### 2. Install dependencies

```bash
pip install -r requirements.txt
```

### 3. Start the Streamlit app

```bash
streamlit run app.py
```

Streamlit will open LearnMate in your default web browser (typically at `http://localhost:8501`).

## Notes for Beginners

- **Adding a new page:** Create a Python file inside `pages/` and register it with `st.Page(...)` in `app.py`.
- **UI vs. logic:** Keep Streamlit widgets and layout inside `pages/`, and put reusable processing or future AI/voice code inside `services/`.
- **Session data:** For now, changes you make (such as adding demo materials or updating your tutor style) live only in memory for the current browser session.
- **Privacy:** Your `.env`, API secrets, and personal files placed in `data/uploads/` are excluded from Git via `.gitignore`.
