# Whisper.cpp Build and Usage Troubleshooting Tips

This document tracks known compilation issues, deprecation details, and model loading errors encountered while setting up `whisper.cpp` on macOS (Apple Silicon).

---

## 1. Deprecated `main` Binary Warning
### Symptoms
Running `./build/bin/main` outputs:
```text
WARNING: The binary 'main' is deprecated.
 Please use 'whisper-cli' instead.
```

### Cause
The standard executable was renamed from `main` to `whisper-cli` to follow modern development naming standards and prevent naming collisions.

### Solution
Always use `whisper-cli` for command-line transcription:
```bash
./build/bin/whisper-cli -m models/ggml-tiny.en.bin -f samples/jfk.wav -nt
```

---

## 2. Model Loading Error: "bad magic"
### Symptoms
Running transcription fails with:
```text
whisper_model_load: loading model
whisper_model_load: invalid model data (bad magic)
whisper_init_with_params_no_state: failed to load model
error: failed to initialize whisper context
```

### Cause
The `-m` parameter was pointed to an invalid file (e.g., a Python script like `models/ggml_to_pt.py` instead of the actual compiled binary model weights file). The binary loader inspects the first few bytes ("magic bytes") of the file to verify if it is a valid GGML model. If they do not match, it terminates.

### Solution
Ensure you are pointing the `-m` flag to a valid `.bin` model weights file:
```bash
./build/bin/whisper-cli -m models/ggml-tiny.en.bin -f samples/jfk.wav
```

---

## 3. Missing Model Binary File
### Symptoms
Pressing Tab or looking inside `models/` directory shows Python scripts but no actual model weight files (such as `ggml-tiny.en.bin`).

### Cause
The model weights are massive and must be downloaded from Hugging Face rather than generated from scratch or compiled locally.

### Solution
Use the provided shell helper script inside the `models/` folder to download the pre-compiled GGML weights:
```bash
# From whisper.cpp directory:
bash ./models/download-ggml-model.sh tiny.en
```
This downloads a ~74MB pre-trained English-only model directly to `models/ggml-tiny.en.bin`.

---

## 4. CMake Compilation & Metal Acceleration
### Symptoms
On macOS, traditional `make` may not cleanly auto-detect Metal, or may fail due to missing dependencies.

### Cause
Modern `whisper.cpp` versions prioritize CMake build configuration to handle complex hardware backends cleanly.

### Solution
1. Install CMake via Homebrew if missing:
   ```bash
   brew install cmake
   ```
2. Run the CMake-based compilation sequence:
   ```bash
   # Generate build files (will auto-detect Apple Metal GPU as GGML_METAL=1)
   cmake -B build
   
   # Build the project under Release config
   cmake --build build --config Release
   ```
This compiles the code with maximum optimizations and registers your Apple Silicon GPU.

---

## 5. Virtual Audio Loopback (BlackHole) Silent / 0.000000 Volume
### Symptoms
Playing a YouTube video, music, or other system audio outputs sound through the speakers, but the python audio router/test prints:
```text
📊 [Diag] Interviewer Signal (BlackHole) Vol: 0.000000 (Threshold: 0.014938)
```
The captured volume stays exactly `0.000000` despite active audio.

### Cause
1. **Wrong Active Output Device**: System sound is outputting directly to the physical "MacBook Speakers" instead of the combined "Multi-Output Device".
2. **Browser Output Device Lock-In**: Web browsers (Arc, Chrome, Safari, etc.) and applications (Zoom, Discord, Spotify) "lock" onto active audio outputs on startup. If you change your active audio device to "Multi-Output Device" *while* a browser tab is already open or playing, the browser bypasses the change and continues streaming directly to your physical speakers, preventing BlackHole from receiving any signal.

### Solution
1. **Configure Multi-Output Device**:
   * Open **Audio MIDI Setup** on macOS.
   * Click the **+** (plus) button at the bottom-left of the sidebar and select **Create Multi-Output Device**.
   * In the right panel, check the boxes for both **MacBook Speakers** (or your active headphones) and **BlackHole 2ch**.
2. **Set System Sound Output**:
   * Click the macOS **Sound/Volume** icon in the top-right menu bar.
   * Select **Multi-Output Device** as your active output device.
3. **Refresh the Source Tab**:
   * Go to the browser tab/application playing the audio (e.g., YouTube video in Arc).
   * **Refresh the page (`Cmd + R`)** or restart the application. This forces the browser to re-bind its audio engine and begin streaming to the newly active Multi-Output Device, routing sound through both your speakers and BlackHole.

---

## 6. Mixed/Overlapping Background Audio (Tab Spillage)
### Symptoms
Whisper transcribes unexpected sentences or fragments mixed in with the interviewer's words, or transcribes duplicate streams of audio that confuse the context.

### Cause
Because the **Multi-Output Device** routes *all* active system sound into the BlackHole virtual cable, any background audio source (e.g., another browser tab running a muted/unmuted video, system sound notifications, Spotify playing in the background, or a separate video on another screen) will be mixed directly into the loopback stream. Whisper cannot differentiate between these sound sources and will merge their voices into a single garbled text block.

### Solution
* Keep browser tabs lean during use: close or pause all background video/audio tabs.
* Check browser tab indicators (the small sound wave/speaker icon on the tab in Arc, Safari, or Chrome) to find and mute any rogue audio players.
* Set individual app volumes or temporarily close background media-heavy apps (like Discord, Spotify, or Telegram) to ensure only the interviewer's active voice call is sending audio to the Multi-Output device.

---

## 7. Console Text Repetition (Sliding Window Duplication)
### Symptoms
The terminal diagnostics print the same sentence multiple times, growing block by block:
```text
💬 [Interviewer Live]: One of the big surprises
💬 [Interviewer Live]: One of the big surprises the last few years
💬 [Interviewer Live]: One of the big surprises the last few years has been the generalizability
```

### Cause
Our pipeline processes a **5-second sliding circular window** of audio to keep transcription latency under 200ms. Whisper naturally re-transcribes the same spoken words multiple times as they slide across that 5-second buffer. 
While the system correctly computes the non-repeating incremental phrase (`new_phrase`), a diagnostic logging bug printed the entire 5-second raw transcribed text (`text`) to the console instead of just the deduplicated `new_phrase`.

### Solution
Surgically patch the `rolling_transcribe_loop` in `server/audio_router.py` to log the deduplicated text:
```python
* Change from:
print(f"💬 [Interviewer Live]: {text} (STT Latency: {latency:.1f}ms)")

# To:
print(f"💬 [Interviewer Live]: {new_phrase.strip()} (STT Latency: {latency:.1f}ms)")
```
This preserves the full 5-second context under the hood for maximum Whisper accuracy while delivering clean, non-repeating incremental word streams to the UI.

---

## 8. Bluetooth Headphones Connected but No Sound Routing (Multi-Output Device Setup)
### Symptoms
Bluetooth headphones/AirPods are connected to the Mac, and the system output is set to **Multi-Output Device**, but audio still plays out of the MacBook Speakers or is completely silent, ignoring the headphones.

### Cause
macOS **Multi-Output Devices** are aggregate virtual sound cards that route audio only to physical devices that were explicitly selected inside the **Audio MIDI Setup** configuration. When Bluetooth headphones connect, macOS does not automatically add them to your custom Multi-Output Device. If "MacBook Speakers" and "BlackHole 2ch" are checked but your "Bluetooth Headphones" are not, macOS will route sound to the laptop speakers instead of your headphones.

### Solution
1. Open **Audio MIDI Setup** on macOS.
2. Select **Multi-Output Device** in the sidebar.
3. In the right-hand panel:
   * **Check** the box next to your connected Bluetooth headphones/AirPods.
   * **Uncheck** "MacBook Speakers" (unless you want audio to play from both).
   * **Ensure** "BlackHole 2ch" remains **checked** (critical for Whisper loopback).
4. Refresh your browser tabs/applications playing the audio (`Cmd + R`) to force them to route through your updated Multi-Output Device.



