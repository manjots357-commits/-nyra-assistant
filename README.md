<div align="center">

# 🎙️ NYRA ASSISTANT

**Next-Generation Modular Voice AI Operating Assistant & Personal Copilot for Windows**

[![CI](https://github.com/manjots357-commits/-nyra-assistant/actions/workflows/ci.yml/badge.svg)](https://github.com/manjots357-commits/-nyra-assistant/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Python 3.10+](https://img.shields.io/badge/python-3.10+-blue.svg)](https://www.python.org/downloads/)
[![Platform: Windows](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6.svg)](https://www.microsoft.com/windows)
[![Tests Passing](https://img.shields.io/badge/Tests-3%2C380%2B%20Passing-brightgreen.svg)](tests/)

</div>

---

## 🌟 Overview

**NYRA ASSISTANT** is a production-grade, voice-driven AI companion and computer-control layer for Windows. Built with a local-first philosophy and a strict security boundary, NYRA combines low-latency offline speech recognition, multi-model AI intelligence (Claude, OpenAI, Gemini), real-time computer vision, and desktop automation into a unified assistant.

NYRA features a **bilingual personality (English & Roman Punjabi / Majha dialect)**, realistic neural voice synthesis, a 3D holographic Second Brain HUD, and continuous background wake-word listening.

---

## ⚡ Key Highlights & Architecture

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

## 🚀 Quickstart Guide

### 1. Prerequisites
- **Operating System**: Windows 10 or Windows 11
- **Python**: Version 3.10 or higher (Python 3.12 recommended)
- **Git**: Installed and accessible on PATH

### 2. Installation
Clone the repository and run the automated PowerShell setup script:

```powershell
git clone https://github.com/manjots357-commits/-nyra-assistant.git
cd -nyra-assistant
.\scripts\setup.ps1
```

The setup script automatically:
1. Creates a dedicated `.venv` virtual environment.
2. Upgrades `pip` and installs dependencies from `requirements.txt`.
3. Creates a `.env` template if not present.
4. Executes the automated preflight diagnostic check (`main.py --check`).

### 3. Configuration
Copy `.env.example` to `.env` and fill in your preferred API keys:

```dotenv
# Provider keys (configure one or all)
GEMINI_API_KEY=your_gemini_api_key_here
ANTHROPIC_API_KEY=your_claude_api_key_here
OPENAI_API_KEY=your_openai_api_key_here

# Speech & Voice
TTS_PROVIDER=edge
STT_PROVIDER=local
WAKE_PHRASE=nyra wake up
```

> [!NOTE]
> NYRA works out of the box for offline voice commands, Windows application control, and local dashboard navigation **without requiring any paid API keys**.

### 4. Running NYRA
Activate the environment and launch:

```powershell
.\.venv\Scripts\Activate.ps1
python main.py
```

Or double-click:
```powershell
.\start_nyra.bat
```

The browser will open **http://127.0.0.1:8756** displaying the NYRA Live Dashboard and Holographic Core.

---

## 🗣️ Common Voice Commands

NYRA understands English, Punjabi, and conversational Hinglish:

| Intent | Spoken Example | Behavior |
|---|---|---|
| **Wake Up** | *"Nyra wake up"* | Transitions from standby to active listening |
| **System Telemetry** | *"System status"* / *"Battery status"* | Speaks CPU, RAM, disk, and battery percentages |
| **App Launch** | *"Open Chrome"* / *"Open VS Code"* / *"Open Notepad"* | Launches allowlisted Windows apps |
| **Folder Explorer** | *"Open Downloads"* / *"Laptop folders dasso"* | Opens allowlisted directories in File Explorer |
| **Multimodal Vision** | *"Screen vekh"* / *"Camera vekh"* | Captures screen or webcam and speaks scene insights |
| **Web Research** | *"Search for latest python releases"* | Queries allowlisted web sources and synthesizes answers |
| **Time & Info** | *"What's the time"* / *"Time ki aa"* | Spoken current local time |

---

## 🔒 Security & Privacy Model

NYRA is built from the ground up for strict local privacy:

1. **Permission Tiers**: All tools and commands declare safety levels:
   - `SAFE` / `LOW_RISK`: Read-only queries, status checks, allowlisted app launches.
   - `CONFIRM_REQUIRED` / `HIGH_RISK`: Destructive operations, publishing, file writes require spoken confirmation ("yes"/"no") before executing.
2. **Log Redaction**: All runtime logs pass through regex filters that scrub tokens, API keys, passwords, and sensitive cookies.
3. **Local-First Boundary**: The dashboard server binds strictly to `127.0.0.1` and authenticates every request via local tokens.

---

## 🧪 Testing & Verification

NYRA has a comprehensive suite of **3,380+ automated tests**:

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

## NYRA voice console

Open [the local console](http://127.0.0.1:8756/) and say **NYRA, wake up**.
**Space** or **Talk now** uses the Windows microphone for one turn. **D** opens
voice diagnostics, **T** plays NYRA's speaker test, **V** samples the next local
browser voice and **Esc** returns NYRA to standby. Browser dictation in
Diagnostics drafts text for review. Use **Send** to submit it.

Voice commands include **make the HUD red**, **reactor ring**,
**reactor size large**, **reactor spin slow**, **hide reactor**,
**show diagnostics**, **HUD scan**, **orbit preview**, **clear display** and
**reset HUD**.
The console's Chat suggestions use the existing allowlisted search and inbox tools.

Optional integrations use the local environment already read by NYRA:

- Set `STT_PROVIDER=elevenlabs` with a configured ElevenLabs key for Scribe
  command transcription. The wake phrase stays local. For ElevenLabs speech
  output, use the existing `TTS_PROVIDER=elevenlabs` setting.
- Set `IMAGE_PROVIDER=gemini` and configure the image provider credentials
  locally for **generate an image of …**. This sends the requested image
  description to Gemini. Generated previews are saved in the local data folder.
- For **take a screenshot of my phone**, pair your Android device with Windows
  ADB yourself, put ADB on PATH, and set `NYRA_ANDROID_SERIAL` to the paired
  device identifier. The preview is saved locally.

The dashboard uses the configured NYRA brain providers. For Claude, use the
[Anthropic-supported API authentication](https://code.claude.com/docs/en/legal-and-compliance).

### GTA 6 campaign Short

Say **NYRA, next video** or type **nxt video** in the console. NYRA checks the
campaign sources listed in the GTA 6 clipper config, records three minutes to TS,
and uses visible motion and brightness to shortlist a 25-second window. It saves
the original recording, the contact sheet, a 1080 x 1920 MP4, a 1280 x 720
thumbnail from the MP4, and upload/campaign notes in `GTA 6/Campaign Shorts`.

Review the contact sheet and the final cut for the correct creator, GTA VI
marathon footage, commercials, background music and an accurate hook. The
motion detector ranks candidates for review. Use the official campaign brief
linked in each draft to check approved sources, YouTube eligibility, audience
and the submission clock. You publish and submit the public link manually.
Record actual approved views and payout separately from public views.

Sources checked for the YouTube workflow include [Reach's Lacy brief](https://reachclipping.com/LACYGTA),
[Clix brief](https://reachclipping.com/ClixGTA), and [YourRAGE brief](https://reachclipping.com/yourRAGE).
[Lauren Hamden's listed Reach brief](https://reachclipping.com/Sisters) is for Instagram Reels.
