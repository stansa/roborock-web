"""SmartPlan / water-slide compatibility for python-roborock 7.38.x.

In 7.38.0, `get_water_modes()` returns only `_WATER_SLIDE_MODES` when
`features.is_water_slide_mode_supported` is true. That drops
`WaterModes.SMART_MODE` even when `is_smart_clean_mode_set_supported` is
true, so `get_cleaning_mode_options()` also hides SmartPlan.

The official app still offers SmartPlan on those robots (including the
QX Revo Max / roborock.vacuum.a294). This module preserves the water-slide
range and appends SmartPlan / Custom when the matching capability flags
are set. It never enables SmartPlan without the device flag.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

_LOGGER = logging.getLogger(__name__)

try:
    from roborock.data.v1.v1_clean_modes import (
        CleaningMode,
        WaterModes,
        get_cleaning_mode_options as _library_cleaning_mode_options,
        get_water_modes as _library_water_modes,
    )
except ImportError:  # pragma: no cover - tests can supply fakes
    CleaningMode = None  # type: ignore[misc, assignment]
    WaterModes = None  # type: ignore[misc, assignment]
    _library_cleaning_mode_options = None
    _library_water_modes = None


def _flag(features: Any, name: str) -> bool:
    value = getattr(features, name, False)
    if callable(value):
        value = value()
    return bool(value)


def complete_water_modes(
    features: Any,
    library_get: Callable[[Any], list[Any]] | None = None,
) -> list[Any]:
    """Return water modes including SmartPlan on water-slide devices that support it."""
    getter = library_get or _library_water_modes
    if getter is None:
        raise RuntimeError("python-roborock is not installed")
    modes = list(getter(features))
    if WaterModes is None:
        return modes

    def _has(mode: Any) -> bool:
        return any(m is mode or getattr(m, "code", None) == getattr(mode, "code", None) for m in modes)

    if _flag(features, "is_smart_clean_mode_set_supported") and not _has(WaterModes.SMART_MODE):
        modes.append(WaterModes.SMART_MODE)
    if _flag(features, "is_customized_clean_supported") and not _has(WaterModes.CUSTOMIZED):
        modes.append(WaterModes.CUSTOMIZED)
    return modes


def get_cleaning_mode_options_compat(
    features: Any,
    library_get: Callable[[Any], list[Any]] | None = None,
) -> list[Any]:
    """High-level cleaning modes, with SmartPlan restored when the flag is set."""
    getter = library_get or _library_cleaning_mode_options
    if getter is None:
        raise RuntimeError("python-roborock is not installed")
    options = list(getter(features))
    if CleaningMode is None:
        return options
    if not _flag(features, "is_support_water_mode"):
        return options
    if _flag(features, "is_smart_clean_mode_set_supported") and CleaningMode.SMART_MODE not in options:
        options.append(CleaningMode.SMART_MODE)
    return options


def install() -> None:
    """Patch python-roborock in-process so `set_cleaning_mode('smart_mode')` works.

    Replaces `get_water_modes` on the library module and on any already-imported
    alias. Safe to call more than once. Does not write to site-packages.
    """
    try:
        import sys
        import roborock.data.v1.v1_clean_modes as src
    except ImportError:
        _LOGGER.info("python-roborock not available; SmartPlan compatibility not installed")
        return

    original = src.get_water_modes
    if getattr(original, "_roborock_web_v2", False):
        return

    def wrapped(features: Any) -> list[Any]:
        return complete_water_modes(features, library_get=original)

    wrapped._roborock_web_v2 = True  # type: ignore[attr-defined]
    wrapped._roborock_web_v2_original = original  # type: ignore[attr-defined]
    src.get_water_modes = wrapped
    patched = 1
    for module in list(sys.modules.values()):
        if module is None or module is src:
            continue
        try:
            current = getattr(module, "get_water_modes", None)
        except Exception:  # noqa: BLE001 - broken modules during import
            continue
        if current is original:
            setattr(module, "get_water_modes", wrapped)
            patched += 1
    _LOGGER.info("Installed SmartPlan water-mode compatibility (%s bindings)", patched)
