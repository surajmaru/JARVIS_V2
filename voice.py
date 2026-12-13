"""Tap-to-talk: record one sentence, then transcribe it (Google; Whisper if installed and offline)."""
import os, queue, threading, time
from collections import deque
import numpy as np

RATE, FRAME = 16000, 1280          # 80 ms
_run = None                         # (stop, cancelled) of the recording in progress

def devices():
    import sounddevice as sd
    apis = [a["name"] for a in sd.query_hostapis()]
    keep = next((i for i, n in enumerate(apis) if "MME" in n), None)
    out = []
    for i, d in enumerate(sd.query_devices()):
        if d["max_input_channels"] > 0 and (keep is None or d["hostapi"] == keep):
            out.append((i, d["name"]))
    return out

def default_device():
    import sounddevice as sd
    return sd.default.device[0]

def rms(x):
    return float(np.sqrt(np.mean(x.astype(np.float32) ** 2)))

def google(audio):
    import speech_recognition as sr
    try:
        data = sr.AudioData(audio.tobytes(), RATE, 2)
        return sr.Recognizer().recognize_google(data, language=os.getenv("JARVIS_STT_LANG_GOOGLE", "en-IN"))
    except sr.UnknownValueError:
        return ""

def whisper(audio):
    from faster_whisper import WhisperModel
    model = WhisperModel(os.getenv("JARVIS_STT_MODEL", "base.en"), device="cpu", compute_type="int8")
    segments, _ = model.transcribe(audio.astype(np.float32) / 32768, language="en", vad_filter=True)
    return " ".join(s.text for s in segments).strip()

def transcribe(audio):
    if os.getenv("JARVIS_STT", "google") == "google":
        try:
            return google(audio)
        except Exception:
            pass                       # offline or blocked: try Whisper
    return whisper(audio)

def start(device, on_text, on_level, on_state):
    """Begin recording. Ends on its own after you stop talking, or when finish() is called."""
    global _run
    cancel()
    stop, cancelled = threading.Event(), threading.Event()
    _run = (stop, cancelled)

    def work():
        try:
            import sounddevice as sd
            q, frames, quiet, spoke, base, n = queue.Queue(), [], 0, False, [], 0
            began = time.time()
            with sd.InputStream(samplerate=RATE, blocksize=FRAME, dtype="int16", channels=1, device=device,
                                callback=lambda d, *a: q.put(d[:, 0].copy())):
                on_state("listening")
                while not stop.is_set():
                    try:
                        f = q.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    frames.append(f)
                    n += 1
                    on_level(int(np.abs(f.astype(np.int32)).max()) / 32768) if n % 2 == 0 else None
                    r = rms(f)
                    if len(base) < 8:                       # first 0.6 s sets the noise floor
                        base.append(r)
                        continue
                    if r > max(2.5 * min(base), 150):
                        spoke, quiet = True, 0
                    else:
                        quiet += 1
                    if spoke and quiet >= 14:               # 1.1 s of quiet after speech
                        break
                    if not spoke and time.time() - began > 7:
                        break
                    if time.time() - began > 20:
                        break
            if cancelled.is_set():
                return on_state("idle")
            if not spoke and not stop.is_set() or len(frames) < 6:
                return on_state("none")
            on_state("thinking")
            audio = np.concatenate(frames).astype(np.float32)
            audio *= min(8.0, 0.8 * 32768 / max(float(np.abs(audio).max()), 1))   # lift quiet mics
            text = transcribe(audio.astype(np.int16))
            if cancelled.is_set():
                return on_state("idle")
            if text:
                on_text(text)
                on_state("idle")
            else:
                on_state("none")
        except Exception as e:
            on_state("error", str(e)[:120])
    threading.Thread(target=work, daemon=True).start()

def finish():                          # tap again: stop recording and use what was heard
    if _run:
        _run[0].set()

def cancel():
    if _run:
        _run[1].set()
        _run[0].set()


_busy, _quiet_until = False, 0.0

def set_busy(on):
    """JARVIS is thinking or talking: hands-free mode must not listen (it would hear itself)."""
    global _busy, _quiet_until
    if _busy and not on:
        _quiet_until = time.time() + 0.8      # let the last echo fade
    _busy = on

def start_auto(device, on_text, on_level, on_state):
    """Hands-free: listen all the time, answer each sentence once you stop talking."""
    global _run, _quiet_until
    cancel()
    stop, cancelled = threading.Event(), threading.Event()
    _run = (stop, cancelled)

    def work():
        global _quiet_until
        try:
            import sounddevice as sd
            q = queue.Queue()
            preroll, frames = deque(maxlen=6), []
            spoke, loud_run, quiet, floor, n = False, 0, 0, None, 0
            with sd.InputStream(samplerate=RATE, blocksize=FRAME, dtype="int16", channels=1, device=device,
                                callback=lambda d, *a: q.put(d[:, 0].copy())):
                on_state("auto")
                while not stop.is_set():
                    try:
                        f = q.get(timeout=0.2)
                    except queue.Empty:
                        continue
                    n += 1
                    if n % 2 == 0:
                        on_level(int(np.abs(f.astype(np.int32)).max()) / 32768)
                    r = rms(f)
                    if _busy or time.time() < _quiet_until:
                        preroll.clear(); frames = []; spoke = False; loud_run = quiet = 0
                        continue
                    floor = r if floor is None else floor
                    loud = r > max(floor * 3, 200)
                    if not spoke:
                        preroll.append(f)
                        if loud:
                            loud_run += 1
                            if loud_run >= 3:                       # 0.25 s of real speech, not a click
                                spoke, frames, quiet = True, list(preroll), 0
                        else:
                            loud_run = 0
                            floor = 0.97 * floor + 0.03 * min(r, floor * 2 + 50)
                        continue
                    frames.append(f)
                    quiet = 0 if loud else quiet + 1
                    if quiet < 12 and len(frames) < 250:             # 1 s of quiet ends the sentence
                        continue
                    audio, spoke, frames, loud_run, quiet = np.concatenate(frames).astype(np.float32), False, [], 0, 0
                    preroll.clear()
                    if len(audio) < RATE * 0.6:
                        continue
                    on_state("thinking")
                    audio *= min(8.0, 0.8 * 32768 / max(float(np.abs(audio).max()), 1))
                    text = transcribe(audio.astype(np.int16))
                    on_state("auto")
                    if text and len(text.strip()) > 1 and not cancelled.is_set():
                        _quiet_until = time.time() + 1.5            # the reply is about to start
                        on_text(text.strip())
                        with q.mutex:
                            q.queue.clear()
        except Exception as e:
            on_state("error", str(e)[:120])
    threading.Thread(target=work, daemon=True).start()
