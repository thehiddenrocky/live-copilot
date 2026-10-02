# Phase 4 Orchestration & Triggering Strategy

## Objective
To build the central intelligence engine (`server/app.py`) and minimal terminal teleprompter (`client/terminal_ui.py`) for the Live Copilot. The system must accommodate the natural cadence of a technical interview: the interviewer often speaks for a prolonged duration to explain context before pausing, at which point the LLM should generate its response.

## Key Challenges Addressed
1. **Sliding Window Amnesia:** The `audio_router.py` only maintains a 5-second sliding window of audio to keep STT latency ultra-low. If the interviewer pauses for 5 seconds, the buffer becomes silent zeros. We must accumulate the raw transcribed phrases into a long-lived "session question buffer" so the LLM has full context.
2. **Trigger Timing:** We should not trigger the LLM constantly while the interviewer is speaking (to avoid UI flicker and LLM overload). We should trigger the LLM when we detect a pause/silence indicating the interviewer has finished asking their question.
3. **Instant Candidate Wiping:** When the candidate starts to answer, the active question buffer, the current LLM generation task (if any), and the UI must be instantly cleared.

## Proposed Architecture

### 1. `server/app.py` (Orchestrator)
This will be the main entry point that instantiates the `AudioRouter` and manages a state machine.
* **State Machine:**
  * `accumulated_question` (string): Stores the ongoing transcription.
  * `last_speech_time` (float): Timestamp of the last non-empty transcription update.
  * `is_generating` (bool): Lock to prevent overlapping Ollama calls.
* **Transcription Callback (`on_transcribe_cb`)**:
  * Appends new phrases to `accumulated_question`.
  * Updates `last_speech_time`.
* **Aggressive Silence Trigger (The "Live" Feel)**:
  * Runs a background loop checking `time.time() - last_speech_time`.
  * If the silence exceeds a very short, aggressive threshold (e.g., 0.8 - 1.0 seconds) AND `accumulated_question` is not empty:
    * We don't wait for the "perfect" complete question. We trigger the async Ollama call based on the partial input.
    * If the interviewer continues speaking, we simply append the new words and re-trigger, allowing the UI bullet points to dynamically evolve as the question becomes clearer.
    * Broadcast the generated bullets to the UI via WebSockets or print directly to the terminal.
* **Candidate Speech Callback (`on_candidate_speech_cb`)**:
  * If `True`: 
    * Clear `accumulated_question`.
    * Cancel any active Ollama HTTP requests.
    * Send a `CLEAR_UI` signal to the terminal.

### 2. `client/terminal_ui.py` (Teleprompter)
Using the `rich` library, this provides a clean, hacker-style terminal display.
* Uses a `Live` display context.
* Subscribes to the orchestrator (via websockets or ZMQ).
* Displays a flashing cursor or "Listening..." state.
* Smoothly streams the 2-3 bullet points from Ollama.
* Instantly wipes the screen when the `CLEAR_UI` signal arrives.

## Implementation Steps
1. Create `server/app.py` and implement the transcription accumulator logic and silence watchdog thread.
2. Implement the local Ollama streaming client using `httpx` (pointing to our `copilot-gemma` custom model).
3. Build the `client/terminal_ui.py` layout with `rich`.
4. Connect the Orchestrator to the UI using a lightweight async websocket or multiprocessing queue.
5. Expose configurations (silence trigger duration, ollama host) in `config/settings.json`.
