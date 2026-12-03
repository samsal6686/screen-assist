# Getting started with Screen Assist

Screen Assist adds a small icon to the top-right of your Mac's screen. Click it, and it
reads whatever is on your screen and answers the question it sees.

This guide assumes you've never used Terminal before. Setup takes about 15 minutes, and
you only do it once.

## What you need

- **A Mac**
- **An internet connection**
- **A paid Claude account**, such as Claude Pro or Max ([claude.com/pricing](https://claude.com/pricing)).
  Screen Assist uses it to answer your questions.

You don't need to install anything else in advance. The steps below cover it.

---

## Step 1: Open Terminal

Terminal is an app that comes with every Mac. You type (or paste) commands into it.

1. Press **Command (⌘) + Space** to open Spotlight search.
2. Type **Terminal** and press **Return**.

A window with text appears. Leave it open.

> **How to run a command:** copy a grey box from this guide, click inside the Terminal
> window, paste with **⌘ + V**, then press **Return**.

## Step 2: Install Apple's free developer tools

These include two programs Screen Assist needs: **git** (which downloads the app) and
**Python** (which runs it).

```bash
xcode-select --install
```

- A pop-up appears. Click **Install**, then **Agree**.
- Wait for it to finish. This can take 5 to 10 minutes.
- If Terminal says **"already installed"**, you already have them. Go on to step 3.

## Step 3: Install Claude Code and sign in

Claude Code is the program that connects Screen Assist to your Claude account.

```bash
curl -fsSL https://claude.ai/install.sh | bash
```

When it finishes:

1. **Quit Terminal completely** (press **⌘ + Q**) and open it again, as in step 1.
2. Run this command to sign in:
   ```bash
   claude
   ```
3. Follow what it says on screen. It opens your web browser so you can sign in to your
   Claude account.
4. When it says you're signed in, type `/exit` and press **Return**.

## Step 4: Download Screen Assist

```bash
cd ~ && git clone https://github.com/samsal6686/screen-assist.git
```

This creates a folder called **screen-assist** in your home folder.

## Step 5: Set it up

```bash
cd ~/screen-assist && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
```

You'll see a lot of text scroll by. Wait until Terminal is ready for a new command
again (about a minute).

## Step 6: Start Screen Assist

```bash
cd ~/screen-assist && .venv/bin/python screen_assist.py
```

- A **viewfinder icon** (four corner brackets with a dot) appears at the **top right**
  of your screen, near the clock.
- **Keep this Terminal window open** while you use Screen Assist. Closing it quits the
  app. You can minimize it with **⌘ + M**.

## Step 7: Give it permission to see your screen (first time only)

The first time you ask a question, your Mac asks whether Terminal can record your
screen. Screen Assist needs this to take the screenshot.

1. Click **Open System Settings** (or go to  **Apple menu → System Settings →
   Privacy & Security → Screen & System Audio Recording**).
2. Turn on the switch next to **Terminal**.
3. When asked, click **Quit & Reopen**.
4. Start Screen Assist again (run the step 6 command).

---

## How to use it

1. Open whatever has the question: a web page, a document, a quiz.
2. Click the **viewfinder icon** at the top right.
3. Choose one:
   - **Short answers (list)**: a numbered list of short answers
   - **One detailed answer**: one longer answer that explains the reasoning
   - **Select a region instead**: drag a box around just the part you want answered
4. "Thinking…" appears next to the icon. After a few seconds the answer appears just
   below it.
5. The answer stays until you click the icon again for a new question. You can also
   choose **Dismiss answer** from the icon's menu.

**To quit:** click the icon and choose **Quit Screen Assist**, or close the Terminal
window.

## Starting it again later

Each time you want to use Screen Assist, open Terminal (step 1) and run:

```bash
cd ~/screen-assist && .venv/bin/python screen_assist.py
```

## Getting the newest version

```bash
cd ~/screen-assist && git pull && .venv/bin/pip install -r requirements.txt
```

---

## If something goes wrong

**I don't see the icon.**
Check that the Terminal window from step 6 is still open. On MacBooks with a notch
(the black area at the top center of the screen), icons can hide behind it. Try
quitting a few other menu bar apps.

**Terminal says `command not found: claude`.**
Quit Terminal completely (**⌘ + Q**), open it again, and retry. If it still happens,
repeat step 3.

**The answer says "claude command failed" or asks you to log in.**
Run `claude` in Terminal, sign in again, then type `/exit`.

**It says "Screen capture blocked", or the answer is about a blank screen.**
Screen Assist doesn't have permission to see your screen yet. Repeat step 7, and make
sure you reopened Terminal afterwards.

**Terminal says `xcrun: error` or `git: command not found`.**
The developer tools from step 2 aren't installed yet. Run step 2 again and let it
finish.

**Optional: keyboard shortcuts.**
Screen Assist also has shortcuts, such as **Control + Shift + A** for short answers.
They need extra permission: in **System Settings → Privacy & Security**, turn on
**Terminal** under both **Accessibility** and **Input Monitoring**, then quit and reopen
Terminal. The icon works without this.

## Removing Screen Assist

Quit it, then delete the **screen-assist** folder from your home folder (in Finder,
press **⌘ + Shift + H** to open your home folder).
