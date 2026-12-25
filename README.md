# Nvidia Agent

A chat app for Windows that runs on your own PC and uses NVIDIA-hosted models with one NVIDIA API key.
A main model answers, and decides by itself when to call a coding or reasoning model, start sub-agents, search the web or work with your files.

## Features
- **Main brain:** answers simple questions directly and calls the coding or reasoning model when needed. Every step is shown live.
- **Sub-agents:** up to 8 per message (coding, reasoning, summary, research), 4 at the same time.
- **Web search:** every model can search and read pages, and answers name their sources. No extra key needed.
- **Files on your PC:** list, read, search, create, edit, move and delete. Manual mode asks before every action; Auto mode asks only for sensitive places. Deletes go to the Recycle Bin, and every action is logged with Undo.
- **Screen control (off by default):** the models can look at a window, or also click and type in it, if you allow it in Settings.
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
Off until you switch it on in Settings, under Screen control: *look* (pictures and button names of a window) or *control* (also click, type and open apps).

- It asks before it sends, buys, deletes or installs something, and before clicks it cannot name. It never types passwords and cannot use terminals, Windows security prompts or this app itself.
- Ctrl+Alt+Pause, Ctrl+Alt+Esc or the red Stop button ends it at once. Moving the mouse pauses it.
- The window it works in, its texts and the titles of your other windows are sent to NVIDIA.
- **It is new and makes mistakes.** So far it was tested on simulated windows and stand-ins, not with real clicks. Watch it, and keep important windows closed. Details: [docs/screen-control.md](docs/screen-control.md).

## Where things are kept
- **NVIDIA key:** in Windows Credential Manager, as `NvidiaAgent/nvapi_key`. It is never written to a file.
- **Settings, chat, notes, file backups and the log of screen control:** in `%LOCALAPPDATA%\NvidiaAgent`.

## Good to know
- What the models read, including your files, is sent to NVIDIA. Search words go to DuckDuckGo, or to Bing News and Wikipedia when that fails.
- NVIDIA's free keys are for testing and evaluation, and its list of models changes often. "Check models" in Settings shows which ones are gone.

## Layout
- `files/`: the app. `main.py` is the server and the models, `index.html` the page, `settings.py` the key and settings, `data.py` the database, `threads.py` the topics, `brain.py`, `branches.py` and `vectors.py` the Second Brain, `files.py` the file tools, `attach.py` attachments, `web.py` web search.
- `files/screenctl/`: screen control.
- `docs/`: how screen control works and what was tested.
- `tests/`: all checks, against stand-ins for NVIDIA and the web.

## Tests
In Git Bash, with the `.venv` from above:

```bash
source .venv/Scripts/activate
bash tests/runall.sh
```

They take about a minute and leave their test files in `NvidiaAgentTest` in your user folder, which you can delete.

## Credits
The topic threads and the Second Brain (`threads.py`, `brain.py`, `branches.py`) are adapted from Aldra.
