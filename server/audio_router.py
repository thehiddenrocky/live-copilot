import os
import sys
import json
import time
import queue
import socket
import wave
import subprocess
import threading
import numpy as np
import sounddevice as sd
import httpx

class AudioRouter:
    def __init__(self, config_path="config/settings.json", ignore_candidate_mic=False):
        # Load configuration
        with open(config_path, "r") as f:
            self.config = json.load(f)

        self.ignore_candidate_mic = ignore_candidate_mic
        self.audio_cfg = self.config["audio"]
        self.whisper_cfg = self.config["whisper"]

        self.sample_rate = self.audio_cfg["sample_rate"]
        self.block_size = int(self.sample_rate * (self.audio_cfg["block_size_ms"] / 1000.0))
        self.silence_blocks_limit = int(self.audio_cfg["silence_duration_sec"] / (self.audio_cfg["block_size_ms"] / 1000.0))

        # Device indices (will be validated and auto-corrected dynamically)
        self.interviewer_device = self.audio_cfg["interviewer_device_index"]
        self.candidate_device = self.audio_cfg["candidate_device_index"]

        # Default Thresholds (will be calibrated dynamically on startup)
        self.threshold_interviewer = self.audio_cfg["volume_threshold_interviewer"]
        self.threshold_candidate = self.audio_cfg["volume_threshold_candidate"]

        # Thread-safe queues
        self.interviewer_queue = queue.Queue()
        self.candidate_queue = queue.Queue()

        # Native rates (queried dynamically in start())
        self.interviewer_native_rate = 16000
        self.candidate_native_rate = 16000

        # Rolling circular buffer for continuous Whisper streaming (5 seconds)
        self.rolling_buffer_len = self.sample_rate * 5
        self.rolling_buffer = np.zeros(self.rolling_buffer_len, dtype=np.float32)

        # States
        self.interviewer_speaking = False
        self.candidate_speaking = False
        self.candidate_silence_blocks = 0

        # Subprocess for whisper-server
        self.whisper_proc = None
        self.whisper_log_file = None
        self.is_running = False
        self.mode = "dual_channel_loopback" # Default mode

        # HTTP Client for Whisper Server
        self.http_client = httpx.Client(timeout=5.0)

    def is_port_open(self, host, port):
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(0.5)
        try:
            s.connect((host, port))
            s.close()
            return True
        except:
            return False

    def ensure_whisper_server(self):
        host = self.whisper_cfg["host"]
        port = self.whisper_cfg["port"]
        model_path = self.whisper_cfg["model_path"]

        if self.is_port_open(host, port):
            print(f"[Whisper] Found active whisper-server on {host}:{port}. Reusing it.")
            return

        print(f"[Whisper] Starting whisper-server in background...")
        binary_path = "whisper.cpp/build/bin/whisper-server"
        if not os.path.exists(binary_path):
            raise FileNotFoundError(f"Whisper server binary not found at {binary_path}. Please compile whisper.cpp.")

        # Start process with Metal GPU acceleration and 4 threads
        cmd = [
            binary_path,
            "-m", model_path,
            "--host", host,
            "--port", str(port),
            "-t", "4"
        ]
        
        os.makedirs("logs", exist_ok=True)
        self.whisper_log_file = open("logs/whisper.log", "w", encoding="utf-8")

        self.whisper_proc = subprocess.Popen(
            cmd,
            stdout=self.whisper_log_file,
            stderr=self.whisper_log_file,
            text=True
        )

        # Wait for port to open
        retries = 30
        print("[Whisper] Waiting for server to initialize model and bind to port...")
        for i in range(retries):
            if self.is_port_open(host, port):
                print(f"[Whisper] Server successfully started and listening on {host}:{port}!")
                return
            time.sleep(1.0)
            
        if self.whisper_proc.poll() is not None:
            if self.whisper_log_file:
                self.whisper_log_file.flush()
            try:
                with open("logs/whisper.log", "r", encoding="utf-8") as lf:
                    log_content = lf.read()
                print(f"[Whisper Error] Process exited. Logs:\n{log_content}")
            except Exception as le:
                print(f"[Whisper Error] Process exited, and could not read log file: {le}")
        raise TimeoutError("Failed to start whisper-server. Check ports and model paths.")

    def validate_audio_devices(self):
        """
        Scans macOS CoreAudio devices to find BlackHole virtual driver and physical microphone.
        Falls back gracefully to Ambient Single-Mic Mode if BlackHole is missing.
        """
        devices = sd.query_devices()
        print("\n🔍 [CoreAudio] Scanning local audio devices...")

        blackhole_idx = None
        mic_idx = None

        for idx, dev in enumerate(devices):
            name = dev["name"]
            max_inputs = dev["max_input_channels"]
            
            if "BlackHole" in name:
                blackhole_idx = idx
            elif "Microphone" in name or "Mic" in name or "Internal" in name:
                if max_inputs > 0 and "BlackHole" not in name and "Microsoft" not in name:
                    mic_idx = idx

        # Update candidate device (physical mic)
        if mic_idx is not None:
            print(f"  -> Found Physical Mic: '{devices[mic_idx]['name']}' (Index: {mic_idx})")
            self.candidate_device = mic_idx
        else:
            self.candidate_device = sd.default.device[0]
            print(f"  -> Physical Mic not found. Falling back to default system input: Index {self.candidate_device}")

        # Active default output device diagnostics
        try:
            default_out_idx = sd.default.device[1]
            default_out_name = devices[default_out_idx]["name"]
            print(f"  -> Active macOS Default Output Device: '{default_out_name}' (Index: {default_out_idx})")
        except Exception as de:
            print(f"  -> Could not determine active macOS output device: {de}")

        # Update interviewer device
        if blackhole_idx is not None:
            print(f"  -> Found Virtual Loopback (BlackHole): '{devices[blackhole_idx]['name']}' (Index: {blackhole_idx})")
            self.interviewer_device = blackhole_idx
            self.mode = "dual_channel_loopback"
            print("\n🔒 [Mode] RUNNING IN DUAL-CHANNEL LOOPBACK MODE")
        else:
            print("  ⚠️  [WARNING] BlackHole virtual driver NOT found.")
            self.interviewer_device = self.candidate_device
            self.mode = "ambient_single_mic"
            print("\n🔒 [Mode] RUNNING IN SINGLE-MIC AMBIENT MODE (No BlackHole required)")
            print("   Both interviewer and candidate voices will be captured from the physical microphone.")

    def calibrate_noise_floor(self):
        """
        A self-calibration sequence that measures ambient room noise for 1.5 seconds
        to dynamically configure the interviewer and candidate VAD thresholds.
        """
        print("\n🎙️  [Calibration] Measuring ambient room noise floor. Please remain silent for 1.5s...")
        try:
            duration = 1.5
            samples = sd.rec(
                int(duration * self.sample_rate),
                samplerate=self.sample_rate,
                channels=1,
                device=self.candidate_device,
                dtype='float32'
            )
            sd.wait()
            rms_floor = np.sqrt(np.mean(samples ** 2))
            
            if rms_floor < 0.0001:
                rms_floor = 0.001
            
            self.threshold_interviewer = max(rms_floor * 1.5, 0.003)
            self.threshold_candidate = max(rms_floor * 4.0, 0.01)
            
            print(f"[Calibration] Success! Noise Floor RMS: {rms_floor:.5f}")
            print(f"[Calibration] Calibrated Interviewer Threshold: {self.threshold_interviewer:.5f}")
            print(f"[Calibration] Calibrated Candidate Threshold:   {self.threshold_candidate:.5f}\n")
        except Exception as e:
            print(f"  ⚠️  [Calibration Warning] Self-calibration failed: {e}. Using settings.json defaults.")
            self.threshold_interviewer = self.audio_cfg["volume_threshold_interviewer"]
            self.threshold_candidate = self.audio_cfg["volume_threshold_candidate"]

    def save_wav_temp(self, audio_data, filename="temp_chunk.wav"):
        pcm_data = (audio_data * 32767).astype(np.int16)
        filepath = os.path.join("/tmp", filename)
        with wave.open(filepath, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(pcm_data.tobytes())
        return filepath

    def transcribe_audio_file(self, filepath):
        url = f"http://{self.whisper_cfg['host']}:{self.whisper_cfg['port']}{self.whisper_cfg['endpoint']}"
        files = {
            "file": (os.path.basename(filepath), open(filepath, "rb"), "audio/wav")
        }
        data = {
            "response_format": "json",
            "temperature": "0.0"
        }
        try:
            start_t = time.time()
            response = self.http_client.post(url, files=files, data=data)
            latency = (time.time() - start_t) * 1000
            if response.status_code == 200:
                result = response.json()
                text = result.get("text", "").strip()
                return text, latency
            else:
                return "", 0
        except Exception:
            return "", 0
        finally:
            files["file"][1].close()
            try:
                os.remove(filepath)
            except OSError:
                pass

    def get_new_phrase(self, old_text, new_text):
        """
        Compares the previous sliding window text with the current sliding window text
        and extracts only the newly added words at the end of the sentence.
        """
        old_words = old_text.strip().lower().split()
        new_words = new_text.strip().lower().split()
        
        if not old_words:
            return new_text
            
        max_match = 0
        # Check suffixes of old text matching prefixes of new text
        for i in range(1, min(len(old_words), len(new_words)) + 1):
            if old_words[-i:] == new_words[:i]:
                max_match = i
                
        if max_match > 0:
            original_new_words = new_text.strip().split()
            return " ".join(original_new_words[max_match:])
        
        return new_text

    def interviewer_callback(self, indata, frames, time, status):
        if status:
            print(f"[Interviewer Stream Warning]: {status}", file=sys.stderr)
        
        # Resample to 16000 Hz if needed
        if self.interviewer_native_rate == 48000:
            resampled = indata[::3]
        elif self.interviewer_native_rate == 44100:
            num_samples = int(len(indata) * 16000 / 44100)
            x_old = np.arange(len(indata))
            x_new = np.linspace(0, len(indata) - 1, num_samples)
            resampled = np.interp(x_new, x_old, indata.flatten()).reshape(-1, 1).astype(np.float32)
        else:
            resampled = indata
            
        self.interviewer_queue.put(resampled.copy())

    def candidate_callback(self, indata, frames, time, status):
        if status:
            print(f"[Candidate Stream Warning]: {status}", file=sys.stderr)
            
        # Resample to 16000 Hz if needed
        if self.candidate_native_rate == 48000:
            resampled = indata[::3]
        elif self.candidate_native_rate == 44100:
            num_samples = int(len(indata) * 16000 / 44100)
            x_old = np.arange(len(indata))
            x_new = np.linspace(0, len(indata) - 1, num_samples)
            resampled = np.interp(x_new, x_old, indata.flatten()).reshape(-1, 1).astype(np.float32)
        else:
            resampled = indata
            
        self.candidate_queue.put(resampled.copy())

    def ambient_callback(self, indata, frames, time, status):
        if status:
            print(f"[Ambient Stream Warning]: {status}", file=sys.stderr)
            
        # Resample to 16000 Hz if needed
        if self.candidate_native_rate == 48000:
            resampled = indata[::3]
        elif self.candidate_native_rate == 44100:
            num_samples = int(len(indata) * 16000 / 44100)
            x_old = np.arange(len(indata))
            x_new = np.linspace(0, len(indata) - 1, num_samples)
            resampled = np.interp(x_new, x_old, indata.flatten()).reshape(-1, 1).astype(np.float32)
        else:
            resampled = indata

        self.interviewer_queue.put(resampled.copy())
        self.candidate_queue.put(resampled.copy())

    def process_interviewer_queue(self):
        """
        Feeds incoming blocks into the rolling 5-second circular buffer.
        """
        last_print_time = time.time()
        max_rms_since_print = 0.0

        while self.is_running:
            try:
                block = self.interviewer_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            rms = np.sqrt(np.mean(block ** 2))
            max_rms_since_print = max(max_rms_since_print, rms)

            # Print diagnostic volume every 1.5 seconds to see if BlackHole is actually getting audio
            current_time = time.time()
            if current_time - last_print_time > 1.5:
                print(f"📊 [Diag] Interviewer Signal (BlackHole) Vol: {max_rms_since_print:.6f} (Threshold: {self.threshold_interviewer:.6f})", flush=True)
                last_print_time = current_time
                max_rms_since_print = 0.0

            if self.mode == "dual_channel_loopback":
                # In dual-channel mode, the interviewer queue is a clean digital loopback stream.
                # It does not contain any candidate audio, so we don't apply volume-based demuxing on it.
                # We only flush the buffer if the dedicated candidate microphone thread has flagged candidate speech.
                if self.candidate_speaking:
                    self.interviewer_speaking = False
                    self.rolling_buffer.fill(0)
                elif rms > self.threshold_interviewer:
                    self.interviewer_speaking = True
                    # Shift buffer left and insert block
                    self.rolling_buffer = np.roll(self.rolling_buffer, -len(block))
                    self.rolling_buffer[-len(block):] = block.flatten()
                else:
                    # Fill trailing silence with zeros
                    self.rolling_buffer = np.roll(self.rolling_buffer, -len(block))
                    self.rolling_buffer[-len(block):] = 0.0
            else:
                # In ambient single-mic mode, we demux based on volume levels from the single physical mic stream.
                if rms > self.threshold_candidate:
                    self.interviewer_speaking = False
                    self.rolling_buffer.fill(0)
                elif rms > self.threshold_interviewer:
                    self.interviewer_speaking = True
                    # Shift buffer left and insert block
                    self.rolling_buffer = np.roll(self.rolling_buffer, -len(block))
                    self.rolling_buffer[-len(block):] = block.flatten()
                else:
                    # Fill trailing silence with zeros
                    self.rolling_buffer = np.roll(self.rolling_buffer, -len(block))
                    self.rolling_buffer[-len(block):] = 0.0

    def process_candidate_queue(self, on_candidate_speech_cb=None):
        """
        Monitors candidate vocals to instantly clear suggestions on physical speech.
        """
        if self.ignore_candidate_mic:
            print("⚠️  [VAD] Candidate Microphone is IGNORED (preventing speaker-loop feedback).")

        while self.is_running:
            try:
                block = self.candidate_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            if self.ignore_candidate_mic:
                self.candidate_speaking = False
                continue

            rms = np.sqrt(np.mean(block ** 2))

            if rms > self.threshold_candidate:
                self.candidate_silence_blocks = 0
                if not self.candidate_speaking:
                    self.candidate_speaking = True
                    print("\n🙋‍♂️ [VAD] Candidate started speaking... (UI Clear Triggered)")
                    if on_candidate_speech_cb:
                        on_candidate_speech_cb(True)
            else:
                if self.candidate_speaking:
                    self.candidate_silence_blocks += 1
                    if self.candidate_silence_blocks >= self.silence_blocks_limit:
                        self.candidate_speaking = False
                        print("🤫 [VAD] Candidate silent.")
                        if on_candidate_speech_cb:
                            on_candidate_speech_cb(False)

    def rolling_transcribe_loop(self, on_transcribe_cb=None):
        """
        Continuous sliding-window transcription loop.
        Every 1.0 seconds, it transcribes the rolling 5-second buffer and streams new words.
        """
        last_text = ""
        while self.is_running:
            time.sleep(1.0) # Tick interval

            # Check if there is active audio in the rolling buffer
            # Since the rolling buffer is 5 seconds long, its overall RMS is heavily diluted by silence.
            # We check the peak amplitude (max absolute value) instead to see if any speech blocks are present.
            peak_amplitude = np.max(np.abs(self.rolling_buffer))
            if peak_amplitude < self.threshold_interviewer:
                last_text = ""
                continue

            if self.candidate_speaking:
                last_text = ""
                continue

            # Save and POST the rolling window
            filepath = self.save_wav_temp(self.rolling_buffer, "interviewer_rolling.wav")
            text, latency = self.transcribe_audio_file(filepath)

            if text:
                # Extract newly added words from the 5-second sliding window
                new_phrase = self.get_new_phrase(last_text, text)
                if new_phrase.strip():
                    # Print ONLY the newly appended incremental words to avoid repeating the full 5s window in the terminal
                    print(f"💬 [Interviewer Live]: {new_phrase.strip()} (STT Latency: {latency:.1f}ms)")
                    if on_transcribe_cb:
                        on_transcribe_cb(new_phrase)
                    last_text = text

    def start(self, on_transcribe_cb=None, on_candidate_speech_cb=None):
        self.is_running = True
        
        # 1. Start background whisper-server
        self.ensure_whisper_server()

        # 2. Dynamic Audio Device Setup
        self.validate_audio_devices()

        # 3. Dynamic Self-Calibration
        self.calibrate_noise_floor()

        # 4. Open Streams
        if self.mode == "dual_channel_loopback":
            try:
                interviewer_info = sd.query_devices(self.interviewer_device)
                self.interviewer_native_rate = int(interviewer_info["default_samplerate"])
            except Exception:
                self.interviewer_native_rate = 16000

            try:
                candidate_info = sd.query_devices(self.candidate_device)
                self.candidate_native_rate = int(candidate_info["default_samplerate"])
            except Exception:
                self.candidate_native_rate = 16000

            interviewer_block_size = int(self.interviewer_native_rate * (self.audio_cfg["block_size_ms"] / 1000.0))
            candidate_block_size = int(self.candidate_native_rate * (self.audio_cfg["block_size_ms"] / 1000.0))

            print(f"[CoreAudio] Opening Interviewer stream (Device: {self.interviewer_device}, Rate: {self.interviewer_native_rate}Hz, BlockSize: {interviewer_block_size})...")
            self.interviewer_stream = sd.InputStream(
                device=self.interviewer_device,
                channels=1,
                samplerate=self.interviewer_native_rate,
                blocksize=interviewer_block_size,
                callback=self.interviewer_callback
            )

            print(f"[CoreAudio] Opening Candidate stream (Device: {self.candidate_device}, Rate: {self.candidate_native_rate}Hz, BlockSize: {candidate_block_size})...")
            self.candidate_stream = sd.InputStream(
                device=self.candidate_device,
                channels=1,
                samplerate=self.candidate_native_rate,
                blocksize=candidate_block_size,
                callback=self.candidate_callback
            )
            self.interviewer_stream.start()
            self.candidate_stream.start()
        else:
            try:
                candidate_info = sd.query_devices(self.candidate_device)
                self.candidate_native_rate = int(candidate_info["default_samplerate"])
            except Exception:
                self.candidate_native_rate = 16000

            candidate_block_size = int(self.candidate_native_rate * (self.audio_cfg["block_size_ms"] / 1000.0))

            print(f"[CoreAudio] Opening Ambient Single-Mic stream (Device: {self.candidate_device}, Rate: {self.candidate_native_rate}Hz, BlockSize: {candidate_block_size})...")
            self.ambient_stream = sd.InputStream(
                device=self.candidate_device,
                channels=1,
                samplerate=self.candidate_native_rate,
                blocksize=candidate_block_size,
                callback=self.ambient_callback
            )
            self.ambient_stream.start()

        # 5. Start Queue & Processing Loops
        self.interviewer_thread = threading.Thread(
            target=self.process_interviewer_queue,
            daemon=True
        )
        self.candidate_thread = threading.Thread(
            target=self.process_candidate_queue,
            args=(on_candidate_speech_cb,),
            daemon=True
        )
        self.rolling_transcribe_thread = threading.Thread(
            target=self.rolling_transcribe_loop,
            args=(on_transcribe_cb,),
            daemon=True
        )

        self.interviewer_thread.start()
        self.candidate_thread.start()
        self.rolling_transcribe_thread.start()
        
        print("\n🚀 Live Copilot Audio Routing System is active! Press Ctrl+C to terminate.")

    def stop(self):
        print("\nStopping audio streams...")
        self.is_running = False
        
        if hasattr(self, 'interviewer_stream'):
            self.interviewer_stream.stop()
            self.interviewer_stream.close()
        if hasattr(self, 'candidate_stream'):
            self.candidate_stream.stop()
            self.candidate_stream.close()
        if hasattr(self, 'ambient_stream'):
            self.ambient_stream.stop()
            self.ambient_stream.close()

        if self.whisper_proc:
            print("Shutting down background whisper-server...")
            self.whisper_proc.terminate()
            try:
                self.whisper_proc.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                self.whisper_proc.kill()
        
        if hasattr(self, 'whisper_log_file') and self.whisper_log_file:
            try:
                self.whisper_log_file.close()
            except:
                pass
        
        self.http_client.close()
        print("Audio Router shut down successfully.")

if __name__ == "__main__":
    router = AudioRouter()
    try:
        router.start()
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        router.stop()
    except Exception as e:
        print(f"[Fatal Error]: {e}")
        router.stop()
