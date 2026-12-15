"""Instant commands, no LLM. Patterns match the WHOLE sentence, so chat is never hijacked."""
import os, re
from difflib import get_close_matches
import extras

APPS = "(" + "|".join(re.escape(name) for name in sorted(extras.APP_ALIASES, key=len, reverse=True)) + ")"
def R(p, tool, args=lambda m: {}): return (re.compile(p, re.I), tool, args)
SITE_ALT = "|".join(sorted(map(re.escape, extras.SEARCH), key=len, reverse=True))
RULES = [
 R(r"(what('s| is) the )?(time|date)( is it| today)?|what time is it", "get_datetime"),
 R(r"system (info|stats|status)", "system_stats"),
 R(rf"open {APPS}", "open_app", lambda m: {"name": m[1]}),
 R(r"play rick ?roll(ed)?", "open_website", lambda m: {"url": "https://open.spotify.com/track/4uLU6hMCjMI75M1A2tKUQC"}),
 R(rf"play (.+) on ({SITE_ALT})", "play", lambda m: {"query": m[1], "site": m[2].lower()}),
 R(rf"search (.+) on ({SITE_ALT})", "play", lambda m: {"query": m[1], "site": m[2].lower()}),
 R(rf"(?:open )?({SITE_ALT}) and (?:search|play|find)(?: for)? (.+)", "play", lambda m: {"query": m[2], "site": m[1].lower()}),
 R(r"play (.+)", "play", lambda m: {"query": m[1], "site": "youtube"}),
 R(r"sing (.+)", "play", lambda m: {"query": m[1], "site": "youtube"}),
 R(r"(?:pull out|look for|find|fetch|bring up)(?: me)?(?: the)? (.+?) (?:from|on|in) (?:the )?(?:web|internet|website|online)",
   "web_search", lambda m: {"query": m[1]}),
 R(r"(?:look|search) (it|them|that|those|these) (?:up|online|on the internet)", "web_search",
   lambda m: {"query": m[1]}),
 R(r"(?:search|google|look up|lookup|research)(?: for| about| up| on)? (.+)", "web_search", lambda m: {"query": m[1]}),
 R(r"(?:get|give|show|bring|fetch|find)(?: me)?(?: the| some| more| all)? ((?:details|info|information|news|results|updates|reviews|prices?)(?: on| about| for| of)? .+)", "web_search", lambda m: {"query": m[1]}),
 R(r"((?:details|info|information|news) (?:on|about|for|of) .+)", "web_search", lambda m: {"query": m[1]}),
 R(r"open (new )?tab|new tab", "keys", lambda m: {"action": "tab", "value": "new"}),
 R(r"(close|next|previous) tab", "keys", lambda m: {"action": "tab", "value": m[1].lower()}),
 R(r"open (.+)", "open_target", lambda m: {"name": m[1]}),
 R(r"(?:turn )?(on|off) (?:the )?lights?|(?:turn (?:the )?)?lights? (on|off)", "set_light", lambda m: {"on": (m[1] or m[2]).lower() == "on"}),
 R(r"lock (my )?(pc|laptop)", "lock_pc"),
 R(r"(shutdown|shut down|restart|log ?off)( (my )?(pc|laptop))?", "power", lambda m: {"action": m[1].lower().replace(" ", "")}),
 R(r"(?:turn )?(?:the )?volume (up|down)", "change_volume", lambda m: {"direction": m[1].lower()}),
 R(r"(?:mute|unmute)(?: (?:my|the))?(?: (?:pc|laptop|computer|audio|sound|speaker|speakers))?",
   "change_volume", lambda m: {"direction": "toggle_mute"}),
 R(r"close (?:the )?(?:this current|current|active|foreground|this)(?: window)?",
   "window", lambda m: {"action": "close", "name": ""}),
 R(r"close (?:the )?window (?:which is )?(?:currently )?(?:on|in) "
   r"(?:you(?: (?:idiot|stupid|dumb))?|front|focus)",
   "window", lambda m: {"action": "close", "name": ""}),
 R(r"(?:set )?brightness (?:to )?(\d{1,3}) ?(%|percent)?", "set_brightness", lambda m: {"percent": int(m[1])}),
 R(r"(minimi[sz]e|maximi[sz]e|restore|close|switch to)(?: window)?(?: (.+))?", "window",
   lambda m: {"action": m[1].lower().split()[0].replace("ise", "ize"), "name": m[2] or ""}),
 R(r"update (?:the )?file (\S+) (.+)", "update_file", lambda m: {"name": m[1], "content": m[2]}),
 R(r"(?:what(?:'s| is) (?:currently )?(?:on|happening on) (?:my |the )?(?:whole )?screen|"
   r"what can you see on (?:(?:my|the) )?(?:whole )?screen|"
   r"(?:see|look at|describe|check|read) (?:(?:my|the) )?(?:whole )?screen)",
   "screen_context"),
 R(r"(?:take a )?screenshot", "screenshot"),
 R(r"whatsapp (\S+) (.+)", "send_whatsapp", lambda m: {"name": m[1], "message": m[2]}),
 R(r"type (.+)", "keys", lambda m: {"action": "type", "value": m[1]}),
 R(r"press (.+)", "keys", lambda m: {"action": "press", "value": m[1].lower()}),
 R(r"scroll (up|down)", "keys", lambda m: {"action": "scroll", "value": m[1].lower()}),
 R(r"(?:mouse )?(double)[ -]?click", "keys", lambda m: {"action": "double"}),
 R(r"(?:mouse )?click", "keys", lambda m: {"action": "click"}),
 R(r"mouse move (-?\d+ -?\d+)", "keys", lambda m: {"action": "move", "value": m[1]}),
]

# ---- files: "create a file called notes", "write a poem in it", "run it", "delete it" ...
KINDS = "python|py|html|javascript|js|text|txt|markdown|md|json|css|batch|bat|csv"
THE = r"(?:the |that |this |my |current )?"
FILE = r"([\w.\-]+\.\w{1,5})"
def _q(text): return text.strip(" \"'")

def default_create(text):
    m = re.fullmatch(rf"(?:create|make|start)(?: (?:a|an|the|new))* (?:({KINDS}) )?file", text, re.I)
    if not m:
        return None
    kind = m[1] or ""
    slug = re.sub(r"\W+", "_", kind.lower()).strip("_") or "text"
    return "create_file", {"name": f"new_{slug}_file", "kind": kind, "unique": True}

def _rename_intent(text, history):
    match = re.fullmatch(r"(?:rename|retitle) (.+?) to (.+)", text, re.I)
    if not match:
        match = re.fullmatch(r"change (?:the )?name of (.+?) to (.+)", text, re.I)
    if not match:
        return None

    source, wanted = match[1].strip(), _q(match[2])
    if re.search(r"\b(?:function|class|method)\b", source, re.I):
        return None
    source = re.sub(r"^(?:the |that |this |my |current )+", "", source, flags=re.I)
    source = re.sub(r"^(?:file called|file named|file)\s+", "", source, flags=re.I)
    source = re.sub(r"\s+file$", "", source, flags=re.I)
    if source.lower() in ("file", "it", "that", "this", "current"):
        source = ""

    if wanted.lower() in ("something else", "something different", "another name", "a different name"):
        suggested = ""
        for item in reversed(history or []):
            if item.get("role") != "assistant":
                continue
            proposal = re.search(
                r"\brename (?:the )?file to ['\"`]?([\w.-]+\.\w{1,5})",
                item.get("content", ""), re.I)
            if proposal:
                suggested = proposal[1]
                break
        if suggested:
            wanted = suggested
        else:
            try:
                original = extras.resolve(source).name
                stem, ext = os.path.splitext(original)
                wanted = f"renamed_{stem}{ext}"
            except ValueError:
                wanted = ""
    return "rename_file", {"name": source, "new_name": wanted}

def _compound_create(text):
    match = re.match(
        r"(?:now )?(?:create|make)(?: (?:a|an|the|new))* (?:(python|py|javascript|js|html|text|txt|markdown|md|json|css|batch|bat|csv) )?file\b(.*)$",
        text, re.I)
    if not match:
        return None

    rest = match[2].strip()
    write = re.search(r"(?:^|\band\s+)(?:maybe\s+)?(write|add|put|draft|code)\s+(.+)$", rest, re.I)
    if not write:
        return None
    name = rest[:write.start()].strip()
    name = re.sub(r"\s+and (?:just )?open (?:it|the file|that)$", "", name, flags=re.I)
    name = re.sub(r"^(?:called|named|with (?:the )?name)\s+", "", name, flags=re.I)
    instruction = write[2].strip()
    literal = write[1].lower() in ("add", "put") and not re.search(
        r"\b(?:code|program|script|function|class|component|handler)\b", instruction, re.I)
    run_after = bool(re.search(r"\s+and (?:execute|executive|run)(?: it)?(?: as well)?$", instruction, re.I)
                     or re.search(r"\s+and executed(?: it)?(?: as well)?$", instruction, re.I))
    if run_after:
        instruction = re.sub(
            r"\s+and (?:execute|executive|run)(?: it)?(?: as well)?$|\s+and executed(?: it)?(?: as well)?$",
            "", instruction, flags=re.I)

    explicit = (match[1] or "").lower()
    code = bool(re.search(r"\b(?:code|program|script|function|class|javascript|java script|python|html|css|batch)\b",
                          instruction, re.I))
    kind = ("javascript" if explicit in ("javascript", "js") or re.search(r"\b(?:javascript|java script)\b", instruction, re.I)
            else "python" if explicit in ("python", "py") or re.search(r"\bpython\b", instruction, re.I)
            else "html" if explicit == "html" or re.search(r"\bhtml\b", instruction, re.I)
            else "text" if explicit in ("text", "txt", "markdown", "md", "json", "css", "batch", "bat", "csv")
            else "python" if code else "text")
    auto_name = not name or bool(re.fullmatch(
        r"(?:any name you like|anything|anything you like|whatever name)", name, re.I))
    if auto_name:
        name = ""
    if not name:
        name = {"python": "new_python_script", "javascript": "new_javascript_script",
                "html": "new_html_page"}.get(kind, "new_script")
    suffix = os.path.splitext(name)[1].lower()
    if not suffix:
        name += extras.EXT[kind]
    else:
        kind = {".py": "python", ".js": "javascript", ".html": "html", ".txt": "text",
                ".md": "markdown", ".json": "json", ".css": "css", ".bat": "batch",
                ".csv": "csv"}.get(suffix, kind)
    if re.fullmatch(r"(?:something|a thing)(?: about| on)? (?:the )?internet|something internet", instruction, re.I):
        instruction = f"Write a short {kind} script that prints a brief description of the internet."
    return "write_ai", {
        "instruction": instruction, "target": name, "kind": kind,
        "create": True, "auto_name": auto_name, "literal": literal,
        "open_after": True, "run_after": run_after
    }

def split_target(body):
    """'a poem about drones in notes.txt' -> ('a poem about drones', 'notes.txt', True)"""
    m = re.search(rf"\s+(?:in|into|to|inside|for)\s+{THE}(?:file|it|that|this|{FILE})\s*$", body, re.I)
    return (body[:m.start()].strip(), m[1] or "", True) if m else (body.strip(), "", False)

def file_intent(t):
    F = lambda p: re.fullmatch(p, t, re.I)
    if hit := _compound_create(t):
        return hit
    if m := F(rf"(?:create|make|new)(?: (?:a|an|the|new))* (?:({KINDS}) )?file(?: called| named| with the name)? (.+)"):
        return "create_file", {"name": m[2], "kind": m[1] or ""}
    if m := F(rf"(?:create|make)(?: (?:a|an|the|new))* {FILE}"):
        return "create_file", {"name": m[1], "kind": ""}
    if hit := default_create(t):
        return hit
    if m := F(r"(?:read|show|display)(?: me)?(?: (?:the|that|this|my))? file (.+)"):
        return "read_file", {"name": m[1]}
    if F(r"(?:i )?(?:don't|do not) see (?:anything|any content)(?:\s+(?:(?:in|inside|on) )?(?:the |that |this |my )?(?:file|it))"):
        return "read_file", {"name": ""}
    if m := F(r"(?:read|show)(?: me)? (?:the )?contents? of (?:the )?(?:file )?(.+)"):
        return "read_file", {"name": m[1]}
    if F(r"(?:read|show|display)(?: me)?(?: (?:the|that|this|my))? (?:file|it|that|this|contents?|current file)"):
        return "read_file", {"name": ""}
    if m := F(rf"(?:rewrite|overwrite|replace|change)(?: (?:the|that|this|my))? (?:file|it|contents?)(?: {FILE})? (?:with|to say|to be|so it says) (.+)"):
        return "update_file", {"name": m[1] or "", "content": _q(m[2])}
    if m := F(r"(?:clear|empty|wipe|erase)(?: (?:the|that|this|my))? (?:file|contents?|it)(?: (.+))?"):
        return "update_file", {"name": m[1] or "", "content": ""}
    if m := F(r"(?:delete|remove|trash)(?: (?:the|that|this|my))? (?:file|it)(?: (.+))?"):
        return "delete_file", {"name": m[1] or ""}
    if m := F(rf"(?:delete|remove|trash) {FILE}"):
        return "delete_file", {"name": m[1]}
    if m := F(r"(?:restore|undelete|bring back|get back)(?: (?:the|that|my))?(?: deleted)? file(?: (.+))?|undo(?: the)? delete"):
        return "restore_file", {"name": m[1] or ""}
    if F(r"(?:delete|remove|trash|erase|wipe)(?: all| every| each)(?: of)?(?: the| my)? files?"
         r"(?: in (?:the )?(?:jarvisfiles|jarvis files|workspace|folder|pc|computer))?"):
        return "reject_bulk_delete", {}
    if F(r"(?:delete|remove|trash|erase|wipe) everything"
         r"(?: in (?:the )?(?:jarvisfiles|jarvis files|workspace|folder|pc|computer))?"):
        return "reject_bulk_delete", {}
    if F(r"where(?:'s| is) (?:the )?(?:jarvisfiles|jarvis files)(?: folder)?|"
         r"(?:(?:what(?:'s| is) the |tell me the |show me the ))?(?:full )?path (?:of|to|for) "
         r"(?:the )?(?:jarvisfiles(?: folder)?|jarvis files(?: folder)?|files folder|workspace)"):
        return "list_files", {}
    if F(r"(?:what(?:'s| is) (?:in|inside) (?:the )?(?:jarvisfiles|jarvis files)(?: folder)?|"
         r"what files are (?:in|inside) (?:the )?(?:jarvisfiles|jarvis files)(?: folder)?|"
         r"(?:show|list)(?: me)?(?: all)?(?: the)? files (?:in|inside) "
         r"(?:the )?(?:jarvisfiles|jarvis files)(?: folder)?)"):
        return "list_files", {}
    if F(r"(?:list|show)(?: me)?(?: all)?(?: (?:my|the))? files|"
         r"what files (?:do i have|are there)(?: on (?:my )?pc)?|my files"):
        return "list_files", {}
    if F(r"open (?:my |the )?(?:jarvis )?files? folder|show (?:me )?(?:my )?files folder"):
        return "open_folder", {}
    if F(r"open (?:the )?result(?: file)?|open (?:the )?(?:file )?(?:you|we) just created(?: in (?:vs ?code|visual studio code))?|open (?:it|that file)(?: in (?:vs ?code|visual studio code))?"):
        editor = "vscode" if re.search(r"\bvs ?code|visual studio code\b", t, re.I) else ""
        return "open_file", {"name": "", "editor": editor}
    if m := F(r"open (?:the |my )?file (.+)"):
        editor = "vscode" if re.search(r"\bvs ?code|visual studio code\b", m[1], re.I) else ""
        name = re.sub(r"\s+in\s+(?:vs ?code|visual studio code)$", "", m[1], flags=re.I)
        if re.search(r"\b(?:you|we) just created\b", name, re.I):
            name = ""
        return "open_file", {"name": name, "editor": editor}
    if F(r"(?:which|what) file (?:is open|are we on|are we working on|am i on)|current file"):
        return "current_info", {}
    if m := F(r"(?:add|write|create|implement) (?:a |an |the )?(?:function|class|method|feature|handler|test|component|validation|logic|code)\b.*\s+(?:to|into|in)\s+(?:the |this |my )?(?:file|it)"):
        return "edit_ai", {"instruction": m[0], "target": ""}
    if m := F(rf"(?:add|append|put|save|note) (.+?) (?:to|into|in|at the end of) {THE}{FILE}"):
        return "append_file", {"name": m[2], "text": _q(m[1])}
    if m := F(rf"(?:add|append|put|save|note) (.+?) (?:to|into|in) {THE}(?:file|it)"):
        return "append_file", {"name": "", "text": _q(m[1])}
    if m := F(rf"(?:run|execute)(?: (?:the|that|this|my))?(?: file| script| program| code)?(?: it)?(?: {FILE})?"):
        return "run_file", {"name": m[1] or ""}
    if m := re.fullmatch(r"(?:now )?(?:write|generate|draft|code|compose)(?: me)? (?!down\b)(.+)", t, re.I):
        body = m[1]
        run_after = bool(re.search(r"\s+and (?:execute|executive|run)(?: it)?$", body, re.I))
        if run_after:
            body = re.sub(r"\s+and (?:execute|executive|run)(?: it)?$", "", body, flags=re.I)
        body, target, explicit = split_target(body)
        if body and not re.search(r"\b(?:in (?:the )?chat|here)$", body, re.I) and (target or explicit or extras.current(600)):
            return "write_ai", {"instruction": body, "target": target, "run_after": run_after}
    if m := F(r"(fix|change|modify|improve|refactor|rewrite|optimi[sz]e|edit)(?: (?:the|that|this|my))? (?:file|code|script|program|it)\b ?(.*)"):
        if extras.current(600):
            return "edit_ai", {"instruction": f"{m[1]} the code. {m[2]}".strip(), "target": ""}
    return None

WORDS = ("volume brightness screenshot system info open notepad calculator chrome vscode light lights lock "
         "mute unmute restart shutdown next previous close scroll down time date").split()
SAFE = {"change_volume", "set_brightness", "system_stats", "get_datetime", "open_app", "screenshot", "set_light"}

def _recent_topic(history):
    """Return the latest useful user topic, preferring explicit corrections."""
    for message in reversed(history or []):
        if message.get("role") != "user":
            continue
        text = message.get("content", "").strip()
        correction = re.match(
            r"^(?:no[, ]*)?(?:i meant|i mean|i was talking about|i'm talking about)\s+(.+)$",
            text, re.I)
        if correction:
            topic = correction[1].strip(" .!?")
            if len(topic.split()) >= 2:
                return topic
    for message in reversed(history or []):
        if message.get("role") != "user":
            continue
        topic = message.get("content", "").strip()
        searched = re.match(
            r"^(?:hey jarvis[, ]*)?(?:please )?(?:search|google|look up|lookup|research)(?: for| about| up| on)?\s+(.+)$",
            topic, re.I)
        if searched:
            topic = searched[1]
        topic = re.sub(r"^(?:hey jarvis[, ]*|can you |could you |please )+", "", topic, flags=re.I)
        if len(topic.split()) >= 2 and not re.match(r"^(?:open|play)\b", topic, re.I):
            return topic.strip(" .!?")
    return ""

def _route_one(text, history=None):
    t = re.sub(r"^(hey |ok )?jarvis[, ]*", "", text.strip(), flags=re.I).rstrip(".!?")
    t = " ".join(t.replace(",", " ").split())
    t = re.sub(r"^(?:(?:yeah|yes|okay|ok|sure|well|then) )*"
               r"(?:(?:i want|i need|i'd like|i would like) you to |i want to |i need to |"
               r"(?:can|could|will|would) you |please |just |hey )+", "", t, flags=re.I)
    t = re.sub(r"^(?:(?:ok|okay|sure|well|then) )*(?:let it be )?(?:just )?", "", t, flags=re.I)
    t = re.sub(r"( please| for me| right now| now)+$", "", t, flags=re.I)
    if t:
        verbs = ("search", "google", "lookup", "look", "research", "open", "play", "sing", "create", "make",
                 "write", "add", "append", "rename", "retitle", "delete", "remove", "update", "modify",
                 "edit", "fix", "read", "show", "run", "execute", "increase", "decrease", "volume",
                 "brightness", "screenshot")
        words = t.split()
        if words[0].lower() not in verbs:
            corrected = get_close_matches(words[0].lower(), verbs, 1, .82)
            if corrected:
                words[0] = corrected[0]
                t = " ".join(words)
    t = re.sub(r"^(?:increase|raise|turn up) (?:the )?(?:volume|sound)$|^(?:turn )?(?:the )?volume up$", "volume up", t, flags=re.I)
    t = re.sub(r"^(?:decrease|lower|reduce|turn down) (?:the )?(?:volume|sound)$|^(?:turn )?(?:the )?volume down$", "volume down", t, flags=re.I)
    t = re.sub(r"^(?:set |change )?(?:the )?brightness (?:to |at )?", "brightness ", t, flags=re.I)
    t = re.sub(r"^open (?:up )?(?:the |my )", "open ", t, flags=re.I)
    if re.fullmatch(r"(?:you can )?name it anything|anything is fine|whatever you like|(?:anything you decide|whatever you decide|you decide|any name is fine|pick one|choose one)", t, re.I):
        for message in reversed(history or []):
            if message.get("role") != "user":
                continue
            pending_create = default_create(message.get("content", "").strip())
            if pending_create:
                asked_for_name = any(
                    item.get("role") == "assistant" and re.search(r"\bwhat .* (?:call|name)\b", item.get("content", ""), re.I)
                    for item in history[history.index(message) + 1:]
                )
                if asked_for_name:
                    return pending_create
                break
    if re.fullmatch(r"(?:anything you decide|whatever you decide|you decide|any name is fine|pick one|choose one)", t, re.I):
        previous = next((m.get("content", "") for m in reversed(history or []) if m.get("role") == "user"), "")
        if re.search(r"\b(?:change|rename|modify|update)\b.*\b(?:function|class|method)\b.*\b(?:file|it)\b", previous, re.I):
            return "edit_ai", {
                "instruction": "Choose a sensible descriptive name for the function based on its behavior, rename it, and preserve the rest of the file."
            }
    phrase = os.getenv("JARVIS_UNLOCK_PHRASE", "").lower()
    if re.match(r"(unlock|log ?in)( to)?( my)? (pc|laptop)", t, re.I):
        return ("unlock_pc", {}) if phrase and t.lower().endswith(phrase) else ("locked_out", {})
    app_match = re.fullmatch(r"open (.+)", t, re.I)
    if app_match and app_match[1].lower() in extras.APP_ALIASES:
        return "open_app", {"name": app_match[1].lower()}
    if hit := file_intent(t):
        return hit
    if hit := _rename_intent(t, history):
        return hit
    if re.fullmatch(r"(?:rename|retitle) (?:it|the file|that file|this file|the current file)", t, re.I):
        return "rename_file", {"name": "", "new_name": ""}
    if (re.search(r"\bopen\b", t, re.I) and re.search(r"\b(?:it|file|result)\b", t, re.I)
            and re.search(r"\b(?:created|current|just|result)\b", t, re.I)):
        editor = "vscode" if re.search(r"\bvs ?code|visual studio code\b", t, re.I) else ""
        return "open_file", {"name": "", "editor": editor}
    def find(sentence):
        for pattern, tool, args in RULES:
            if m := pattern.fullmatch(sentence):
                return tool, args(m)
    fixed = " ".join((get_close_matches(w, WORDS, 1, .8) or [w])[0] if len(w) > 3 else w for w in t.lower().split())
    hit = find(fixed)
    hit = hit if hit and hit[0] in SAFE else find(t)
    if not hit and re.match(
            r"^(?:what(?:'s| is)|how(?:'s| is)|tell me|give me|find|search for)?\s*(?:the )?"
            r"(?:weather|forecast|latest news|today'?s news|who won|who is winning|current score)\b", t, re.I):
        hit = ("web_search", {"query": t})
    if re.fullmatch(r"(?:change|rename|update|modify) (?:the )?(?:name of )?(?:the )?(?:function|class|method)\b.*\b(?:in|of|inside)\s+(?:the |that |this |my )?file\b.*", t, re.I):
        return "edit_ai", {
            "instruction": "Choose a sensible descriptive name for the function based on its behavior, rename it, and preserve the rest of the file."
        }
    if hit and hit[0] in ("web_search", "play"):
        query = hit[1].get("query", "")
        if hit[0] == "web_search":
            query = re.sub(r"^(?:for|about)\s+", "", query, flags=re.I)
            query = re.sub(r"\s+(?:from|on|in)\s+(?:the\s+)?(?:web|internet|website|online)$",
                           "", query, flags=re.I).strip()
            hit[1]["query"] = query
        if re.fullmatch(r"(?:(?:for|about|up)\s+)?(?:it|them|that|those|these|there)(?:\s+(?:online|on the internet|up|there))?", query, re.I):
            topic = _recent_topic(history)
            if topic:
                hit[1]["query"] = topic
    return hit

def _split_clauses(text):
    """Split only when a conjunction clearly introduces another command."""
    starts = ("open", "run", "execute", "search", "google", "look up", "lookup", "research",
              "play", "sing", "write", "add", "append", "read", "show", "create", "make", "rename",
              "retitle", "delete", "remove", "update", "modify", "edit", "fix", "clear",
              "restore", "list", "screenshot", "volume", "brightness", "turn on", "turn off",
              "lock", "shutdown", "restart", "minimize", "maximize", "close", "switch to")
    matcher = re.compile(r"\s+(?:and then|then|and)\s+(?=(?:" + "|".join(
        re.escape(value) for value in sorted(starts, key=len, reverse=True)) + r")\b)", re.I)
    return [part.strip(" ,.") for part in matcher.split(text) if part and part.strip(" ,.")]

def plan(text, history=None):
    clauses = _split_clauses(text.strip())
    whole = _route_one(text, history)
    if len(clauses) <= 1:
        return [whole] if whole else []
    if whole and whole[0] in ("play", "write_ai", "edit_ai"):
        return [whole]
    actions = []
    context = list(history or [])
    for clause in clauses:
        hit = _route_one(clause, context)
        if hit:
            actions.append(hit)
        context.append({"role": "user", "content": clause})
    return actions

def route(text, history=None):
    actions = plan(text, history)
    return actions[0] if actions else None
