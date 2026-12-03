#!/usr/bin/env python3
"""
Screen Assist: a small personal screenshot -> AI answer helper for macOS.

Menu bar: click the viewfinder icon at the top right of the screen and pick
the kind of answer you want:
  Short answers (list)   one short answer per question, as a numbered list
  One detailed answer    a single thorough answer with the reasoning
It screenshots the screen and shows the answer in a popover under the icon,
which stays open until you ask the next question.

Hotkeys (work from any app):
  Ctrl+Shift+A   whole screen, short answers (list)
  Ctrl+Shift+D   whole screen, one detailed answer
  Ctrl+Shift+S   drag to select a region, short answers (Esc cancels)
  Ctrl+Shift+H   hide / show the answer window
  Ctrl+Shift+Q   quit

Config (environment variables):
  SA_BACKEND        "cli" (default): uses your Claude subscription through the
                      `claude` command (Claude Code), no API key needed
                    "claude": Anthropic API, needs ANTHROPIC_API_KEY
                    "ollama": free local model
  SA_CLI_MODEL      model for the cli backend: haiku (default, fastest) | sonnet | opus
  SA_CLAUDE_MODEL   default: claude-sonnet-5-5
  SA_EFFORT         low | medium (default) | high
  SA_OLLAMA_MODEL   default: qwen2.5vl:7b
"""
from __future__ import annotations

import base64
import io
import json
import multiprocessing as mp
import os
import queue
import shutil
import subprocess
import tempfile
import threading
import time
import urllib.request
import tkinter as tk
from multiprocessing.process import BaseProcess
from multiprocessing.queues import Queue as MPQueue
from typing import Any, Callable, Literal, cast

from PIL import Image

BACKEND = os.environ.get("SA_BACKEND", "cli").lower()
CLI_MODEL = os.environ.get("SA_CLI_MODEL", "haiku")
CLAUDE_MODEL = os.environ.get("SA_CLAUDE_MODEL", "claude-sonnet-5-5")
Effort = Literal["low", "medium", "high"]
_effort = os.environ.get("SA_EFFORT", "medium").lower()
EFFORT: Effort = (cast(Effort, _effort) if _effort in ("low", "medium", "high")
                  else "medium")
OLLAMA_MODEL = os.environ.get("SA_OLLAMA_MODEL", "qwen2.5vl:7b")
OLLAMA_URL = os.environ.get("SA_OLLAMA_URL", "http://localhost:11434/api/chat")
POPOVER_WIDTH, POPOVER_MAX_HEIGHT = 380, 420  # answer popover size (points)
MAX_EDGE = 1568  # downscale big Retina screenshots; keeps requests fast and cheap

SYSTEM_PROMPT = (
    "You are a screen assistant. The user sends a screenshot of their screen. Find "
    "the questions, problems, or tasks visible on screen and answer them in the "
    "format the user asks for. The user can already see their screen, so never just "
    "repeat or transcribe the question or other on-screen text: always give the "
    "actual answer. If a question asks for examples, types, options or steps, "
    "provide them. Ignore the menu bar and this assistant's own window. If no "
    "question is visible, briefly describe what is on screen and what might help. "
    "Write plain text only: no Markdown, no asterisks, no # headers."
)
# What to ask for in each answer style (picked from the menu bar icon or a hotkey).
STYLE_PROMPTS = {
    "list": (
        "Reply with a numbered list of many short answers to the question in this "
        "screenshot: one answer per line, each just a few words.\n"
        "- Give 8 to 12 different answers that each fulfil the question, e.g. for "
        "questions asking for examples, ideas, types, options, phrases, names or ways "
        "to do something. Never give only one, and never put several answers on one "
        "line separated by commas: each answer gets its own numbered line.\n"
        "- Only when a question has exactly one correct answer (a calculation, a single "
        "fact, a multiple-choice pick) give just that answer.\n"
        "- If several questions each have one correct answer (like a quiz), just give "
        "one numbered line per question, with its answer.\n"
        "- If two or more open questions are visible, write 'Question 1', 'Question 2' "
        "and so on, each on its own line, with that question's numbered answers under "
        "it. With only one question, use no heading.\n"
        "No explanations, no introduction, and never repeat the question itself."
    ),
    "detailed": (
        "Give one thorough answer to the question or task shown in this screenshot. "
        "Put the final answer on the first line, then explain the reasoning step by "
        "step in a few clear paragraphs."
    ),
}
STYLE_LABELS = {"list": "short answers", "detailed": "detailed answer"}

HELP = (
    "Ready.\n\n"
    "Ctrl+Shift+A  full screen, short answers\n"
    "Ctrl+Shift+D  full screen, detailed answer\n"
    "Ctrl+Shift+S  select a region, short answers\n"
    "Ctrl+Shift+H  hide / show\n"
    "Ctrl+Shift+Q  quit\n"
)

# macOS virtual keycodes (layout-independent, so modifiers can't garble them)
VK_ACTIONS = {0: "full:list", 2: "full:detailed", 1: "region:list",  # A, D, S
              4: "toggle", 12: "quit"}                                 # H, Q


# ---------------------------------------------------------------- helper processes
def exit_with_parent() -> None:
    """Quits this helper process if the main app dies, so no stray icon is left behind."""
    parent = os.getppid()

    def watch() -> None:
        while True:
            time.sleep(1)
            if os.getppid() != parent:  # parent gone: we were re-parented to launchd
                os._exit(0)
    threading.Thread(target=watch, daemon=True).start()


# ---------------------------------------------------------------- hotkeys
def hotkey_process(out_q: MPQueue[str]) -> None:
    """Runs pynput in its own process so it never fights Tk for the Cocoa main thread."""
    from pynput import keyboard  # type: ignore[import-untyped]

    exit_with_parent()

    K = keyboard.Key
    mod_names = {"ctrl": "ctrl", "ctrl_l": "ctrl", "ctrl_r": "ctrl",
                 "shift": "shift", "shift_l": "shift", "shift_r": "shift",
                 "cmd": "cmd", "cmd_l": "cmd", "cmd_r": "cmd",
                 "alt": "alt", "alt_l": "alt", "alt_r": "alt"}
    mods_map = {getattr(K, n): m for n, m in mod_names.items() if hasattr(K, n)}
    held: set[str] = set()

    def on_press(key: Any) -> None:
        m = mods_map.get(key)
        if m:
            held.add(m)
            return
        vk = getattr(key, "vk", None)
        if held == {"ctrl", "shift"} and vk in VK_ACTIONS:
            out_q.put(VK_ACTIONS[vk])

    def on_release(key: Any) -> None:
        m = mods_map.get(key)
        if m:
            held.discard(m)

    with keyboard.Listener(on_press=on_press, on_release=on_release) as listener:
        listener.join()


# ---------------------------------------------------------------- menu bar
ICON_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "menubar_icon.png")


def make_icon() -> None:
    """Draws a small viewfinder icon (corner brackets + dot) for the menu bar."""
    from PIL import ImageDraw

    s, w, arm = 44, 4, 13  # 22pt @2x
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    black = (0, 0, 0, 255)
    p = 4
    for x, y, dx, dy in [(p, p, 1, 1), (s - p - 1, p, -1, 1),
                         (p, s - p - 1, 1, -1), (s - p - 1, s - p - 1, -1, -1)]:
        d.line([(x, y), (x + dx * arm, y)], fill=black, width=w)
        d.line([(x, y), (x, y + dy * arm)], fill=black, width=w)
    c, r = s // 2, 6
    d.ellipse([c - r, c - r, c + r, c + r], fill=black)
    img.save(ICON_PATH)


def menubar_process(out_q: MPQueue[str], status_q: MPQueue[str]) -> None:
    """Menu bar icon in its own process.

    Left-click: screenshot the whole screen right away and ask about it.
    Right-click (or Ctrl-click): menu with region select, show/hide and quit.
    The main process reports progress on status_q:
      "busy"            a capture is starting: close the popover, show "Thinking…"
      "start"           screenshot taken: open the popover with a "Thinking…" note
      "append\0<text>"  more answer text to show in the popover
      "done"            answer finished: the popover stays open until the next click
      "idle"            cancelled: close the popover
    """
    # PyObjC creates these names at runtime, so linters can't see them: not real errors
    # pylint: disable=no-name-in-module
    from AppKit import (  # type: ignore[import-untyped]
        NSApplication, NSApplicationActivationPolicyAccessory, NSColor, NSFont, NSImage,
        NSMenu, NSMenuItem, NSPopover, NSScrollView, NSStatusBar, NSTextView,
        NSVariableStatusItemLength, NSViewController)
    from Foundation import NSObject, NSTimer  # type: ignore[import-untyped]
    # pylint: enable=no-name-in-module

    app = NSApplication.sharedApplication()
    app.setActivationPolicy_(NSApplicationActivationPolicyAccessory)  # no Dock icon

    if not os.path.exists(ICON_PATH):
        make_icon()

    class Controller(NSObject):  # type: ignore[misc]
        item: Any = None
        menu: Any = None
        popover: Any = None
        text_view: Any = None
        answer: str = ""

        # ---- answer popover: stays open until the icon is clicked again
        def set_answer(self, text: str) -> None:
            self.answer = text
            tv = self.text_view
            tv.setString_(text)
            tv.setFont_(NSFont.systemFontOfSize_(13))
            tv.setTextColor_(NSColor.labelColor())
            # grow the popover to fit the text, up to a maximum height
            tv.layoutManager().ensureLayoutForTextContainer_(tv.textContainer())
            used = tv.layoutManager().usedRectForTextContainer_(tv.textContainer())
            height = min(max(used.size.height + 24, 44), POPOVER_MAX_HEIGHT)
            self.popover.setContentSize_((POPOVER_WIDTH, height))

        def open_popover(self) -> None:
            if not self.popover.isShown():
                button = self.item.button()
                self.popover.showRelativeToRect_ofView_preferredEdge_(
                    button.bounds(), button, 1)  # 1 = NSMinYEdge: just below the icon

        def close_popover(self) -> None:
            if self.popover.isShown():
                self.popover.close()

        def dismiss_(self, _sender: Any) -> None:
            self.close_popover()

        # menu choices (the old answer closes once the new capture starts)
        def fullList_(self, _sender: Any) -> None:
            out_q.put("full:list")

        def fullDetailed_(self, _sender: Any) -> None:
            out_q.put("full:detailed")

        def regionList_(self, _sender: Any) -> None:
            out_q.put("region:list")

        def regionDetailed_(self, _sender: Any) -> None:
            out_q.put("region:detailed")

        def toggle_(self, _sender: Any) -> None:
            out_q.put("toggle")

        def quit_(self, _sender: Any) -> None:
            out_q.put("quit")

        def tick_(self, _timer: Any) -> None:
            while True:
                try:
                    state = status_q.get_nowait()
                except queue.Empty:
                    return
                except (EOFError, OSError):
                    NSApplication.sharedApplication().terminate_(None)
                    return
                kind, _, text = state.partition("\0")
                button = self.item.button()
                if kind == "busy":
                    self.close_popover()  # keep it out of the screenshot
                    button.setTitle_(" Thinking…")
                elif kind == "start":
                    self.set_answer("Screenshot taken. Thinking…")
                    self.open_popover()
                    self.answer = ""  # first answer text replaces the note
                elif kind == "append":
                    self.set_answer(self.answer + text)
                elif kind == "done":
                    button.setTitle_("")
                elif kind == "idle":
                    button.setTitle_("")
                    self.close_popover()

    exit_with_parent()
    ctrl = Controller.alloc().init()

    item = NSStatusBar.systemStatusBar().statusItemWithLength_(NSVariableStatusItemLength)
    icon = NSImage.alloc().initWithContentsOfFile_(ICON_PATH)
    icon.setSize_((18, 18))
    icon.setTemplate_(True)  # adapts to light / dark menu bar
    button = item.button()
    button.setImage_(icon)
    button.setImagePosition_(2)  # NSImageLeft: icon, then the "Thinking…" text
    button.setToolTip_("Screen Assist: click to answer what's on screen")

    def add(target_menu: Any, title: str | None, sel: str | None = None) -> Any:
        if title is None:
            target_menu.addItem_(NSMenuItem.separatorItem())
            return None
        mi = NSMenuItem.alloc().initWithTitle_action_keyEquivalent_(title, sel, "")
        if sel:
            mi.setTarget_(ctrl)
        target_menu.addItem_(mi)
        return mi

    # clicking the icon opens this menu: pick the kind of answer, then it captures
    menu = NSMenu.alloc().init()
    add(menu, "Short answers (list)   ⌃⇧A", "fullList:")
    add(menu, "One detailed answer   ⌃⇧D", "fullDetailed:")
    region_menu = NSMenu.alloc().init()
    add(region_menu, "Short answers (list)   ⌃⇧S", "regionList:")
    add(region_menu, "One detailed answer", "regionDetailed:")
    add(menu, "Select a region instead").setSubmenu_(region_menu)
    add(menu, None)
    add(menu, "Dismiss answer", "dismiss:")
    add(menu, "Show / hide window   ⌃⇧H", "toggle:")
    add(menu, None)
    add(menu, "Quit Screen Assist   ⌃⇧Q", "quit:")
    item.setMenu_(menu)

    # answer popover: a scrollable, selectable text view (so you can copy from it)
    scroll = NSScrollView.alloc().initWithFrame_(((0, 0), (POPOVER_WIDTH, 120)))
    scroll.setHasVerticalScroller_(True)
    scroll.setDrawsBackground_(False)
    text_view = NSTextView.alloc().initWithFrame_(((0, 0), (POPOVER_WIDTH, 120)))
    text_view.setEditable_(False)
    text_view.setSelectable_(True)
    text_view.setDrawsBackground_(False)
    text_view.setTextContainerInset_((8, 10))
    text_view.setVerticallyResizable_(True)
    text_view.setHorizontallyResizable_(False)
    text_view.setAutoresizingMask_(2)  # NSViewWidthSizable
    text_view.textContainer().setWidthTracksTextView_(True)
    scroll.setDocumentView_(text_view)
    controller = NSViewController.alloc().init()
    controller.setView_(scroll)
    popover = NSPopover.alloc().init()
    popover.setContentViewController_(controller)
    popover.setBehavior_(0)  # application-defined: clicking elsewhere doesn't close it
    popover.setAnimates_(False)  # close instantly, before the next screenshot

    ctrl.item, ctrl.menu, ctrl.popover, ctrl.text_view = item, menu, popover, text_view
    NSTimer.scheduledTimerWithTimeInterval_target_selector_userInfo_repeats_(
        0.05, ctrl, "tick:", None, True)
    app.run()


# ---------------------------------------------------------------- capture
def capture(mode: str) -> str | None:
    """Returns base64 PNG of the screen (or a selected region), or None if cancelled."""
    fd, path = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    try:
        cmd = ["screencapture", "-x"]           # -x: no shutter sound
        if mode == "region":
            cmd.append("-i")                    # interactive drag-select
        cmd.append(path)
        res = subprocess.run(cmd, check=False, capture_output=True, text=True)
        if "could not create image" in (res.stderr or ""):
            raise RuntimeError(
                "Screen capture blocked. Grant Screen Recording to your terminal app in "
                "System Settings > Privacy & Security > Screen Recording, then restart it.")
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            return None                         # user pressed Esc
        with Image.open(path) as raw:
            img = raw.convert("RGB")       # convert() loads the pixels
    finally:
        if os.path.exists(path):
            os.remove(path)

    img.thumbnail((MAX_EDGE, MAX_EDGE))
    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return base64.b64encode(buf.getvalue()).decode()


# ---------------------------------------------------------------- models
def ask_claude(b64: str, prompt: str, emit: Callable[[str], None]) -> None:
    import anthropic

    client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY
    # Thinking is on by default and counts toward max_tokens, so leave headroom.
    # Medium effort keeps answers quick; set SA_EFFORT=high for harder problems.
    with client.beta.messages.stream(
        model=CLAUDE_MODEL,
        max_tokens=16000,
        output_config={"effort": EFFORT},
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",  # retry on a fallback model if this one declines
        system=SYSTEM_PROMPT,
        messages=[{
            "role": "user",
            "content": [
                {"type": "image",
                 "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                {"type": "text", "text": prompt},
            ],
        }],
    ) as stream:
        for text in stream.text_stream:
            emit(text)
        final = stream.get_final_message()
    if final.stop_reason == "refusal":
        emit("\n\n[The model declined to answer this one.]")
    elif final.stop_reason == "max_tokens":
        emit("\n\n[Answer was cut off: hit the token limit.]")


def ask_ollama(b64: str, prompt: str, emit: Callable[[str], None]) -> None:
    body = json.dumps({
        "model": OLLAMA_MODEL,
        "stream": True,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt, "images": [b64]},
        ],
    }).encode()
    req = urllib.request.Request(OLLAMA_URL, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        for line in resp:
            if not line.strip():
                continue
            chunk = json.loads(line)
            emit(chunk.get("message", {}).get("content", ""))
            if chunk.get("done"):
                break


def find_claude_cli() -> str | None:
    """Finds the `claude` command, even when launched without a full shell PATH."""
    found = shutil.which("claude")
    if found:
        return found
    for path in ("~/.local/bin/claude", "~/.claude/local/claude",
                 "/usr/local/bin/claude", "/opt/homebrew/bin/claude"):
        path = os.path.expanduser(path)
        if os.access(path, os.X_OK):
            return path
    return None


def ask_claude_cli(b64: str, prompt: str, emit: Callable[[str], None]) -> None:
    """Asks Claude through the `claude` command, so it runs on your subscription."""
    claude = find_claude_cli()
    if claude is None:
        raise RuntimeError("Couldn't find the `claude` command. Install Claude Code, "
                           "or use SA_BACKEND=claude / ollama.")
    message = {"type": "user", "message": {"role": "user", "content": [
        {"type": "image",
         "source": {"type": "base64", "media_type": "image/png", "data": b64}},
        {"type": "text", "text": prompt},
    ]}}
    cmd = [claude, "-p", "--model", CLI_MODEL,
           "--input-format", "stream-json", "--output-format", "stream-json",
           "--verbose", "--include-partial-messages",
           "--tools", "",                    # just look and answer: no file access
           "--no-session-persistence",       # don't fill your session history
           "--system-prompt", SYSTEM_PROMPT]
    # without an API key in its environment, `claude` uses your logged-in subscription
    env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, text=True, env=env,
                          cwd=tempfile.gettempdir()) as proc:
        assert proc.stdin and proc.stdout and proc.stderr
        proc.stdin.write(json.dumps(message) + "\n")
        proc.stdin.close()
        streamed = False
        result: dict[str, Any] = {}
        for line in iter(proc.stdout.readline, ""):
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "stream_event":
                inner = event.get("event", {})
                delta = inner.get("delta", {})
                if inner.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                    emit(delta.get("text", ""))
                    streamed = True
            elif event.get("type") == "result":
                result = event
        err = proc.stderr.read()
        proc.wait()
    if result.get("is_error") or proc.returncode:
        detail = result.get("result") or err.strip() or f"exit code {proc.returncode}"
        raise RuntimeError(f"claude command failed: {detail}"
                           "  (Try running `claude` once in Terminal to log in.)")
    if not streamed:
        emit(str(result.get("result", "")))


ASK: Callable[[str, str, Callable[[str], None]], None]
if BACKEND == "ollama":
    ASK, MODEL_LABEL = ask_ollama, OLLAMA_MODEL
elif BACKEND == "claude":
    ASK, MODEL_LABEL = ask_claude, CLAUDE_MODEL
else:
    ASK, MODEL_LABEL = ask_claude_cli, f"Claude {CLI_MODEL} (subscription)"


# ---------------------------------------------------------------- UI
class App:
    BG, FG, DIM = "#1c1c1e", "#ececec", "#8e8e93"

    def __init__(self, hotkey_q: MPQueue[str], status_q: MPQueue[str],
                 procs: list[BaseProcess]) -> None:
        self.q: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.status_q = status_q  # tells the menu bar icon when we are busy
        self.procs = procs
        self.busy = False
        self.closing = False

        self.root = tk.Tk()
        self.root.title("Screen Assist")
        self.root.geometry("440x340+40+60")
        self.root.attributes("-topmost", True)
        self.root.attributes("-alpha", 0.95)
        self.root.configure(bg=self.BG)
        self.root.protocol("WM_DELETE_WINDOW", self.hide)  # red button just hides

        self.status = tk.Label(self.root, text=f"Model: {MODEL_LABEL}", anchor="w",
                               bg=self.BG, fg=self.DIM, padx=10, pady=6)
        self.status.pack(fill="x")

        frame = tk.Frame(self.root, bg=self.BG)
        frame.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        sb = tk.Scrollbar(frame)
        sb.pack(side="right", fill="y")
        self.text = tk.Text(frame, wrap="word", bg=self.BG, fg=self.FG,
                            insertbackground=self.FG, relief="flat",
                            highlightthickness=0, font=("Menlo", 13),
                            padx=6, pady=6, yscrollcommand=sb.set)
        self.text.pack(side="left", fill="both", expand=True)
        sb.config(command=self.text.yview)
        self.text.insert("end", HELP)

        # forward hotkey events from the child process into the UI queue
        def bridge() -> None:
            while True:
                try:
                    action = hotkey_q.get()
                except (EOFError, OSError):
                    return
                self.q.put(("hotkey", action))
        threading.Thread(target=bridge, daemon=True).start()

        self.root.after(30, self.poll)

    # window helpers
    def show(self) -> None:
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)

    def hide(self) -> None:
        self.root.withdraw()

    # main-thread event pump
    def poll(self) -> None:
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == "hotkey":
                    self.on_hotkey(val)
                elif kind == "start":
                    self.text.delete("1.0", "end")
                    label = STYLE_LABELS.get(val, "")
                    self.status.config(
                        text=f"Screenshot taken · thinking… ({label}, {MODEL_LABEL})")
                    self.status_q.put("start")
                    self.show()
                elif kind == "append":
                    self.text.insert("end", val)
                    self.text.see("end")
                    self.status_q.put("append\0" + val)
                elif kind == "done":
                    self.busy = False
                    self.status_q.put("idle" if val == "Cancelled." else "done")
                    self.status.config(text=val)
                    self.show()
                if self.closing:
                    return
        except queue.Empty:
            pass
        self.root.after(30, self.poll)

    def on_hotkey(self, action: str) -> None:
        if action == "quit":
            self.closing = True
            for p in self.procs:
                p.terminate()
            self.root.destroy()
        elif action == "toggle":
            if self.root.state() == "withdrawn":
                self.show()
            else:
                self.hide()
        elif action.split(":")[0] in ("full", "region") and not self.busy:
            self.busy = True
            self.status_q.put("busy")
            self.hide()  # keep our own window out of the screenshot
            self.root.after(250, lambda: threading.Thread(
                target=self.worker, args=tuple(action.split(":")), daemon=True).start())

    # background: capture + model call (never touches Tk directly)
    def worker(self, mode: str, style: str = "list") -> None:
        try:
            b64 = capture(mode)
            if b64 is None:
                self.q.put(("done", "Cancelled."))
                return
            self.q.put(("start", style))
            ASK(b64, STYLE_PROMPTS.get(style, STYLE_PROMPTS["list"]),
                lambda t: self.q.put(("append", t)))
            self.q.put(("done", "Done · ⌃⇧A short answers · ⌃⇧D detailed · ⌃⇧S region"))
        except Exception as e:  # show errors in the window instead of crashing
            self.q.put(("append", f"\n\n[error] {type(e).__name__}: {e}"))
            self.q.put(("done", "Error"))

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    if BACKEND == "claude":
        try:
            import anthropic  # noqa: F401  # pylint: disable=import-outside-toplevel,unused-import
        except ImportError:
            raise SystemExit(  # pylint: disable=raise-missing-from
                "API key mode needs the anthropic package (Python 3.10+): "
                ".venv/bin/pip install anthropic") from None
    if BACKEND == "claude" and not os.environ.get("ANTHROPIC_API_KEY"):
        raise SystemExit("Set ANTHROPIC_API_KEY first (or run with SA_BACKEND=cli).")
    if BACKEND not in ("claude", "ollama") and find_claude_cli() is None:
        raise SystemExit("Couldn't find the `claude` command (Claude Code). Install it, "
                         "or run with SA_BACKEND=ollama.")

    ctx = mp.get_context("spawn")
    action_q: MPQueue[str] = ctx.Queue()  # hotkeys and the menu bar icon both feed this
    status_q: MPQueue[str] = ctx.Queue()  # main -> menu bar icon: "busy" / "idle"
    procs: list[BaseProcess] = [
        ctx.Process(target=hotkey_process, args=(action_q,), daemon=True),
        ctx.Process(target=menubar_process, args=(action_q, status_q), daemon=True),
    ]
    for p in procs:
        p.start()
    try:
        App(action_q, status_q, procs).run()
    finally:
        for p in procs:
            if p.is_alive():
                p.terminate()


if __name__ == "__main__":
    main()
