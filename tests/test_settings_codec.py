"""Setting payloads must change one field and keep the rest."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from roborock.data.v1.v1_code_mappings import RoborockChargeStatus, RoborockStateCode

from settings_codec import (
    carpet_clean_from_response,
    carpet_code,
    carpet_mode_update,
    dryer_setting_payload,
    smart_wash_update,
    status_notices,
    timers_from_response,
)


def test_carpet_code_rejects_unknown_names():
    assert carpet_code("avoid") == 1
    with pytest.raises(ValueError, match="Unknown carpet mode"):
        carpet_code("crosshatch")


def test_carpet_clean_read_offers_cross_without_the_deep_carpet_flag():
    parsed = carpet_clean_from_response(
        {"carpet_clean_mode": 0, "extra": 9},
        {"is_carpet_supported": True, "is_carpet_deep_clean_supported": False},
    )
    assert parsed is not None
    assert parsed["value"] == "rise"
    assert parsed["options"] == ["rise", "avoid", "ignore", "cross"]
    assert parsed["raw"]["extra"] == 9


def test_carpet_boost_update_keeps_calibration_fields():
    raw = {
        "enable": 1,
        "current_integral": 450,
        "current_high": 500,
        "current_low": 400,
        "stall_time": 10,
        "vendor_extra": 7,
    }
    updated = carpet_mode_update([raw], False)
    assert updated == [{
        "current_integral": 450,
        "current_high": 500,
        "current_low": 400,
        "stall_time": 10,
        "vendor_extra": 7,
        "enable": 0,
    }]


def test_dryer_duration_keeps_status_and_cliff_profile():
    setting = SimpleNamespace(
        status=0,
        is_on=False,
        on=SimpleNamespace(cliff_on=1, cliff_off=1, count=1, dry_time=10800, dry_heating_film_time=7200),
        off=SimpleNamespace(cliff_on=1, cliff_off=1, count=1),
    )
    payload = dryer_setting_payload(setting, dry_time=7200)
    assert payload["status"] == 0
    assert payload["on"]["dry_time"] == 7200
    assert payload["on"]["cliff_on"] == 1
    assert payload["on"]["dry_heating_film_time"] == 7200
    assert payload["off"] == {"cliff_on": 1, "cliff_off": 1, "count": 1}

    forced = dryer_setting_payload(setting, dry_time=14400, enabled=True)
    assert forced["status"] == 1
    assert forced["on"]["dry_time"] == 14400
    assert forced["on"]["cliff_off"] == 1


def test_smart_wash_changes_one_field_and_rejects_a_new_unknown_interval():
    assert smart_wash_update(True, 1200, interval=600) == {"smart_wash": 1, "wash_interval": 600}
    assert smart_wash_update(True, 1200, enabled=False) == {"smart_wash": 0, "wash_interval": 1200}
    assert smart_wash_update(1, 777, interval=777) == {"smart_wash": 1, "wash_interval": 777}
    assert smart_wash_update(True, None) == {"smart_wash": 1, "wash_interval": 1200}
    with pytest.raises(ValueError, match="interval"):
        smart_wash_update(True, 1200, interval=100)


def test_timer_list_keeps_id_and_cron():
    parsed = timers_from_response([
        ["morning", "0 8 * * 1,2,3,4,5", ["segment", 16], 1],
        {"id": "evening", "cron": "0 20 * * *", "enabled": 0, "extra": "keep"},
    ])
    assert parsed[0]["id"] == "morning"
    assert parsed[0]["cron"] == "0 8 * * 1,2,3,4,5"
    assert parsed[0]["enabled"] is True
    assert parsed[1]["enabled"] is False
    assert parsed[1]["raw"]["extra"] == "keep"


def test_status_notices_appear_only_when_the_robot_reports_them():
    quiet = status_notices(
        is_locating=0,
        is_exploring=0,
        water_shortage_status=0,
        water_box_carriage_status=1,
        unsave_map_reason=0,
        unsave_map_flag=0,
        state=RoborockStateCode.charging,
        battery=80,
        charge_status=RoborockChargeStatus.charge_waiting,
        valley_electricity=False,
    )
    assert quiet == []
    assert status_notices() == []

    paused = status_notices(
        state=RoborockStateCode.charging,
        battery=80,
        charge_status=RoborockChargeStatus.charge_waiting,
        valley_electricity=True,
    )
    assert [item["code"] for item in paused] == ["off_peak"]
    assert paused[0]["level"] == "info"

    # A full battery is "fully charged", even if the charge-waiting bit is set.
    assert status_notices(
        state=RoborockStateCode.charging,
        battery=100,
        charge_status=RoborockChargeStatus.charge_waiting,
        valley_electricity=True,
    ) == []

    reported = status_notices(
        is_locating=1,
        water_shortage_status=1,
        water_box_carriage_status=0,
        unsave_map_flag=1,
    )
    assert [item["code"] for item in reported] == ["locating", "water_shortage", "mop_off", "map_unsaved"]
    assert reported[0]["level"] == "info"
    assert reported[1]["level"] == "warn"
