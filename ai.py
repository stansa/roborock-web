"""AI assistant: turn plain requests into robot steps, and explain runs.

The model only proposes steps. Every step is checked here against an allow-list and the robot's
real rooms and modes; nothing runs until the person presses Run in the browser.

The key stays on this computer. Calls go to the provider chosen in Settings: xAI, OpenAI,
Anthropic, or another service that speaks the OpenAI chat API.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

from fastapi import Body, FastAPI, HTTPException

log = logging.getLogger(__name__)

MODEL = "claude-opus-5-5"
BETAS = ["server-side-fallback-2026-07-01"]
KEY_FILE = Path(__file__).resolve().parent / "data" / "ai.json"
LEGACY_KEY_FILE = Path(__file__).resolve().parent / "data" / "anthropic.json"
NOT_SET_UP = "Add an API key in Settings → AI assistant"
XAI_BASE = "https://api.x.ai/v1"
OPENAI_BASE = "https://api.openai.com/v1"

# id, label, default model, where the key lives in the environment, which HTTP shape to use.
PROVIDERS: dict[str, dict[str, str]] = {
    "xai": {"label": "xAI", "model": "grok-4.7", "env": "XAI_API_KEY", "api": "responses", "base_url": XAI_BASE},
    "openai": {"label": "OpenAI", "model": "gpt-4.1-mini", "env": "OPENAI_API_KEY", "api": "chat", "base_url": OPENAI_BASE},
    "anthropic": {"label": "Anthropic", "model": "claude-opus-5-5", "env": "ANTHROPIC_API_KEY", "api": "anthropic", "base_url": ""},
    "compatible": {"label": "OpenAI-compatible", "model": "", "env": "AI_API_KEY", "api": "chat", "base_url": ""},
}

# Steps the model may propose, with the params each one takes (see action() in robot.py / demo.py).
ALLOWED: dict[str, tuple[str, ...]] = {
    "start": ("repeat",),
    "pause": (),
    "resume": (),
    "stop": (),
    "dock": (),
    "locate": (),
    "clean_rooms": ("rooms", "repeat"),
    "set_repeat": ("repeat",),
    "set_cleaning_mode": ("mode",),
    "set_fan": ("code",),
    "set_water": ("code",),
    "set_mop": ("code",),
    "empty_bin": (),
    "wash_mop": (),
}

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "say": {"type": "string"},
        "actions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(ALLOWED)},
                    "rooms": {"type": "array", "items": {"type": "integer"}},
                    "repeat": {"type": "integer"},
                    "mode": {"type": "string"},
                    "code": {"type": "integer"},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["say", "actions"],
    "additionalProperties": False,
}

PLAN_SYSTEM = """You help someone run their Roborock robot vacuum from a web app.
You get the robot's rooms (with ids, size, when last cleaned and when due), its status and
cleaning-mode options, and things that come and go on the floor ("suspects").
Reply with "say": one or two short, friendly sentences, and "actions": the steps to do it, in order.
Use only these actions: start (whole home), pause, resume, stop, dock, locate (robot beeps),
clean_rooms {rooms: [room ids], repeat: 1-3}, set_repeat {repeat}, set_cleaning_mode {mode},
set_fan {code}, set_water {code}, set_mop {code}, empty_bin, wash_mop.
Use only room ids, modes and codes that appear in the context. Set the cleaning mode before cleaning.
If it's a question (for example "what got missed this week?"), answer in "say" and return no actions.
If you can't do what was asked, say so briefly and return no actions."""

EXPLAIN_SYSTEM = """You explain a robot vacuum's cleaning run or error to its owner.
Write 2-3 short plain sentences: what happened, the likely cause, and one thing to do.
No headings, no lists, no jargon."""


# ---------- credentials ----------

@dataclass(frozen=True)
class AiCredentials:
    provider: str
    key: str | None
    model: str
    base_url: str | None
    source: str


def _provider_public() -> list[dict[str, Any]]:
    return [
        {
            "id": pid,
            "label": spec["label"],
            "model": spec["model"],
            "needs_base_url": pid == "compatible",
        }
        for pid, spec in PROVIDERS.items()
    ]


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _stored() -> dict[str, Any] | None:
    """The saved key file. A V1 file that only has api_key is an Anthropic key."""
    data = _read_json(KEY_FILE)
    legacy = False
    if data is None:
        data = _read_json(LEGACY_KEY_FILE)
        legacy = data is not None
    if not data:
        return None
    key = data.get("api_key")
    if not isinstance(key, str) or not key.strip():
        return None
    provider = data.get("provider") or ("anthropic" if legacy or "provider" not in data else "")
    if provider not in PROVIDERS:
        provider = "anthropic"
    return {"provider": provider, "api_key": key.strip(), "model": data.get("model") or "", "base_url": data.get("base_url") or ""}


def saved_key() -> str | None:
    stored = _stored()
    return stored["api_key"] if stored else None


def _clean_model(value: str | None, fallback: str) -> str:
    text = (value or "").strip() or fallback
    if not text:
        raise HTTPException(400, "Type the model name for that API.")
    if len(text) > 80 or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789._:/-" for c in text):
        raise HTTPException(400, "That model name isn't usable.")
    return text


def _clean_base_url(value: str | None) -> str:
    text = (value or "").strip().rstrip("/")
    parsed = urlparse(text)
    host = (parsed.hostname or "").lower()
    local = host in {"localhost", "127.0.0.1", "::1"}
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise HTTPException(400, "The API address should be a plain https URL.")
    if parsed.scheme == "https" and host:
        return text
    if parsed.scheme == "http" and local:
        return text
    raise HTTPException(400, "The API address must be https, or http://localhost.")


def save_settings(provider: str, key: str, model: str | None, base_url: str | None, *, keep_key: bool = False) -> None:
    if provider not in PROVIDERS:
        raise HTTPException(400, "Pick xAI, OpenAI, Anthropic, or an OpenAI-compatible API.")
    spec = PROVIDERS[provider]
    current = _stored()
    key = key.strip()
    if not key and keep_key and current:
        key = current["api_key"]
    if not key:
        KEY_FILE.unlink(missing_ok=True)
        return
    model_text = _clean_model(model, spec["model"])
    stored_url = ""
    if provider == "compatible":
        stored_url = _clean_base_url(base_url)
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(KEY_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"provider": provider, "api_key": key, "model": model_text, "base_url": stored_url}, f)
    os.chmod(KEY_FILE, 0o600)


def _anthropic_profile() -> bool:
    return (Path.home() / ".config" / "anthropic").exists() or (Path.home() / ".anthropic").exists()


def credentials() -> AiCredentials | None:
    stored = _stored()
    if stored:
        spec = PROVIDERS[stored["provider"]]
        base = stored["base_url"] or spec["base_url"] or None
        model = stored["model"] or spec["model"]
        if stored["provider"] == "compatible" and not base:
            return None
        return AiCredentials(stored["provider"], stored["api_key"], model, base, "settings")
    for pid in ("xai", "openai", "anthropic"):
        spec = PROVIDERS[pid]
        env = os.environ.get(spec["env"], "").strip()
        if env:
            return AiCredentials(pid, env, spec["model"], spec["base_url"] or None, "environment")
    custom_key = os.environ.get("AI_API_KEY", "").strip()
    custom_url = os.environ.get("AI_BASE_URL", "").strip()
    if custom_key and custom_url:
        try:
            base = _clean_base_url(custom_url)
        except HTTPException:
            return None
        raw_model = os.environ.get("AI_MODEL", "").strip()
        if not raw_model:
            return None
        try:
            model = _clean_model(raw_model, "")
        except HTTPException:
            return None
        return AiCredentials("compatible", custom_key, model, base, "environment")
    if _anthropic_profile():
        return AiCredentials("anthropic", None, MODEL, None, "profile")
    return None


def key_source() -> str | None:
    creds = credentials()
    return creds.source if creds else None


def _state() -> dict[str, Any]:
    creds = credentials()
    return {
        "configured": creds is not None,
        "source": creds.source if creds else None,
        "provider": creds.provider if creds else None,
        "model": creds.model if creds else None,
        "base_url": creds.base_url if creds and creds.provider == "compatible" else None,
        "providers": _provider_public(),
    }


def make_client() -> Any:
    import anthropic

    creds = credentials()
    key = creds.key if creds and creds.provider == "anthropic" else None
    try:
        return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
    except Exception:  # no credentials anywhere
        raise HTTPException(400, NOT_SET_UP) from None


def _provider_error(provider: str, status: int) -> None:
    label = PROVIDERS.get(provider, {}).get("label", "The AI service")
    if status in (401, 403):
        raise HTTPException(400, f"That {label} API key didn't work. Check it in Settings → AI assistant.")
    if status == 429:
        raise HTTPException(429, f"{label} is busy right now. Try again in a minute.")
    log.warning("AI %s error %s", provider, status)
    raise HTTPException(502, f"{label} couldn't answer just now. Try again in a bit.")


def _http_json(url: str, key: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        method="POST",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=90) as res:
            raw = res.read()
            status = res.status
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        status = exc.code
    except urllib.error.URLError:
        raise HTTPException(502, "Couldn't reach the AI service. Check your internet connection.") from None
    try:
        parsed = json.loads(raw)
    except ValueError:
        raise HTTPException(502, "The AI service returned something that wasn't JSON.") from None
    return status, parsed if isinstance(parsed, dict) else {"_error": "not an object"}


def _responses_text(payload: dict[str, Any]) -> str:
    if isinstance(payload.get("output_text"), str) and payload["output_text"].strip():
        return payload["output_text"]
    parts: list[str] = []
    for item in payload.get("output") or []:
        if not isinstance(item, dict):
            continue
        if item.get("type") == "refusal":
            raise HTTPException(422, "The model can't help with that one.")
        if item.get("type") != "message":
            continue
        for block in item.get("content") or []:
            if isinstance(block, dict) and block.get("type") in ("output_text", "text") and block.get("text"):
                parts.append(str(block["text"]))
    if parts:
        return "\n".join(parts)
    reason = ((payload.get("incomplete_details") or {}) if isinstance(payload.get("incomplete_details"), dict) else {}).get("reason")
    if reason in ("refusal", "content_filter"):
        raise HTTPException(422, "The model can't help with that one.")
    raise HTTPException(502, "The model returned an empty answer.")


def _json_text(text: str) -> str:
    """Drop a ```json fence if the model added one."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.split("\n", 1)[-1]
        fence = cleaned.rfind("```")
        if fence != -1:
            cleaned = cleaned[:fence]
    return cleaned.strip()


def _chat_text(payload: dict[str, Any]) -> str:
    choices = payload.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        raise HTTPException(502, "The model returned an empty answer.")
    message = choices[0].get("message") or {}
    if message.get("refusal"):
        raise HTTPException(422, "The model can't help with that one.")
    content = message.get("content")
    if isinstance(content, str) and content.strip():
        return content
    if isinstance(content, list):
        texts = [str(p.get("text")) for p in content if isinstance(p, dict) and p.get("text")]
        if texts:
            return "\n".join(texts)
    raise HTTPException(502, "The model returned an empty answer.")


def ask_responses(creds: AiCredentials, system: str, prompt: str, schema: dict | None, schema_name: str) -> str:
    assert creds.key and creds.base_url
    body: dict[str, Any] = {
        "model": creds.model,
        "input": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    if schema:
        body["text"] = {"format": {"type": "json_schema", "name": schema_name, "schema": schema, "strict": True}}
    status, payload = _http_json(creds.base_url.rstrip("/") + "/responses", creds.key, body)
    if status >= 400:
        _provider_error(creds.provider, status)
    return _responses_text(payload)


def ask_chat(creds: AiCredentials, system: str, prompt: str, schema: dict | None, schema_name: str) -> str:
    assert creds.key and creds.base_url
    messages = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
    body: dict[str, Any] = {"model": creds.model, "messages": messages}
    if schema:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": schema_name, "strict": True, "schema": schema},
        }
    status, payload = _http_json(creds.base_url.rstrip("/") + "/chat/completions", creds.key, body)
    if status == 400 and schema:
        # Some compatible servers reject json_schema. Ask again in plain JSON.
        retry = {
            "model": creds.model,
            "messages": [
                {"role": "system", "content": system + "\n\nReply with JSON only."},
                {"role": "user", "content": prompt},
            ],
        }
        status, payload = _http_json(creds.base_url.rstrip("/") + "/chat/completions", creds.key, retry)
    if status >= 400:
        _provider_error(creds.provider, status)
    return _chat_text(payload)


def ask_claude(client: Any, system: str, prompt: str, effort: str, schema: dict | None = None, model: str | None = None) -> str:
    import anthropic

    output_config: dict[str, Any] = {"effort": effort}
    if schema:
        output_config["format"] = {"type": "json_schema", "schema": schema}
    try:
        response = client.beta.messages.create(
            model=model or MODEL,
            max_tokens=2000,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config=output_config,
            betas=BETAS,
            fallbacks="default",
        )
    except anthropic.AuthenticationError:
        raise HTTPException(400, "That Anthropic API key didn't work. Check it in Settings → AI assistant.") from None
    except anthropic.RateLimitError:
        raise HTTPException(429, "Anthropic is busy right now. Try again in a minute.") from None
    except anthropic.APIStatusError as e:
        log.warning("Anthropic API error %s", e.status_code)
        raise HTTPException(502, "Anthropic couldn't answer just now. Try again in a bit.") from None
    except anthropic.APIConnectionError:
        raise HTTPException(502, "Couldn't reach Anthropic. Check your internet connection.") from None
    except TypeError:  # the SDK found no API key or login profile
        raise HTTPException(400, NOT_SET_UP) from None
    if response.stop_reason == "refusal":
        raise HTTPException(422, "The model can't help with that one.")
    return next((b.text for b in response.content if b.type == "text"), "")


def complete(system: str, prompt: str, effort: str, schema: dict | None = None, schema_name: str = "answer") -> str:
    creds = credentials()
    if creds is None:
        raise HTTPException(400, NOT_SET_UP)
    if creds.provider == "anthropic":
        return ask_claude(make_client(), system, prompt, effort, schema, model=creds.model)
    return ask_responses(creds, system, prompt, schema, schema_name) if PROVIDERS[creds.provider]["api"] == "responses" else ask_chat(creds, system, prompt, schema, schema_name)


# ---------- validation ----------

def validate_actions(raw: Any, rooms: set[int], status: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep only allowed actions with valid params; drop everything else."""
    mode = status.get("mode") or {}
    modes = set(mode.get("cleaning_options") or [])
    codes = {k: {o.get("code") for o in mode.get(f"{k}_options") or []} for k in ("fan", "water", "mop")}
    out: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        name = item.get("action")
        if name not in ALLOWED:
            continue
        params: dict[str, Any] = {}
        ok = True
        for p in ALLOWED[name]:
            v = item.get(p, (item.get("params") or {}).get(p) if isinstance(item.get("params"), dict) else None)
            if p == "rooms":
                ids = [int(r) for r in v or [] if isinstance(r, (int, float, str)) and str(r).lstrip("-").isdigit()]
                ids = [r for r in dict.fromkeys(ids) if r in rooms]
                ok = bool(ids)
                params["rooms"] = ids
            elif p == "repeat":
                if v is None:
                    if name == "set_repeat":
                        ok = False
                    elif name == "clean_rooms":
                        params["repeat"] = 1
                    continue
                try:
                    params["repeat"] = max(1, min(3, int(v)))
                except (TypeError, ValueError):
                    ok = False
            elif p == "mode":
                ok = isinstance(v, str) and v in modes
                params["mode"] = v
            elif p == "code":
                ok = isinstance(v, int) and v in codes[name.removeprefix("set_")]
                params["code"] = v
            if not ok:
                break
        if ok:
            out.append({"action": name, "params": params})
    return out[:12]


# ---------- context ----------

def _ago(ts: Any, now: float) -> str | None:
    if not ts:
        return None
    days = (now - ts) / 86400
    return f"{days:.1f} days ago"


async def _context(c: Any) -> tuple[dict[str, Any], dict[str, Any], set[int]]:
    status = await c.status()
    m = await c.map()
    fresh = await c.freshness()
    try:
        sus = await c.suspects()
    except Exception:  # optional
        sus = {}
    now = time.time()
    fr = {r["id"]: r for r in fresh.get("rooms") or []}
    names = {r["id"]: r.get("name") or f"Room {r['id']}" for r in m.get("rooms") or []}
    rooms = []
    for r in m.get("rooms") or []:
        f = fr.get(r["id"], {})
        due_in = None
        if f.get("last_cleaned") and f.get("interval"):
            due_in = round(f["interval"] - (now - f["last_cleaned"]) / 86400, 1)
        rooms.append({
            "id": r["id"], "name": names[r["id"]], "area_m2": r.get("area"),
            "last_cleaned": _ago(f.get("last_cleaned"), now), "last_mopped": _ago(f.get("last_mopped"), now),
            "interval_days": f.get("interval"), "due_in_days": due_in, "overdue": f.get("overdue"),
        })
    mode = status.get("mode") or {}
    ctx = {
        "rooms": rooms,
        "status": {
            "phase": status.get("phase"), "state": status.get("state"), "battery": status.get("battery"),
            "error": status.get("error"),
            "cleaning_mode": mode.get("cleaning"), "cleaning_options": mode.get("cleaning_options"),
            "fan_options": mode.get("fan_options"), "water_options": mode.get("water_options"),
            "mop_options": mode.get("mop_options"), "repeat": mode.get("repeat"),
        },
        "recent_runs": [
            {"when": _ago(r.get("begin"), now), "minutes": round((r.get("duration") or 0) / 60),
             "area_m2": r.get("area"), "complete": r.get("complete"), "mopped": r.get("mopped"),
             "rooms": [names.get(i, f"Room {i}") for i in r.get("rooms") or []]}
            for r in (fresh.get("runs") or [])[:10]
        ],
        "suspects": [
            {"name": s.get("name") or "unnamed", "room": names.get(s.get("room"), s.get("room")), "status": s.get("status")}
            for s in (sus.get("suspects") or [])[:15]
        ],
    }
    return ctx, status, set(names)


# ---------- routes ----------

def register_ai_routes(app: FastAPI, get_controller: Callable[[str], Awaitable[Any]]) -> None:
    @app.get("/api/ai")
    async def ai_state():
        return _state()

    @app.post("/api/ai/key")
    async def ai_key(body: dict[str, Any] = Body(...)):
        provider = str(body.get("provider") or "xai")
        save_settings(
            provider,
            str(body.get("key") or ""),
            str(body.get("model") or "") or None,
            str(body.get("base_url") or "") or None,
            keep_key=bool(body.get("keep_key")),
        )
        return _state()

    @app.post("/api/devices/{duid}/ai/plan")
    async def ai_plan(duid: str, text: str = Body(..., embed=True)):
        text = text.strip()[:500]
        if not text:
            raise HTTPException(400, "Type what you'd like it to do")
        c = await get_controller(duid)
        ctx, status, rooms = await _context(c)
        prompt = f"Context:\n{json.dumps(ctx)}\n\nRequest: {text}"
        raw = await asyncio.to_thread(complete, PLAN_SYSTEM, prompt, "low", PLAN_SCHEMA, "plan")
        try:
            data = json.loads(_json_text(raw))
        except ValueError:
            raise HTTPException(502, "The model's answer didn't make sense. Try again.") from None
        return {"say": str(data.get("say") or ""), "actions": validate_actions(data.get("actions"), rooms, status)}

    @app.post("/api/devices/{duid}/ai/explain")
    async def ai_explain(duid: str, body: dict[str, Any] = Body(...)):
        c = await get_controller(duid)
        ctx, status, _ = await _context(c)
        if body.get("error"):
            what = {"current_error": status.get("error"), "dock_error": status.get("dock_error"),
                    "state": status.get("state"), "battery": status.get("battery")}
            ask = "Explain the robot's current error."
        else:
            begin = body.get("run_begin")
            fresh = await c.freshness()
            run = next((r for r in fresh.get("runs") or [] if r.get("begin") == begin), None)
            if run is None:
                raise HTTPException(404, "That run isn't in the history any more")
            names = {r["id"]: r["name"] for r in ctx["rooms"]}
            what = {
                "run": {"minutes": round((run.get("duration") or 0) / 60), "area_m2": run.get("area"),
                        "complete": run.get("complete"), "mopped": run.get("mopped"),
                        "rooms_covered": [names.get(i, f"Room {i}") for i in run.get("rooms") or []]},
                "typical_speed": await c.estimates(),
            }
            ask = "Explain this cleaning run."
        prompt = f"{ask}\n{json.dumps(what)}\n\nHome context:\n{json.dumps({'rooms': ctx['rooms'], 'status': ctx['status']})}"
        say = await asyncio.to_thread(complete, EXPLAIN_SYSTEM, prompt, "medium", None, "explain")
        return {"say": say.strip()}


# ---------- suggesting room names ----------

NAMES_SCHEMA = {
    "type": "object",
    "properties": {
        "rooms": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "integer"}, "name": {"type": "string"}},
                "required": ["id", "name"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["rooms"],
    "additionalProperties": False,
}

NAMES_SYSTEM = """You name the rooms of a home from a robot vacuum's floor map.
For each room you get its id, floor area, the size of the box around it, how much of it is carpet,
which rooms it touches and whether the robot's dock is in it. Some rooms already have a name.
Return a short everyday name for every room without one ("Kitchen", "Living room", "Hallway",
"Bedroom", "Bathroom", "Office", "Kids' room", "Toilet", "Laundry"…), in plain English, at most 3 words.
Hints: hallways are long and narrow and touch many rooms; toilets and bathrooms are small and
touch one room, usually a hallway; the biggest room is usually the living room; bedrooms often
have carpet; the dock usually stands in a living room, kitchen or hallway.
Don't reuse a name; number repeats ("Bedroom 2"). Keep the rooms that already have a name as they are."""


def room_facts(m: dict[str, Any]) -> list[dict[str, Any]]:
    """What the map says about each room, for guessing what it is: size, shape, carpet,
    neighbours (through a wall up to 4 blocks thick) and whether the dock stands in it."""
    import base64
    import io

    from PIL import Image

    rooms = m.get("rooms") or []
    ids = {int(r["id"]) for r in rooms}
    blocks = dict.fromkeys(ids, 0)
    carpet = dict.fromkeys(ids, 0)
    near: dict[int, set[int]] = {rid: set() for rid in ids}
    dock: int | None = None
    src = m.get("mask") or ""
    if src.startswith("data:") and ids:
        mask = Image.open(io.BytesIO(base64.b64decode(src.split(",", 1)[1]))).convert("RGBA")
        w, h = mask.size
        data = mask.get_flattened_data() if hasattr(mask, "get_flattened_data") else mask.getdata()
        px = list(data)
        red = [p[0] if p[3] and p[0] in ids else 0 for p in px]
        for i, p in enumerate(px):
            if red[i]:
                blocks[red[i]] += 1
                carpet[red[i]] += p[2] == 1
        for y in range(h):
            for x in range(w):
                a = red[y * w + x]
                if not a:
                    continue
                for d in range(1, 5):
                    for b in (red[y * w + x + d] if x + d < w else 0, red[(y + d) * w + x] if y + d < h else 0):
                        if b and b != a:
                            near[a].add(b)
                            near[b].add(a)
        ch = m.get("charger")
        if ch:
            scale = m.get("scale") or 4
            cx, cy = int(ch["x"] // scale), int(ch["y"] // scale)
            best = None
            for y in range(max(0, cy - 12), min(h, cy + 13)):
                for x in range(max(0, cx - 12), min(w, cx + 13)):
                    if (rid := red[y * w + x]) and (best is None or (x - cx) ** 2 + (y - cy) ** 2 < best[0]):
                        best = ((x - cx) ** 2 + (y - cy) ** 2, rid)
            dock = best[1] if best else None
    out = []
    for r in rooms:
        rid = int(r["id"])
        default = r.get("name") == f"Room {rid}" or not r.get("name")
        out.append({
            "id": rid,
            "name": None if default else r.get("name"),
            "area_m2": r.get("area"),
            "box_m": [r.get("w"), r.get("h")],
            "carpet_share": round(carpet[rid] / blocks[rid], 2) if blocks.get(rid) else 0,
            "touches": sorted(near.get(rid, ())),
            "dock_here": dock == rid,
        })
    return out


def register_name_rooms(app: FastAPI, get_controller: Callable[[str], Awaitable[Any]]) -> None:
    import asyncio

    @app.post("/api/devices/{duid}/ai/name-rooms")
    async def ai_name_rooms(duid: str):
        c = await get_controller(duid)
        m = await c.map()
        if not m.get("available") or not m.get("rooms"):
            raise HTTPException(409, "There's no map yet. Let the robot finish a full clean first.")
        facts = await asyncio.to_thread(room_facts, m)
        prompt = f"Rooms:\n{json.dumps(facts)}\n\nSuggest names for the rooms that don't have one."
        raw = await asyncio.to_thread(complete, NAMES_SYSTEM, prompt, "low", NAMES_SCHEMA, "room_names")
        try:
            data = json.loads(_json_text(raw))
        except ValueError:
            raise HTTPException(502, "The model's answer didn't make sense. Try again.") from None
        ids = {f["id"] for f in facts}
        names: dict[int, str] = {}
        for item in data.get("rooms") or [] if isinstance(data, dict) else []:
            if not isinstance(item, dict) or not isinstance(item.get("id"), int) or item["id"] not in ids:
                continue
            name = " ".join(str(item.get("name") or "").split())[:30]
            if name and item["id"] not in names:
                names[item["id"]] = name
        return {"names": [{"id": rid, "name": n} for rid, n in names.items()]}
