"""Device capability snapshots for the UI.

Flags come from python-roborock `DeviceFeatures` (and dock features), not from
hard-coded model names. Model ids are included only as identity.
"""

from __future__ import annotations

from dataclasses import fields
from typing import Any

# Official-app features this UI can actually drive, or can at least report.
UI_FEATURES = (
    "is_smart_clean_mode_set_supported",
    "is_water_slide_mode_supported",
    "is_support_water_mode",
    "is_pure_clean_mop_supported",
    "is_customized_clean_supported",
    "is_custom_mode_supported",
    "is_clean_route_setting_supported",
    "is_clean_count_setting_supported",
    "is_max_plus_mode_supported",
    "is_carpet_supported",
    "is_carpet_deep_clean_supported",
    "is_setting_carpet_first_supported",
    "is_carpet_custom_clean_supported",
    "is_supported_drying",
    "is_dry_interval_timer_supported",
    "is_dust_collection_setting_supported",
    "is_collect_dust_mode_supported",
    "is_supported_valley_electricity",
    "is_set_child_supported",
    "is_led_status_switch_supported",
    "is_flow_led_setting_supported",
    "is_support_custom_dnd",
    "is_avoid_collision_supported",
    "is_avoid_collision_mode_supported",
    "is_multi_floor_supported",
    "is_support_backup_map",
    "is_hot_wash_towel_supported",
    "is_clean_then_mop_mode_supported",
    "is_custom_clean_mode_count_supported",
    "is_two_gears_no_collision_supported",
    "is_auto_collection_2_supported",
    "is_super_deep_wash_supported",
    "is_dirty_replenish_clean_supported",
    "is_mop_shake_module_supported",
    "is_support_fetch_timer_summary",
    "is_multi_map_segment_timer_supported",
    "is_fw_filter_obstacle_supported",
    "is_ai_recognition_obstacle_supported",
    "is_room_name_supported",
    "is_re_segment_supported",
    "is_mop_forbidden_supported",
    "is_current_map_restore_enabled",
)


def _flag(obj: Any, name: str) -> bool:
    if obj is None:
        return False
    value = getattr(obj, name, False)
    if callable(value):
        try:
            value = value()
        except TypeError:
            return False
    return bool(value)


def snapshot_features(features: Any) -> dict[str, bool]:
    """Every `is_*` boolean on DeviceFeatures, plus a focused UI subset."""
    all_flags: dict[str, bool] = {}
    try:
        for field in fields(features):
            if field.name.startswith("is_"):
                all_flags[field.name] = _flag(features, field.name)
    except TypeError:
        for name in dir(features):
            if name.startswith("is_") and not name.endswith("_"):
                value = getattr(features, name, False)
                if not callable(value):
                    all_flags[name] = bool(value)
    ui = {key: all_flags.get(key, _flag(features, key)) for key in UI_FEATURES}
    return {"ui": ui, "all": all_flags}


def snapshot_dock(features: Any) -> dict[str, bool]:
    dock = getattr(features, "dock_features", None)
    names = ("is_collectable", "is_washable", "is_dryable")
    return {name: _flag(dock, name) for name in names}


def capabilities_payload(device: Any, features: Any | None = None) -> dict[str, Any]:
    product = getattr(device, "product", None)
    feats = features if features is not None else getattr(getattr(device, "v1_properties", None), "device_features", None)
    flags = snapshot_features(feats) if feats is not None else {"ui": {}, "all": {}}
    return {
        "duid": getattr(device, "duid", None),
        "name": getattr(device, "name", None),
        "model": getattr(product, "model", None),
        "product": getattr(product, "name", None),
        "features": flags["ui"],
        "features_all": flags["all"],
        "dock": snapshot_dock(feats) if feats is not None else {},
        "smartplan": {
            "device": flags["ui"].get("is_smart_clean_mode_set_supported", False),
            "water_slide": flags["ui"].get("is_water_slide_mode_supported", False),
            # Exposed when the device flag is on, even on water-slide firmware.
            "offered": flags["ui"].get("is_smart_clean_mode_set_supported", False),
        },
    }
