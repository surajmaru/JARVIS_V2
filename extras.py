"""Everything ported from the old assistant.py, plus files, running code and web search."""
import glob, json, logging, os, re, shutil, subprocess, sys, tempfile, threading, time, webbrowser
from datetime import datetime
from urllib.error import HTTPError, URLError
from pathlib import Path
from urllib.parse import quote_plus, urlsplit
from urllib.request import Request, urlopen

WORK = Path(os.getenv("JARVIS_FILES", Path.home() / "JarvisFiles"))
WORK.mkdir(parents=True, exist_ok=True)
TRASH, STATE = WORK / ".trash", WORK / ".state.json"
SESSION = 30 * 60            # the "current file" is forgotten after 30 idle minutes

SITES = {"google": "google.com", "youtube": "youtube.com", "youtube music": "music.youtube.com",
         "gmail": "mail.google.com", "github": "github.com", "google docs": "docs.google.com/document",
         "google drive": "drive.google.com", "spotify": "open.spotify.com", "chatgpt": "chatgpt.com",
         "facebook": "facebook.com", "instagram": "instagram.com", "amazon": "amazon.in", "flipkart": "flipkart.com",
         "reddit": "reddit.com", "wikipedia": "wikipedia.org", "whatsapp": "web.whatsapp.com", "netflix": "netflix.com"}
SEARCH = {"youtube": "youtube.com/results?search_query=", "youtube music": "music.youtube.com/search?q=",
          "spotify": "open.spotify.com/search/", "google": "google.com/search?q=",
          "github": "github.com/search?q=", "google drive": "drive.google.com/drive/search?q=",
          "amazon": "amazon.in/s?k=", "flipkart": "flipkart.com/search?q=", "reddit": "reddit.com/search/?q=",
          "wikipedia": "en.wikipedia.org/w/index.php?search=", "maps": "google.com/maps/search/"}
ENGINES = {"google": "https://www.google.com/search?q=", "brave": "https://search.brave.com/search?q=",
           "duckduckgo": "https://duckduckgo.com/?q=", "bing": "https://www.bing.com/search?q="}
EXT = {"python": ".py", "py": ".py", "html": ".html", "javascript": ".js", "js": ".js", "text": ".txt", "txt": ".txt",
       "markdown": ".md", "md": ".md", "json": ".json", "css": ".css", "batch": ".bat", "bat": ".bat", "csv": ".csv"}
BAD = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
BLOCKED_EXTENSIONS = {
    ".exe", ".dll", ".com", ".msi", ".scr", ".lnk", ".reg", ".vbs", ".wsf",
    ".jar", ".hta", ".url", ".application", ".msix", ".sys", ".cpl", ".pif",
}
MAX_FILE_BYTES = 1_000_000
TRASH_MAX_AGE = 30 * 24 * 60 * 60
APP_ALIASES = {
    "notepad": "notepad", "calculator": "calculator", "calc": "calculator",
    "chrome": "chrome", "vs code": "vscode", "vscode": "vscode",
    "command prompt": "cmd", "cmd": "cmd", "file explorer": "file explorer",
    "explorer": "file explorer", "task manager": "task manager", "taskmgr": "task manager",
    "settings": "settings", "windows settings": "settings", "brave": "brave",
}
logger = logging.getLogger("jarvis")

class Speech(str):
    """A short sentence to say aloud, plus longer text that is only shown on screen."""
    more = ""

def say(spoken, more=""):
    s = Speech(spoken)
    s.more = more
    return s

def _brave_executable():
    configured = os.getenv("JARVIS_BRAVE")
    if configured and Path(configured).is_file():
        return configured
    for command in ("brave.exe", "gbrave.exe", "brave", "gbrave"):
        found = shutil.which(command)
        if found:
            return found
    candidates = []
    for root in (os.getenv("PROGRAMFILES", ""), os.getenv("PROGRAMFILES(X86)", ""),
                 os.getenv("LOCALAPPDATA", "")):
        if root:
            for binary in ("brave.exe", "gbrave.exe"):
                candidates.append(Path(root) / "BraveSoftware" / "Brave-Browser" / "Application" / binary)
    return next((str(path) for path in candidates if path.is_file()), None)

def open_url(url):
    """Dispatch a URL to Brave; Chromium opens it in a tab in its existing profile."""
    if os.name == "nt":
        executable = _brave_executable()
        if not executable:
            raise RuntimeError("Brave Browser was not found. Open or install Brave, then try again.")
        subprocess.Popen([executable, url])
        return
    webbrowser.open(url, new=2)

def ollama_is_local():
    address = (os.getenv("OLLAMA_HOST") or "http://127.0.0.1:11434").strip()
    try:
        parsed = urlsplit(address if "://" in address else "//" + address)
    except ValueError:
        return False
    return parsed.hostname in ("localhost", "127.0.0.1", "::1")

# ---------- which file are we working on (remembered, so "write something in it" just works) ----------
def current(max_age=SESSION):
    try:
        _inside_work(STATE)
        data = json.loads(STATE.read_text("utf-8"))
        p = WORK / data["current"]
        if time.time() - data["at"] < max_age and p.is_file():
            return _inside_work(p)
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
        logger.warning("Could not read the current-file state: %s", e)
    return None

def set_current(p):
    _inside_work(STATE)
    _write_atomic(STATE, json.dumps({"current": p.name, "at": time.time()}))

def clean_name(name):
    raw = re.sub(r"\s+dot\s+", ".", str(name).strip(), flags=re.I)
    if BAD.search(raw) or re.search(r"[&^%()!;|]", raw):
        raise ValueError("File names can't contain path separators or shell characters.")
    name = re.sub(r"\s+", "_", raw.strip(" ."))
    if not name or name.split(".")[0].lower() in RESERVED:
        raise ValueError("That isn't a name I can use for a file.")
    name = name[:80]
    if Path(name).suffix.lower() in BLOCKED_EXTENSIONS:
        raise ValueError("That file type is blocked for safety.")
    return name

def _inside_work(p):
    if p.resolve().parent != WORK.resolve():
        raise ValueError("That isn't a name I can use for a file.")
    return p

def unique_name(name, kind=""):
    p = WORK / clean_name(name)
    if not p.suffix:
        p = p.with_suffix(EXT.get(kind.lower(), ".txt"))
    p = _inside_work(p)
    if not p.exists():
        return p.name
    for number in range(2, 10000):
        candidate = p.with_name(f"{p.stem}_{number}{p.suffix}")
        if not candidate.exists():
            return candidate.name
    raise FileExistsError("Couldn't find an unused file name.")

def resolve(name="", kind=""):
    """What was said -> a path inside the JARVIS folder. Empty, 'it' or 'that file' mean the current file."""
    if not name or re.fullmatch(r"(?:the |that |this |my )?(?:it|file|current file|current)", name.strip(), re.I):
        p = current()
        if not p:
            raise ValueError("No file is open. Say: create a file called notes.")
        return p
    n = clean_name(name)
    p = WORK / n
    if not p.suffix:                      # "notes" finds notes.txt; a new file gets the type that was asked for
        hits = sorted(f for f in WORK.glob(glob.escape(n) + ".*") if f.is_file())
        p = hits[0] if hits else p.with_suffix(EXT.get(kind.lower(), ".txt"))
    if p.suffix.lower() in BLOCKED_EXTENSIONS:
        raise ValueError("That file type is blocked for safety.")
    return _inside_work(p)

def precheck(name, args):
    """Error text if a risky file action can't work, so we never ask permission for nothing."""
    if name in ("delete_file", "update_file", "run_file"):
        try:
            p = resolve(args.get("name", ""))
        except ValueError as e:
            return str(e)
        if not p.is_file():
            return f"I can't find {p.name} in your JarvisFiles folder."
    return None

def target_name(args):
    return resolve(args.get("name", "")).name

def _open(p):
    try:
        if shutil.which("code"):
            subprocess.Popen([shutil.which("code"), str(p)])
            return
    except OSError:
        pass
    os.startfile(p)

def _open_vscode(p):
    executable = shutil.which("code")
    if not executable:
        candidates = [
            Path(os.getenv("LOCALAPPDATA", "")) / "Programs/Microsoft VS Code/Code.exe",
            Path(os.getenv("PROGRAMFILES", "")) / "Microsoft VS Code/Code.exe",
            Path(os.getenv("PROGRAMFILES(X86)", "")) / "Microsoft VS Code/Code.exe",
        ]
        executable = next((str(path) for path in candidates if path.is_file()), None)
    if not executable:
        raise RuntimeError("VS Code was not found. Install it or add the 'code' command to PATH.")
    subprocess.Popen([executable, str(p)])

def _stash(p, move):
    """Keep a copy in the trash folder, so deleting or overwriting can always be undone."""
    cleanup_trash()
    _inside_work(TRASH)
    TRASH.mkdir(exist_ok=True)
    dest = TRASH / f"{datetime.now():%Y%m%d-%H%M%S-%f}__{p.name}"
    (shutil.move if move else shutil.copy2)(str(p), str(dest))

def cleanup_trash():
    if not TRASH.exists():
        return
    _inside_work(TRASH)
    cutoff = time.time() - TRASH_MAX_AGE
    for item in TRASH.iterdir():
        try:
            if item.is_file() and item.stat().st_mtime < cutoff:
                item.unlink()
        except OSError:
            logger.warning("Could not remove expired trash entry %s", item, exc_info=True)

def _read(p):
    if p.stat().st_size > MAX_FILE_BYTES:
        raise ValueError(f"{p.name} is too large to read; the limit is {MAX_FILE_BYTES} bytes.")
    try:
        return p.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"{p.name} doesn't look like a text file.")

def _write_atomic(p, content):
    data = content.encode("utf-8")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError(f"That change is too large; the limit is {MAX_FILE_BYTES} bytes.")
    _inside_work(p)
    fd, temp_name = tempfile.mkstemp(prefix=".jarvis-", suffix=".tmp", dir=str(WORK))
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(temp_name, p)
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            logger.warning("Could not clean up temporary file %s", temp_name, exc_info=True)
        raise

# ---------- files ----------
def create_file(name: str, kind: str = "", unique: bool = False) -> str:
    """Create an empty file (it becomes the file we are working on) and open it.

    Args:
        name: file name, such as notes.txt
        kind: optional type such as python, html, text
    """
    p = resolve(name, kind)
    if unique:
        p = WORK / unique_name(p.name, kind)
    _inside_work(p)
    existed = p.exists()
    if not existed:
        try:
            p.open("x", encoding="utf-8").close()
        except FileExistsError:
            existed = True
    set_current(p)
    _open(p)
    if existed:
        return f"{p.name} already exists, so I opened it and left it as it is."
    return f"Created {p.name}. Tell me what to write in it."

def read_file(name: str = "") -> str:
    """Read a text file from the JARVIS folder (empty name means the current file).

    Args:
        name: file name
    """
    p = resolve(name)
    if not p.is_file():
        return f"I can't find {p.name} in your JarvisFiles folder."
    set_current(p)
    text = _read(p)
    if not text.strip():
        return f"{p.name} is empty."
    return say(f"Here's {p.name}.", text[:3000] + ("\n…" if len(text) > 3000 else ""))

def append_file(name: str, text: str) -> str:
    """Add text to the end of a file (empty name means the current file).

    Args:
        name: file name
        text: the text to add
    """
    p = resolve(name)
    old = _read(p) if p.exists() else ""
    sep = "" if not old or old.endswith("\n") else "\n"
    _write_atomic(p, old + sep + text.rstrip("\n") + "\n")
    set_current(p)
    return f"Added that to {p.name}."

def update_file(name: str, content: str) -> str:
    """Replace everything in a file. Needs the user's confirmation.

    Args:
        name: file name
        content: the new text
    """
    p = resolve(name)
    if len(content.encode("utf-8")) > MAX_FILE_BYTES:
        raise ValueError(f"That change is too large; the limit is {MAX_FILE_BYTES} bytes.")
    if p.exists():
        _stash(p, move=False)
    _write_atomic(p, content)
    set_current(p)
    return f"Updated {p.name}." if content else f"Cleared {p.name}."

def delete_file(name: str = "") -> str:
    """Delete a file (it goes to a trash folder first). Needs the user's confirmation.

    Args:
        name: file name
    """
    p = resolve(name)
    _stash(p, move=True)
    try:
        _inside_work(STATE)
        if json.loads(STATE.read_text("utf-8")).get("current") == p.name:
            STATE.unlink()
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError) as e:
        logger.warning("Could not clear current-file state after deleting %s: %s", p.name, e)
    return f"Deleted {p.name}. Say restore file {p.stem} to bring it back."

def rename_file(name: str = "", new_name: str = "") -> str:
    """Rename a file inside JarvisFiles without overwriting an existing file.

    Args:
        name: current file name; empty means the current file
        new_name: new file name; the current extension is kept when omitted
    """
    source = resolve(name)
    if not source.is_file():
        return f"I can't find {source.name} in your JarvisFiles folder."
    if not new_name.strip():
        return f"What should I rename {source.name} to?"
    wanted = clean_name(new_name)
    if not Path(wanted).suffix:
        wanted += source.suffix
    destination = WORK / wanted
    if destination.resolve().parent != WORK.resolve():
        raise ValueError("That isn't a name I can use for a file.")
    if destination == source:
        return f"{source.name} already has that name."
    if destination.exists():
        raise FileExistsError(f"{destination.name} already exists; I didn't overwrite it.")
    source.rename(destination)
    set_current(destination)
    return f"Renamed {source.name} to {destination.name}."

def restore_file(name: str = "") -> str:
    """Bring back a deleted file."""
    wanted = clean_name(name) if name.strip() else ""
    cleanup_trash()
    _inside_work(TRASH)
    found = sorted(f for f in TRASH.glob("*__*") if f.is_file() and not f.is_symlink()) if TRASH.exists() else []
    found = [f for f in found if not wanted or wanted in (f.name.split("__", 1)[1], f.name.split("__", 1)[1].rsplit(".", 1)[0])]
    if not found:
        return "There's nothing in the trash to restore."
    f = found[-1]
    restored_name = clean_name(f.name.split("__", 1)[1])
    dest = _inside_work(WORK / restored_name)
    if dest.exists():
        dest = WORK / f"{dest.stem}_restored{dest.suffix}"
    shutil.copy2(str(f), str(dest))
    set_current(dest)
    return f"Restored {dest.name}."

def list_files() -> str:
    """Report the resolved JARVIS folder path and its visible files only."""
    files = sorted((f for f in WORK.iterdir()
                    if f.is_file() and not f.is_symlink() and not f.name.startswith(".")),
                   key=lambda f: f.name.lower())
    shown = [f.name for f in files[:50]]
    if len(files) > len(shown):
        shown.append(f"...and {len(files) - len(shown)} more.")
    inventory = "\n".join(shown) if shown else "(empty)"
    return say(f"Your JarvisFiles folder contains {len(files)} visible files.",
               f"Folder: {WORK.resolve()}\nFiles:\n{inventory}\n\n"
               "This inventory covers only the JARVIS folder, not the rest of your PC.")

def reject_bulk_delete() -> str:
    """Decline broad deletion requests; only explicitly named files can be deleted."""
    return say("I won't delete every file at once. Tell me the exact file name instead.",
               f"No files were changed. JARVIS manages files only in {WORK.resolve()}.")

def open_file(name: str = "", editor: str = "") -> str:
    """Open a file in its default app (empty name means the current file).

    Args:
        name: file name
    """
    p = resolve(name)
    if not p.is_file():
        return f"I can't find {p.name} in your JarvisFiles folder."
    set_current(p)
    _open_vscode(p) if editor.lower() == "vscode" else _open(p)
    return f"Opened {p.name}."

def open_folder() -> str:
    """Open the JARVIS files folder."""
    os.startfile(WORK)
    return "Opened your JarvisFiles folder."

def current_info() -> str:
    p = current()
    return f"We're working on {p.name}." if p else "No file is open right now."

def run_file(name: str = "") -> str:
    """Run a file (Python, JavaScript, batch) or open it. Needs the user's confirmation."""
    p = resolve(name)
    if not p.is_file():
        return f"I can't find {p.name} in your JarvisFiles folder."
    set_current(p)
    ext = p.suffix.lower()
    if ext in BLOCKED_EXTENSIONS:
        return f"Running {ext} files is blocked for safety."
    cmds = {".py": [sys.executable, "-u", str(p)], ".pyw": [sys.executable, str(p)], ".js": ["node", str(p)],
            ".bat": ["cmd", "/c", str(p)], ".cmd": ["cmd", "/c", str(p)],
            ".ps1": ["powershell", "-ExecutionPolicy", "Bypass", "-File", str(p)]}
    if ext in (".html", ".htm"):
        open_url(p.as_uri())
        return f"Opened {p.name} in your browser."
    if ext not in cmds:
        os.startfile(p)
        return f"Opened {p.name}."
    if ext == ".js" and not shutil.which("node"):
        return "Node.js isn't installed, so I can't run that."
    env = {k: v for k, v in os.environ.items() if not k.startswith("JARVIS_")}   # keep secrets away from the script
    proc = subprocess.Popen(cmds[ext], cwd=WORK, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace",
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        out, _ = proc.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        def drain_output():
            try:
                proc.stdout.read()
            except (OSError, ValueError):
                logger.debug("Output stream for %s closed before it could be drained.", p.name)
        threading.Thread(target=drain_output, daemon=True).start()
        return f"Started {p.name}. It's still running, so close its window to stop it."
    out = (out or "").strip()
    if proc.returncode == 0:
        return say(f"{p.name} ran fine." + (" Here's what it printed." if out else " It printed nothing."), out[-1500:])
    last = out.splitlines()[-1] if out else ""
    return say(f"{p.name} failed. {last[:160]}", out[-1500:])

# ---------- web ----------
def _brave_search_results(query: str):
    """Fetch result snippets from Brave's API when the user has configured an API key."""
    key = os.getenv("JARVIS_BRAVE_SEARCH_API_KEY", "").strip()
    if not key:
        return None, ""
    request = Request(
        "https://api.search.brave.com/res/v1/web/search?q=" + quote_plus(query) + "&count=3",
        headers={"Accept": "application/json", "X-Subscription-Token": key, "User-Agent": "JARVIS/19"},
    )
    try:
        with urlopen(request, timeout=8) as response:
            payload = response.read(1_000_001)
    except HTTPError as error:
        message = ("Brave Search rejected its API key. Check JARVIS_BRAVE_SEARCH_API_KEY."
                   if error.code in (401, 403) else "Brave Search could not return summaries right now.")
        logger.warning("Brave Search API request failed with HTTP %s.", error.code)
        return None, message
    except (URLError, TimeoutError):
        logger.warning("Brave Search API request could not reach the service.")
        return None, "I couldn't reach the Brave Search results service."
    if len(payload) > 1_000_000:
        return None, "The Brave Search response was too large to read safely."
    try:
        data = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        logger.warning("Brave Search API returned invalid JSON.")
        return None, "Brave Search returned an unreadable response."
    web = data.get("web", {}) if isinstance(data, dict) else {}
    items = web.get("results", []) if isinstance(web, dict) else []
    if not isinstance(items, list):
        logger.warning("Brave Search API response had an unexpected results shape.")
        return None, "Brave Search returned an unexpected response."
    results = []
    for item in items[:3]:
        if not isinstance(item, dict):
            continue
        title, description, url = (str(item.get(key, "")).strip()
                                   for key in ("title", "description", "url"))
        if title and description:
            results.append((title[:180], description[:400], url[:500]))
    return results, ""

def web_search(query: str) -> str:
    """Search the web in a new tab of the foreground browser.

    Args:
        query: what to look up
    """
    q = " ".join(query.split())[:300]
    if not q:
        return "What should I search for?"
    engine = os.getenv("JARVIS_SEARCH", "google").lower()
    open_url(ENGINES.get(engine, ENGINES["google"]) + quote_plus(q))
    if engine == "brave" and os.getenv("JARVIS_BRAVE_SEARCH_API_KEY", "").strip():
        results, error = _brave_search_results(q)
        if results:
            spoken = f"I opened Brave results for {q}. The top result is {results[0][0]}. {results[0][1][:180]}"
            more = "\n\n".join(f"{i}. {title}\n{description}\n{url}"
                               for i, (title, description, url) in enumerate(results, 1))
            return say(spoken, "Brave Search results; verify important details:\n\n" + more)
        if error:
            return say(f"I opened Brave results for {q}, but couldn't retrieve their summaries. {error}")
        return say(f"I opened Brave results for {q}, but the search returned no readable results.")
    return say(f"I opened search results for {q} in a new Brave tab. "
               "I can't read that page from here, so I won't guess. To show snippets, configure "
               "JARVIS_SEARCH=brave and JARVIS_BRAVE_SEARCH_API_KEY.")

def open_website(url: str) -> str:
    """Open a website in a new tab of the foreground browser.

    Args:
        url: the address, such as youtube.com
    """
    url = url.strip()
    if not url.startswith(("https://", "http://")):
        url = "https://" + url
    open_url(url)
    return "Opening " + re.sub(r"^https?://(www\.)?", "", url).split("/")[0] + "."

def open_target(name: str) -> str:
    """'open X': a file of ours, a known site, an address, or (for anything else) a web search."""
    n = " ".join(name.split())
    alias = APP_ALIASES.get(n.lower())
    if alias:
        return launch_app(alias)
    if n.lower() in SITES:
        return open_website(SITES[n.lower()])
    if re.fullmatch(r"[\w\-]+\.(?:txt|py|md|json|html|css|js|csv|bat|log)", n):
        try:
            if resolve(n).is_file():
                return open_file(n)
        except ValueError:
            pass
    if re.fullmatch(r"[\w\-]+(?:\.[\w\-]+)+(?:/\S*)?", n):
        return open_website(n)
    if re.fullmatch(r"[\w\-]+", n):
        return open_website(n + ".com")
    return web_search(n)

def launch_app(name):
    key = APP_ALIASES.get(" ".join(str(name).lower().split()), str(name).lower()).replace(" ", "")
    if key == "brave":
        executable = _brave_executable()
        if not executable:
            raise RuntimeError("Brave Browser was not found. Install it or set JARVIS_BRAVE.")
        subprocess.Popen([executable])
    elif key == "vscode":
        executable = shutil.which("code")
        if not executable:
            candidates = [Path(os.getenv("LOCALAPPDATA", "")) / "Programs/Microsoft VS Code/Code.exe",
                          Path(os.getenv("PROGRAMFILES", "")) / "Microsoft VS Code/Code.exe"]
            executable = next((str(path) for path in candidates if path.is_file()), None)
        if not executable:
            raise RuntimeError("VS Code was not found. Install it or add the 'code' command to PATH.")
        subprocess.Popen([executable])
    elif key == "fileexplorer":
        subprocess.Popen(["explorer.exe"])
    elif key == "taskmanager":
        subprocess.Popen(["taskmgr.exe"])
    elif key == "settings":
        os.startfile("ms-settings:")
    else:
        targets = {"notepad": "notepad", "calculator": "calc", "chrome": "chrome", "cmd": "cmd"}
        target = targets.get(key)
        if not target:
            raise ValueError(f"I can't open {name} yet.")
        os.startfile(target)
    return f"Opened {name}."

def play(query: str, site: str = "youtube") -> str:
    """Open a search for a song or topic on a site.

    Args:
        query: what to search
        site: youtube, youtube music, spotify, google, github, amazon, wikipedia or reddit
    """
    site = site if site in SEARCH else "youtube"
    open_url("https://" + SEARCH[site] + quote_plus(" ".join(query.split())[:300]))
    return f"Opened {site} search for {query}. Choose the official recording to play it."

def window(action: str, name: str = "") -> str:
    """Control a window.

    Args:
        action: minimize, maximize, restore, switch or close
        name: part of the window title, empty for the active window
    """
    import pygetwindow as gw
    w = next((w for w in gw.getAllWindows() if name and name.lower() in w.title.lower()), None) \
        if name else gw.getActiveWindow()
    if not w:
        return f"No window matching {name or 'the active one'}."
    if action in ("restore", "switch"):
        if w.isMinimized: w.restore()
        w.activate()
    else:
        getattr(w, action)()
    return f"{action.title()}: {w.title}"

def send_whatsapp(name: str, message: str) -> str:
    """Send a WhatsApp Desktop message. Needs confirmation.

    Args:
        name: contact name
        message: text to send
    """
    import pyautogui as g, pygetwindow as gw
    wins = [w for w in gw.getAllWindows() if "WhatsApp" in w.title]
    if not wins:
        return "WhatsApp is not running."
    if wins[0].isMinimized: wins[0].restore()
    wins[0].activate(); time.sleep(.4)
    g.hotkey("ctrl", "f"); g.write(name, interval=.05); time.sleep(.6)
    g.press("down"); g.press("enter"); time.sleep(.3)
    g.write(message, interval=.03); g.press("enter")
    return f"Message sent to {name}."

def screenshot() -> str:
    """Take a screenshot."""
    import pyautogui
    p = WORK / f"screenshot_{datetime.now():%Y-%m-%d_%H-%M-%S}.png"
    pyautogui.screenshot(str(p))
    return f"Screenshot saved to {p}"

def capture_screen() -> bytes:
    """Capture the current screen in memory for a single local vision request."""
    from io import BytesIO
    import pyautogui
    image = pyautogui.screenshot()
    image.thumbnail((1600, 1200))
    output = BytesIO()
    image.convert("RGB").save(output, format="JPEG", quality=82)
    return output.getvalue()

def keys(action: str, value: str = "") -> str:
    """Keyboard and mouse control (typed or spoken commands only, never the model)."""
    import pyautogui as g
    tabs = {"new": ("ctrl", "t"), "close": ("ctrl", "w"), "next": ("ctrl", "tab"), "previous": ("ctrl", "shift", "tab")}
    if action == "tab": g.hotkey(*tabs[value])
    elif action == "type":
        if value.isascii():
            g.write(value, interval=.03)
        else:
            import pyperclip
            original = pyperclip.paste()
            try:
                pyperclip.copy(value)
                g.hotkey("ctrl", "v")
                time.sleep(.1)
            finally:
                pyperclip.copy(original)
    elif action == "press": g.hotkey(*value.split())
    elif action == "scroll": g.scroll(500 if value == "up" else -500)
    elif action == "click": g.click()
    elif action == "double": g.doubleClick()
    elif action == "move": g.moveRel(*map(int, value.split()), duration=.3)
    return f"Done: {action} {value}".strip()

def unlock_pc() -> str:
    """Ask the ESP32 HID to unlock the PC."""
    import tools
    esp = tools.esp()
    if not esp: return "ESP32 not found. Plug it in."
    esp.write(b"UNLOCK_PC\n")
    return "Trying to unlock your PC."

MODEL_TOOLS = (create_file, read_file, append_file, update_file, delete_file, rename_file, list_files, web_search, play,
               window, send_whatsapp, screenshot)
