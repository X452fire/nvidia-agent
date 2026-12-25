# Nvidia Agent

A chat app for Windows that runs on your own PC and uses NVIDIA-hosted models with one NVIDIA API key.
A main model answers, and decides by itself when to call a coding or reasoning model, start sub-agents, search the web or work with your files.

## Features
- **Main brain:** answers simple questions directly and calls the coding or reasoning model when needed. Every step is shown live.
- **Sub-agents:** up to 8 per message (coding, reasoning, summary, research), 4 at the same time.
- **Web search:** every model can search and read pages, and answers name their sources. No extra key needed.
- **Files on your PC:** list, read, search, create, edit, move and delete. Manual mode asks before every action; Auto mode asks only for sensitive places on the disk. Deletes go to the Recycle Bin, and every action is logged with Undo.
- **Screen control (off by default):** the models can look at a window, or also click and type in it, if you allow it in Settings. A white glow around the screen shows when they do.
- **Voice (off by default):** talk with the AI, hear its answers, and interrupt it.
- **Attachments:** pictures, PDF, Word, Excel, PowerPoint and text files.
- **One long chat:** sorted into topics in the background, with older topics searchable by the models.
- **Second Brain:** short notes saved from the chat, shown as a list, a branch graph and an embedding map.

## Install and run
You need Windows 10 or 11, Python 3.11 or newer, and Edge or Chrome for the app window.

```powershell
git clone https://github.com/X452fire/nvidia-agent.git
cd nvidia-agent
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python files\main.py
```

The app opens in its own window (http://127.0.0.1:8792) and stops when you close it. Get a key at https://build.nvidia.com and paste it in Settings.

## Screen control
Off until you switch it on in Settings, under Screen control: *look* (it sees your screen and can bring windows to the front) or *control* (also click, type and open apps).

- In Manual mode it asks before it sends, buys, deletes or installs something, and before clicks it cannot name. **In Auto mode it asks nothing**, so choose Manual if you want to check risky clicks.
- In both modes it never types passwords or card details and cannot use terminals, Windows security prompts or this app itself.
- Ctrl+Alt+Pause, Ctrl+Alt+Esc or the red Stop button ends it at once. Your own mouse or keyboard pauses it; it goes on 3 seconds after you stop, or when you press Resume, with a fresh look at the screen.
- Messages you send while it works go into the running task, and the newest one counts.
- While it works, a white glow lies along the edges of the screen. It is not in your own screenshots. It can be switched off in Settings.
- It sees and uses your real screen, never a view of its own. "Switch to my Chrome window" brings the real window to the front.
- The AI decides by itself when to use it, as with web search, so it may look at your screen without being told to.
- It pastes words and sentences in one go and puts your clipboard back afterwards. Single keys are for shortcuts, menus and games.
- **Pictures of your whole screen, with everything that shows on it**, the texts of the window in front and the titles of your other windows are sent to NVIDIA. Only password managers, password fields of the window in front and apps on your own blocked list are black in the pictures.
- **It is new and makes mistakes.** The real mouse and keyboard were tested on one PC, in a test window, in Notepad and for switching to Chrome, and with a real model only a few times. Watch it, and keep important windows closed. Details: [docs/screen-control.md](docs/screen-control.md).

## Voice
Off until you switch it on in Settings, under Voice. Then a microphone button appears next to the message box.

- NVIDIA's speech services write down what you say and read the answers aloud. The main model does everything else, with the same tools and limits.
- Talking over an answer cuts it, and the models then know only what you heard. A spoken "yes" never approves anything.
- Everything the microphone hears counts as you talking, also a TV or other people. Manual mode is the safer choice with voice. English only.
- **Not tested yet** with a real microphone or with NVIDIA's live speech services, which were down while it was built. Details: [docs/voice.md](docs/voice.md).

## Where things are kept
- **NVIDIA key:** in Windows Credential Manager, as `NvidiaAgent/nvapi_key`. It is never written to a file.
- **Settings, chat, notes, file backups and the log of screen control:** in `%LOCALAPPDATA%\NvidiaAgent`.

## Good to know
- What the models read, including your files, is sent to NVIDIA, and so is what you say in a voice chat. Search words go to DuckDuckGo, or to Bing News and Wikipedia when that fails.
- NVIDIA's free keys are for testing and evaluation, and its list of models changes often. "Check models" in Settings shows which ones are gone.

## Layout
- `files/`: the app. `main.py` is the server and the models, `index.html` the page, `settings.py` the key and settings, `data.py` the database, `threads.py` the topics, `brain.py`, `branches.py` and `vectors.py` the Second Brain, `files.py` the file tools, `attach.py` attachments, `web.py` web search.
- `files/screenctl/`: screen control. `files/voice/`: voice.
- `docs/`: how screen control and voice work and what was tested.
- `tests/`: all checks, against stand-ins for NVIDIA and the web.

## Tests
In Git Bash, with the `.venv` from above:

```bash
source .venv/Scripts/activate
bash tests/runall.sh
```

They take about two minutes and leave their test files in `NvidiaAgentTest` in your user folder, which you can delete.

## Credits
The topic threads and the Second Brain (`threads.py`, `brain.py`, `branches.py`) are adapted from Aldra. The way a voice conversation flows, and the way you can step in during screen control, follow Aldra's.
