"""SmartPlan must survive the python-roborock 7.38.0 water-slide early return.

These tests call the installed library. They do not talk to a robot.
"""

from __future__ import annotations

import pytest
from roborock.device_features import DeviceFeatures
from roborock.exceptions import RoborockUnsupportedFeature

import roborock.data.v1.v1_clean_modes as clean_modes
from compat.clean_modes import complete_water_modes, get_cleaning_mode_options_compat, install
from roborock.data.v1.v1_clean_modes import (
    CleaningMode,
    WaterModes,
    get_cleaning_mode_options,
    get_cleaning_mode_parameters,
)


def _features(**flags: bool) -> DeviceFeatures:
    features = DeviceFeatures.from_feature_flags(0, "", [], None)
    for name, value in flags.items():
        setattr(features, name, value)
    return features


def _original_water_modes():
    current = clean_modes.get_water_modes
    return getattr(current, "_roborock_web_v2_original", current)


QX = dict(
    is_support_water_mode=True,
    is_water_slide_mode_supported=True,
    is_smart_clean_mode_set_supported=True,
    is_pure_clean_mop_supported=True,
    is_customized_clean_supported=True,
    is_clean_route_setting_supported=True,
)

S7 = dict(
    is_support_water_mode=True,
    is_water_slide_mode_supported=False,
    is_smart_clean_mode_set_supported=False,
    is_mop_shake_module_supported=True,
    is_pure_clean_mop_supported=True,
    is_customized_clean_supported=True,
    is_clean_route_setting_supported=True,
)


def test_unpatched_water_slide_drops_smartplan():
    features = _features(**QX)
    modes = _original_water_modes()(features)
    assert WaterModes.PURE_WATER_FLOW_MIDDLE in modes
    assert WaterModes.SMART_MODE not in modes
    assert WaterModes.CUSTOMIZED not in modes


def test_compat_keeps_slide_modes_and_appends_smartplan_only_with_the_flag():
    original = _original_water_modes()
    flagged = _features(**QX)
    modes = complete_water_modes(flagged, library_get=original)
    assert WaterModes.PURE_WATER_FLOW_MIDDLE in modes
    assert WaterModes.SMART_MODE in modes
    assert WaterModes.CUSTOMIZED in modes

    no_smart = _features(**{**QX, "is_smart_clean_mode_set_supported": False})
    modes = complete_water_modes(no_smart, library_get=original)
    assert WaterModes.SMART_MODE not in modes
    assert WaterModes.PURE_WATER_FLOW_MIDDLE in modes
    assert WaterModes.CUSTOMIZED in modes


def test_shake_mop_without_the_flag_stays_mild_standard_intense():
    features = _features(**S7)
    modes = _original_water_modes()(features)
    assert WaterModes.MILD in modes
    assert WaterModes.STANDARD in modes
    assert WaterModes.INTENSE in modes
    assert WaterModes.SMART_MODE not in modes
    assert WaterModes.LOW not in modes
    options = [mode.value for mode in get_cleaning_mode_options_compat(features)]
    assert "smart_mode" not in options
    assert "vacuum" in options and "mop" in options


def test_installed_patch_exposes_and_encodes_smartplan():
    install()
    features = _features(**QX)
    options = get_cleaning_mode_options(features)
    assert CleaningMode.SMART_MODE in options
    compat_options = get_cleaning_mode_options_compat(features)
    assert CleaningMode.SMART_MODE in compat_options
    assert get_cleaning_mode_parameters(CleaningMode.SMART_MODE, features) == [
        {"fan_power": 110, "water_box_mode": 209, "mop_mode": 306}
    ]


def test_without_the_patch_smartplan_is_rejected_again():
    """The regression is the library, not a hardcoded mode list."""
    install()
    original = _original_water_modes()
    features = _features(**QX)
    clean_modes.get_water_modes = original
    try:
        with pytest.raises(RoborockUnsupportedFeature):
            get_cleaning_mode_parameters(CleaningMode.SMART_MODE, features)
        assert CleaningMode.SMART_MODE not in get_cleaning_mode_options(features)
    finally:
        clean_modes.get_water_modes = original
        install()
    assert CleaningMode.SMART_MODE in get_cleaning_mode_options(features)


def test_compat_options_append_smartplan_when_the_library_list_omits_it():
    features = _features(**QX)

    def library_get(_features):
        return [CleaningMode.VACUUM, CleaningMode.VAC_AND_MOP]

    options = get_cleaning_mode_options_compat(features, library_get=library_get)
    assert options[-1] is CleaningMode.SMART_MODE

    features.is_smart_clean_mode_set_supported = False
    assert CleaningMode.SMART_MODE not in get_cleaning_mode_options_compat(features, library_get=library_get)


def test_install_is_idempotent():
    install()
    first = clean_modes.get_water_modes
    install()
    assert clean_modes.get_water_modes is first
    assert getattr(first, "_roborock_web_v2", False) is True
