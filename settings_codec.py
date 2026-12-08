"""Parse and preserve Roborock setting payloads without dropping unknown fields."""

from __future__ import annotations

from typing import Any

from roborock.data.v1.v1_code_mappings import RoborockDockState
from roborock.data.v1.v1_containers import get_dock_state

# Numeric codes follow the Q-series carpet enum that has been live-checked on
# similar docks (0 rise, 1 avoid, 2 ignore, 3 cross). Older S-series notes
# disagree, so V2 still treats a successful read as authoritative and labels
# a write as awaiting verification on the QX Revo Max. See FEATURE_COMPATIBILITY.md.
CARPET_CLEAN_MODES = (
    (0, "rise", "Lift the mop and vacuum the carpet"),
    (1, "avoid", "Stay off carpets"),
    (2, "ignore", "Treat carpets like hard floor"),
    (3, "cross", "Cross carpets without cleaning them"),
)
CARPET_CODE = {name: code for code, name, _label in CARPET_CLEAN_MODES}

# Fields the carpet-boost command stores beside the on/off switch.
CARPET_PRESERVE = ("enable", "current_integral", "current_high", "current_low", "stall_time")
DRY_ON_PRESERVE = ("cliff_on", "cliff_off", "count", "dry_time", "dry_heating_film_time")
DRY_OFF_PRESERVE = ("cliff_on", "cliff_off", "count")

DRY_TIME_OPTIONS = (7200, 10800, 14400)  # 2h, 3h, 4h as used by the official app
WASH_INTERVAL_OPTIONS = (600, 900, 1200, 1500, 1800)  # seconds


def status_notices(
    *,
    is_locating: int | None = None,
    is_exploring: int | None = None,
    water_shortage_status: int | None = None,
    water_box_carriage_status: int | None = None,
    unsave_map_reason: int | None = None,
    unsave_map_flag: int | None = None,
    state: Any = None,
    battery: int | None = None,
    charge_status: Any = None,
    valley_electricity: bool = False,
) -> list[dict[str, str]]:
    """Status lines the robot already reports. A missing or zero field stays hidden.

    Off-peak waiting uses python-roborock's dock-state helper, and only when
    this robot's valley-electricity flag is on. A zero charge-waiting value on
    an older robot is not treated as paused charging.
    """
    notes: list[dict[str, str]] = []
    if is_locating:
        notes.append({"code": "locating", "level": "info", "text": "Finding its place"})
    if is_exploring:
        notes.append({"code": "exploring", "level": "info", "text": "Mapping the home"})
    if water_shortage_status:
        notes.append({"code": "water_shortage", "level": "warn", "text": "Clean water is low"})
    # 1 means the mop module is on the robot. 0 means it reported the mop is off.
    if water_box_carriage_status == 0:
        notes.append({"code": "mop_off", "level": "warn", "text": "Mop is off the robot"})
    if unsave_map_reason or unsave_map_flag:
        notes.append({"code": "map_unsaved", "level": "warn", "text": "This map was not saved"})
    if valley_electricity:
        dock = get_dock_state(
            state=state,
            battery=battery,
            charge_status=charge_status,
            is_supported_valley_electricity=True,
        )
        if dock == RoborockDockState.off_peak_waiting:
            notes.append({
                "code": "off_peak",
                "level": "info",
                "text": "Charging paused until off-peak hours",
            })
    return notes


def unwrap(res: Any) -> Any:
    if isinstance(res, list) and res:
        return res[0]
    return res


def as_dict(res: Any) -> dict[str, Any]:
    item = unwrap(res)
    if isinstance(item, dict):
        return dict(item)
    if hasattr(item, "as_dict"):
        return dict(item.as_dict())
    return {}


def truthy(value: Any) -> bool:
    if value in (True, 1, "1", "true", "True"):
        return True
    return bool(value) and value not in (0, "0", False, None)


def carpet_boost_from_response(res: Any) -> dict[str, Any]:
    item = as_dict(res)
    return {
        "enabled": truthy(item.get("enable", item.get("enabled"))),
        "current_integral": item.get("current_integral"),
        "current_high": item.get("current_high"),
        "current_low": item.get("current_low"),
        "stall_time": item.get("stall_time"),
        "raw": item,
    }


def carpet_clean_from_response(res: Any, features: dict[str, bool] | None = None) -> dict[str, Any] | None:
    """Normalise GET_CARPET_CLEAN_MODE.

    A successful read is the capability. The four Q-series names are offered
    together. `features` is accepted so callers can pass the device snapshot,
    but it does not hide Cross behind the separate deep-carpet flag.
    """
    del features  # capability is the successful read, not a second flag
    if isinstance(unwrap(res), int):
        item = {"carpet_clean_mode": unwrap(res)}
    else:
        item = as_dict(res)
    if not item:
        return None
    code = item.get("carpet_clean_mode", item.get("mode"))
    if code is None:
        return None
    code = int(code)
    names = {c: n for c, n, _ in CARPET_CLEAN_MODES}
    options = [name for _code, name, _label in CARPET_CLEAN_MODES]
    current = names.get(code, str(code))
    if current not in options:
        options.append(current)
    return {"code": code, "value": current, "options": options, "raw": item}


def collision_from_response(res: Any) -> dict[str, Any] | None:
    item = as_dict(res)
    if not item:
        return None
    if "status" in item:
        return {"enabled": truthy(item["status"]), "raw": item}
    if "enable" in item:
        return {"enabled": truthy(item["enable"]), "raw": item}
    if "enabled" in item:
        return {"enabled": truthy(item["enabled"]), "raw": item}
    return {"enabled": False, "raw": item}


def carpet_code(name: str) -> int:
    try:
        return CARPET_CODE[name]
    except KeyError as err:
        raise ValueError(f"Unknown carpet mode: {name}") from err


def carpet_mode_update(res: Any, enabled: bool) -> list[dict[str, Any]]:
    """Toggle carpet boost and keep every other field the robot sent."""
    item = as_dict(res)
    kept = {key: item[key] for key in CARPET_PRESERVE if key in item and key != "enable"}
    for key, value in item.items():
        if key not in kept and key != "enable":
            kept[key] = value
    kept["enable"] = 1 if enabled else 0
    return [kept]


def _profile(profile: Any, keys: tuple[str, ...]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if profile is None:
        return out
    if isinstance(profile, dict):
        source = profile
        for key in keys:
            if key in source and source[key] is not None:
                out[key] = source[key]
        return out
    for key in keys:
        value = getattr(profile, key, None)
        if value is not None:
            out[key] = value
    return out


def dryer_setting_payload(setting: Any, dry_time: int | None = None, enabled: bool | None = None) -> dict[str, Any]:
    """Build APP_SET_DRYER_SETTING without dropping the profiles the dock already has.

    `enabled` left as None keeps the current auto-dry switch. Changing the
    duration must not force drying on.
    """
    if enabled is None:
        status = getattr(setting, "status", None)
        if status is None:
            status = 1 if getattr(setting, "is_on", False) else 0
    else:
        status = 1 if enabled else 0
    on = _profile(getattr(setting, "on", None), DRY_ON_PRESERVE)
    if dry_time is not None:
        on["dry_time"] = int(dry_time)
    off = _profile(getattr(setting, "off", None), DRY_OFF_PRESERVE)
    payload: dict[str, Any] = {"status": int(status)}
    if on:
        payload["on"] = on
    if off:
        payload["off"] = off
    return payload


def smart_wash_update(
    current_enabled: Any,
    current_interval: Any,
    *,
    enabled: bool | None = None,
    interval: int | None = None,
) -> dict[str, int]:
    """Change smart-wash fields that were passed and keep the other one."""
    if interval is not None and interval not in WASH_INTERVAL_OPTIONS and interval != current_interval:
        raise ValueError("Unsupported mop-wash interval")
    smart = truthy(current_enabled) if enabled is None else bool(enabled)
    gap = current_interval if interval is None else interval
    if gap is None:
        gap = 1200
    return {"smart_wash": 1 if smart else 0, "wash_interval": int(gap)}


def deep_carpet_from_response(res: Any) -> dict[str, Any] | None:
    item = as_dict(res)
    if not item:
        return None
    for key in ("status", "enable", "enabled", "carpet_deep_clean"):
        if key in item:
            return {"enabled": truthy(item[key]), "raw": item}
    return {"enabled": False, "raw": item}


def timers_from_response(res: Any) -> list[dict[str, Any]]:
    """Best-effort normalisation of GET_TIMER. Format varies by firmware."""
    raw = res if isinstance(res, list) else [res] if res else []
    out: list[dict[str, Any]] = []
    for i, item in enumerate(raw):
        if item in (None, "", []):
            continue
        if isinstance(item, dict):
            out.append({
                "id": item.get("id", i),
                "enabled": truthy(item.get("enabled", item.get("enable", 1))),
                "cron": item.get("cron") or item.get("time"),
                "raw": item,
            })
            continue
        if isinstance(item, (list, tuple)) and item:
            ident = item[0]
            enabled = 1
            cron = None
            if len(item) > 1 and isinstance(item[1], str):
                cron = item[1]
            if len(item) > 3:
                enabled = item[3] if isinstance(item[3], int) else 1
            out.append({"id": ident, "enabled": truthy(enabled), "cron": cron, "raw": list(item)})
            continue
        out.append({"id": i, "enabled": True, "cron": None, "raw": item})
    return out
