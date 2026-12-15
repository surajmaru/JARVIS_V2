"""Run: python app.py"""
import asyncio, json, logging, os, warnings
from logging.handlers import RotatingFileHandler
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
VERSION = "v20"
HERE = Path(__file__).parent
MIC_FILE = HERE / "mic.txt"
ORIGINS = {f"http://127.0.0.1:{PORT}", f"http://localhost:{PORT}"}
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
MAX_WS_BYTES = 16 * 1024
logger = logging.getLogger("jarvis")
if not any(isinstance(handler, RotatingFileHandler) for handler in logger.handlers):
    log_handler = RotatingFileHandler(HERE / "jarvis.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    log_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(log_handler)
logger.setLevel(logging.INFO)
logger.propagate = False
app = FastAPI()
mic_owner = None

def valid_message(msg):
    if not isinstance(msg, dict) or not isinstance(msg.get("type"), str):
        return "Message must be an object with a type."
    kind = msg["type"]
    if kind == "ask" and isinstance(msg.get("value"), str) and len(msg["value"]) <= 4000:
        return None
    if kind == "model" and isinstance(msg.get("value"), str) and 0 < len(msg["value"]) <= 256:
        return None
    if kind in ("forget", "mics", "stop"):
        return None
    if kind in ("auto", "busy") and isinstance(msg.get("on"), bool):
        return None
    if kind == "tts" and type(msg.get("n")) is int and isinstance(msg.get("text"), str) \
            and len(msg["text"]) <= 3000 and isinstance(msg.get("voice", ""), str) \
            and len(msg.get("voice", "")) <= 128:
        return None
    if kind == "mic" and isinstance(msg.get("on"), bool) and isinstance(msg.get("cancel", False), bool):
        return None
    if kind == "device" and (isinstance(msg.get("value"), int) or
                             isinstance(msg.get("value"), str) and msg["value"].isdigit()):
        return None
    if kind == "confirm" and isinstance(msg.get("id"), str) and len(msg["id"]) <= 128 \
            and isinstance(msg.get("yes"), bool):
        return None
    return f"Invalid or unsupported {kind!r} message."

def user_error(error):
    message = str(error).strip()
    lowered = message.lower()
    if "ollama" in lowered or "11434" in lowered or type(error).__name__ in ("ConnectError", "ConnectionError"):
        return "Ollama is unavailable. Start Ollama and try again."
    if isinstance(error, (ValueError, PermissionError, FileNotFoundError)):
        return message or type(error).__name__
    return message[:400] if message else f"Request failed ({type(error).__name__}). Check jarvis.log for details."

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
            logger.info("Model ready: %s", name)
        except Exception as e:
            logger.warning("Could not warm the Ollama model: %s", e)
    asyncio.create_task(load())

@app.websocket("/ws")
async def ws(sock: WebSocket):
    global mic_owner
    if sock.headers.get("origin") not in ORIGINS or sock.headers.get("host") not in HOSTS:
        logger.warning("Rejected WebSocket request from host=%r origin=%r",
                       sock.headers.get("host"), sock.headers.get("origin"))
        return await sock.close(code=1008)
    await sock.accept()
    brain, job, speech = Brain(), None, set()
    loop = asyncio.get_running_loop()

    async def send(**msg):
        await sock.send_json(msg)

    def push(**m):   # called from the mic thread
        asyncio.run_coroutine_threadsafe(send(**m), loop)

    async def say(n, text, voice_name):
        try:
            data, error = await tts.synth(text, voice_name)
            await send(type="audio", n=n, data=data, error=error)
        except Exception as e:
            logger.exception("Speech synthesis failed")
            await send(type="audio", n=n, data="", error=f"Speech synthesis failed ({type(e).__name__}). Check jarvis.log.")

    async def answer(text):
        try:
            await brain.ask(text, send)
        except Exception as e:
            logger.exception("Conversation request failed")
            await send(type="error", value=user_error(e))
        finally:
            await send(type="state", value="idle")

    async def vitals():
        while True:
            try:
                await send(type="stats", value=tools.stats())
            except Exception:
                logger.exception("Could not read system stats")
                await send(type="error", value="System stats are unavailable. Check jarvis.log for details.")
            await asyncio.sleep(2)

    pulse = asyncio.create_task(vitals())
    try:
        chosen, names = await brainmod.choose(brain.client, brain.model)
        brain.use_model(chosen)
        await send(type="models", value=names, current=brain.model)
    except Exception:
        logger.exception("Could not list Ollama models")
        await send(type="error", value="Ollama models could not be loaded. Check jarvis.log for details.")
    await send(type="chat", value=brain.mem.log)       # this model's own conversation, remembered from last time
    try:
        while True:
            raw = await sock.receive_text()
            if len(raw.encode("utf-8")) > MAX_WS_BYTES:
                await send(type="error", value="Message is too large.")
                continue
            try:
                msg = json.loads(raw)
            except json.JSONDecodeError:
                await send(type="error", value="Message must be valid JSON.")
                continue
            problem = valid_message(msg)
            if problem:
                await send(type="error", value=problem)
                continue
            kind = msg["type"]
            if kind == "ask":
                if job: job.cancel()
                job = asyncio.create_task(answer(msg["value"]))
            elif kind == "model":
                if job: job.cancel()
                try:
                    brain.set_model(msg["value"])
                    await send(type="chat", value=brain.mem.log, note=f"Switched to {msg['value']}")
                except Exception as e:
                    logger.exception("Could not switch model")
                    await send(type="error", value=user_error(e))
            elif kind == "forget":
                try:
                    brain.mem.clear()
                    await send(type="chat", value=[], note=f"Memory cleared for {brain.model}")
                except Exception as e:
                    logger.exception("Could not clear model memory")
                    await send(type="error", value=user_error(e))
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
                except Exception as e:
                    logger.exception("Could not enumerate microphones")
                    await send(type="error", value=user_error(e))
            elif kind == "device":
                try:
                    MIC_FILE.write_text(str(msg["value"]))
                except OSError as e:
                    logger.exception("Could not save microphone selection")
                    await send(type="error", value=user_error(e))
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
    print(f"JARVIS {VERSION}  http://127.0.0.1:{PORT}")
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
