"""Everything JARVIS can do. Add a function, list it in TOOLS, done."""
import logging, os, subprocess
from datetime import datetime
import psutil
logger = logging.getLogger("jarvis")
logger.addHandler(logging.NullHandler())

def get_datetime() -> str:
    """Get the current local date and time."""
    return datetime.now().strftime("%A, %d %B %Y, %H:%M")

def system_stats() -> str:
    """Get CPU, RAM, disk and battery usage of this PC."""
    s = stats()
    return ", ".join(f"{k} {v}%" for k, v in s.items() if v is not None)

def stats() -> dict:
    b = psutil.sensors_battery()
    return {"cpu": psutil.cpu_percent(), "ram": psutil.virtual_memory().percent,
            "disk": psutil.disk_usage(os.path.abspath(os.sep)).percent,
            "battery": round(b.percent) if b else None}

def open_app(name: str) -> str:
    """Open a desktop app.

    Args:
        name: one of notepad, calculator, chrome, vscode, cmd
    """
    import extras
    return extras.launch_app(name)

def open_website(url: str) -> str:
    """Open a website in the browser.

    Args:
        url: full address starting with https://
    """
    if not url.startswith(("https://", "http://")):
        url = "https://" + url
    extras.open_url(url)
    return f"Opened {url}"

def set_brightness(percent: int) -> str:
    """Set screen brightness.

    Args:
        percent: 0 to 100
    """
    import screen_brightness_control as sbc
    value = max(0, min(100, int(percent)))
    sbc.set_brightness(value)
    return f"Brightness set to {value}%."

def _send_media_key(key: int, presses: int):
    if os.name == "nt":
        import ctypes
        user32 = ctypes.windll.user32
        user32.keybd_event.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_uint, ctypes.c_void_p]
        for _ in range(presses):
            user32.keybd_event(key, 0, 0x0001, None)
            user32.keybd_event(key, 0, 0x0001 | 0x0002, None)
        return
    import pyautogui
    names = {0xAF: "volumeup", 0xAE: "volumedown", 0xAD: "volumemute"}
    pyautogui.press(names[key], presses=presses)

def change_volume(direction: str) -> str:
    """Change the system volume.

    Args:
        direction: one of up, down, toggle_mute
    """
    keys = {"up": 0xAF, "down": 0xAE, "toggle_mute": 0xAD}
    key = keys.get(direction)
    if key is None:
        return "Direction must be up, down or toggle_mute."
    _send_media_key(key, 1 if direction == "toggle_mute" else 5)
    return "Mute toggled." if direction == "toggle_mute" else f"Volume {direction} adjusted."

_esp = None

def esp():
    global _esp
    import serial
    from serial.tools import list_ports
    if _esp is None:
        port = os.getenv("JARVIS_ESP_PORT") or next(
            (p.device for p in list_ports.comports() if p.vid in (0x303A, 0x10C4, 0x1A86)), None)
        if port:
            _esp = serial.Serial(port, 115200, timeout=1)
    return _esp

def set_light(on: bool) -> str:
    """Turn the room light on or off through the ESP32.

    Args:
        on: true to turn on, false to turn off
    """
    global _esp
    import serial
    if not esp():
        return "ESP32 not found. Plug it in."
    on = str(on).lower() in ("true", "1", "on")
    try:
        _esp.write(b"LIGHT_ON\n" if on else b"LIGHT_OFF\n")
    except serial.SerialException:
        _esp = None
        return "Lost the ESP32 connection."
    return f"Sent light {'on' if on else 'off'}."

def lock_pc() -> str:
    """Lock this Windows PC."""
    subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], check=True)
    return "PC locked."

def power(action: str) -> str:
    """Shut down, restart or log off the PC. Needs the user's confirmation.

    Args:
        action: one of shutdown, restart, logoff
    """
    flags = {"shutdown": ["/s", "/t", "5"], "restart": ["/r", "/t", "5"], "logoff": ["/l"]}.get(action)
    if not flags:
        return "Unknown power action."
    subprocess.run(["shutdown", *flags], check=True)
    return f"{action} started."

TOOLS = {f.__name__: f for f in (get_datetime, system_stats, open_app, open_website,
                                 set_brightness, change_volume, set_light, lock_pc, power)}
import extras
TOOLS.update({f.__name__: f for f in extras.MODEL_TOOLS})
# never run without confirmation
RISKY = {"power", "delete_file", "update_file", "send_whatsapp", "run_file"}

LOCAL_ONLY = {"keys": extras.keys, "unlock_pc": extras.unlock_pc, "run_file": extras.run_file,
              "restore_file": extras.restore_file, "open_file": extras.open_file, "open_folder": extras.open_folder,
              "open_target": extras.open_target, "current_info": extras.current_info,
              "reject_bulk_delete": extras.reject_bulk_delete}

def run(name: str, args: dict, trusted: bool = True):
    """trusted=False is for tool calls that came from the model: it may only use the tools it was offered."""
    try:
        fn = TOOLS.get(name) or (LOCAL_ONLY.get(name) if trusted else None)
        if fn is None:
            return f"No tool called {name}."
        return fn(**args)
    except ValueError as e:
        return str(e)
    except FileNotFoundError as e:
        logger.exception("Tool %s could not find a required file", name)
        return f"{name} couldn't find a required file or program: {e}"
    except PermissionError:
        logger.exception("Permission denied while running tool %s", name)
        return "Windows won't let me touch that file. It may be open in another program."
    except Exception as e:
        logger.exception("Tool %s failed", name)
        return f"{name} failed: {e}"
