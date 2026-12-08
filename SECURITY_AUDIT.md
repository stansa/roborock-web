# Security and privacy audit

V2 stays local-first. This review covers the tree in `roborock-web-V2` as of this change. It did not include a live login, so `data/` was not created and no token was inspected.

## Credentials and tokens

- Sign-in still uses the Roborock email code. The session python-roborock returns is written to `data/session.json`.
- `server.py` sets umask `077` before a real (non-demo) start. `secure_data_dir` creates `data/` as mode `0700` and tightens files already in it to `0600`.
- `robot.py` writes the session through a temp file and `chmod 0600`.
- `data/` is gitignored. Do not copy it into a commit, a screenshot, or a bug report. It holds the account session, the robot local key, maps, and history.
- The AI key, if you save one, is `data/ai.json`, also mode `0600`. An older `data/anthropic.json` is still read and treated as an Anthropic key. The settings API reports the provider and whether a key is configured. It does not return the key. A custom API address must be https, or http on localhost. Covered by `tests/test_ai.py`.

## Local API

- Default bind is `127.0.0.1:8765`.
- Every request checks the Host header against localhost, loopback, a bare IP, a `.local` name, or `ROBOROCK_WEB_HOSTS`. That blocks a DNS-rebinding name pointed at the loopback address.
- State-changing requests with an `Origin` header must come from the same host, or from another loopback name. A page on another site cannot post a command through the browser.
- `--host 0.0.0.0` still has no password. Anyone who can open the port can start a clean, change settings, and read the map. Leave that flag off unless the network is one you trust. This is unchanged from V1 and is not fixed by adding an account system.
- `/api/restart` refuses non-loopback clients. Under pytest the process is not marked restartable, so the route returns 409.

## What leaves the machine

| Data | Where it goes |
|---|---|
| Login code, session, robot commands, maps, status | Roborock cloud when the local channel is down, and the robot on the LAN when the local channel is up. Maps are fetched through the library's map command. This is required to control the robot. |
| Page, CSS, scripts, icons | Served by this process. `static/index.html` no longer loads Google Fonts. Fonts are the system stack in `static/styles.css`. |
| Room names, the text you type, and cleaning history | The AI provider you pick (xAI, OpenAI, Anthropic, or an OpenAI-compatible URL), only after you save a key or set that provider's environment variable. The model may only return actions on a fixed allow-list. You still have to press Run. |
| New dock, carpet, off-peak, and room-mode actions | Not added to the AI allow-list. The assistant cannot change those. |
| Map images, room nicknames, freshness, suspects | `data/` on this computer. |

No analytics endpoint, no extra cloud SDK, and no telemetry flag were added.

## Logging

- A non-demo start appends to `data/app.log` (1 MB, two backups). Connection errors can include robot addresses. The file is under `data/`, so the directory mode applies.
- Setting reads log the command name and the exception when a robot refuses a command. They should not log the session token. Do not attach `app.log` to a public issue without reading it.
- Demo mode does not open `data/app.log`.

## Dependency surface

- Python: FastAPI, uvicorn, python-roborock 7.38.0, and optional `anthropic` for the Anthropic provider. `anthropic` is imported only when that provider is used. xAI and OpenAI-compatible calls use the Python standard library. No extra AI SDK was added.
- The SmartPlan fix wraps `get_water_modes` in memory. It does not write site-packages and it does not phone home.
- Frontend build tools (TypeScript, esbuild, three.js) run on your machine at build time. three.js is bundled. The browser does not fetch it from a CDN.
- `npm ci` and the first Node download talk to the npm and Node registries. That is install-time only.

## Findings

| Item | Result |
|---|---|
| Session file permissions | Kept from V1. `0600` file, `0700` directory, umask `077` |
| Google Fonts | Removed. The page no longer contacts `fonts.googleapis.com` or `fonts.gstatic.com` |
| SmartPlan hidden by a localStorage toggle | Removed. The device flag is the switch |
| Third-party AI | Still opt-in. New setting commands were not given to the model |
| LAN exposure without a password | Still true for `--host 0.0.0.0`. Documented, not redesigned |
| Map backup command | Not wired. A bad payload can replace stored maps |
| Credentials in the repo | None added. `data/` is ignored |

No credential, map, or history was sent anywhere during the tests. Tests use the in-process demo and mocked model responses.
