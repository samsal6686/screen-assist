# Screen Assist

Screenshot → AI answer helper for macOS.

> **New to Terminal or coding?** Follow the step-by-step guide in
> [GETTING_STARTED.md](GETTING_STARTED.md). It covers everything you need to install.

**Click the viewfinder icon in the menu bar** (top right of the screen) and pick what
kind of answer you want:

- **Short answers (list)**: a numbered list of many short answers (or one per quiz question)
- **One detailed answer**: a single thorough answer with the reasoning
- **Select a region instead**: the same two choices, for part of the screen

It screenshots the screen, shows *Thinking…* next to the icon, and streams the answer
into a popover under the icon. The popover stays open until you ask the next question
(or choose **Dismiss answer**).

## Requirements

- A Mac (macOS only: it uses the menu bar and `screencapture`)
- Python 3.9 or newer (the one in Apple's developer tools, `xcode-select --install`, works)
- One of these for the AI:
  - [Claude Code](https://claude.com/claude-code) installed and logged in (default: uses
    your Claude subscription, no API key needed), or
  - an Anthropic API key (`SA_BACKEND=claude`), or
  - [Ollama](https://ollama.com) for a free local model (`SA_BACKEND=ollama`)

## Install

```bash
git clone https://github.com/samsal6686/screen-assist.git
cd screen-assist
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

## Run

```bash
.venv/bin/python screen_assist.py
```

By default it uses your Claude subscription through the `claude` command with the fast
Haiku model, so answers take a second or two. Use `SA_CLI_MODEL=sonnet` for harder
questions, `SA_BACKEND=claude` with an `ANTHROPIC_API_KEY` for the API, or
`SA_BACKEND=ollama` for a free local model. Keep the terminal open while it runs.

## macOS permissions

In System Settings → Privacy & Security, give the app you launch it from (Terminal,
iTerm or VS Code) **Screen Recording** and **Accessibility / Input Monitoring**,
then restart that app.

## Hotkeys

| Keys | Action |
|---|---|
| Ctrl+Shift+A | whole screen, short answers (list) |
| Ctrl+Shift+D | whole screen, one detailed answer |
| Ctrl+Shift+S | select a region, short answers |
| Ctrl+Shift+H | hide / show the answer |
| Ctrl+Shift+Q | quit |

## Settings (environment variables)

- `SA_BACKEND`: `cli` (default, your Claude subscription), `claude` (API key) or `ollama`
- `SA_CLI_MODEL`: `haiku` (default, fastest), `sonnet` or `opus`
- `SA_CLAUDE_MODEL`: default `claude-sonnet-5-5`
- `SA_EFFORT`: `low`, `medium` (default) or `high`
- `SA_OLLAMA_MODEL`: default `qwen2.5vl:7b`
