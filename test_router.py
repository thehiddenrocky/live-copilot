import time
from server.audio_router import AudioRouter

def test():
    print("Initializing AudioRouter in Speaker-Testing Mode (ignoring mic to prevent speaker feedback)...")
    # Setting ignore_candidate_mic=True is perfect when testing with speakers (no headphones)
    router = AudioRouter(ignore_candidate_mic=True)
    try:
        # Start the router which will boot whisper-server and calibrate mic
        router.start()
        
        print("\n🎙️  System is live! Play some English audio to BlackHole and/or speak into your mic.")
        print("Press Ctrl+C to stop the test and shutdown cleanly.\n")
        
        while True:
            time.sleep(0.5)
            
    except KeyboardInterrupt:
        print("\nStopping AudioRouter (KeyboardInterrupt)...")
    except Exception as e:
        print(f"\n[Test Error]: {e}")
    finally:
        router.stop()
        print("Test completed.")

if __name__ == "__main__":
    test()
