# Step-by-Step Implementation & Testing Plan

This document breaks down the development of the **Live Interview Co-Pilot** into 5 distinct, highly testable phases. Each phase features specific deliverables and isolated testing commands to verify success before moving to the next layer of complexity.

---

## 🛠️ Phase 1: Environment Setup & Routing Configuration
**Goal:** Verify system audio loopback routing and construct the core project workspace.

### 📋 Deliverables
1.  **Virtual Audio Driver:** Install and configure **BlackHole 2ch** (or Loopback).
2.  **macOS Aggregate/Multi-Output Device:** Combine your physical microphone and BlackHole into an aggregate audio device, enabling Zoom to output to your headphones AND BlackHole simultaneously.
3.  **`requirements.txt` Setup:** Standardize python libraries (`sounddevice`, `numpy`, `fastapi`, `rich`, `ollama`).
4.  **Local `whisper.cpp` installation:** Clone and build the streaming binary.

### 🧪 Validation & Testing Steps
*   Run a diagnostic script to print all available macOS audio inputs and verify device indices:
    ```bash
    python3 -c "import sounddevice; print(sounddevice.query_devices())"
    ```
    *Verification:* Ensure "BlackHole 2ch" and your physical Microphone are recognized and mapped to clear integer indices.

---

## 🎙️ Phase 2: Dual-Channel Streaming & STT (Speech-To-Text)
**Goal:** Stream audio buffers in real-time from the virtual devices, capture text chunks, and demux who is talking.

### 📋 Deliverables
1.  **`server/audio_router.py`:** Reads incoming floats from Channel A (Interviewer via BlackHole) and Channel B (Candidate via Mic) concurrently.
2.  **`whisper.cpp` Integration:** Subprocess pipe or python wrapper routing these raw floats straight to the running whisper binary.
3.  **Real-Time Sub-500ms Transcription:** Process and print the text as a stream of raw tokens.

### 🧪 Validation & Testing Steps
*   Run the router with speaker labeling in the terminal:
    ```bash
    python3 server/audio_router.py
    ```
    *Verification:* Speak into your microphone and play a YouTube video on your desktop. The terminal must instantly output:
    *   `[Interviewer]: <Text from video...>`
    *   `[Candidate]: <Text from microphone...>`

---

## 🧠 Phase 3: Custom Ollama Prompt, Caching & Performance Benchmark
**Goal:** Structure your resume/project background as a static system prompt, verify prefix caching, and achieve `<15ms` processing latency.

### 📋 Deliverables
1.  **`config/Modelfile-copilot`:** Dockerfile-styled configuration compiling your customized `copilot-gemma` model loaded with:
    *   Temperature and Top_P configurations (`temperature 0.2`, `top_p 0.9`).
    *   Static markdown resume & project descriptions (Git-Gemma Pro, Eye-Gemma).
2.  **Ollama Creation Script:** Installs/creates the customized model.
3.  **Benchmark Script:** Measures prompt processing time (KV caching validation).

### 🧪 Validation & Testing Steps
*   Build the custom model:
    ```bash
    ollama create copilot-gemma -f config/Modelfile-copilot
    ```
*   Run a query loop:
    ```bash
    # Run twice to test caching. Turn 2 must be dramatically faster than Turn 1.
    python3 test/benchmark_caching.py
    ```
    *Verification:* Turn 1 (cache generation) might take ~300ms. Turn 2 (loaded from cached matrices in unified VRAM) must complete prompt evaluation in **less than 15ms**.

---

## ⚡ Phase 4: Orchestrator, Keyword Triggers & Terminal UI
**Goal:** Glue the STT streams, LLM inference, and UI rendering together using asynchronous WebSockets and smart triggers.

### 📋 Deliverables
1.  **`server/app.py` (FastAPI / WebSockets):** 
    *   Hosts the main pipeline state.
    *   Monitors interviewer transcription. Matches semantic query patterns (e.g. *"how did you write git gemma..."*) or custom trigger lists.
    *   Monitors candidate transcription. If candidate talks, immediately pushes a `"CLEAR_UI"` socket signal.
2.  **`client/terminal_ui.py`:** Simple Rich terminal window that listens to the websocket and paints beautiful bullet points live (scrolling output, fading on Candidate input).

### 🧪 Validation & Testing Steps
*   Start the server and UI concurrently:
    ```bash
    python3 server/app.py &
    python3 client/terminal_ui.py
    ```
    *Verification:* Simulate an interviewer question. Bullet pointers should stream onto the UI. Start talking into the mic; the bullets must immediately disappear.

---

## 🎬 Phase 5: Simulated Dry-Run & Complete Latency Audit
**Goal:** Audit, measure, and optimize every link in the pipeline under simulated real-world conditions.

### 📋 Deliverables
1.  **`test/mock_interview.wav`:** A pre-recorded stereo WAV file:
    *   *Left Channel:* Simulated interviewer asking 5-6 common questions (including keyword triggers).
    *   *Right Channel:* Silent intervals followed by candidate speaking answers.
2.  **`test/simulate_interview.py`:** Plays the audio file directly into the loopback system and logs timestamp milestones for every question.

### 🧪 Validation & Testing Steps
*   Run the end-to-end dry run:
    ```bash
    python3 test/simulate_interview.py
    ```
    *Verification:* View the detailed performance summary printout at the end of the simulation:
    *   `[STT Latency]: 280ms` (Target: <300ms)
    *   `[Prompt Eval]: 8ms` (Target: <15ms)
    *   `[First Token Render]: 95ms` (Target: <100ms)
    *   **Total system response time must stay under 500ms.**
