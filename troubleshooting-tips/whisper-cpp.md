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
