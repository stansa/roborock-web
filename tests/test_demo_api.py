"""Demo API: QX and S7 expose different controls, and errors stay HTTP errors.

The demo is not the robots. Nothing here was run on hardware.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def client():
    from server import create_app

    with TestClient(create_app(demo=True), base_url="http://localhost") as app:
        yield app


def _act(client: TestClient, duid: str, action: str, **params):
    return client.post(f"/api/devices/{duid}/action", json={"action": action, **params})


def test_two_demo_robots_keep_their_own_models(client):
    devices = {item["duid"]: item for item in client.get("/api/devices").json()}
    assert devices["demo-qx-revo-max"]["model"] == "roborock.vacuum.a294"
    assert devices["demo-s7"]["model"] == "roborock.vacuum.a15"
    assert "QX Revo Max" in devices["demo-qx-revo-max"]["product"]
    assert devices["demo-s7"]["product"] == "S7"


def test_smartplan_is_offered_and_executed_only_on_the_qx_profile(client):
    qx = client.get("/api/devices/demo-qx-revo-max/status").json()
    s7 = client.get("/api/devices/demo-s7/status").json()
    assert "smart_mode" in qx["mode"]["cleaning_options"]
    assert "smart_mode" not in s7["mode"]["cleaning_options"]
    assert qx["capabilities"]["smartplan"]["offered"] is True
    assert s7["capabilities"]["smartplan"]["offered"] is False
    assert qx["dock"]["can_wash"] is True
    assert s7["dock"]["can_wash"] is False
    assert qx["dock"]["clean_fluid"] == "okay"
    assert s7["dock"]["clean_fluid"] is None
    assert qx["notices"] == []
    assert s7["notices"] == []
    assert qx["spot_supported"] is True
    s7_settings = client.get("/api/devices/demo-s7/settings").json()
    for hidden in ("wash_mode", "smart_wash", "mop_dryer", "offpeak", "dust_mode", "carpet_clean"):
        assert hidden not in s7_settings

    ran = _act(client, "demo-qx-revo-max", "set_cleaning_mode", mode="smart_mode")
    assert ran.status_code == 200
    mode = ran.json()["mode"]
    assert mode["cleaning"] == "smart_mode"
    assert mode["fan"] == 110 and mode["water"] == 209 and mode["mop"] == 306

    denied = _act(client, "demo-s7", "set_cleaning_mode", mode="smart_mode")
    assert denied.status_code == 400


def test_s7_rejects_dock_controls_the_qx_profile_accepts(client):
    assert _act(client, "demo-s7", "set_wash_mode", value="balanced").status_code == 400
    assert _act(client, "demo-s7", "empty_bin").status_code == 400
    assert _act(client, "demo-s7", "set_mop_dryer_time", dry_time=7200).status_code == 400
    assert _act(client, "demo-s7", "set_offpeak", enabled=True, start="00:00", end="07:00").status_code == 400
    wash = _act(client, "demo-qx-revo-max", "set_wash_mode", value="deep")
    assert wash.status_code == 200


def test_carpet_boost_dryer_and_smart_wash_keep_unrelated_fields(client):
    assert _act(client, "demo-qx-revo-max", "set_carpet_boost", on=False).status_code == 200
    assert _act(client, "demo-qx-revo-max", "set_mop_dryer", on=False).status_code == 200
    assert _act(client, "demo-qx-revo-max", "set_mop_dryer_time", dry_time=7200).status_code == 200
    assert _act(client, "demo-qx-revo-max", "set_smart_wash", interval=600).status_code == 200
    assert _act(client, "demo-qx-revo-max", "set_carpet_clean", value="avoid").status_code == 200
    settings = client.get("/api/devices/demo-qx-revo-max/settings").json()
    carpet = settings["carpet_mode"]
    assert carpet["enabled"] is False
    assert carpet["current_high"] == 500
    assert carpet["current_integral"] == 450
    assert carpet["stall_time"] == 10
    assert carpet["raw"]["enable"] == 0
    dryer = settings["mop_dryer"]
    assert dryer["enabled"] is False
    assert dryer["dry_time"] == 7200
    assert dryer["on"]["cliff_on"] == 1
    assert dryer["on"]["dry_heating_film_time"] == 7200
    assert settings["smart_wash"]["enabled"] is True
    assert settings["smart_wash"]["interval"] == 600
    assert settings["carpet_clean"]["value"] == "avoid"
    assert settings["carpet_clean"]["code"] == 1
    assert "strainer_work_times" not in {item["key"] for item in client.get("/api/devices/demo-s7/settings").json()["consumables"]}


def test_charging_schedules_rooms_and_api_errors(client):
    assert _act(
        client, "demo-qx-revo-max", "set_offpeak", enabled=True, start="01:30", end="06:00"
    ).status_code == 200
    assert _act(client, "demo-qx-revo-max", "delete_schedule", id="morning").status_code == 200
    assert _act(
        client, "demo-qx-revo-max", "set_room_mode",
        segment=16, fan=102, water=202, mop=300, repeat=1,
    ).status_code == 200
    denied = _act(client, "demo-s7", "set_room_mode", segment=16, fan=102, water=202, mop=300, clean_then_mop=True)
    assert denied.status_code == 400
    settings = client.get("/api/devices/demo-qx-revo-max/settings").json()
    assert settings["offpeak"] == {"enabled": True, "start": "01:30", "end": "06:00"}
    assert settings["schedules"] == []
    room = settings["room_modes"]["rooms"][0]
    assert room["fan"] == 102 and room["water"] == 202 and room["mop"] == 300
    assert room["segment"] == 16

    assert _act(client, "demo-qx-revo-max", "not_a_command").status_code == 400
    assert client.get("/api/devices/missing/status").status_code == 404
    stuck = _act(client, "demo-qx-revo-max", "demo_error", code="wheels_suspended")
    assert stuck.status_code == 200
    assert stuck.json()["phase"] == "error"
    assert stuck.json()["error"] == "wheels_suspended"


def test_obstacle_photo_stop_dock_and_last_clean_counts(client):
    from robot import clean_photo_id

    for bad in ("a/b", "a?b", "../secret", "", "demo shoes"):
        with pytest.raises(ValueError):
            clean_photo_id(bad)
    assert clean_photo_id(" demo-shoes ") == "demo-shoes"

    rendered = client.get("/api/devices/demo-qx-revo-max/map")
    assert rendered.status_code == 200
    body = rendered.json()
    shoes = [item for item in body["obstacles"] if item.get("photo_id") == "demo-shoes"]
    assert len(shoes) == 1
    assert shoes[0]["photo"] is True
    assert shoes[0]["label"] == "Shoes"
    kinds = {item["kind"] for item in body["objects"]}
    assert {"furniture", "curtain", "threshold", "smart_threshold", "low_space", "erased"} <= kinds
    sofa = next(item for item in body["objects"] if item["kind"] == "furniture" and item["id"] == 1)
    xs = [point[0] for point in sofa["points"]]
    assert min(xs) == pytest.approx(80, abs=1)
    assert max(xs) == pytest.approx(232, abs=1)
    s7 = client.get("/api/devices/demo-s7/map").json()
    assert s7["objects"] == []

    photo = client.get("/api/devices/demo-qx-revo-max/obstacle-photo/demo-shoes")
    assert photo.status_code == 200
    assert photo.headers["content-type"].startswith("image/png")
    assert photo.content.startswith(b"\x89PNG")
    assert client.get("/api/devices/demo-qx-revo-max/obstacle-photo/not-a-photo").status_code == 400
    assert client.get("/api/devices/demo-qx-revo-max/obstacle-photo/a%3Fb").status_code == 400

    assert _act(client, "demo-s7", "stop_empty").status_code == 400
    assert _act(client, "demo-s7", "stop_wash").status_code == 400
    emptying = _act(client, "demo-qx-revo-max", "empty_bin")
    assert emptying.status_code == 200
    assert emptying.json()["state"] == "emptying_the_bin"
    stopped = _act(client, "demo-qx-revo-max", "stop_empty")
    assert stopped.status_code == 200
    assert stopped.json()["state"] in ("charging", "charging_complete")
    washing = _act(client, "demo-qx-revo-max", "wash_mop")
    assert washing.json()["state"] == "washing_the_mop"
    assert _act(client, "demo-qx-revo-max", "stop_wash").json()["state"] in ("charging", "charging_complete")

    last = client.get("/api/devices/demo-qx-revo-max/settings").json()["summary"]["last"]
    assert last["avoid_count"] == 4
    assert last["wash_count"] == 2
    s7_last = client.get("/api/devices/demo-s7/settings").json()["summary"]["last"]
    assert s7_last["avoid_count"] == 4
    assert s7_last["wash_count"] is None

    panels = (ROOT / "web" / "panels.ts").read_text()
    assert "stop_empty" in panels and "stop_wash" in panels
    assert "showObstaclePhoto" in (ROOT / "web" / "photos.ts").read_text()
    assert "avoid_count" in (ROOT / "web" / "settings.ts").read_text()


def test_frontend_does_not_hide_smartplan_or_call_google_fonts():
    panels = (ROOT / "web" / "panels.ts").read_text()
    labels = (ROOT / "web" / "labels.ts").read_text()
    html = (ROOT / "static" / "index.html").read_text()
    assert "show-smartplan" not in panels
    assert "const modes = m.cleaning_options" in panels
    assert "clean_fluid" in panels and "notices" in panels
    assert "smart_mode" in labels
    assert "fonts.googleapis.com" not in html
    assert "fonts.gstatic.com" not in html
