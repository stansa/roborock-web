# Changelog

## 2.0.0

V2 exposes robot settings that V1 fetched partially or not at all, and it fixes SmartPlan on water-slide firmware without editing the installed library.

### Bugs fixed

- python-roborock 7.38.0 `get_water_modes()` returned only the water-slide list and dropped `WaterModes.SMART_MODE` even when `is_smart_clean_mode_set_supported` was true. `set_cleaning_mode("smart_mode")` then raised unsupported. `compat/clean_modes.py` keeps the slide modes and appends SmartPlan, and Custom when that flag is set. The patch is in-process and idempotent.
- The cleaning-mode selector hid `smart_mode` until a localStorage toggle was turned on. The toggle is gone. The selector follows `cleaning_options`.
- Mop-dryer duration updates forced drying on. The setter now keeps the current on/off state and the cliff profiles, and only changes `dry_time`.
- Carpet boost updates could have replaced the robot's calibration object with a bare enable bit. The setter reads `GET_CARPET_MODE` and writes the same fields back with `enable` changed.
- Carpet behavior hid Cross unless a different feature, deep carpet, was flagged. A successful `GET_CARPET_CLEAN_MODE` now offers rise, avoid, ignore, and cross together.
- The page loaded fonts from Google. It now uses the system font stack.
- The demo was one Qrevo-style robot, so S7 sessions could be offered dock commands. Demo actions for empty, wash, and dry return 400 on the S7 profile.

### Existing behavior newly shown

Shown only when that robot's trait or reply is present:

- SmartPlan in the mode selector, with the library payload fan 110, water 209, mop 306.
- Carpet behavior and deep carpet cleaning, beside carpet boost.
- Auto-empty frequency separate from emptying power.
- Smart mop-wash interval (10, 15, 20, 25, 30 minutes, or the robot's current value).
- Mop-drying duration (2, 3, 4 hours, or the robot's current value).
- Off-peak charging window.
- Obstacle avoidance switch, or the two-level mode when the trait has options.
- Spot clean while the robot is idle.
- Schedules: list and delete. Create stays in the official app.
- Per-room suction, water, route, repeat, and vac-then-mop when those flags are on.
- Capability snapshot on status and settings, including whether SmartPlan is offered.
- Product name next to the model in the header, device list, and About.
- Obstacle photos. When a map obstacle has a `photo_name`, the marker opens that image through `ObstaclePhotoTrait.get_photo`. The live camera stream is not included.
- Stop empty and stop wash. While the robot reports `emptying_the_bin` or `washing_the_mop`, the dock button sends the library's stop method.
- Last-clean `avoid_count` and `wash_count` on the History card when the clean record includes them.
- The AI assistant accepts xAI, OpenAI, Anthropic, or an OpenAI-compatible address. A saved `data/anthropic.json` still works. The key is not returned by the API.
- Furniture, curtains, door thresholds, cliffs, low spaces, custom carpets, dirty areas, missed areas and removed areas. The stock map parser dropped those blocks. V2 reads the published V1 layouts and draws them. Saving a move is still the Roborock app: the library has command names and no payload.
- Cleaning solution on the dock, when `clean_fluid_status` is not null. The S7 demo leaves it out.
- Status chips for locating, mapping, low water, a mop that is off the robot, and a map the robot did not save. Each chip is omitted when that field is missing or zero.
- "Charging paused" while the robot is on the dock waiting for off-peak hours. This uses the library dock state and appears only when `is_supported_valley_electricity` is true.

### Tests

- `tests/test_clean_modes.py` calls python-roborock 7.38.0 before and after the patch.
- `tests/test_settings_codec.py` checks carpet, dryer, smart-wash, and timer payloads.
- `tests/test_capabilities.py` checks that SmartPlan is offered only with the device flag.
- `tests/test_demo_api.py` checks the QX and S7 demo profiles, preserved fields, and HTTP 400 / 404.
- Existing AI and recap tests still pass.
- The demo API also checks the shoes obstacle photo, rejected photo ids, stop empty, stop wash, and the last-clean counts.
- `tests/test_mapblocks.py` checks furniture, curtain and threshold bytes, including a block that is too short to trust.
- `tests/test_settings_codec.py` checks that status notices stay empty until the robot reports them, and that off-peak pause stays hidden without the valley-electricity flag.

On this machine: 42 passed, Python 3.14.10, python-roborock 7.38.0. `tsc --noEmit` and the UI build passed with Node 26.14.0. No test talked to a robot. No test called a real model.

### Not in this release

Wash-water temperature, carpet-first, dry-interval timer, identify-furniture, dirty-replenish, smart-cliff, map backup and restore, creating schedules, writing no-carpet zones, saving furniture or thresholds, the live camera, remote driving, and skip-current-area. Those command names have no request model in python-roborock 7.38.0. See [KNOWN_LIMITATIONS.md](KNOWN_LIMITATIONS.md).
