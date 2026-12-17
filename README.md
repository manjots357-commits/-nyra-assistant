<div align="center">

# 🎙️ Cyber ASSISTANT

**Next-Generation Modular Voice AI Operating Assistant & Personal Copilot for Windows**

[![CI](https://github.com/manjots357-commits/-nyra-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/manjots357-commits/-nyra-assistant/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](https://www.microsoft.com/windows)
[![Tests Passing](https://img.shields.io/badge/Tests-3%2C380%2B%20Passing-brightgreen.svg)](tests/)

</div>

---

## 🌟 What is Cyber?

**Cyber** is a hands-free voice assistant for Windows 11 that speaks **Majha Punjabi (Gurmukhi) and English**.
You say *"Cyber, wake up"* and then just talk: she opens apps and websites, drafts and sends email
(after you approve it by voice), searches the web, controls media and answers questions. You don't
need a keyboard, mouse or button press. A **Google Gemini** brain plans the actions, and a strict
permission-gated command registry carries them out. Raw speech is never passed to a shell.

## ✨ Features

| | Feature | What it does |
|---|---|---|
| 🎙️ | **Zero-click, hands-free wake-up** | Always-on local wake word. After *"Cyber, wake up"* she stays in a continuous conversation, and silence doesn't end it. She returns to standby only on *"Cyber, sleep"* / *"stop"* or after a configurable idle timeout (`CONTINUOUS_LISTEN_TIMEOUT_SECONDS`, default 15 min, `0` = never). |
| 🗣️ | **Gurmukhi Punjabi + English voice control** | Understands mixed Punjabi/English speech (local `faster-whisper` or Gemini STT). She replies in natural Gurmukhi Punjabi with neural TTS and falls back to offline Windows voices. |
| 🤖 | **Gemini-powered automation** | A Gemini function-calling agent (`gemini-3.5-flash-lite` by default) drives OS, browser and email actions. It opens apps and sites visibly in Chrome, closes tabs and apps, finds files, gives a daily briefing, and dictates emails that you confirm by voice before they're sent. |
| 🌐 | **3D holographic HUD** | A glass-orb dashboard at `http://127.0.0.1:8756` with a lip-synced Three.js 3D avatar. Three.js (r160) is vendored, so the HUD works offline. |
| 🔒 | **Local-first and permission-gated** | The dashboard binds to `127.0.0.1` with a local token. Risky actions (sending email, deleting, publishing) need spoken confirmation, and logs are redacted. |

---

## 🚀 Setup in 3 steps

> Requires Windows 10/11 and Python 3.10+ (3.12 recommended). A free [Gemini API key](https://aistudio.google.com/apikey) unlocks the AI agent. Offline voice commands work without any key.

**1. Install the dependencies**

```powershell
git clone https://github.com/manjots357-commits/-nyra-assistant.git
cd -cyber-assistant
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**2. Configure `.env`**

```powershell
Copy-Item .env.example .env
```

Then open `.env` and set at least:

```dotenv
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-3.5-flash-lite
CONTINUOUS_LISTEN_TIMEOUT_SECONDS=900
```

All other keys (Gmail app password, Telegram, Spotify, ElevenLabs…) are optional and documented in `.env.example`.

**3. Start Cyber**

```powershell
.\start_cyber.bat
```

The dashboard opens at **http://127.0.0.1:8756**. Say ***"Cyber, wake up"*** and start talking.
`start_cyber.bat` supervises the app and restarts it after a crash. You can also run `python main.py`, or `python main.py --check` for a preflight diagnostic.
`.\scripts\setup.ps1` automates steps 1–2.

---

## 🏗️ Architecture

```text
                                  ┌─────────────────────────────┐
                                  │      Spoken Voice Mic       │
                                  └──────────────┬──────────────┘
                                                 │
                                                 ▼
┌───────────────────────────┐     ┌─────────────────────────────┐     ┌─────────────────────────────┐
│    Faster-Whisper STT     │◄───►│ Wake Service & Echo Guard   │◄───►│ Neural TTS (Edge/ElevenLabs)│
└───────────────────────────┘     └──────────────┬──────────────┘     └─────────────────────────────┘
                                                 │
                                                 ▼
                                  ┌─────────────────────────────┐
                                  │ Deterministic Allowlist     │
                                  │ Command Registry            │
                                  └──────────────┬──────────────┘
                                                 │
                  ┌──────────────────────────────┼──────────────────────────────┐
                  ▼                              ▼                              ▼
    ┌───────────────────────────┐  ┌───────────────────────────┐  ┌───────────────────────────┐
    │   Multi-Model AI Brain    │  │    Windows OS Automation  │  │   Playwright Web Browser  │
    │  (Claude / OpenAI/Gemini) │  │  (Apps / Folders / Files) │  │  (Allowlisted Navigation) │
    └───────────────────────────┘  └───────────────────────────┘  └───────────────────────────┘
                  │                              │                              │
                  └──────────────────────────────┼──────────────────────────────┘
                                                 │
                                                 ▼
                                  ┌─────────────────────────────┐
                                  │ FastAPI Dashboard & 3D HUD  │
                                  │ (Bound to 127.0.0.1:8756)   │
                                  └─────────────────────────────┘
```

- **Zero-Shell Voice Invariant**: Raw voice inputs are **never** passed to PowerShell, cmd.exe, or arbitrary shell execution. Every action routes through an explicit, permission-gated command registry.
- **Multi-Model Intelligence**: Dynamic fallback and task-oriented routing between Anthropic Claude, OpenAI GPT-4o, and Google Gemini.
- **Low-Latency Neural Speech**: Offline transcription with `faster-whisper`, natural streaming neural voice with Microsoft Edge TTS or ElevenLabs, and automatic offline fallback to Windows SAPI (pyttsx3).
- **Vision & Multimodal Awareness**: One-click and spoken webcam ("*camera vekh*") and screen capture ("*screen vekh*") with real-time scene understanding.
- **Once-Per-Boot Voice Lock**: Speaker verification profile preventing unauthorized voice activation across sessions.
- **Deep File & Application Indexing**: Fast SQLite-backed desktop search across user directories, documents, media, and external drives.
- **3D Second Brain HUD**: Interactive Three.js graphical node explorer visualizing memory, connected services, and conversation topology.


---

## 🗣️ Common Voice Commands

Cyber understands English, Punjabi, and conversational Hinglish:

| Intent | Spoken Example | Behavior |
|---|---|---|
| **Wake Up** | *"Cyber wake up"* | Transitions from standby to active listening |
| **System Telemetry** | *"System status"* / *"Battery status"* | Speaks CPU, RAM, disk, and battery percentages |
| **App Launch** | *"Open Chrome"* / *"Open VS Code"* / *"Open Notepad"* | Launches allowlisted Windows apps |
| **Folder Explorer** | *"Open Downloads"* / *"Laptop folders dasso"* | Opens allowlisted directories in File Explorer |
| **Multimodal Vision** | *"Screen vekh"* / *"Camera vekh"* | Captures screen or webcam and speaks scene insights |
| **Web Research** | *"Search for latest python releases"* | Queries allowlisted web sources and synthesizes answers |
| **Time & Info** | *"What's the time"* / *"Time ki aa"* | Spoken current local time |

---

## 🔒 Security & Privacy Model

Cyber is built from the ground up for strict local privacy:

1. **Permission Tiers**: All tools and commands declare safety levels:
   - `SAFE` / `LOW_RISK`: Read-only queries, status checks, allowlisted app launches.
   - `CONFIRM_REQUIRED` / `HIGH_RISK`: Destructive operations, publishing, file writes require spoken confirmation ("yes"/"no") before executing.
2. **Log Redaction**: All runtime logs pass through regex filters that scrub tokens, API keys, passwords, and sensitive cookies.
3. **Local-First Boundary**: The dashboard server binds strictly to `127.0.0.1` and authenticates every request via local tokens.

---

## 🧪 Testing & Verification

Cyber has a comprehensive suite of **3,380+ automated tests**:

```powershell
# Run the complete test suite
python -m pytest -q

# Run specific functional suites
python -m pytest tests/test_jarvis_control.py
python -m pytest tests/test_gemini_tts.py
python -m pytest tests/test_eyes_vision.py
```

Tests run in hermetic sandboxes with mocked hardware and isolated settings to prevent unintended audio playback or network calls.

---

## 🤝 Contributing

We welcome contributions! Please review [CONTRIBUTING.md](CONTRIBUTING.md) and [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) before opening a pull request.

To report security vulnerabilities, see our [SECURITY.md](SECURITY.md) disclosure policy.

---

## 📄 License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.

## Cyber voice console

Open [the local console](http://127.0.0.1:8756/) and say **Cyber, wake up**.
**Space** or **Talk now** uses the Windows microphone for one turn. **D** opens
voice diagnostics, **T** plays Cyber's speaker test, **V** samples the next local
browser voice and **Esc** returns Cyber to standby. Browser dictation in
Diagnostics drafts text for review. Use **Send** to submit it.

Voice commands include **make the HUD red**, **reactor ring**,
**reactor size large**, **reactor spin slow**, **hide reactor**,
**show diagnostics**, **HUD scan**, **orbit preview**, **clear display** and
**reset HUD**.
The console's Chat suggestions use the existing allowlisted search and inbox tools.

Optional integrations use the local environment already read by Cyber:

- Set `STT_PROVIDER=elevenlabs` with a configured ElevenLabs key for Scribe
  command transcription. The wake phrase stays local. For ElevenLabs speech
  output, use the existing `TTS_PROVIDER=elevenlabs` setting.
- Set `IMAGE_PROVIDER=gemini` and configure the image provider credentials
  locally for **generate an image of …**. This sends the requested image
  description to Gemini. Generated previews are saved in the local data folder.
- For **take a screenshot of my phone**, pair your Android device with Windows
  ADB yourself, put ADB on PATH, and set `CYBER_ANDROID_SERIAL` to the paired
  device identifier. The preview is saved locally.

The dashboard uses the configured Cyber brain providers. For Claude, use the
[Anthropic-supported API authentication](https://code.claude.com/docs/en/legal-and-compliance).

