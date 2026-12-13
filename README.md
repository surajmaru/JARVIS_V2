# JARVIS v17
1. Ollama running, with a model pulled (recommended: ollama pull huihui_ai/qwen3-abliterated:4b-instruct-2507-q4_K_M).
2. python -m pip install -r requirements.txt
3. python app.py

Talk: tap the mic (or Space) for one sentence, or switch on "Always listening" for hands-free.
Each model keeps its own memory in the memory folder. /help lists everything.
Optional offline speech fallback: python -m pip install faster-whisper
Settings: JARVIS_MODEL, JARVIS_MIC, JARVIS_STT=whisper, JARVIS_RATE=+5%, JARVIS_STT_LANG_GOOGLE=hi-IN
