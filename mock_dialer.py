import asyncio
import websockets
import sounddevice as sd
import numpy as np

# Configuration
WS_URL = "ws://localhost:8080/ws/mock_dialer_01"
SAMPLE_RATE = 16000
CHANNELS = 1
CHUNK_SIZE = 4000 # 0.25 seconds of audio

async def run_dialer():
    print(f"Connecting to {WS_URL}...")
    try:
        async with websockets.connect(WS_URL) as ws:
            print("Connected! Mock Dialer is running. Speak into your microphone.")
            
            # Queue to pass audio data from callback to asyncio task
            audio_queue = asyncio.Queue()

            def audio_callback(indata, outdata, frames, time, status):
                if status:
                    print(status)
                
                # Convert float32 [-1.0, 1.0] from microphone to int16 for websocket
                audio_int16 = (indata[:, 0] * 32767).astype(np.int16)
                
                # Send to queue (non-blocking)
                asyncio.run_coroutine_threadsafe(audio_queue.put(audio_int16.tobytes()), loop)

            loop = asyncio.get_running_loop()
            
            # Start full-duplex stream
            stream = sd.Stream(samplerate=SAMPLE_RATE, channels=CHANNELS, callback=audio_callback)
            with stream:
                # Task to send audio to server
                async def send_audio():
                    while True:
                        data = await audio_queue.get()
                        await ws.send(data)

                # Task to receive text/audio from server
                async def receive_messages():
                    while True:
                        try:
                            msg = await ws.recv()
                            if isinstance(msg, bytes):
                                # Received audio bytes (from Piper TTS)
                                # Play it back via sounddevice
                                audio_np = np.frombuffer(msg, dtype=np.int16).astype(np.float32) / 32768.0
                                # Reshape to (frames, channels)
                                audio_np = audio_np.reshape(-1, 1)
                                # Actually, since stream callback provides outdata, we could feed it there,
                                # but sd.play blocks. Let's just play it in the background
                                sd.play(audio_np, samplerate=22050) # Piper en_US-lessac-low is 22050Hz
                            else:
                                print(f"\n[SERVER] {msg}")
                                if "[TRANSFER]" in msg or "[DROP]" in msg:
                                    print("Call ended by bot.")
                                    break
                        except websockets.ConnectionClosed:
                            print("Server closed connection.")
                            break

                send_task = asyncio.create_task(send_audio())
                recv_task = asyncio.create_task(receive_messages())
                
                done, pending = await asyncio.wait(
                    [send_task, recv_task],
                    return_when=asyncio.FIRST_COMPLETED,
                )
                
                for task in pending:
                    task.cancel()
                
    except Exception as e:
        print(f"Error: {e}")

if __name__ == "__main__":
    asyncio.run(run_dialer())
