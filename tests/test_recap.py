"""Cleaning Wrapped, the Freshness replay and AI room names, on the demo's made-up history.
The Claude client is mocked: no real API calls."""

import base64
import io
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ai  # noqa: E402
import demo  # noqa: E402
from history import recap, timelapse  # noqa: E402

KITCHEN, LIVING, HALLWAY, BEDROOM, BATHROOM, OFFICE = 17, 16, 20, 18, 19, 21


@pytest.fixture(scope="module")
def home():
    c = demo.DemoController()
    return c.history, c._rendered()


def test_recap_month(home):
    history, m = home
    now = time.time()
    r = recap(history, m, 0, 30, now)
    start = datetime.combine(datetime.fromtimestamp(now).date() - timedelta(days=29), datetime.min.time()).timestamp()
    runs = [x for x in history.runs if x.begin >= start]
    assert r["runs"] == len(runs) > 20
    assert r["area"] == round(sum(x.area for x in runs), 1)
    assert r["seconds"] == sum(x.duration for x in runs)
    assert r["home"] == round(sum(p["area"] for p in m.rooms.values()), 1)
    assert r["times_home"] == round(r["area"] / r["home"], 1)
    assert sum(r["weekdays"]) == sum(r["hours"]) == r["runs"]
    assert r["weekdays"][r["busiest_day"]] == max(r["weekdays"])
    assert r["longest"]["duration"] == max(x.duration for x in runs)
    assert r["fastest"]["pace"] == round(min(x.duration / x.area for x in runs), 1)
    # The demo's kitchen gets cleaned most days; the bedroom, bathroom and office are left a while.
    assert r["most_cleaned"]["id"] == KITCHEN
    assert r["most_neglected"]["id"] in {BEDROOM, BATHROOM, OFFICE}
    assert r["most_neglected"]["cleans"] < r["most_cleaned"]["cleans"]
    assert [x["id"] for x in r["rooms"]][0] == KITCHEN and len(r["rooms"]) == 6
    mopped = [x for x in runs if x.mode == "vac_and_mop"]
    assert r["mopped"]["runs"] == len(mopped) and 0 < r["mopped"]["share"] < 1
    assert r["streak"] >= 2 and r["best_streak"] >= 2
    assert len(r["recent"]) == 14 and (r["recent"][-1] or r["recent"][-2])
    assert 0 < r["active_days"] <= 30


def test_recap_periods(home):
    history, m = home
    week, month, ever = (recap(history, m, 0, d) for d in (7, 30, 0))
    assert week["runs"] <= month["runs"] <= ever["runs"] == len(history.runs)
    assert ever["from"] == ever["first"] == history.runs[0].begin
    assert week["days"] == 7 and ever["days"] == 0


def test_recap_without_runs(home):
    _, m = home
    from history import History

    r = recap(History(None), m, 0, 30)
    assert r["runs"] == 0 and r["area"] == 0 and r["longest"] is None and r["fastest"] is None
    assert r["busiest_day"] is None and r["most_cleaned"] is None and r["most_neglected"] is None
    assert r["streak"] == 0 and r["mopped"]["share"] == 0


def test_timelapse_frames(home):
    history, m = home
    now = time.time()
    t = timelapse(history, m, 0, 30, now)
    frames = t["frames"]
    assert len(frames) == 30
    assert frames[-1]["day"] == datetime.fromtimestamp(now).date().isoformat()
    assert [f["ts"] for f in frames] == sorted(f["ts"] for f in frames)
    mask = Image.open(io.BytesIO(m.mask_png))
    assert (t["w"], t["h"]) == mask.size
    home_area = sum(p["area"] for p in m.rooms.values())
    days = {datetime.fromtimestamp(r.begin).date().isoformat() for r in history.runs}
    for f in frames:
        if f["day"] not in days:
            assert f["runs"] == 0 and f["image"] is None and f["area"] == 0
            continue
        assert f["runs"] >= 1 and f["mapped"]
        assert 0 < f["area"] <= home_area
        img = Image.open(io.BytesIO(base64.b64decode(f["image"].split(",", 1)[1])))
        assert img.mode == "1" and img.size == mask.size
        assert len(f["image"]) < 4000  # small enough to send 30 of them
    # Every day with a run in the demo includes the kitchen, or the living room and hallway.
    assert any(KITCHEN in f["rooms"] for f in frames)
    assert all(f["area"] > 0 for f in frames if f["runs"])


def test_routes():
    with TestClient(demo_app(), base_url="http://localhost") as app:
        duid = app.get("/api/devices").json()[0]["duid"]
        r = app.get(f"/api/devices/{duid}/recap", params={"days": 7}).json()
        assert r["available"] and r["days"] == 7 and r["runs"] > 0
        assert app.get(f"/api/devices/{duid}/recap", params={"days": 0}).json()["days"] == 0
        t = app.get(f"/api/devices/{duid}/timelapse").json()
        assert len(t["frames"]) == 30


# ---------- AI room names ----------

def demo_app():
    from server import create_app

    return create_app(demo=True)


def fake_client(text, stop="end_turn", calls=None):
    def create(**kw):
        if calls is not None:
            calls.append(kw)
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=text)])
    return SimpleNamespace(beta=SimpleNamespace(messages=SimpleNamespace(create=create)))


@pytest.fixture()
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(ai, "KEY_FILE", tmp_path / "ai.json")
    monkeypatch.setattr(ai, "LEGACY_KEY_FILE", tmp_path / "anthropic.json")
    monkeypatch.setattr(ai, "_anthropic_profile", lambda: False)
    for name in ("ANTHROPIC_API_KEY", "XAI_API_KEY", "OPENAI_API_KEY", "AI_API_KEY", "AI_BASE_URL", "AI_MODEL"):
        monkeypatch.delenv(name, raising=False)
    with TestClient(demo_app(), base_url="http://localhost") as c:
        yield c


def test_room_facts():
    import asyncio

    payload = asyncio.run(demo.DemoController().map())
    facts = {f["id"]: f for f in ai.room_facts(payload)}
    assert set(facts) == {KITCHEN, LIVING, HALLWAY, BEDROOM, BATHROOM, OFFICE}
    assert [rid for rid, f in facts.items() if f["dock_here"]] == [LIVING]
    assert {LIVING, KITCHEN, BATHROOM, OFFICE} <= set(facts[HALLWAY]["touches"])
    assert KITCHEN not in facts[BATHROOM]["touches"]
    assert all(0 <= f["carpet_share"] <= 1 for f in facts.values())
    assert any(f["carpet_share"] > 0 for f in facts.values())
    assert facts[KITCHEN]["name"] == "Kitchen" and facts[KITCHEN]["area_m2"] > 0


def test_name_rooms_route(app, monkeypatch):
    ai.save_settings("anthropic", "sk-ant-test", None, None)
    calls = []
    answer = json.dumps({"rooms": [
        {"id": KITCHEN, "name": "  Cosy   kitchen "},
        {"id": 999, "name": "Ghost room"},
        {"id": HALLWAY, "name": ""},
        {"id": OFFICE, "name": "x" * 50},
    ]})
    monkeypatch.setattr(ai, "make_client", lambda: fake_client(answer, calls=calls))
    duid = app.get("/api/devices").json()[0]["duid"]
    r = app.post(f"/api/devices/{duid}/ai/name-rooms")
    assert r.status_code == 200
    assert r.json() == {"names": [{"id": KITCHEN, "name": "Cosy kitchen"}, {"id": OFFICE, "name": "x" * 30}]}
    kw = calls[0]
    assert kw["model"] == "claude-opus-5-5" and kw["fallbacks"] == "default" and kw["betas"] == ai.BETAS
    assert kw["output_config"]["effort"] == "low"
    assert kw["output_config"]["format"] == {"type": "json_schema", "schema": ai.NAMES_SCHEMA}
    sent = json.loads(kw["messages"][0]["content"].split("\n", 1)[1].split("\n\n", 1)[0])
    assert {"id", "name", "area_m2", "box_m", "carpet_share", "touches", "dock_here"} <= set(sent[0])


def test_name_rooms_refusal(app, monkeypatch):
    ai.save_settings("anthropic", "sk-ant-test", None, None)
    monkeypatch.setattr(ai, "make_client", lambda: fake_client("", stop="refusal"))
    duid = app.get("/api/devices").json()[0]["duid"]
    assert app.post(f"/api/devices/{duid}/ai/name-rooms").status_code == 422
