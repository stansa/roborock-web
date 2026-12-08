# Migration and install

V2 is this repository.

Do not replace a working V1 checkout if you still have one somewhere else. This workspace did not contain a second copy. The app here was updated in place and is no longer the unmodified upstream tree.

## What moves across

If a V1 folder has a `data/` directory you want to keep using:

1. Quit V1.
2. Copy `data/` into this repository's `data/` directory.
3. Leave the copy mode as your user can read it. On launch, the server tightens `data/` to `0700` and the files to `0600`.

That folder holds `session.json` (Roborock login), `ai.json` (only if you use the assistant), `room_names.json`, `history-*.json`, `map-*.json`, and `app.log`. An older `anthropic.json` is still accepted as an Anthropic key. None of it should be committed. `data/` is in `.gitignore`.

If you do not copy `data/`, V2 starts signed out and asks for an email code. This workspace currently has no `data/` directory.

`.venv/` from V1 should not be copied. V2 pins `python-roborock==7.38.0` and creates its own virtualenv. Do not patch files inside `.venv`. SmartPlan is applied by `compat/clean_modes.py` when `robot.py` imports.

## macOS 27 Golden Gate

This Mac now has Homebrew Python 3.14.10 (`/opt/homebrew/bin/python3.14`) and Node 26.14.0. The project virtualenv was rebuilt with that Python. Homebrew also upgraded Node from 18.5.0, which did not start, and installed the libraries Node 26 needs.

1. Python 3.14.10 and Node 26 are already installed. A later machine needs `brew install python@3.14` and a current `brew install node` (or `brew upgrade node`).
2. Confirm `python3.14 --version` prints 3.14.10 and `node -e 'process.exit(0)'` exits 0.
3. Launch:

```bash
./start.command --demo --no-browser
```

Demo mode needs no account. Pick **QX Revo Max (demo)** or **S7 (demo)** in the device list. Dock, SmartPlan, carpet behavior, and off-peak controls show on the QX profile only.

4. For the real robots, stop the demo and start again:

```bash
./start.command --no-browser
```

Open http://localhost:8765 and sign in with the Roborock app email. The code arrives by email. Mi Home accounts do not work.

`start.command` creates `.venv` with the first of `python3.14`, `python3.13`, `python3.12`, `python3.11`, or `uv`, installs `requirements.txt`, and builds `static/dist`. Later launches reuse `.venv`.

## Tests

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
npm run typecheck
```

`requirements-dev.txt` includes the app requirements plus pytest and httpx. `anthropic` is installed with the app requirements because the Anthropic provider imports it. The assistant still does nothing until you add a key for xAI, OpenAI, Anthropic, or another OpenAI-compatible API.

## Flags

| Flag | |
|---|---|
| `--demo` | QX Revo Max and S7 stand-ins |
| `--port 8765` | Other port |
| `--host 0.0.0.0` | Reachable on your LAN, with no password |
| `--no-browser` | Do not open a window |
| `--debug` | Verbose logs in the terminal and, outside demo mode, in `data/app.log` |
