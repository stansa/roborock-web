"""Capability snapshots follow device flags, not model names."""

from __future__ import annotations

from types import SimpleNamespace

from capabilities import capabilities_payload, snapshot_dock, snapshot_features


def _device(model: str, features: SimpleNamespace):
    return SimpleNamespace(
        duid="duid",
        name=model,
        product=SimpleNamespace(model=model, name="Robot"),
        v1_properties=SimpleNamespace(device_features=features),
    )


def test_simple_namespace_flags_and_dock():
    features = SimpleNamespace(
        is_smart_clean_mode_set_supported=True,
        is_water_slide_mode_supported=True,
        is_carpet_supported=False,
        dock_features=SimpleNamespace(is_collectable=True, is_washable=True, is_dryable=False),
    )
    snap = snapshot_features(features)
    assert snap["ui"]["is_smart_clean_mode_set_supported"] is True
    assert snap["ui"]["is_carpet_supported"] is False
    assert snap["all"]["is_water_slide_mode_supported"] is True
    assert snapshot_dock(features) == {
        "is_collectable": True,
        "is_washable": True,
        "is_dryable": False,
    }


def test_smartplan_is_offered_only_when_the_device_flag_is_set():
    on = SimpleNamespace(is_smart_clean_mode_set_supported=True, is_water_slide_mode_supported=True)
    off = SimpleNamespace(is_smart_clean_mode_set_supported=False, is_water_slide_mode_supported=True)
    assert capabilities_payload(_device("roborock.vacuum.a294", on), on)["smartplan"] == {
        "device": True,
        "water_slide": True,
        "offered": True,
    }
    denied = capabilities_payload(_device("roborock.vacuum.a15", off), off)
    assert denied["smartplan"]["offered"] is False
    assert denied["model"] == "roborock.vacuum.a15"
    assert denied["dock"]["is_washable"] is False


def test_missing_features_do_not_invent_support():
    payload = capabilities_payload(SimpleNamespace(duid="x", name="n", product=None), None)
    assert payload["features"] == {}
    assert payload["smartplan"]["offered"] is False
    assert payload["dock"] == {}
