"""Run: python app.py"""
import asyncio, os, threading, webbrowser, warnings
from pathlib import Path
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
warnings.filterwarnings("ignore")
import ollama, uvicorn
from fastapi import FastAPI, Response, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
import brain as brainmod
from brain import Brain
import tools, voice, tts

PORT = 8000
HERE = Path(__file__).parent
MIC_FILE = HERE / "mic.txt"
ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
app = FastAPI()
mic_owner = None

def mic_device():
    want = os.getenv("JARVIS_MIC") or (MIC_FILE.read_text().strip() if MIC_FILE.exists() else "")
    return int(want) if want.isdigit() else None

@app.middleware("http")
async def no_cache(request, call_next):   # so an update never runs old files
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response

@app.get("/favicon.ico")
async def favicon():
    return Response(status_code=204)

@app.on_event("startup")
async def warm():
    """Load the model into memory now, so the first answer is not slow."""
    async def load():
        try:
            client = ollama.AsyncClient()
            name, _ = await brainmod.choose(client, brainmod.MODEL)
            await client.generate(model=name, prompt="", keep_alive="30m")
            print(f"Model ready: {name}")
        except Exception as e:
            print(f"Could not reach Ollama ({e}). Start it, then refresh the page.")
    asyncio.create_task(load())

@app.websocket("/ws")
async def ws(sock: WebSocket):
    global mic_owner
    # Without this, any website you visit could drive your PC.
    if sock.headers.get("origin") not in ORIGINS:
        return await sock.close(code=1008)
    await sock.accept()
    brain, job, speech = Brain(), None, set()
    loop = asyncio.get_running_loop()

    async def send(**msg):
        await sock.send_json(msg)

    def push(**m):   # called from the mic thread
        asyncio.run_coroutine_threadsafe(send(**m), loop)

    async def say(n, text, voice_name):
        data, error = await tts.synth(text, voice_name)
        await send(type="audio", n=n, data=data, error=error)

    async def answer(text):
        try:
            await brain.ask(text, send)
        except Exception as e:
            await send(type="error", value=f"{e}. Is Ollama running?")
        finally:
            await send(type="state", value="idle")

    async def vitals():
        while True:
            await send(type="stats", value=tools.stats())
            await asyncio.sleep(2)

    pulse = asyncio.create_task(vitals())
    try:
        chosen, names = await brainmod.choose(brain.client, brain.model)
        brain.use_model(chosen)
        await send(type="models", value=names, current=brain.model)
    except Exception:
        pass
    await send(type="chat", value=brain.mem.log)       # this model's own conversation, remembered from last time
    try:
        while True:
            msg = await sock.receive_json()
            kind = msg["type"]
            if kind == "ask":
                if job: job.cancel()
                job = asyncio.create_task(answer(msg["value"]))
            elif kind == "model":
                if job: job.cancel()
                brain.set_model(msg["value"])
                await send(type="chat", value=brain.mem.log, note=f"Switched to {msg['value']}")
            elif kind == "forget":
                brain.mem.clear()
                await send(type="chat", value=[], note=f"Memory cleared for {brain.model}")
            elif kind == "auto":
                if msg["on"]:
                    mic_owner = sock
                    voice.start_auto(mic_device(), lambda t: push(type="heard", value=t),
                                     lambda v: push(type="level", value=v),
                                     lambda s, d="": push(type="mic_state", value=s, detail=d))
                else:
                    voice.cancel()
            elif kind == "busy":
                voice.set_busy(bool(msg["on"]))
            elif kind == "tts":
                task = asyncio.create_task(say(msg["n"], msg["text"], msg.get("voice", "")))
                speech.add(task); task.add_done_callback(speech.discard)
            elif kind == "mic":
                if msg["on"]:
                    mic_owner = sock
                    voice.start(mic_device(), lambda t: push(type="heard", value=t),
                                lambda v: push(type="level", value=v),
                                lambda s, d="": push(type="mic_state", value=s, detail=d))
                else:
                    (voice.cancel if msg.get("cancel") else voice.finish)()
            elif kind == "mics":
                try:
                    now = mic_device()
                    await send(type="mics", value=await asyncio.to_thread(voice.devices),
                               current=now if now is not None else await asyncio.to_thread(voice.default_device))
                except Exception:
                    await send(type="mics", value=[], current=None)
            elif kind == "device":
                MIC_FILE.write_text(str(msg["value"]))
            elif kind == "stop" and job:
                job.cancel()
            elif kind == "confirm":
                await brain.confirm(msg["id"], msg["yes"], send)
    except WebSocketDisconnect:
        pass
    finally:
        pulse.cancel()
        if mic_owner is sock:
            voice.cancel()
        if job: job.cancel()

app.mount("/", StaticFiles(directory=HERE / "web", html=True))

if __name__ == "__main__":
    print(f"JARVIS v17  http://127.0.0.1:{PORT}")
    threading.Timer(1.5, webbrowser.open, [f"http://127.0.0.1:{PORT}"]).start()
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
