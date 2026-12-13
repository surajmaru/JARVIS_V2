"""Instant commands, no LLM. Patterns match the WHOLE sentence, so chat is never hijacked."""
import os, re
from difflib import get_close_matches
import extras

APPS = r"(notepad|calculator|chrome|vs ?code|cmd)"
def R(p, tool, args=lambda m: {}): return (re.compile(p, re.I), tool, args)
RULES = [
 R(r"(what('s| is) the )?(time|date)( is it| today)?|what time is it", "get_datetime"),
 R(r"system (info|stats|status)", "system_stats"),
 R(rf"open {APPS}", "open_app", lambda m: {"name": m[1]}),
 R(r"play rick ?roll(ed)?", "open_website", lambda m: {"url": "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"}),
 R(r"play (.+) on (youtube music|youtube|spotify|google drive|google|github)", "play", lambda m: {"query": m[1], "site": m[2].lower()}),
 R(r"open (new )?tab|new tab", "keys", lambda m: {"action": "tab", "value": "new"}),
 R(r"(close|next|previous) tab", "keys", lambda m: {"action": "tab", "value": m[1].lower()}),
 R(r"open (.+)", "open_website", lambda m: {"url": extras.SITES.get(m[1].lower(), m[1].replace(" ", "") + ("" if "." in m[1] else ".com"))}),
 R(r"(?:turn )?(on|off) (?:the )?lights?|(?:turn (?:the )?)?lights? (on|off)", "set_light", lambda m: {"on": (m[1] or m[2]).lower() == "on"}),
 R(r"lock (my )?(pc|laptop)", "lock_pc"),
 R(r"(shutdown|shut down|restart|log ?off)( (my )?(pc|laptop))?", "power", lambda m: {"action": m[1].lower().replace(" ", "").replace("shutdown", "shutdown")}),
 R(r"volume (up|down)", "change_volume", lambda m: {"direction": m[1].lower()}),
 R(r"(un)?mute", "change_volume", lambda m: {"direction": "toggle_mute"}),
 R(r"(?:set )?brightness (?:to )?(\d{1,3}) ?(%|percent)?", "set_brightness", lambda m: {"percent": int(m[1])}),
 R(r"(minimi[sz]e|maximi[sz]e|restore|close|switch to)(?: window)?(?: (.+))?", "window",
   lambda m: {"action": m[1].lower().split()[0].replace("ise", "ize"), "name": m[2] or ""}),
 R(r"create a file(?: called| named)? (.+)", "create_file", lambda m: {"name": m[1]}),
 R(r"read (?:the )?file (.+)", "read_file", lambda m: {"name": m[1]}),
 R(r"delete (?:the )?file (.+)", "delete_file", lambda m: {"name": m[1]}),
 R(r"update (?:the )?file (\S+) (.+)", "update_file", lambda m: {"name": m[1], "content": m[2]}),
 R(r"(?:take a )?screenshot", "screenshot"),
 R(r"whatsapp (\S+) (.+)", "send_whatsapp", lambda m: {"name": m[1], "message": m[2]}),
 R(r"type (.+)", "keys", lambda m: {"action": "type", "value": m[1]}),
 R(r"press (.+)", "keys", lambda m: {"action": "press", "value": m[1].lower()}),
 R(r"scroll (up|down)", "keys", lambda m: {"action": "scroll", "value": m[1].lower()}),
 R(r"(?:mouse )?(double)[ -]?click", "keys", lambda m: {"action": "double"}),
 R(r"(?:mouse )?click", "keys", lambda m: {"action": "click"}),
 R(r"mouse move (-?\d+ -?\d+)", "keys", lambda m: {"action": "move", "value": m[1]}),
]

WORDS = ("volume brightness screenshot system info open notepad calculator chrome vscode light lights lock "
         "mute unmute restart shutdown next previous close scroll down time date").split()
SAFE = {"change_volume", "set_brightness", "system_stats", "get_datetime", "open_app", "screenshot", "set_light"}

def route(text):
    t = re.sub(r"^(hey |ok )?jarvis[, ]*", "", text.strip(), flags=re.I).rstrip(".!?")
    t = " ".join(t.replace(",", " ").split())
    t = re.sub(r"^((can|could|will) you |please |just |hey )+", "", t, flags=re.I)
    t = re.sub(r"( please| for me| right now| now)+$", "", t, flags=re.I)
    t = re.sub(r"^(?:increase|raise|turn up) (?:the )?(?:volume|sound)$|^(?:turn )?(?:the )?volume up$", "volume up", t, flags=re.I)
    t = re.sub(r"^(?:decrease|lower|reduce|turn down) (?:the )?(?:volume|sound)$|^(?:turn )?(?:the )?volume down$", "volume down", t, flags=re.I)
    t = re.sub(r"^(?:set |change )?(?:the )?brightness (?:to |at )?", "brightness ", t, flags=re.I)
    t = re.sub(r"^open (?:up )?(?:the |my )", "open ", t, flags=re.I)
    phrase = os.getenv("JARVIS_UNLOCK_PHRASE", "").lower()
    if re.match(r"(unlock|log ?in)( to)?( my)? (pc|laptop)", t, re.I):
        return ("unlock_pc", {}) if phrase and t.lower().endswith(phrase) else ("locked_out", {})
    def find(sentence):
        for pattern, tool, args in RULES:
            if m := pattern.fullmatch(sentence):
                return tool, args(m)
    fixed = " ".join((get_close_matches(w, WORDS, 1, .8) or [w])[0] if len(w) > 3 else w for w in t.lower().split())
    hit = find(fixed)
    return hit if hit and hit[0] in SAFE else find(t)
