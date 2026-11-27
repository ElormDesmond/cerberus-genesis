# Cerberus Genesis 🐺⚡

> **A personal cyberpunk AI assistant with persistent memory, autonomous behavior, and a neon desktop HUD.**

Cerberus Genesis is a fully integrated AI agent built for Linux. It has a conversational brain powered by LangChain (Groq / Google Gemini / local Ollama), a ChromaDB long-term memory, real-time system monitoring via a Go sensor daemon, voice I/O (edge-TTS + SpeechRecognition), and a PyQt6 neon-cyberdeck desktop overlay.

---

##  Features

| Layer | What it does |
|---|---|
| **Brain** (`core/brain.py`) | Multi-provider LangChain agent (Groq, Gemini, OpenAI-compatible). Falls back to local Ollama. |
| **Memory** (`memory/`) | ChromaDB vector store with Gemini embeddings — remembers conversations + learned facts across reboots. |
| **Autonomy** (`core/autonomy.py`) | Background thread: vitals watch, security reflex sweeps, morning briefings, idle musings, reminders, nightly memory consolidation. |
| **Go Sensor** (`system/sensor.go`) | Low-latency Unix-socket daemon — real CPU/RAM/disk stats fed to the HUD. |
| **Reflex Scan** (`system/reflex_scan.go`) | Fast Go binary that sweeps for exposed secrets and open ports. |
| **Desktop Orb** (`genesis_core.py`) | PyQt6 frameless animated orb — always-on-top, draggable, voice + text input, speaking pulse. |
| **Neon HUD** (`gui/interface.py`) | Full DESIGN.md "Neon Cyberdeck" panel — matrix rain, CRT scanlines, real stat bars, Cerberus sigil glitch. |
| **Voice** (`audio/voice.py`) | edge-TTS output + SpeechRecognition input (continuous or push-to-talk). |
| **Tools** | Shell execution, desktop automation (pyautogui), browser pilot (Selenium), OSINT sweeps, file I/O, self-evolution. |

---

## Project Structure

```
cerberus/
├── main.py                  # Entry point (terminal TUI + --gui flag for HUD)
├── genesis_core.py          # PyQt6 desktop orb (the visual AI presence)
├── genesis_welcome.py       # Context-aware boot greeting (weather + time aware)
├── DESIGN.md                # Neon Cyberdeck design plan
├── requirements.txt
├── .env.example             # Template — copy to .env and fill in keys
│
├── core/
│   ├── brain.py             # LangChain agent brain
│   ├── autonomy.py          # Background autonomy engine
│   ├── self_model.py        # Persistent identity / boot memory
│   └── instance.py          # Single-instance guard + command socket
│
├── memory/
│   ├── memory_manager.py    # ChromaDB interface (history + knowledge)
│   └── web_search.py        # Tavily web search tool
│
├── system/
│   ├── sensor.go            # Go Unix-socket CPU/RAM daemon
│   ├── reflex_scan.go       # Go security sweep binary
│   ├── sys_tools.py         # LangChain system tools
│   ├── automation_tools.py  # Mouse/keyboard/OSINT/scraper tools
│   ├── browser_pilot.py     # Selenium browser automation tool
│   ├── evolution.py         # Self-code-read tool
│   ├── file_tools.py        # File read/write tools
│   ├── harvester.py         # Context harvester
│   └── device_watch.py      # USB device listener (auto-launch on mic connect)
│
├── gui/
│   └── interface.py         # Neon Cyberdeck PyQt6 HUD window
│
└── audio/
    └── voice.py             # TTS + STT engine
```

---

##  Setup

### 1. Prerequisites

- Python 3.13+
- Go 1.21+
- `libxcrypt-dev` (for Go sensor)
- An X11/Wayland display (for GUI / pyautogui tools)

### 2. Install Python dependencies

```bash
cd cerberus
python3.13 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure API keys

```bash
cp .env.example .env
# Edit .env and add your keys:
# GOOGLE_API_KEY, GROQ_API_KEY, TAVILY_API_KEY
```

### 4. Build Go binaries

```bash
# System sensor (real-time stats)
cd system
go build -o sensor sensor.go

# Reflex scan (security sweep)
go build -o reflex_scan reflex_scan.go
cd ..
```

### 5. Run

```bash
# Terminal mode
python main.py

# GUI mode (desktop orb + neon HUD)
python main.py --gui
```

### 6. Optional: auto-launch on mic/headset connect

```bash
bash system/install_listener.sh
```

---

##  Security Notes

- **Never commit your `.env` file.** It is listed in `.gitignore`.
- The reflex scan will alert if `.env` is world-readable — intentional by design.
- `genesis_self.json` (session state) is excluded from the repo; it is created fresh on first boot.
- `cerberus_memory/` (ChromaDB vector data) is excluded — it is local to your machine.

---

## 🧠 Architecture Overview

```
User (voice / text)
      │
      ▼
  main.py  ──── GuiEvents ──── genesis_core.py (orb)
      │                               │
      ▼                               ▼
  GenesisBrain                 gui/interface.py (HUD)
  (LangChain agent)
      │
      ├── Tools: sys_tools, automation_tools, browser_pilot,
      │          file_tools, evolution, web_search
      │
      ├── MemoryManager (ChromaDB + Gemini embeddings)
      │
      └── AutonomyEngine (background thread)
              ├── Vitals watch
              ├── Reflex scan
              ├── Morning briefing
              ├── Reminders
              └── Night memory consolidation
```

---

## 📄 License

MIT
