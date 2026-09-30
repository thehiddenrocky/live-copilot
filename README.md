# Live Interview Co-Pilot 🎙️🧠

An ultra-low latency, real-time interview teleprompter running entirely locally on macOS (optimized for Apple Silicon). 

This co-pilot listens to your interviewer's questions, references your condensed resume and local workspace projects (`Git-Gemma Pro`, `Eye-Gemma`), and streams high-density suggestions directly into your terminal in **sub-300ms**.

---

## 🏗️ 1. Architecture & Low-Latency Path

```text
  [ Interviewer Audio ] ──────►  BlackHole 2ch (Virtual Audio Loopback) ──┐
                                                                          ├─► whisper.cpp (Local GPU Stream)
  [ Candidate Audio ]   ──────►  Mac Microphone (Default Input)        ──┘
                                                                          │
                                                                          ▼
  [ Co-Pilot Terminal UI ] ◄── Streamed Tokens ◄── Ollama (KV Caching) ◄── Python Orchestrator (WebSocket)
```

By separating the audio feeds via **Dual-Channel CoreAudio routing**, the system instantly demuxes who is speaking with **0ms computational overhead** and zero algorithmic guessing.

---

## ⚡ 2. System Prerequisites

Because this system interfaces with the macOS kernel to intercept desktop audio, it requires both **system-level drivers** and **Python dependencies**.

### A. System-Level Dependencies (Must be installed first)
1.  **BlackHole 2ch (Virtual Audio Loopback Driver):** Required to pipe Zoom/Meet/Teams system audio into Python.
    ```bash
    brew install blackhole-2ch
    ```
2.  **Ollama:** Running locally to process queries.
    *   Download from [ollama.com](https://ollama.com) and ensure it's in your application folder.

---

## 🛠️ 3. Quick Start Setup Guide

### Step 1: Install System Virtual Audio Driver
Install **BlackHole** using Homebrew:
```bash
brew install blackhole-2ch
```
*(If already installed, restart your terminal or CoreAudio server so Python can detect it).*

### Step 2: Configure macOS Multi-Output Device (Crucial 💡)
To send Zoom/Meet audio to both your ears AND the Python listener, you must set up a Multi-Output Device on macOS:
1. Open **Audio MIDI Setup** app (Press `Cmd+Space` and search "Audio MIDI").
2. Click the **`+`** icon in the bottom-left corner and select **Create Multi-Output Device**.
3. Check the boxes for:
   * **BlackHole 2ch**
   * **Your Headphones / Built-in Speakers** (Default Output).
4. Set **Primary Device** (Master Device) to your Headphones.
5. In Zoom/Meet settings, select **Multi-Output Device** as your speaker/audio output. Now, all audio from the meeting goes to your ears and BlackHole simultaneously.

### Step 3: Install Python Packages
Set up your local virtual environment and install dependencies:
```bash
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

### Step 4: Verify Audio Routing Detection
Run this diagnostic to make sure Python sees your microphone and BlackHole:
```bash
python3 -c "import sounddevice; print(sounddevice.query_devices())"
```
*Verification:* Look for `MacBook Air Microphone` and `BlackHole 2ch` in the printout list.

---

## 📂 4. Project Directory Layout

```text
live-copilot/
├── plans/
│   ├── architecture.md            <-- Architectural design document
│   └── implementation.md          <-- Granular phase-by-phase development checklist
├── troubleshooting-tips/
│   └── whisper-cpp.md             <-- Troubleshooting build & usage for whisper.cpp
├── config/
│   ├── Modelfile-copilot          <-- Custom Ollama Modelfile with Resume & Projects
│   └── settings.json              <-- Custom trigger words, volume threshold configs
├── server/
│   ├── app.py                     <-- FastAPI / WebSocket orchestration backend
│   └── audio_router.py            <-- PyAudio/SoundDevice multi-channel capture
├── client/
│   └── terminal_ui.py             <-- Minimalistic telemetry dashboard and teleprompter
├── test/
│   ├── mock_interview.wav         <-- Pre-recorded stereo test interview questions
│   └── simulate_interview.py      <-- Performance latency auditing runner
├── requirements.txt               <-- Core python packages
└── README.md                      <-- This documentation
```

---

## 🚀 5. Development Phases

We develop the project in 5 testable, isolated cycles:
*   **Phase 1:** Environment setup, system audio configuration, and library checks. *(Active)*
*   **Phase 2:** Dual-channel microphone & loopback stream parsing with local `whisper.cpp`.
*   **Phase 3:** Compiling custom `copilot-gemma` model in Ollama & verifying KV prefix caching.
*   **Phase 4:** Asynchronous WebSocket server triggering and simple Rich terminal-UI.
*   **Phase 5:** Simulation dry-run containing end-to-end latency profiling.
