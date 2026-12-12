# SATY — Personal AI Desktop Assistant

> *"At your service, Sir."*

**SATY** is a futuristic, voice-enabled, security-first personal AI desktop assistant built for **Satyansh** on Windows 10/11. Inspired by JARVIS, it combines a FastAPI + WebSocket backend, SQLite persistent memory, configurable multi-provider LLM reasoning, natural English voice interaction (`Hey SATY`), safe Windows desktop automation, permission-gated OpenCV vision, and a custom dark cyan holographic React HUD.

---

## Architecture

```text
C:\SATY\
├── backend\
│   ├── main.py                  # FastAPI + WebSocket + production static serving
│   ├── config.py                # Pydantic Settings loaded from .env
│   ├── requirements.txt         # Backend Python dependencies
│   ├── core\
│   │   ├── assistant.py         # Central SATY orchestrator & intent router
│   │   ├── brain.py             # Configurable LLM client (OpenAI, Anthropic, Gemini, Groq, Ollama, OpenRouter)
│   │   ├── memory.py            # SQLite conversation history & user-approved memories
│   │   └── personality.py       # SATY persona, greetings, and system prompt
│   ├── voice\
│   │   ├── wake_word.py         # "Hey SATY" wake-phrase detector & command extractor
│   │   ├── speech_to_text.py    # Audio transcription (faster-whisper / SpeechRecognition / browser)
│   │   └── text_to_speech.py    # Natural speech synthesis via Edge TTS (en-GB-RyanNeural)
│   ├── automation\
│   │   ├── applications.py      # Allowlisted Windows app launcher, folder/file access, diagnostic commands
│   │   ├── application_control.py # Windows app discovery, running window switching, and confirmed closing
│   │   ├── browser.py           # Validated URL opener, Google Search, YouTube Search
│   │   ├── file_search.py       # Incremental SQLite file & project index with fuzzy + PDF keyword search
│   │   ├── filesystem.py        # Multi-drive navigation, metadata, smart app opening, and confirmed mutations
│   │   ├── intent_router.py     # Natural-language PC intent router & structured tool registry
│   │   ├── permissions.py       # Protected-path & credential guards, confirmation policies, action history
│   │   ├── system_control.py    # psutil telemetry, pycaw volume control, confirmed screenshots
│   │   └── windows_control.py   # Windows utilities, full system status, and confirmation-gated power actions
│   ├── vision\
│   │   ├── camera.py            # Permission-gated OpenCV webcam manager (disabled by default)
│   │   └── image_analysis.py    # OpenCV image telemetry + multimodal LLM analysis
│   ├── integrations\
│   │   ├── weather.py           # Live weather via Open-Meteo (no key) or OpenWeatherMap
│   │   ├── calendar_reminders.py# SQLite-backed reminders & calendar events
│   │   ├── email_client.py      # IMAP inbox reader & confirmation-gated SMTP sender
│   │   ├── news.py              # Live RSS headlines or NewsAPI
│   │   └── briefing.py          # Daily briefing aggregator
│   ├── api\
│   │   ├── routes.py            # REST API endpoints
│   │   ├── schemas.py           # Pydantic validation models
│   │   └── websocket.py         # Real-time streaming & telemetry WebSocket (/ws)
│   ├── database\
│   │   └── sqlite_db.py         # Thread-safe SQLite manager
│   └── utils\
│       ├── audit_log.py         # Rotating JSONL audit log (data/logs/saty_audit.log)
│       └── security.py          # Path allowlisting, emergency stop, confirmation workflow
├── frontend\                    # React + Vite holographic HUD
├── data\                        # Local SQLite database, logs, screenshots, uploads
├── tests\                       # Pytest unit & API test suite
├── .env.example                 # Environment variable template
├── .gitignore
└── start_saty.bat               # Windows one-click launcher
```

---

## Windows Setup Instructions

### 1. Prerequisites
- **Python 3.12 (recommended)** — If Python 3.12 is not installed, install it on Windows with:
  ```powershell
  winget install Python.Python.3.12
  ```
  *(Note: On this machine, Python 3.14.10 was detected and used to initialize `.venv`, and all core dependencies install and pass tests on it. If you install optional heavy ML packages such as `faster-whisper` or `pyaudio` later, Python 3.12 provides the widest prebuilt wheel compatibility.)*
- **Node.js 18+** and `npm` (use `npm.cmd` in PowerShell if script execution policy restricts `npm.ps1`).
- **Chrome or Microsoft Edge** (recommended for continuous Web Speech API wake-word listening).

### 2. Backend Virtual Environment
```powershell
cd C:\SATY
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

### 3. Environment Configuration
Copy `.env.example` to `.env` (never commit `.env`):
```powershell
copy .env.example .env
```

Edit `.env` to configure your preferred AI provider and optional integrations:
- **LLM Reasoning** (`LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`):
  - Supports `openai`, `anthropic`, `gemini`, `groq`, `openrouter`, `ollama` (local, no API key required), or `custom`.
  - Without an API key, SATY's deterministic command router, system telemetry, automation, memory, reminders, weather, and RSS news still function cleanly.
- **Weather**: Works out of the box via Open-Meteo (no key required), or set `OPENWEATHER_API_KEY`.
- **News**: Works out of the box via RSS (`NEWS_RSS_URL`), or set `NEWS_API_KEY`.
- **Email**: Set `EMAIL_IMAP_HOST`, `EMAIL_SMTP_HOST`, `EMAIL_ADDRESS`, and `EMAIL_PASSWORD` (use an app password).

### 4. Frontend Dependencies
```powershell
cd C:\SATY\frontend
npm.cmd install
npm.cmd run build
```

---

## Running SATY

Double-click **`start_saty.bat`**, or run both servers manually:

**Terminal 1 (Backend):**
```powershell
cd C:\SATY
.\.venv\Scripts\python.exe -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

**Terminal 2 (Frontend Dev HUD):**
```powershell
cd C:\SATY\frontend
npm.cmd run dev
```

Open `http://localhost:5173` (or `http://127.0.0.1:8000` when serving the built `frontend/dist` bundle directly from FastAPI).

---

## Voice & UI Controls
- **Wake Word**: Click **Wake Off -> Wake Live** in the chat bar and say `"Hey SATY, good morning"` (powered by browser Web Speech API + backend wake-word parser).
- **Push-to-Talk**: Hold **Hold PTT** to speak a direct command.
- **Voice Output**: Powered by `edge-tts` (`en-GB-RyanNeural` by default) with automatic browser `speechSynthesis` fallback if offline, plus an instant **Stop Speaking** interrupt button.
- **UI States**: The central animated core reflects `idle`, `listening`, `processing`, `speaking`, `error`, and `offline`.

---

## Security & Safety Guarantees
- **Absolute Read-Only PC Access**: SATY enforces a centralized backend read-only policy ([permissions.py](file:///C:/SATY/backend/automation/permissions.py)). Deleting, modifying, overwriting, renaming, moving, copying, creating user files, or executing user scripts/executables is strictly forbidden and blocked inside the backend (HTTP 403 / `ReadOnlyPolicyError`). Only SATY's own `data/` directory (SQLite databases, logs, audio cache) is writable.
- **No hardcoded secrets**: All credentials live in `.env` and are never exposed to the frontend.
- **No arbitrary shell execution**: SATY only executes predefined, validated read-only Python tools.
- **Protected system & credential guards**: Protected Windows directories (`C:\Windows`, `WindowsApps`, `$Recycle.Bin`) and credential stores (Chrome/Edge/Brave/Firefox profiles, password managers, auth tokens, Windows Vault/Credentials, `.ssh` keys, `.aws` credentials) are strictly blocked and excluded from indexing.
- **Confirmation gates**: Closing running apps, screenshots, locking/shutting down/restarting Windows, sending emails, and activating the webcam require explicit user approval in the HUD modal.
- **Privacy by default**: The OpenCV webcam remains disabled until explicitly activated and is immediately released on deactivation, shutdown, or Emergency Stop.
- **Audit Logging**: Sensitive actions and read-only policy blocks are logged to `data/logs/saty_audit.log`.

---

## PC Control Dashboard
Switch to **PC Control** in the top HUD bar to access:
- **Connected Drives & Drive Selection** (`C:`, `D:`, etc.) with checkboxes to choose which drives to index.
- **Live Indexing Progress** & incremental SQLite file/project search across TXT, PDF (via PyMuPDF, with scanned-PDF OCR detection), DOCX, PPTX, XLSX, CSV, and source code.
- **Document Reader, Summarizer, Code Explainer & File Q&A** grounded in actual extracted file contents.
- **Application Discovery & Control** across Microsoft Store AppUserModelIDs (`WhatsApp`, `Spotify`, `Calculator`), Start Menu shortcuts, Registry App Paths, and known executables.
- **Running Applications**, **Recently Accessed Files**, **Recent Automation Actions**, and **Read-Only Access Status**.

---

## Running Tests
```powershell
cd C:\SATY
.\.venv\Scripts\python.exe -m pytest tests -v
```