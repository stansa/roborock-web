"""AI assistant: allow-list validation and routes, with the Claude client mocked (no real API calls)."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ai  # noqa: E402

STATUS = {"mode": {"cleaning_options": ["vacuum", "vac_and_mop"],
                   "fan_options": [{"code": 102, "name": "balanced"}],
                   "water_options": [], "mop_options": []}}


def test_validate_keeps_only_allowed_and_valid():
    raw = [
        {"action": "set_cleaning_mode", "mode": "vacuum"},
        {"action": "clean_rooms", "rooms": [16, 99, 16], "repeat": 7},
        {"action": "set_volume", "value": 100},          # not allowed
        {"action": "set_cleaning_mode", "mode": "turbo"},  # unknown mode
        {"action": "clean_rooms", "rooms": [99]},          # no real rooms
        {"action": "set_fan", "code": 102},
        {"action": "set_fan", "code": 5},                  # unknown code
        {"action": "set_repeat"},                          # missing repeat
        {"action": "dock", "params": {"evil": 1}},
        "nonsense",
    ]
    out = ai.validate_actions(raw, {16, 17}, STATUS)
    assert out == [
        {"action": "set_cleaning_mode", "params": {"mode": "vacuum"}},
        {"action": "clean_rooms", "params": {"rooms": [16], "repeat": 3}},
        {"action": "set_fan", "params": {"code": 102}},
        {"action": "dock", "params": {}},
    ]


def fake_client(text, stop="end_turn", calls=None):
    def create(**kw):
        if calls is not None:
            calls.append(kw)
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


def _clear_ai_env(monkeypatch):
    monkeypatch.setattr(ai, "_anthropic_profile", lambda: False)
    for name in ("ANTHROPIC_API_KEY", "XAI_API_KEY", "OPENAI_API_KEY", "AI_API_KEY", "AI_BASE_URL", "AI_MODEL"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "KEY_FILE", tmp_path / "ai.json")
    monkeypatch.setattr(ai, "LEGACY_KEY_FILE", tmp_path / "anthropic.json")
    _clear_ai_env(monkeypatch)
    from server import create_app
    with TestClient(create_app(demo=True), base_url="http://localhost") as c:
        yield c


def test_key_save_and_remove(app, tmp_path):
    r = app.post("/api/ai/key", json={"key": "sk-test", "provider": "xai"}).json()
    assert r["configured"] is True
    assert r["source"] == "settings"
    assert r["provider"] == "xai"
    assert r["model"] == "grok-4.7"
    assert "sk-test" not in json.dumps(r)
    assert "sk-test" not in json.dumps(app.get("/api/ai").json())
    assert (tmp_path / "ai.json").stat().st_mode & 0o777 == 0o600
    assert app.post("/api/ai/key", json={"key": ""}).json()["configured"] is False


def test_legacy_anthropic_file_still_counts(app, tmp_path):
    (tmp_path / "anthropic.json").write_text(json.dumps({"api_key": "sk-ant-old"}))
    state = app.get("/api/ai").json()
    assert state["configured"] is True
    assert state["provider"] == "anthropic"
    assert state["model"] == "claude-opus-5-5"
    assert "sk-ant-old" not in json.dumps(state)


def test_custom_address_must_be_https_or_localhost(app):
    denied = app.post("/api/ai/key", json={
        "provider": "compatible", "key": "local-key", "model": "llama3",
        "base_url": "http://169.254.169.254/latest",
    })
    assert denied.status_code == 400
    ok = app.post("/api/ai/key", json={
        "provider": "compatible", "key": "local-key", "model": "llama3",
        "base_url": "http://127.0.0.1:11434/v1",
    })
    assert ok.status_code == 200
    assert ok.json()["base_url"] == "http://127.0.0.1:11434/v1"
    assert "local-key" not in json.dumps(ok.json())


def test_plan_filters_actions(app, monkeypatch):
    ai.save_settings("anthropic", "sk-ant-test", None, None)
    calls = []
    answer = json.dumps({"say": "Cleaning the kitchen.", "actions": [
        {"action": "clean_rooms", "rooms": [17], "repeat": 1},
        {"action": "set_volume", "value": 100},
    ]})
    monkeypatch.setattr(ai, "make_client", lambda: fake_client(answer, calls=calls))
    duid = app.get("/api/devices").json()
    duid = (duid[0] if isinstance(duid, list) else duid["devices"][0])["duid"]
    r = app.post(f"/api/devices/{duid}/ai/plan", json={"text": "clean the kitchen"}).json()
    assert r["say"] == "Cleaning the kitchen."
    assert r["actions"] == [{"action": "clean_rooms", "params": {"rooms": [17], "repeat": 1}}]
    kw = calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default"
    assert kw["output_config"]["effort"] == "low" and kw["output_config"]["format"]["type"] == "json_schema"
    assert "Kitchen" in kw["messages"][0]["content"]


def test_xai_plan_uses_grok(app, monkeypatch):
    ai.save_settings("xai", "xai-test-key", None, None)
    seen = {}

    def fake_http(url, key, body):
        seen["url"] = url
        seen["key"] = key
        seen["body"] = body
        return 200, {"output_text": json.dumps({"say": "On my way.", "actions": []})}

    monkeypatch.setattr(ai, "_http_json", fake_http)
    duid = app.get("/api/devices").json()[0]["duid"]
    r = app.post(f"/api/devices/{duid}/ai/plan", json={"text": "come home"})
    assert r.status_code == 200
    assert r.json()["say"] == "On my way."
    assert seen["url"] == "https://api.x.ai/v1/responses"
    assert seen["key"] == "xai-test-key"
    assert seen["body"]["model"] == "grok-4.7"
    assert seen["body"]["text"]["format"]["type"] == "json_schema"
    assert "xai-test-key" not in json.dumps(r.json())


def test_openai_compatible_chat_falls_back_without_schema(app, monkeypatch):
    ai.save_settings("openai", "sk-openai", "gpt-4.1-mini", None)
    calls = []

    def fake_http(url, key, body):
        calls.append((url, body))
        if "response_format" in body:
            return 400, {"error": "schema unsupported"}
        return 200, {"choices": [{"message": {"content": json.dumps({"say": "Paused.", "actions": [{"action": "pause"}]})}}]}

    monkeypatch.setattr(ai, "_http_json", fake_http)
    duid = app.get("/api/devices").json()[0]["duid"]
    r = app.post(f"/api/devices/{duid}/ai/plan", json={"text": "pause"})
    assert r.status_code == 200
    assert r.json()["actions"] == [{"action": "pause", "params": {}}]
    assert calls[0][0] == "https://api.openai.com/v1/chat/completions"
    assert "response_format" in calls[0][1]
    assert "response_format" not in calls[1][1]


def test_refusal_and_explain(app, monkeypatch):
    ai.save_settings("anthropic", "sk-ant-test", None, None)
    duid = app.get("/api/devices").json()
    duid = (duid[0] if isinstance(duid, list) else duid["devices"][0])["duid"]
    monkeypatch.setattr(ai, "make_client", lambda: fake_client("", stop="refusal"))
    assert app.post(f"/api/devices/{duid}/ai/plan", json={"text": "x"}).status_code == 422
    begin = app.get(f"/api/devices/{duid}/freshness").json()["runs"][0]["begin"]
    monkeypatch.setattr(ai, "make_client", lambda: fake_client("It finished the kitchen."))
    r = app.post(f"/api/devices/{duid}/ai/explain", json={"run_begin": begin})
    assert r.json() == {"say": "It finished the kitchen."}
    assert app.post(f"/api/devices/{duid}/ai/explain", json={"error": True}).status_code == 200
