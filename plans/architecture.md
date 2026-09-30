# Real-Time Live Interview Co-Pilot: Architecture & Development Plan

This document outlines the architecture, data-flow pipelines, and step-by-step development strategy for building an ultra-low latency, real-time interview co-pilot.

The project is designed to run entirely locally on macOS (optimized for Apple Silicon) with zero-latency cloud dependencies, ensuring complete privacy, air-gapped security, and sub-300ms reaction times.

---

## 1. System Overview & Objectives
The co-pilot acts as an intelligent, real-time teleprompter in the terminal. It listens to the interviewer's questions, references the candidate's resume and local workspace projects (`Git-Gemma Pro`, `Eye-Gemma`), and streams dynamic, high-density bulleted prompts.

### Key Performance Indicators (KPIs)
*   **Total Latency (Speech to Suggestion):** `< 500ms` (Target: `300ms`).
*   **Prompt Processing Overhead (TTFT):** `< 15ms` (achieved via static prefix caching).
*   **Speech-to-Text Latency:** `< 300ms` sliding window (achieved via local GPU-accelerated `whisper.cpp`).
*   **Output Render Rate:** `80+ tokens/second` (using quantized Gemma-2 2B / Llama-3.2 1B).

---

## 2. Low-Latency Architecture & Data Flow

```
              ┌────────────────────────┐             ┌────────────────────────┐
              │   INTERVIEWER AUDIO    │             │    CANDIDATE AUDIO     │
              │ (Zoom/Teams/Meet/etc)  │             │   (Physical Microphone)│
              └───────────┬────────────┘             └───────────┬────────────┘
                          │ (System Output)                      │ (Mic Input)
                          ▼                                      ▼
              ┌────────────────────────┐             ┌────────────────────────┐
              │   BlackHole Virtual    │             │  Mac Audio Subsystem   │
              │  Audio Driver (2ch)    │             │   (CoreAudio Input)    │
              └───────────┬────────────┘             └───────────┬────────────┘
                          │                                      │
                          │ Audio Stream A                       │ Audio Stream B
                          ▼                                      ▼
            ========================== TRANSCRIPTION TIER ==========================
              ┌───────────────────────────────────────────────────────────────┐
              │              Whisper.cpp (Local Streaming Server)             │
              │      - GPU Accelerated via Metal on Apple Silicon             │
              │      - Tiny sliding chunk windows (sub-500ms processing)      │
              └───────────────────────────────┬───────────────────────────────┘
                                              │ Continuous Text Output
                                              ▼
            =========================== CONTROLLER TIER ============================
              ┌───────────────────────────────────────────────────────────────┐
              │           Python Orchestration Engine (WebSockets)            │
              │                                                               │
              │   * IF Interviewer Audio contains keyword or pattern:         │
              │     ──► Triggers asynchronous stream call to Ollama.          │
              │                                                               │
              │   * IF Candidate speaks:                                      │
              │     ──► Clears the suggestions immediately (clean visual cue) │
              └───────────────────────────────┬───────────────────────────────┘
                                              │
                           ┌──────────────────┴──────────────────┐
                           ▼ (Trigger Request)                   ▼ (Token Render Stream)
            =============== INFERENCE TIER ================   ===== UI TIER ======
              ┌────────────────────────┐                        ┌────────────────┐
              │    Ollama Backend      │                        │   Minimalist   │
              │                        │                        │  Terminal UI   │
              │ * Prefix Caching:      │                        │                │
              │   Static Resume &      │                        │ * Displays key │
              │   Project prompt       │                        │   prompts and  │
              │   cached in GPU VRAM.  │                        │   bullet points│
              │                        │                        │   live as they │
              │ * Quantized LLM        │                        │   stream from  │
              │   (Gemma-2 2B /        │                        │   Ollama.      │
              │   Llama-3.2 3B).       │                        │                │
              │                        │                        │ * Instantly    │
              │ * Streams responses    │                        │   fades out on │
              │   instantaneously.     │                        │   candidate    │
              │                        │                        │   speech.      │
              └────────────────────────┘                        └────────────────┘
```

---

## 3. Key Optimization Strategies

### A. Mathematical Representation Caching (Ollama KV Cache)
*   The system prompt stores the **Candidate Resume** and **Workspace Projects** (Git-Gemma Pro, Eye-Gemma, etc.).
*   Ollama compiles this static prompt into **Key-Value Attention Matrices** and retains them in unified memory (VRAM).
*   Any incoming interviewer query simply appends to this state, bypassing prompt recalculation.
*   **Rules for Success:**
    *   *Character-perfect consistency:* The static block must not change by a single whitespace between calls.
    *   *Keep-Alive:* Ollama configuration `keep_alive = -1` keeps model weights and cache permanently active in RAM.

### B. Dual-Channel Audio Demultiplexing
*   By separating System Loopback (`BlackHole 2ch`) and Mic input, we eliminate semantic voice clustering algorithms.
*   The script gains absolute certainty on speaker identities with zero computation delay.

### C. Constrained Output Generation
*   **Max Token Budget:** Output is bounded to `num_predict = 40` tokens (exactly 2–3 short bullets).
*   This ensures the LLM's physical generation cycle takes no longer than `250ms` to complete.

---

## 4. Step-by-Step Development Roadmap

```
  ┌─────────────────────────────────────────────────────────────────┐
  │  PHASE 1: ENVIRONMENT SETUP & AUDIO ROUTING                     │
  │  - Install BlackHole 2ch Virtual Driver.                        │
  │  - Configure macOS Multi-Output Device (Zoom + BlackHole).      │
  │  - Download & compile whisper.cpp with Metal acceleration.      │
  └────────────────────────────────┬────────────────────────────────┘
                                   │
                                   ▼
  ┌─────────────────────────────────────────────────────────────────┐
  │  PHASE 2: STREAMING SPEECH-TO-TEXT                              │
  │  - Write Python audio-listener reading from channels A & B.     │
  │  - Pipe live buffers to whisper.cpp streaming executable.       │
  │  - Validate text stream updates with < 500ms latency.           │
  └────────────────────────────────┬────────────────────────────────┘
                                   │
                                   ▼
  ┌─────────────────────────────────────────────────────────────────┐
  │  PHASE 3: STATIC PROMPT CACHING & OLLAMA SETUPS                 │
  │  - Build customized `Modelfile` containing Resume + Projects.   │
  │  - Benchmark Prompt Processing Time with/without KV cache.      │
  │  - Verify LLM streaming tokens over WebSocket/Local HTTP.       │
  └────────────────────────────────┬────────────────────────────────┘
                                   │
                                   ▼
  ┌─────────────────────────────────────────────────────────────────┐
  │  PHASE 4: TRIGGERS & MINIMAL TERMINAL UI                        │
  │  - Code triggering heuristic (questions patterns or keywords).  │
  │  - Build terminal UI using `rich` displaying dynamic bullet text.│
  │  - Implement automatic clear when Channel B (Candidate) speaks. │
  └────────────────────────────────┬────────────────────────────────┘
                                   │
                                   ▼
  ┌─────────────────────────────────────────────────────────────────┐
  │  PHASE 5: SIMULATED DRY-RUN & SYSTEM AUDIT                      │
  │  - Create mock interview audio file (Interviewer questions).    │
  │  - Play audio to test complete pipeline end-to-end.             │
  │  - Audit and measure latency bottleneck at every hop.          │
  └─────────────────────────────────────────────────────────────────┘
```

---

## 5. Directory Structure Plan

The new project will be structured under `projects/live-copilot/` as follows:

```text
projects/live-copilot/
├── plans/
│   └── architecture.md            <-- This design plan
├── config/
│   ├── Modelfile-copilot         <-- Custom Ollama Modelfile with Resume/Projects
│   └── settings.json             <-- Trigger words, device IDs, latency profiles
├── server/
│   ├── app.py                    <-- Python WebSocket/API orchestrator
│   └── audio_router.py           <-- CoreAudio / PyAudio input channel demuxer
├── client/
│   └── terminal_ui.py            <-- Rich Terminal Live Display (Teleprompter)
├── test/
│   ├── mock_interview.wav        <-- Sample test audio for end-to-end dry runs
│   └── simulate_interview.py     <-- Simulation runner script to profile latencies
└── README.md                     <-- Setup and execution guide
```
