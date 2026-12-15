"""JARVIS acceptance tests: what the assistant MUST do. Run:  python tests/acceptance.py
Behaviour-level (talks to Brain like the UI does), so it works however the internals are written.
Nothing real is launched: browsers, apps, keyboard and mouse are mocked."""
import asyncio, json, os, platform, re, shutil, subprocess, sys, tempfile, types
from pathlib import Path
platform.uname()
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.dont_write_bytecode = True
TMP = Path(tempfile.mkdtemp(prefix="jarvis_acc_"))
os.environ["JARVIS_FILES"] = str(TMP / "files"); os.environ.pop("JARVIS_UNLOCK_PHRASE", None)
os.environ.pop("JARVIS_BRAVE_SEARCH_API_KEY", None)
from unittest.mock import MagicMock
for mod in ("pyautogui", "pygetwindow", "serial", "serial.tools", "serial.tools.list_ports", "screen_brightness_control"):
    sys.modules[mod] = MagicMock()
import webbrowser
import pygetwindow
LAUNCHED = []                                         # everything that tried to start a browser/app/editor
webbrowser.open = lambda url, *a, **k: LAUNCHED.append(("webbrowser", url)) or True
webbrowser.open_new_tab = webbrowser.open
os.startfile = lambda p, *a, **k: LAUNCHED.append(("startfile", str(p)))
_real_popen = subprocess.Popen
class _Dummy:
    returncode = 0; stdout = None
    def communicate(self, *a, **k): return ("", None)
    def poll(self): return 0
    def wait(self, *a, **k): return 0
def fake_popen(args, *a, **k):                        # scripts inside the files folder really run; everything else is only recorded
    first = str(args[0] if isinstance(args, (list, tuple)) else args)
    if k.get("cwd") and Path(str(k["cwd"])) == Path(os.environ["JARVIS_FILES"]):
        return _real_popen(args, *a, **k)
    LAUNCHED.append(("popen", " ".join(map(str, args)) if isinstance(args, (list, tuple)) else str(args)))
    return _Dummy()
subprocess.Popen = fake_popen
import brain, extras, router, tools
brain.MEMORY_DIR = TMP / "memory"; brain.CHOICE = TMP / "model.txt"
WORK = extras.WORK
CLAIM = "I've created the file and I'm updating welcome.js for you. Just a moment."

class FakeOllama:
    def __init__(self, chat_reply=CLAIM): self.chat_reply, self.calls = chat_reply, []
    async def show(self, m): return types.SimpleNamespace(capabilities=[])
    async def list(self): return types.SimpleNamespace(models=[])
    async def generate(self, **k):
        self.calls.append(k)
        code = re.search(r"Write (Python|JavaScript|an HTML|CSS|a Windows batch)", k["prompt"]) or "Here is the file" in k["prompt"]
        text = "print('GEN CODE')" if code else "GEN PROSE LINE"
        async def g(): yield types.SimpleNamespace(response=text)
        return g()
    async def chat(self, **k):
        self.calls.append(k)
        if not k.get("stream"): return types.SimpleNamespace(message=types.SimpleNamespace(content="notes"))
        async def g(): yield types.SimpleNamespace(message=types.SimpleNamespace(content=self.chat_reply, tool_calls=None))
        return g()

def files():
    return {f.name: f.read_text("utf-8") for f in WORK.glob("*") if f.is_file() and not f.name.startswith(".")}

async def say(*utterances, seed=None, chat_reply=CLAIM):
    """Fresh folder + fresh Brain; speak the utterances in order. Returns (files, launched, said, confirms, brain)."""
    for f in list(WORK.glob("*")):
        if f.is_file(): f.unlink()
    shutil.rmtree(WORK / ".trash", ignore_errors=True); extras.STATE.unlink(missing_ok=True)
    shutil.rmtree(brain.MEMORY_DIR, ignore_errors=True); LAUNCHED.clear()
    b = brain.Brain(); b.client = FakeOllama(chat_reply); b.use_model("acceptance-test")
    for u, a in (seed or []): b.mem.add(u, a)
    said, confirms = [], []
    async def send(**m):
        if m["type"] == "token" and not m.get("silent"): said.append(m["value"])
        if m["type"] == "confirm": confirms.append(m["label"]); said.append(m["label"])
    for u in utterances:
        try:
            await b.ask(u, send)
        except Exception as e:                        # the UI would show this as an error
            said.append(f"EXCEPTION {type(e).__name__}: {e}")
    return files(), list(LAUNCHED), " ".join(said), confirms, b

failures, total = [], 0
def check(name, cond, detail=""):
    global total; total += 1
    if not cond: failures.append(f"{name}  {detail}")
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   <- {detail}"))
def launched_text(l): return " | ".join(x[1] for x in l).lower()
def only_one(fs, ext=None):
    names = [n for n in fs if ext is None or n.endswith(ext)]
    return names[0] if len(names) == 1 else None

async def main():
    # ---------- A. creating files, including several steps in one sentence ----------
    fs, l, s, c, _ = await say("create a file called notes")
    check("A1 create a file called notes", list(fs) == ["notes.txt"] and fs["notes.txt"] == "", f"{list(fs)}")
    fs, l, s, c, _ = await say("create a file called notes and open it")
    check("A2 '... and open it' does not become part of the name", list(fs) == ["notes.txt"], f"{list(fs)}")
    check("A2b ...and it was opened", any("notes.txt" in x[1] for x in l), f"{l}")
    fs, l, s, c, _ = await say("create a python file called hello and run it")
    check("A3 create then run: right name", list(fs) == ["hello.py"], f"{list(fs)}")
    check("A3b ...and it asks before running", len(c) == 1 and "hello.py" in c[0], f"{c}")
    fs, l, s, c, _ = await say("create a python file called hello and write a program that prints hello and run it")
    check("A4 create + AI write + run", list(fs) == ["hello.py"] and "GEN CODE" in fs.get("hello.py", "") and len(c) == 1, f"{list(fs)} {c}")
    fs, l, s, c, _ = await say("create a file called ideas and write five video ideas")
    check("A5 prose goes into a .txt, not .py", list(fs) == ["ideas.txt"] and "GEN PROSE" in fs.get("ideas.txt", ""), f"{fs}")
    fs, l, s, c, _ = await say("create a file called shopping list and add milk and eggs")
    check("A6 'add X' writes X literally", fs.get("shopping_list.txt", "").strip() == "milk and eggs", f"{fs}")
    fs, l, s, c, _ = await say("create a text file called todo and write buy batteries")
    check("A7 'text file' + write", list(fs) == ["todo.txt"] and fs["todo.txt"].strip() != "", f"{list(fs)}")
    fs, l, s, c, _ = await say("create a file called notes and write a poem about drones")
    check("A8 poem is not saved as notes.py", list(fs) == ["notes.txt"] and "GEN PROSE" in fs.get("notes.txt", ""), f"{fs}")
    fs, l, s, c, _ = await say("make a javascript file called welcome and write a function that adds two numbers")
    check("A9 javascript file", list(fs) == ["welcome.js"] and "GEN CODE" in fs.get("welcome.js", ""), f"{fs}")
    fs, l, s, c, _ = await say("create a new html file and write a landing page for my drone")
    check("A10 html file", only_one(fs, ".html") is not None and fs[only_one(fs, ".html")].strip() != "", f"{list(fs)}")
    fs, l, s, c, _ = await say("create a file any name you like and write a few lines of code")
    n = only_one(fs)
    check("A11 'any name' picks a sensible code file", n is not None and n.endswith((".py", ".js")) and "any" not in n and "GEN CODE" in fs[n], f"{list(fs)}")
    fs, l, s, c, _ = await say("create a new python file and write something", "create a new python file and write something")
    check("A12 same request twice makes two files, never refuses", len(fs) == 2 and all(v.strip() for v in fs.values()) and "choose a different" not in s.lower(), f"{list(fs)} | {s[-120:]}")
    fs, l, s, c, _ = await say("create a file called con")
    check("A13 reserved name: no file, no crash", fs == {} and "EXCEPTION" not in s, f"{list(fs)} | {s}")
    fs, l, s, c, _ = await say("create a file called con and write hi")
    check("A13b ...also inside a longer sentence", fs == {} and "EXCEPTION" not in s, f"{list(fs)} | {s}")
    fs, l, s, c, _ = await say("create a file called a&calc.bat")
    check("A14 shell characters never reach a file name", all(not re.search(r"[&^%()!;|]", n) for n in fs) and "EXCEPTION" not in s, f"{list(fs)}")
    fs, l, s, c, _ = await say("create a file called notes", "create a file called notes and write a poem about drones")
    check("A15 existing file: never wiped, user told", fs.get("notes.txt", "x") != "" or "already" in s.lower(), f"{fs} | {s}")
    # ---------- B. renaming ----------
    fs, l, s, c, _ = await say("create a python file called hello", "rename it to blink")
    check("B1 rename keeps the extension", list(fs) == ["blink.py"], f"{list(fs)} | {s}")
    fs, l, s, c, _ = await say("create a python file called hello", "rename it")
    check("B2 'rename it' with no name asks for one", list(fs) == ["hello.py"] and re.search(r"call|name", s.split("Created")[-1], re.I), f"{list(fs)} | {s}")
    fs, l, s, c, _ = await say("create a python file called hello", "rename it to ../evil")
    check("B3 rename can't leave the folder", all("/" not in n and ".." not in n for n in fs) and not (WORK.parent / "evil.py").exists(), f"{list(fs)}")
    # ---------- C. the chat model must never pretend it did something ----------
    fs, l, s, c, b = await say("yo wassap")
    check("C1 small talk: no invented file actions", "welcome.js" not in s and "I've created" not in s, s)
    check("C1b ...and the invented claim is not remembered", all("welcome.js" not in m["content"] for m in b.mem.history + b.mem.log))
    fs, l, s, c, b = await say("can you write a python program for fibonacci")
    check("C2 no claim of saving when nothing was saved", fs == {} and "welcome.js" not in s and "I've created" not in s, s)
    # ---------- D. opening things ----------
    fs, l, s, c, _ = await say("search for drone rules")
    check("D1 search submits a URL directly to Brave", "search?q=drone+rules" in launched_text(l)
          and "--new-tab" not in launched_text(l), f"{l}")
    check("D17 search does not pretend to read inaccessible results",
          "won't guess" in s.lower() and "jarvis_brave_search_api_key" in s.lower(), s)
    fs, l, s, c, _ = await say("sing Sorry by Justin Bieber")
    check("D23 sing opens the official recording search instead of pretending to sing",
          "youtube.com/results" in launched_text(l) and "sorry" in launched_text(l)
          and "choose the official recording" in s.lower(), f"{l} | {s}")
    fs, l, s, c, _ = await say("open youtube")
    check("D2 open youtube", "youtube.com" in launched_text(l), f"{l}")
    fs, l, s, c, _ = await say("open brave")
    check("D3 'open brave' starts the browser, not brave.com", "brave.com" not in launched_text(l) and ("brave" in launched_text(l) or "brave" in s.lower()), f"{l} | {s}")
    fs, l, s, c, _ = await say("open file explorer")
    check("D4 'open file explorer' is not a file called explorer", "explorer" in launched_text(l) and "can't find" not in s, f"{l} | {s}")
    fs, l, s, c, _ = await say("open task manager")
    check("D5 task manager opens the program", "taskmgr" in launched_text(l) or "task manager" in launched_text(l), f"{l} | {s}")
    fs, l, s, c, _ = await say("open settings")
    check("D6 settings opens Windows settings", "ms-settings" in launched_text(l), f"{l} | {s}")
    fs, l, s, c, _ = await say("what's the weather in mumbai today")
    check("D7 live-info questions go to a web search", "weather" in launched_text(l) and "search" in launched_text(l), f"{l} | {s}")
    fs, l, s, c, _ = await say("who won the match yesterday")
    check("D8 'who won' goes to a web search", "search" in launched_text(l), f"{l} | {s}")
    fs, l, s, c, _ = await say("search it online", seed=[("tell me about the esp32 c3 supermini board", "It is a tiny board.")])
    check("D9 'it' means the last topic", "esp32" in launched_text(l), f"{l}")
    fs, l, s, c, _ = await say("look them up", seed=[("tell me about fpv goggles", "They are video glasses.")])
    check("D10 'look them up' means the last topic", "fpv" in launched_text(l), f"{l}")
    fs, l, s, c, _ = await say("yo wassap")
    check("D11 small talk launches nothing", l == [] and fs == {}, f"{l}")
    media_keys = []
    old_media_key = tools._send_media_key
    tools._send_media_key = lambda key, presses: media_keys.append((key, presses))
    try:
        fs, l, s, c, _ = await say("mute my PC")
    finally:
        tools._send_media_key = old_media_key
    check("D22 mute my PC sends the native mute key",
          media_keys == [(0xAD, 1)] and "mute toggled" in s.lower(), f"{media_keys} | {s}")
    close_route = router.plan("close this current window")
    closed = []
    old_active = pygetwindow.getActiveWindow
    pygetwindow.getActiveWindow = lambda: types.SimpleNamespace(
        title="Brave", close=lambda: closed.append("Brave"))
    try:
        close_result = extras.window("close")
    finally:
        pygetwindow.getActiveWindow = old_active
    check("D24 close current window targets the foreground window",
          close_route == [("window", {"action": "close", "name": ""})]
          and closed == ["Brave"] and "Brave" in close_result,
          f"{close_route} | {closed} | {close_result}")
    path_route = router.plan("what is the full path to the JarvisFiles folder")
    inventory_route = router.plan("what files are in the JarvisFiles folder")
    check("D12 folder path question uses live inventory", path_route == [("list_files", {})], f"{path_route}")
    check("D13 folder contents question uses live inventory", inventory_route == [("list_files", {})], f"{inventory_route}")
    (WORK / "inventory_probe.txt").write_text("private contents stay unread", "utf-8")
    inventory = extras.list_files()
    check("D14 inventory gives actual path and names without reading contents",
          str(WORK.resolve()) in inventory.more and "inventory_probe.txt" in inventory.more
          and "private contents stay unread" not in inventory.more, inventory.more)
    (WORK / "inventory_probe.txt").unlink()
    fs, l, s, c, _ = await say("create a file called keep", "delete all files")
    check("D15 bulk delete is declined without touching files",
          list(fs) == ["keep.txt"] and not c and "exact file name" in s.lower(), f"{list(fs)} | {s}")
    class FakeResponse:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self, size): return json.dumps({"web": {"results": [
            {"title": "FPV drone guide", "description": "A concise guide.", "url": "https://example.test/guide"}
        ]}}).encode("utf-8")
    old_key, old_urlopen = os.environ.get("JARVIS_BRAVE_SEARCH_API_KEY"), extras.urlopen
    os.environ["JARVIS_BRAVE_SEARCH_API_KEY"] = "test-key"
    extras.urlopen = lambda *args, **kwargs: FakeResponse()
    try:
        results, error = extras._brave_search_results("fpv drone guide")
    finally:
        extras.urlopen = old_urlopen
        if old_key is None: os.environ.pop("JARVIS_BRAVE_SEARCH_API_KEY", None)
        else: os.environ["JARVIS_BRAVE_SEARCH_API_KEY"] = old_key
    check("D16 Brave API summaries are parsed without guessing",
          results == [("FPV drone guide", "A concise guide.", "https://example.test/guide")] and not error,
          f"{results} | {error}")
    check("D18 natural 'pull out ... from web' request routes to search",
          router.plan("can you pull out the latest Doomsday trailer from the web")
          == [("web_search", {"query": "latest Doomsday trailer"})])
    check("D19 follow-up 'I want you to search' wording routes to search",
          router.plan("yeah I want you to search for the Doomsday trailer on website")
          == [("web_search", {"query": "the Doomsday trailer"})])
    check("D20 screen questions route to one-time screen analysis",
          router.plan("can you see my whole screen") == [("screen_context", {})]
          and router.plan("what is on my screen") == [("screen_context", {})])
    class FakeVision:
        def __init__(self): self.image = None
        async def show(self, model): return types.SimpleNamespace(capabilities=["vision"])
        async def chat(self, **kwargs):
            self.image = kwargs["messages"][-1]["images"][0]
            return types.SimpleNamespace(message=types.SimpleNamespace(content="Brave is open on a blank tab."))
    old_capture, old_host, old_vision_model = extras.capture_screen, os.environ.get("OLLAMA_HOST"), os.environ.get("JARVIS_VISION_MODEL")
    extras.capture_screen = lambda: b"mock-screen-image"
    os.environ["OLLAMA_HOST"] = "http://127.0.0.1:11434"
    os.environ["JARVIS_VISION_MODEL"] = "vision-test"
    try:
        viewer = brain.Brain(); viewer.client = FakeVision(); viewer.use_model("screen-check")
        screen_events = []
        async def screen_send(**event): screen_events.append(event)
        await viewer.ask("what is on my screen", screen_send)
    finally:
        extras.capture_screen = old_capture
        if old_host is None: os.environ.pop("OLLAMA_HOST", None)
        else: os.environ["OLLAMA_HOST"] = old_host
        if old_vision_model is None: os.environ.pop("JARVIS_VISION_MODEL", None)
        else: os.environ["JARVIS_VISION_MODEL"] = old_vision_model
    check("D21 screen image is sent to local vision and not saved in memory",
          viewer.client.image == b"mock-screen-image"
          and any(e.get("type") == "token" and e.get("value") == "Brave is open on a blank tab." for e in screen_events)
          and not viewer.mem.log, f"{screen_events} | memory={viewer.mem.log}")
    print(f"\n{total - len(failures)} of {total} passed")
    for f in failures: print("  FAILED:", f)
asyncio.run(main())
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if failures else 0)
