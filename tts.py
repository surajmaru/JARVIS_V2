"""Neural voice (Edge TTS, needs internet). The HUD falls back to a Windows voice."""
import asyncio, base64, os, re
import edge_tts

ENGLISH = os.getenv("JARVIS_VOICE_EN", "en-IN-NeerjaExpressiveNeural")
HINDI = os.getenv("JARVIS_VOICE_HI", "hi-IN-SwaraNeural")

async def _audio(text, voice):
    if not voice:
        voice = HINDI if re.search(r"[\u0900-\u097F]", text) else ENGLISH
    data = bytearray()
    async for chunk in edge_tts.Communicate(text, voice, rate=os.getenv("JARVIS_RATE", "+12%")).stream():
        if chunk["type"] == "audio":
            data += chunk["data"]
    return base64.b64encode(bytes(data)).decode()

async def synth(text, voice=""):
    """Returns (audio, error). Long text gets more time, and one retry before giving up."""
    error = ""
    for _ in range(2):
        try:
            return await asyncio.wait_for(_audio(text, voice), 6 + len(text) / 30), ""
        except Exception as e:
            error = str(e) or type(e).__name__
    return None, error
