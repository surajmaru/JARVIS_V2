"""LLM loop: stream the reply, run tools the model asks for, keep a separate memory for every model."""
import asyncio, json, os, re, uuid
from pathlib import Path
import ollama
import tools, extras, router

HERE = Path(__file__).parent
MEMORY_DIR = HERE / "memory"
CHOICE = HERE / "model.txt"
MODEL = os.getenv("JARVIS_MODEL") or (CHOICE.read_text().strip() if CHOICE.exists() else "huihui_ai/qwen3-abliterated:4b-instruct-2507-q4_K_M")
SYSTEM = ("You are JARVIS, Suraj's friend and assistant. Answer only his latest message, like a person in a voice "
          "chat: one or two short sentences. If it is unclear or looks like a mistyped command, say you didn't catch "
          "it and mention /help. Reply in the language he used. No lists, brackets, notes, translations or emojis. "
          "Give long answers only if he says 'explain' or 'in detail'.")

ACTION = re.compile(r"\b(open|play|close|launch|start|set|turn|send|message|whatsapp|delete|create|read|update|"
    r"screenshot|volume|mute|brightness|bright|dim|dark|lights?|lock|shut ?down|restart|time|date|battery|cpu|ram|"
    r"minimi[sz]e|maximi[sz]e|window|file|search|kholo|chalao|band|bhejo)\b", re.I)
THINKERS = ("qwen3", "deepseek-r1", "mimo", "r1")
KEEP, LOG_MAX, NOTES_MAX = 20, 400, 700    # messages the model sees / kept for the chat window / note length

async def choose(client, wanted):
    """The saved model if installed, else the best installed one (so a deleted model never breaks JARVIS)."""
    names = [m.model for m in (await client.list()).models]
    for pref in (wanted, wanted + ":latest", "huihui_ai/qwen3-abliterated:4b-instruct-2507-q4_K_M", "qwen3:4b-instruct", "qwen3:4b", "qwen3:8b", "qwen3", "mistral"):
        for n in names:
            if n == pref or (pref in ("qwen3", "mistral") and n.startswith(pref)):
                return n, names
    return (names[0] if names else wanted), names

def unthink(raw):
    """Hide a model's <think>…</think> reasoning, even while it is still streaming in."""
    if "</think>" in raw and "<think>" not in raw[:raw.index("</think>")]:
        raw = raw[raw.index("</think>") + 8:]
    text = re.sub(r"<think>.*?</think>", "", raw, flags=re.S)
    if "<think>" in text:
        text = text[:text.index("<think>")]
    for k in range(6, 0, -1):               # a half-arrived "<thi" must not flash on screen
        if "<think>".startswith(text[-k:]) and text.endswith("<think>"[:k]):
            return text[:-k]
    return text

class Memory:
    """One file per model: the chat window, what the model sees, and short notes about older talk."""
    def __init__(self, model):
        self.model = model
        MEMORY_DIR.mkdir(exist_ok=True)
        self.path = MEMORY_DIR / (re.sub(r"[^A-Za-z0-9._-]+", "_", model) + ".json")
        self.log, self.history, self.notes, self.dropped = [], [], "", []
        try:
            data = json.loads(self.path.read_text("utf-8"))
            self.log, self.history = data.get("log", []), data.get("history", [])
            self.notes, self.dropped = data.get("notes", ""), data.get("dropped", [])
        except Exception:
            pass

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"log": self.log, "history": self.history, "notes": self.notes,
                                   "dropped": self.dropped}, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    def add(self, user, reply, chat=True):
        pair = [{"role": "user", "content": user}, {"role": "assistant", "content": reply}]
        self.log = (self.log + pair)[-LOG_MAX:]
        if chat:                             # commands show in the window but do not clutter the model's context
            self.history += pair
            if len(self.history) > KEEP:
                self.dropped = (self.dropped + self.history[:-KEEP])[-40:]
                self.history = self.history[-KEEP:]
        self.save()

    def clear(self):
        self.log, self.history, self.notes, self.dropped = [], [], "", []
        self.save()

class Brain:
    def __init__(self):
        self.client = ollama.AsyncClient()
        self.pending, self.thinks = {}, {}
        self.model = MODEL
        self.mem = Memory(self.model)
        self.partial = ""
        self.summarizing = False

    def use_model(self, name):
        if name != self.model or self.mem.model != name:
            self.model = name
            self.mem = Memory(name)

    def set_model(self, name):
        global MODEL
        MODEL = name
        CHOICE.write_text(name)
        self.use_model(name)

    async def ask(self, text, send):
        self.partial = ""
        try:
            reply, chat = await self._ask(text, send)
        except asyncio.CancelledError:
            if self.partial.strip():             # stopped halfway: keep what was said
                self.mem.add(text, self.partial.strip(), True)
            raise
        if reply and reply.strip():
            self.mem.add(text, reply.strip(), chat)
            if len(self.mem.dropped) >= 6 and not self.summarizing:
                asyncio.create_task(self.summarize())

    async def _ask(self, text, send):
        system = SYSTEM + (f" What you remember from earlier chats with Suraj: {self.mem.notes}" if self.mem.notes else "")
        messages = [{"role": "system", "content": system}, *self.mem.history, {"role": "user", "content": text}]
        extra = {"options": {"temperature": 0.6, "num_ctx": 2048, "num_predict": 700 if re.search(r"explain|detail|code", text, re.I) else 200}}
        if re.search(r"\b(which|what) (ai )?(model|llm)\b.*\b(you|using|running)\b", text, re.I):
            answer = f"I'm running on {self.model} through Ollama."
            await send(type="token", value=answer)
            return answer, False
        if text.lower().startswith(("write ", "add ")) and extras.current_file:
            return await self.write(text, send), False
        if hit := router.route(text):
            return await self.command(*hit, send), False
        if self.model not in self.thinks:
            try:   # thinking models: skip the long think so replies start quickly
                self.thinks[self.model] = "thinking" in ((await self.client.show(self.model)).capabilities or [])
            except Exception:
                self.thinks[self.model] = False
        if self.thinks[self.model] or any(t in self.model.lower() for t in THINKERS):
            extra["think"] = False
        offered = list(tools.TOOLS.values()) if ACTION.search(text) else None
        reply = ""
        for _ in range(4):
            await send(type="state", value="thinking")
            part, calls = "", []
            for attempt in range(3):
                part, calls, raw = "", [], ""
                try:
                    stream = await self.client.chat(model=self.model, messages=messages, tools=offered,
                                                    stream=True, keep_alive="30m", **extra)
                    async for chunk in stream:       # (a server error only shows up once we start reading)
                        msg = chunk.message
                        if msg.content:
                            raw += msg.content
                            clean = unthink(raw)
                            if not clean.startswith(part):   # reasoning just got cut away: start the bubble over
                                await send(type="reset")
                                part = ""
                            if len(clean) > len(part):
                                await send(type="token", value=clean[len(part):])
                                part = clean
                                self.partial = reply + part
                        calls += msg.tool_calls or []
                    break
                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    err = str(e).lower()
                    if not raw and "think" in extra and "think" in err:
                        extra.pop("think")            # this model has no thinking switch
                    elif not raw and offered and "tool" in err:
                        offered = None                # this model cannot call tools
                    else:
                        raise
            reply += part
            self.partial = reply
            if not calls:
                break
            messages.append({"role": "assistant", "content": part, "tool_calls": calls})
            for call in calls:
                name, args = call.function.name, dict(call.function.arguments)
                if name in tools.RISKY or (name == "window" and args.get("action") == "close"):
                    key = uuid.uuid4().hex
                    self.pending[key] = (name, args)
                    await send(type="confirm", id=key, label=f"{name}: {', '.join(map(str, args.values()))}")
                    result = "Not run yet. Waiting for the user to press Confirm on screen."
                else:
                    await send(type="state", value="acting")
                    result = await asyncio.to_thread(tools.run, name, args)
                    await send(type="action", name=name, result=result)
                messages.append({"role": "tool", "tool_name": name, "content": result})
        return reply, True

    async def summarize(self):
        """Fold older messages into short notes, so the model still 'remembers' them later."""
        self.summarizing = True
        mem = self.mem
        chunk, notes = list(mem.dropped), mem.notes
        try:
            talk = "\n".join(f"{'Suraj' if m['role'] == 'user' else 'JARVIS'}: {m['content']}" for m in chunk)
            messages = [{"role": "system", "content": "You keep short memory notes for a voice assistant. Merge the old notes "
                         "with the new conversation. Keep lasting facts about Suraj (projects, preferences, decisions) and what "
                         "was discussed. Under 90 words, plain text, no lists."},
                        {"role": "user", "content": f"Old notes: {notes or 'none'}\n\nNew conversation:\n{talk}"}]
            options = {"temperature": 0.2, "num_ctx": 2048, "num_predict": 200}
            try:
                res = await self.client.chat(model=mem.model, messages=messages, options=options, think=False)
            except Exception:
                res = await self.client.chat(model=mem.model, messages=messages, options=options)
            out = unthink(res.message.content or "").strip()
            if out:
                mem.notes = out[:NOTES_MAX]
                mem.dropped = mem.dropped[len(chunk):]
                mem.save()
        except Exception:
            pass
        finally:
            self.summarizing = False

    async def command(self, name, args, send):
        if name == "locked_out":
            msg = "Unlock needs your secret phrase. Set JARVIS_UNLOCK_PHRASE."
            await send(type="token", value=msg)
            return msg
        if name in tools.RISKY or (name == "window" and args["action"] == "close"):
            key = uuid.uuid4().hex
            self.pending[key] = (name, args)
            label = f"{name}: {', '.join(map(str, args.values()))}"
            await send(type="confirm", id=key, label=label)
            return f"Waiting for your confirmation: {label}"
        result = await asyncio.to_thread(tools.run, name, args)
        await send(type="token", value=result)
        await send(type="action", name=name, result=result)
        return result

    async def write(self, text, send):
        path = extras.current_file
        prompt = f"Write only the content for {path.name}, no explanation, no code fences: {text}"
        stream = await self.client.generate(model=self.model, prompt=prompt, stream=True)
        with open(path, "a", encoding="utf-8") as f:
            async for c in stream:
                f.write(c.response); f.flush()
        msg = f"Finished writing to {path.name}."
        await send(type="token", value=msg)
        return msg

    async def confirm(self, key, yes, send):
        item = self.pending.pop(key, None)
        if item:
            result = await asyncio.to_thread(tools.run, *item) if yes else "Cancelled."
            await send(type="action", name=item[0], result=result)
