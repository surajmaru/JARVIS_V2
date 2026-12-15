# JARVIS v20

## Run

1. Start Ollama and make sure a model is available. The default is
   `huihui_ai/qwen3-abliterated:4b-instruct-2507-q4_K_M`.
2. Install Python dependencies: `python -m pip install -r requirements.txt`
3. Run `python app.py`.
4. Open `http://127.0.0.1:8000` yourself. JARVIS prints the URL but does not open a browser.

The server binds to loopback only. Its WebSocket accepts only the local JARVIS page's
Host and Origin, and rejects malformed or oversized messages.

## Commands

Talk or type naturally. Examples:

- `search for drone rules`, then `search it online`
- `pull out the latest trailer from the web`, `search for a trailer on a website`
- `sing Sorry by Justin Bieber` (opens the official recording on YouTube)
- `close this current window`
- `what's on my screen`, `can you see my whole screen`
- `open youtube`, `play lofi on youtube`, `open brave`
- `open file explorer`, `open task manager`, `open settings`
- `create a python file called hello and write a program that prints hello`
- `create a file called notes and write a poem about drones`
- `read it`, `add milk and eggs to it`, `rename it to shopping`, `run it`

JARVIS plans clear action clauses in order. It keeps the active file for follow-up
requests, asks before running scripts or replacing/deleting files, and does not treat
an LLM's unsupported claim as proof that an action succeeded. `/help` shows examples;
`/forget` clears the selected model's conversation memory.

## Files and permissions

Files are stored in `~/JarvisFiles` by default; set `JARVIS_FILES` to choose another
folder. Names cannot escape that folder or use shell metacharacters. Text reads and
writes are limited to 1 MB. Deletes and replacements retain recoverable copies in
`.trash`; entries older than 30 days are removed when the trash is next used. Running
Python, JavaScript, batch, or PowerShell files requires confirmation. Batch and
PowerShell confirmation prompts include a short script preview. File inventory reports
the resolved JarvisFiles path and visible names only; it does not scan other PC folders
or read file contents. Bulk-delete requests are declined; name a specific file instead.

## Browser and apps

On Windows, searches and websites pass the URL directly to Brave. A running Brave
installation routes it into its existing profile/window as a new tab; JARVIS does not
type into whichever window has focus. Both
`brave.exe` and `gbrave.exe` are detected. If Brave is installed in a custom location,
set `JARVIS_BRAVE` to its executable path. On non-Windows systems JARVIS uses the
system browser. Searches open the submitted query directly in that tab. JARVIS can
display real result snippets when `JARVIS_SEARCH=brave` and a Brave Search API key is
configured; otherwise it will say it cannot read the browser page rather than invent
results.

For a `sing ...` request, JARVIS opens a YouTube search for the recording. It does not
pretend to perform copyrighted songs or imitate an artist's voice.

## Screen viewing

Ask `what's on my screen` for a one-time description of the current display. JARVIS
captures and downsizes the image in memory, sends it only to a loopback Ollama server,
does not save the image or description in conversation memory, and never continuously
monitors the screen. It uses the installed `qwen3.5:4b` vision model by default; if it
is missing, install it with `ollama pull qwen3.5:4b`. Set `JARVIS_VISION_MODEL` to
another installed Ollama vision model if desired. Screen
viewing is disabled when `OLLAMA_HOST` points to a non-local server.

Volume and mute commands use Windows' native multimedia-key event. They change the
system audio output, not a particular app or browser.

## Privacy and configuration

The local dashboard and Ollama requests stay on this PC. Search requests go to the
selected search engine; configured Brave Search snippets also use the Brave Search
API. Neural speech uses the Edge TTS service; always-listening
speech recognition uses Google's online recognition. Optional `faster-whisper` can
provide offline speech recognition. Unicode text typed into another app is pasted via
the system clipboard, then the prior text clipboard value is restored.

Conversation memory is stored per model under `memory/`. Diagnostics are written to
`jarvis.log` with rotation; logs do not intentionally include conversation text. Do
not share memory files or logs without checking them first.

Environment settings:

- `JARVIS_MODEL`: initial Ollama model
- `JARVIS_VISION_MODEL`: local Ollama vision model for on-demand screen descriptions (default `qwen3.5:4b`)
- `JARVIS_FILES`: file workspace directory
- `JARVIS_BRAVE`: custom Brave executable path
- `JARVIS_SEARCH`: `google` (default), `brave`, `duckduckgo`, or `bing`
- `JARVIS_BRAVE_SEARCH_API_KEY`: optional Brave Search API key; used only when `JARVIS_SEARCH=brave`
- `JARVIS_MIC`: microphone device index
- `JARVIS_STT=whisper`: use optional offline Whisper speech recognition
- `JARVIS_RATE`: neural speech rate, for example `+5%`
- `JARVIS_STT_LANG_GOOGLE`: online recognition language, for example `hi-IN`
- `JARVIS_UNLOCK_PHRASE`: optional phrase required for the ESP32 unlock command

Optional offline speech dependency: `python -m pip install faster-whisper`.
