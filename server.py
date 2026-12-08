"""Small local web app for controlling a Roborock vacuum.

    python server.py            # real robot (sign in from the browser)
    python server.py --demo     # simulated Qrevo S, no account needed
"""

from __future__ import annotations

import argparse
import asyncio
import os
import secrets
import shutil
import subprocess
import sys
import ipaddress
import hashlib
import logging
from logging.handlers import RotatingFileHandler
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from ai import register_ai_routes
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from roborock.exceptions import RoborockException

ROOT = Path(__file__).parent
STATIC = ROOT / "static"
BUNDLE = STATIC / "dist" / "main.js"  # built from web/*.ts by `npm run build`


_fingerprint: tuple[float, str] | None = None  # (when, hash): /api/auth asks often


def code_fingerprint(max_age: float = 5.0) -> str:
    """Hash of the app's Python files, to notice updates made after the server started.
    Worked out again at most every `max_age` seconds."""
    global _fingerprint
    now = time.monotonic()
    if _fingerprint is None or now - _fingerprint[0] >= max_age:
        h = hashlib.sha1()
        for f in sorted(ROOT.glob("*.py")):
            h.update(f.read_bytes())
        _fingerprint = (now, h.hexdigest())
    return _fingerprint[1]


def ui_outdated() -> bool:
    """True when the TypeScript sources changed after the last build."""
    if not BUNDLE.exists():
        return True
    newest = max((f.stat().st_mtime for f in (ROOT / "web").rglob("*.ts")), default=0.0)
    return newest > BUNDLE.stat().st_mtime


EXTRA_HOSTS = {h.strip().lower() for h in os.environ.get("ROBOROCK_WEB_HOSTS", "").split(",") if h.strip()}


def _is_local(host: str) -> bool:
    return host in ("localhost", "127.0.0.1", "::1")


def _allowed_host(host: str) -> bool:
    if not host or _is_local(host) or host.endswith(".local") or host in EXTRA_HOSTS:
        return True
    try:
        ipaddress.ip_address(host)  # a bare address can't be a rebinding attack
        return True
    except ValueError:
        return False


def secure_data_dir(path: Path) -> None:
    """Keep data/ private: it holds the login, the robot's local key and your home's map."""
    path.mkdir(exist_ok=True)
    try:
        os.chmod(path, 0o700)
        for f in path.iterdir():
            if f.is_file():
                os.chmod(f, 0o600)
    except OSError:
        pass


def create_app(demo: bool) -> FastAPI:
    started_with = code_fingerprint(max_age=0)
    if demo:
        from demo import DemoService

        service: Any = DemoService()
    else:
        from robot import RoborockService

        service = RoborockService(ROOT / "data")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await service.start()
        yield
        await service.stop()

    app = FastAPI(title="Roborock", lifespan=lifespan, docs_url=None, redoc_url=None)
    # Mostly for opening it from another device: the script and map data shrink to about a third.
    app.add_middleware(GZipMiddleware, minimum_size=2048, compresslevel=5)

    @app.middleware("http")
    async def same_site_only(request: Request, call_next):
        # Stop other websites from reaching this server through the browser: DNS rebinding
        # (a hostile name pointed at 127.0.0.1) and cross-site posts. Names: localhost, IP
        # addresses, .local names and any listed in ROBOROCK_WEB_HOSTS.
        host = (request.headers.get("host") or "").rsplit(":", 1)[0].strip("[]").lower()
        if not _allowed_host(host):
            return JSONResponse({"detail": "Unknown host name"}, status_code=403)
        origin = request.headers.get("origin")
        if origin and request.method not in ("GET", "HEAD", "OPTIONS"):
            o = origin.split("://", 1)[-1].split("/", 1)[0].rsplit(":", 1)[0].strip("[]").lower()
            if o != host and not (_allowed_host(o) and _is_local(o) and _is_local(host)):
                return JSONResponse({"detail": "Cross-site request refused"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def revalidate_static(request: Request, call_next):
        # Always re-check UI files so a normal reload picks up changes.
        response = await call_next(request)
        if request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(RoborockException)
    async def roborock_error(_req: Request, exc: RoborockException):
        return JSONResponse({"detail": str(exc) or type(exc).__name__}, status_code=502)

    @app.exception_handler(ValueError)
    async def value_error(_req: Request, exc: ValueError):
        return JSONResponse({"detail": str(exc)}, status_code=400)

    async def ctrl(duid: str):
        try:
            return await service.controller(duid)
        except KeyError:
            raise HTTPException(404, "Robot not found") from None

    register_ai_routes(app, ctrl)
    register_restart_routes(app, service)

    # Cleaning Wrapped, the Freshness replay and AI room names.
    from ai import register_name_rooms

    register_name_rooms(app, ctrl)

    @app.get("/api/devices/{duid}/recap")
    async def recap(duid: str, days: int = 30):
        return await (await ctrl(duid)).recap(max(0, min(days, 3650)))

    @app.get("/api/devices/{duid}/timelapse")
    async def timelapse(duid: str, days: int = 30):
        return await (await ctrl(duid)).timelapse(max(1, min(days, 60)))

    @app.get("/api/auth")
    async def auth():
        # The UI files are always served fresh, but Python changes need a restart
        # and TypeScript changes need a rebuild (start.command does both).
        outdated = code_fingerprint() != started_with or ui_outdated()
        return {**service.auth_state(), "restart_needed": outdated, "boot": BOOT}

    @app.post("/api/auth/code")
    async def request_code(email: str = Body(..., embed=True), send: bool = Body(True, embed=True)):
        await service.request_code(email, send)
        return service.auth_state()

    @app.post("/api/auth/login")
    async def login(code: str = Body(..., embed=True)):
        await service.login(code)
        return service.auth_state()

    @app.post("/api/reconnect")
    async def reconnect():
        await service.reconnect()
        return service.auth_state()

    @app.post("/api/auth/logout")
    async def logout():
        await service.logout()
        return service.auth_state()

    @app.get("/api/devices")
    async def devices():
        return await service.devices()

    @app.get("/api/devices/{duid}/status")
    async def status(duid: str):
        return await (await ctrl(duid)).status()

    @app.get("/api/devices/{duid}/map")
    async def map_(duid: str, since: str | None = None, img: str | None = None):
        return await (await ctrl(duid)).map(since, img)

    @app.get("/api/devices/{duid}/settings")
    async def settings(duid: str):
        return await (await ctrl(duid)).settings()

    @app.get("/api/devices/{duid}/capabilities")
    async def capabilities(duid: str):
        return await (await ctrl(duid)).capabilities()

    @app.get("/api/devices/{duid}/obstacle-photo/{photo_id}")
    async def obstacle_photo(duid: str, photo_id: str):
        data, media = await (await ctrl(duid)).obstacle_photo(photo_id)
        return Response(content=data, media_type=media, headers={"Cache-Control": "private, max-age=300"})

    @app.get("/api/devices/{duid}/estimates")
    async def estimates(duid: str):
        return await (await ctrl(duid)).estimates()

    @app.get("/api/devices/{duid}/freshness")
    async def freshness(duid: str):
        return await (await ctrl(duid)).freshness()

    @app.get("/api/devices/{duid}/suspects")
    async def suspects(duid: str):
        return await (await ctrl(duid)).suspects()

    @app.post("/api/devices/{duid}/suspects/name")
    async def name_suspect(duid: str, x: int = Body(...), y: int = Body(...), name: str = Body("")):
        return await (await ctrl(duid)).name_suspect(x, y, name)

    @app.post("/api/devices/{duid}/action")
    async def action(duid: str, body: dict[str, Any] = Body(...)):
        name = body.pop("action", None)
        if not name:
            raise HTTPException(400, "Missing action")
        return await (await ctrl(duid)).action(name, body)

    @app.get("/")
    async def index():
        if not BUNDLE.exists():
            return HTMLResponse(
                "<p style='font:16px system-ui;margin:40px'>The interface isn't built yet. Start the app with "
                "<code>start.command</code>, or run <code>npm install</code> and <code>npm run build</code>.</p>",
                status_code=503,
            )
        return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-store"})

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--demo", action="store_true", help="run with a simulated robot")
    parser.add_argument("--host", default="127.0.0.1", help="use 0.0.0.0 to open it from your phone on the LAN")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--no-browser", action="store_true", help="don't open the browser on start")
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    global _RESTARTABLE
    _RESTARTABLE = True  # started as a program, so /api/restart may start it again
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    os.umask(0o077)  # files the app writes are readable by you only
    if not args.demo:
        secure_data_dir(ROOT / "data")
        # Also keep a log in data/, so connection trouble can be looked into afterwards.
        log_file = RotatingFileHandler(ROOT / "data" / "app.log", maxBytes=1_000_000, backupCount=2)
        log_file.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.getLogger().addHandler(log_file)
    url = f"http://localhost:{args.port}"
    print(f"\n  Roborock is running at {url}" + ("  (demo mode)" if args.demo else "") + "\n  Press Ctrl+C to stop.\n")
    if not args.no_browser:
        threading.Timer(1.2, webbrowser.open, [url]).start()
    uvicorn.run(create_app(args.demo), host=args.host, port=args.port, log_level="warning")


# ---------- one-click restart (the "This app was updated" banner) ----------

BOOT = secrets.token_hex(6)  # new on every start; a restart keeps the pid, so the page watches this
_RESTARTABLE = False  # only when started through main(), never under a test runner
_LOGGER = logging.getLogger("server")


def _is_loopback(addr: str | None) -> bool:
    try:
        ip = ipaddress.ip_address((addr or "").split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_loopback


def _npm() -> str | None:
    # Apps started outside a terminal often lack Homebrew's folder on their PATH.
    found = shutil.which("npm")
    if found:
        return found
    return next((p for p in ("/opt/homebrew/bin/npm", "/usr/local/bin/npm") if os.access(p, os.X_OK)), None)


def build_ui() -> bool:
    """Rebuild the interface like start.command does. False when Node.js isn't installed."""
    npm = _npm()
    if not npm:
        return False
    env = {**os.environ, "PATH": f"{Path(npm).parent}{os.pathsep}{os.environ.get('PATH', '')}"}
    if not (ROOT / "node_modules").is_dir():
        subprocess.run([npm, "ci", "--silent"], cwd=ROOT, env=env, check=True, capture_output=True, timeout=600)
    subprocess.run([npm, "run", "--silent", "build"], cwd=ROOT, env=env, check=True, capture_output=True, timeout=180)
    return True


def restart_process() -> None:
    """Start this server again in place, with the same arguments. The page is already open,
    so the new one doesn't open another browser tab."""
    args = [str(Path(__file__).resolve()), *sys.argv[1:]]
    if "--no-browser" not in args:
        args.append("--no-browser")
    for handler in logging.getLogger().handlers:
        handler.flush()
    sys.stdout.flush()
    sys.stderr.flush()
    os.execv(sys.executable, [sys.executable, *args])


def register_restart_routes(app: FastAPI, service: Any) -> None:
    pending: dict[str, Any] = {"busy": False, "task": None}  # the task is kept so it isn't garbage-collected

    async def restart_soon() -> None:
        await asyncio.sleep(0.4)  # let the answer reach the browser first
        try:
            await asyncio.wait_for(service.stop(), 10)  # what shutting down would do (exec skips it)
        except Exception as err:  # noqa: BLE001 - restart anyway
            _LOGGER.info("Stopping before the restart: %s", err or type(err).__name__)
        _LOGGER.info("Restarting")
        restart_process()

    @app.post("/api/restart")
    async def restart(request: Request):
        if not _is_loopback(request.client.host if request.client else None):
            raise HTTPException(403, "Restart it on the computer it runs on.")
        if not _RESTARTABLE:
            raise HTTPException(409, "This server can't restart itself. Start it again by hand.")
        if pending["busy"]:
            raise HTTPException(409, "Already restarting.")
        pending["busy"] = True
        try:
            built = await asyncio.to_thread(build_ui)
        except (OSError, subprocess.SubprocessError) as err:
            pending["busy"] = False
            detail = (getattr(err, "stderr", None) or b"").decode(errors="replace").strip()
            _LOGGER.warning("Building the interface failed: %s", detail or err)
            raise HTTPException(500, "Building the interface failed. Run npm run build in the app's folder to see why.") from None
        pending["task"] = asyncio.create_task(restart_soon())
        return {"ok": True, "built": built, "boot": BOOT}


if __name__ == "__main__":
    main()
