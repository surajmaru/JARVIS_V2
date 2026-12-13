"""Everything ported from the old assistant.py."""
import os, shutil, subprocess, time, webbrowser
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus

WORK = Path(os.getenv("JARVIS_FILES", Path.home() / "JarvisFiles"))
WORK.mkdir(exist_ok=True)
current_file = None
SITES = {"google": "google.com", "youtube": "youtube.com", "youtube music": "music.youtube.com",
         "gmail": "mail.google.com", "github": "github.com", "google docs": "docs.google.com/document",
         "google drive": "drive.google.com", "spotify": "open.spotify.com", "chatgpt": "chatgpt.com",
         "facebook": "facebook.com", "instagram": "instagram.com"}
SEARCH = {"youtube": "youtube.com/results?search_query=", "youtube music": "music.youtube.com/search?q=",
          "spotify": "open.spotify.com/search/", "google": "google.com/search?q=",
          "github": "github.com/search?q=", "google drive": "drive.google.com/drive/search?q="}

def _path(name):
    p = WORK / Path(name.strip().replace(" ", "_")).name   # never leaves WORK
    if not p.suffix and not p.exists():   # "notes" finds notes.txt
        matches = sorted(WORK.glob(p.name + ".*"))
        if matches:
            return matches[0]
    return p

def create_file(name: str) -> str:
    """Create an empty file and open it in VS Code.

    Args:
        name: file name, such as notes.txt
    """
    global current_file
    p = _path(name)
    if not p.suffix:
        p = p.with_suffix(".py" if "python" in p.name else ".html" if "html" in p.name else ".txt")
    p.touch()
    current_file = p
    try:
        subprocess.Popen([shutil.which("code") or "code", str(p)])
    except OSError:
        os.startfile(p)
    return f"Created {p.name} in {WORK}"

def read_file(name: str) -> str:
    """Read a text file from the JARVIS folder.

    Args:
        name: file name
    """
    return _path(name).read_text(encoding="utf-8")[:4000]

def update_file(name: str, content: str) -> str:
    """Replace the contents of a file in the JARVIS folder.

    Args:
        name: file name
        content: the new text
    """
    _path(name).write_text(content, encoding="utf-8")
    return f"Updated {name}."

def delete_file(name: str) -> str:
    """Delete a file in the JARVIS folder.

    Args:
        name: file name
    """
    _path(name).unlink()
    return f"Deleted {name}."

def play(query: str, site: str = "youtube") -> str:
    """Search for a song or topic on a site.

    Args:
        query: what to search
        site: youtube, youtube music, spotify, google, github or google drive
    """
    webbrowser.open("https://" + SEARCH.get(site, SEARCH["youtube"]) + quote_plus(query))
    return f"Opening {query} on {site}."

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

def keys(action: str, value: str = "") -> str:
    """Keyboard and mouse control (typed or spoken commands only, never the model)."""
    import pyautogui as g
    tabs = {"new": ("ctrl", "t"), "close": ("ctrl", "w"), "next": ("ctrl", "tab"), "previous": ("ctrl", "shift", "tab")}
    if action == "tab": g.hotkey(*tabs[value])
    elif action == "type": g.write(value, interval=.03)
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

MODEL_TOOLS = (create_file, read_file, update_file, delete_file, play, window, send_whatsapp, screenshot)
