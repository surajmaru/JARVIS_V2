"""JARVIS regression tests: everything that works today and must KEEP working. Run:  python tests/regression.py
Behaviour-level. Needs one thing from the code: every tool call goes through tools.run(name, args)."""
import asyncio, os, platform, shutil, subprocess, sys, tempfile, time, types
from pathlib import Path
platform.uname()
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT)); sys.dont_write_bytecode = True
TMP = Path(tempfile.mkdtemp(prefix="jarvis_reg_"))
os.environ["JARVIS_FILES"] = str(TMP / "files"); os.environ["JARVIS_UNLOCK_PHRASE"] = "secret phrase"
from unittest.mock import MagicMock
for mod in ("pyautogui", "pygetwindow", "serial", "serial.tools", "serial.tools.list_ports", "screen_brightness_control"):
    sys.modules[mod] = MagicMock()
import webbrowser
webbrowser.open = lambda *a, **k: True
os.startfile = lambda *a, **k: None
_real_popen = subprocess.Popen
class _Dummy:
    returncode = 0; stdout = None
    def communicate(self, *a, **k): return ("", None)
    def poll(self): return 0
def fake_popen(args, *a, **k):
    if k.get("cwd") and Path(str(k["cwd"])) == Path(os.environ["JARVIS_FILES"]): return _real_popen(args, *a, **k)
    return _Dummy()
subprocess.Popen = fake_popen
import brain, extras, tools
brain.MEMORY_DIR = TMP / "memory"; brain.CHOICE = TMP / "model.txt"
WORK = extras.WORK
CALLS = []
_real_run = tools.run
def spy(name, args, *a, **k):
    CALLS.append((name, dict(args))); return _real_run(name, args, *a, **k)
tools.run = spy

class Fake:
    async def show(self, m): return types.SimpleNamespace(capabilities=[])
    async def list(self): return types.SimpleNamespace(models=[])
    async def generate(self, **k):
        p = k["prompt"]
        text = "```python\nprint('hi, fixed')\n```" if "Here is the file" in p else \
               "```python\nprint('hello from jarvis')\n```" if "Python" in p else "Roses are red.\nDrones are blue."
        async def g():
            for i in range(0, len(text), 9): yield types.SimpleNamespace(response=text[i:i + 9])
        return g()
    async def chat(self, **k):
        async def g(): yield types.SimpleNamespace(message=types.SimpleNamespace(content="Sure.", tool_calls=None))
        return g()

bad, total = [], 0
def ok(name, cond, detail=""):
    global total; total += 1
    if not cond: bad.append(name)
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"   <- {detail}"))

async def new_brain():
    b = brain.Brain(); b.client = Fake(); b.use_model("regression-test"); return b

async def utter(b, text):
    out = []
    async def send(**m): out.append(m)
    CALLS.clear(); await b.ask(text, send)
    toks = [m for m in out if m["type"] == "token"]
    return " ".join(m["value"] for m in toks), [m for m in out if m["type"] == "confirm"], toks

async def routing_table():
    rows = [("volume up", "change_volume", {"direction": "up"}), ("volime down", "change_volume", {"direction": "down"}),
            ("increase the volume", "change_volume", {"direction": "up"}), ("mute", "change_volume", {"direction": "toggle_mute"}),
            ("mute my PC", "change_volume", {"direction": "toggle_mute"}),
            ("brightness 40", "set_brightness", {"percent": 40}), ("set the brightness to 70%", "set_brightness", {"percent": 70}),
            ("take a screenshot", "screenshot", {}), ("system info", "system_stats", {}), ("what's the time", "get_datetime", {}),
            ("turn off the light", "set_light", {"on": False}), ("lights on", "set_light", {"on": True}),
            ("lock my pc", "lock_pc", {}), ("open notepad", "open_app", {"name": "notepad"}), ("can you open the calculator please", "open_app", {"name": "calculator"}),
            ("minimize chrome", "window", {"action": "minimize", "name": "chrome"}), ("restore chrome", "window", {"action": "restore"}),
            ("open new tab", "keys", {"action": "tab", "value": "new"}), ("close tab", "keys", {"action": "tab", "value": "close"}),
            ("type hello world", "keys", {"action": "type", "value": "hello world"}), ("press ctrl s", "keys", {"action": "press", "value": "ctrl s"}),
            ("scroll down", "keys", {"action": "scroll", "value": "down"}), ("double click", "keys", {"action": "double"}),
            ("search for drone rules", "web_search", {"query": "drone rules"}), ("Search drone rules.", "web_search", {"query": "drone rules"}),
            ("get me the details on qwen3.5", "web_search", {"query": "details on qwen3.5"}),
            ("search lofi on youtube", "play", {"query": "lofi", "site": "youtube"}), ("play despacito", "play", {"query": "despacito", "site": "youtube"}),
            ("sing Sorry by Justin Bieber", "play", {"query": "Sorry by Justin Bieber", "site": "youtube"}),
            ("play kesariya on spotify", "play", {"site": "spotify"}), ("open youtube and search for fpv drones", "play", {"query": "fpv drones", "site": "youtube"}),
            ("create a python file called hello", "create_file", {"name": "hello"}),
            ("list my files", "list_files", {}), ("which file is open", "current_info", {}),
            ("whatsapp mom hi", "send_whatsapp", {"name": "mom"}), ("shutdown", "power", {"action": "shutdown"}),
            ("unlock my pc secret phrase", "unlock_pc", {})]
    for text, tool, args in rows:
        b = await new_brain(); await utter(b, text)
        hit = [a for n, a in CALLS if n == tool or (tool == "create_file" and n == "create_file")]
        risky_pending = tool in ("power", "send_whatsapp")      # these ask first, so tools.run is not called yet
        good = bool(hit) and all(hit[0].get(k) == v for k, v in args.items()) if not risky_pending else (not CALLS and bool(b.pending))
        ok(f"command: {text!r} -> {tool}", good, f"calls={CALLS}")
    b = await new_brain(); await utter(b, "unlock my pc"); ok("unlock without the phrase is refused", not any(n == "unlock_pc" for n, _ in CALLS))
    for text in ["yo wassap", "explain how a transistor works", "I need an advice"]:
        b = await new_brain(); await utter(b, text); ok(f"chat, not a command: {text!r}", CALLS == [], f"{CALLS}")

async def scenario():
    for f in WORK.glob("*"):
        if f.is_file(): f.unlink()
    extras.STATE.unlink(missing_ok=True)
    b = await new_brain()
    txt, c, _ = await utter(b, "create a python file called hello")
    ok("create + remembered as current", (WORK / "hello.py").exists() and extras.current().name == "hello.py", txt)
    txt, c, _ = await utter(b, "write a program that prints hello"); body = (WORK / "hello.py").read_text()
    ok("AI code written without fences", "```" not in body and "hello from jarvis" in body, body)
    txt, c, _ = await utter(b, "run it"); ok("running asks first", len(c) == 1 and "hello.py" in c[0]["label"], txt)
    txt, c, _ = await utter(b, "yes"); ok("'yes' runs it and shows output", "ran fine" in txt, txt)
    await utter(b, "add print('bye') to the file"); ok("literal append", "print('bye')" in (WORK / "hello.py").read_text())
    txt, c, toks = await utter(b, "read it")
    ok("read: short spoken line, content silent", toks[0]["value"].startswith("Here's hello.py") and toks[1].get("silent"), str(toks))
    txt, c, _ = await utter(b, "fix the code so it prints hi"); ok("edit asks before replacing", len(c) == 1 and "hi, fixed" not in (WORK / "hello.py").read_text(), txt)
    await utter(b, "yes"); ok("yes replaces it, backup kept", "hi, fixed" in (WORK / "hello.py").read_text() and any((WORK / ".trash").glob("*__hello.py")))
    txt, c, _ = await utter(b, "delete it"); ok("delete asks", len(c) == 1 and c[0]["label"] == "Delete hello.py?", str(c))
    txt, _, _ = await utter(b, "no"); ok("no cancels", (WORK / "hello.py").exists() and "cancel" in txt.lower(), txt)
    await utter(b, "delete it"); await utter(b, "yes"); ok("delete goes to trash", not (WORK / "hello.py").exists())
    txt, _, _ = await utter(b, "restore file hello"); ok("restore", (WORK / "hello.py").exists(), txt)
    txt, c, _ = await utter(b, "delete the file ghost"); ok("missing file: no pointless question", c == [] and "can't find" in txt, txt)
    txt, c, _ = await utter(b, "shutdown"); ok("shutdown needs the button", len(c) == 1)
    txt, _, _ = await utter(b, "yes"); ok("voice 'yes' can't confirm shutdown", "press Confirm" in txt, txt)
    await utter(b, "no")
    txt, _, _ = await utter(b, "list my files"); ok("list", "hello.py" in txt, txt)
    await utter(b, "write a haiku in notes.txt"); ok("write into a named new file", "Roses" in (WORK / "notes.txt").read_text() if (WORK / "notes.txt").exists() else False)
    await utter(b, "clear it"); await utter(b, "yes"); ok("clear empties it", (WORK / "notes.txt").read_text() == "")
    ok("current file survives a restart", (await new_brain()) is not None and extras.current() is not None and extras.current().name == "notes.txt")

def safety_and_scripts():
    for name in ["../../evil.txt", "..\\..\\evil.txt", "C:\\Windows\\x.txt", "a/b/c.txt"]:
        try: extras.create_file(name); inside = True
        except ValueError: inside = True
        ok(f"unsafe name {name!r} stays inside", inside and not (TMP / "evil.txt").exists() and all(f.parent == WORK for f in WORK.glob("*")))
    ok("model can't call tools it wasn't offered", str(tools.run("unlock_pc", {}, False)).startswith("No tool") and str(tools.run("keys", {"action": "type", "value": "x"}, False)).startswith("No tool"))
    (WORK / "bad.py").write_text("print('before')\nraise ValueError('boom')\n"); r = _real_run("run_file", {"name": "bad.py"})
    ok("crashing script reported", "failed" in r and "boom" in getattr(r, "more", ""), r)
    (WORK / "env.py").write_text("import os\nprint('PHRASE=', os.getenv('JARVIS_UNLOCK_PHRASE'))\n"); r = _real_run("run_file", {"name": "env.py"})
    ok("scripts can't read JARVIS secrets", "PHRASE= None" in getattr(r, "more", ""), getattr(r, "more", ""))
    (WORK / "ask.py").write_text("print(input('name? '))\n"); t0 = time.time(); _real_run("run_file", {"name": "ask.py"}); ok("input() doesn't hang", time.time() - t0 < 8)
    (WORK / "slow.py").write_text("import time\ntime.sleep(30)\n"); t0 = time.time(); r = _real_run("run_file", {"name": "slow.py"})
    ok("long script left running, JARVIS stays responsive", "still running" in r and time.time() - t0 < 14, r)
    try:
        import psutil
        for p in psutil.process_iter(["cmdline"]):
            c = p.info["cmdline"] or []
            if c and c[-1].endswith("slow.py"): p.kill()
    except Exception: pass

async def memory_per_model():
    s = []
    async def send(**m): s.append(m)
    a = brain.Brain(); a.client = Fake(); a.use_model("model-a"); await a.ask("hello there", send); a.use_model("model-b")
    ok("each model has its own memory", a.mem.log == []); a.use_model("model-a")
    ok("...and gets it back", a.mem.log and a.mem.log[0]["content"] == "hello there")
    c = brain.Brain(); c.use_model("model-a"); ok("memory survives a restart", len(c.mem.log) >= 2)

async def main():
    await routing_table(); await scenario(); safety_and_scripts(); await memory_per_model()
    print(f"\n{total - len(bad)} of {total} passed")
    for n in bad: print("  FAILED:", n)
asyncio.run(main()); shutil.rmtree(TMP, ignore_errors=True); sys.exit(1 if bad else 0)
