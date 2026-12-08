# Feature compatibility

V2 decides what to show from the connected robot's flags and from settings the robot actually returns. Model names are labels only. Nothing in this file was checked by running V2 against the QX Revo Max or the S7. There is no `data/` session in this workspace, so the robots were not queried.

Labels used below:

| Label | Meaning |
|---|---|
| Implemented and unit-tested | Covered by pytest against the library, the payload codec, or the demo API. |
| Implemented, awaiting hardware verification | The code path exists and the demo or a mock exercises it. It has not been sent to either robot. |
| Unsupported by the device or library | Hidden on that profile because the flag, trait, or demo stand-in does not offer it. A live robot can still reveal it if its reply says so. |
| Requires further protocol investigation | The command or flag exists, and V2 does not send it, because the payload is unpublished or the action is destructive. |
| Owner-reported | You confirmed this on the QX Revo Max before V2. V2 reimplements that behavior. This workspace did not repeat the check. |

The demo robots (`demo-qx-revo-max`, `demo-s7`) are stand-ins. The QX demo uses named water levels (`low` / `medium` / `high`). A live QX with water-slide mode reports slider codes 221–250 from python-roborock. The S7 demo uses mild / standard / intense, which is what `get_water_modes()` returns for a vibrating mop.

Official-app column: "Typical" means the official Roborock app usually has this on that product line. It is not a screenshot of your phone.

## QX Revo Max

Costco RRE0QUI. Internal model `roborock.vacuum.a294`.

You reported `is_smart_clean_mode_set_supported = True`, and that `is_water_slide_mode_supported` made python-roborock 7.38.0 drop SmartPlan. A local append of `WaterModes.SMART_MODE` worked on this robot. V2 does that append in-process (`compat/clean_modes.py`) and does not edit `.venv`.

### Cleaning modes

| Feature | Official app | Device support | Library | Backend | Frontend | V2 status |
|---|---|---|---|---|---|---|
| SmartPlan | Typical | Owner-reported flag | `WaterModes.SMART_MODE` (209), fan 110, mop 306. 7.38.0 omits it when water-slide is on | `set_cleaning_mode("smart_mode")` after the compat patch | Selector shows `smart_mode` when the status list contains it | Implemented and unit-tested. Execution on this robot was owner-reported for the same wire values, not re-run from V2 |
| Vacuum, vac+mop, mop | Typical | Expected | `CleaningMode` plus `is_pure_clean_mop_supported` | `status.set_cleaning_mode` | Mode selector | Implemented and unit-tested on the demo. Awaiting hardware verification |
| Custom mode | Typical | Expected when `is_customized_clean_supported` | `WaterModes.CUSTOMIZED` (204) | Same setter | Shown when the device list includes `custom` | Implemented and unit-tested. Awaiting hardware verification |
| Water flow | Typical slider on this dock | Owner-reported water-slide flag | `get_water_modes`. Slide codes 221–250, default mopping water `PURE_WATER_FLOW_MIDDLE` (235) | Fan / water / mop setters | Chips from `water_options`. `smart_mode` and `custom` stay off the chips | Implemented and unit-tested for the library list. Live slider codes awaiting hardware verification |
| Suction | Typical | Expected, including Max+ when flagged | `get_clean_modes` | `SET_CUSTOM_MODE` | Suction chips. Max+ hidden while mopping | Implemented, awaiting hardware verification |
| Mop route | Typical | Expected | `get_clean_routes` (`standard`, `deep`, `deep_plus`, `fast`) | `SET_MOP_MODE` | Route chips | Implemented, awaiting hardware verification. Cross-hatch cleaning is this route (`deep` / `deep_plus`), not carpet code 3 |
| Repeat | Typical | Expected when `is_clean_count_setting_supported` | Status trait | `set_repeat` / start payload | Pass picker, 1–2 for the whole home, 1–3 for rooms and zones | Already in V1. Awaiting a V2 hardware check |
| Per-room modes | Typical inside Custom | Expected when the customize-clean trait exists | `customize_clean_mode.set_segment_clean_mode` | `set_room_mode` sends only the fields you change. A new room still needs fan, water, and mop | Settings → Room cleaning | Implemented and unit-tested on the demo. Awaiting hardware verification |

### Carpet

| Feature | Official app | Device support | Library | Backend | Frontend | V2 status |
|---|---|---|---|---|---|---|
| Carpet boost | Typical | Expected | `GET_CARPET_MODE` / `SET_CARPET_MODE` | Toggle rewrites `enable` and copies `current_integral`, `current_high`, `current_low`, `stall_time`, and any other field | Settings switch | Implemented and unit-tested. Awaiting hardware verification |
| Carpet behavior | Typical: Rise, Avoid, Ignore, Cross | Unknown until `GET_CARPET_CLEAN_MODE` succeeds | No trait. Command pair is in the library | `{"carpet_clean_mode": code}` | Four choices when the read succeeds | Implemented and unit-tested. Code map 0 rise, 1 avoid, 2 ignore, 3 cross is the Q-series mapping and is awaiting hardware verification. Older S-series notes swap some of these names |
| Deep carpet | Typical separate switch | Flag `is_carpet_deep_clean_supported` | `APP_GET/SET_CARPET_DEEP_CLEAN_STATUS` `{status: 0\|1}` | `set_carpet_deep` | Switch, only if the read returns | Implemented and unit-tested on the demo. Awaiting hardware verification |
| Carpet recognition / crossing | Part of the behavior above | Same read | Same command | Not a second control | Not a second control | Rise / Avoid / Ignore / Cross cover this. No extra command was added |

### Dock

| Feature | Official app | Device support | Library | Backend | Frontend | V2 status |
|---|---|---|---|---|---|---|
| Auto-empty frequency | Typical | Dock trait | `dust_collection.set_frequency` | `set_dust_frequency`. `off` + `balanced` renders as one switch | Settings | Implemented and unit-tested on the demo. Awaiting hardware verification |
| Emptying power | Typical | `dust_collection_mode` | `set_dust_collection_mode`. `strong` is omitted unless it is already active | `set_dust_mode` | Choice list from the trait | Implemented, awaiting hardware verification |
| Wash intensity | Typical | `wash_towel_mode` | `WashTowelModes` light / balanced / deep / smart or super_deep from flags | `set_wash_mode` | Choice list | Implemented and unit-tested on the demo. Awaiting hardware verification |
| Smart mop wash interval | Typical, 10–30 min | `smart_wash_params` | `SET_SMART_WASH_PARAMS` `{smart_wash, wash_interval}` | Changing one field keeps the other. Known steps 600, 900, 1200, 1500, 1800. The robot's current value is also accepted | Switch plus minute chips | Implemented and unit-tested. Awaiting hardware verification |
| Mop drying and duration | Typical, 2 / 3 / 4 h | `mop_dryer` | `APP_SET_DRYER_SETTING` | Duration update keeps `status` and the on/off cliff profiles. It does not force drying on | Switch plus hour chips | Implemented and unit-tested. Awaiting hardware verification |
| Wash-water temperature | Some Q Revo docks | Flag `is_hot_wash_towel_supported` only | `GET/SET_WASH_WATER_TEMPERATURE` with no payload model | Not sent | Hidden | Requires further protocol investigation |
| Dust bag, tanks, strainer, brushes | Typical maintenance | Dock consumable keys when the robot returns them | Consumables trait | Reset by key | Maintenance card | Already in V1. Awaiting a V2 hardware check |
| Cleaning solution | Typical on docks that dose it | `clean_fluid_status` is null when the dock status bits say the bottle is absent | Decoded from the dock status word. No setter in 7.38.0 | Status field `dock.clean_fluid`, omitted when null | Dock tank, and a refill warning when the status is `empty_not_installed` | Implemented and unit-tested on the demo. The QX stand-in reports it. The S7 stand-in does not. Awaiting hardware verification |
| Start and stop empty | Typical while the dock is emptying | `dust_collection` when the dock can collect | `start_dust_collection` / `stop_dust_collection` | `empty_bin`, `stop_empty`. Raw `APP_START/STOP_COLLECT_DUST` only if the trait is missing | Empty becomes Stop empty while the state is `emptying_the_bin` | Implemented and unit-tested on the demo. Awaiting hardware verification |
| Start and stop mop wash | Typical while the dock is washing | `wash_towel_mode` when the dock can wash | `start_wash` / `stop_wash` | `wash_mop`, `stop_wash`. Raw `APP_START/STOP_WASH` only if the trait is missing | Wash becomes Stop wash while the state is `washing_the_mop` | Implemented and unit-tested on the demo. Awaiting hardware verification |

### Charging and behavior

| Feature | Official app | Device support | Library | Backend | Frontend | V2 status |
|---|---|---|---|---|---|---|
| Off-peak charging | Typical on this generation | `valley_electricity_timer` when the flag is on | `set_timer` / `disable`. Live pause is `get_dock_state` → `off_peak_waiting`, and only when `is_supported_valley_electricity` is true | `set_offpeak`. Status notice `off_peak` | Time window. While paused, the status line says charging is waiting for off-peak hours | Implemented and unit-tested. The window is awaiting hardware verification |
| Locating, mapping, low water, mop off, unsaved map | The app shows these while they are true | The matching status fields. A zero or a missing field is not shown | `StatusV2` fields already parsed by python-roborock. No new command | `notices` on the status payload | A chip on the status card | Implemented and unit-tested. Awaiting hardware verification. Integers with no library name (wash phase, corner mode, replenish mode) are not labeled |
| Schedules | Typical | `GET_TIMER` | `DEL_TIMER` to remove. `SET_TIMER` shape depends on the model | List and delete only | Settings → Schedules | Implemented and unit-tested for delete. Creating a schedule requires further protocol investigation |
| Child lock, status light, flow light | Typical. Flow light is model-specific | Traits | Switch traits | `set_child_lock`, `set_led`, `set_flow_led` | Shown when the value is not null | Already in V1 for child lock and status light. Flow light awaiting hardware verification |
| Do not disturb | Typical | DND trait | `set_dnd_timer` / `disable` | `set_dnd` | Time window | Already in V1. Awaiting a V2 hardware check |
| Obstacle avoidance | Typical on Q Revo | `collision_avoidance`, or `collision_avoidance_mode` when the two-level flag is on | Switch sends `{status: 0\|1}`. Modes are `high_coverage` (1) and `less_collision` (2) | `set_collision_avoid` or `set_collision_mode` | Switch, or a two-choice control when options exist | Implemented and unit-tested for the switch payload. Awaiting hardware verification |
| Spot clean | Typical | `APP_SPOT` is a standard command | `RoborockCommand.APP_SPOT` | `spot` | Spot button while idle, unless `spot_supported` is false | Implemented, awaiting hardware verification |
| Find robot | Typical | `FIND_ME` | Same | `locate` | Find button | Already in V1 |
| Routines | Typical | Routines trait | `get_routines` / run | `run_routine` | Settings list | Already in V1. Awaiting a V2 hardware check |

### Maps, maintenance, history

| Feature | Official app | Device support | Library | Backend | Frontend | V2 status |
|---|---|---|---|---|---|---|
| Multi-floor maps | Typical | `maps` trait | `set_current_map` | `select_map` | Map picker when more than one map is returned | Already in V1 |
| Rooms, merge, split | Typical | Map segments | `MERGE_SEGMENT`, `SPLIT_SEGMENT` | Existing editor actions | Edit map | Already in V1 |
| Room names | Official names come from the cloud. This app can keep a local nickname | `rooms` trait, `is_room_name_supported` | Read-only cloud names | `rename_room` writes `data/room_names.json` only | Editor and the name prompt | Local nickname only. The official name is not written back |
| No-go, no-mop, virtual walls | Typical | Map blocks | `SAVE_MAP` via `build_restriction_payload` | `save_restrictions` | Editor | Already in V1 |
| No-carpet zones | Typical | Parsed from the map | Shown. The save payload does not include them | Warning in the editor | Drawn on the map | Requires further protocol investigation before they can be written back |
| Furniture, curtains, thresholds | The app draws furniture, curtains, door sills, cliffs, low spaces, custom carpets, dirty areas, missed areas and removed areas from the map | Those blocks are in the V1 map. The stock parser drops them | `mapblocks.py` reads the published layouts (furniture 23 bytes, curtain 20 bytes, sills the same quad as a no-go) | Drawn on the map payload as `objects` | 2D, 3D and plan, with a Layers switch. The editor says they are not part of a wall save | Display only. `save_furnitures`, `service.save_sill` and the door-sill commands have names and no request model in python-roborock 7.38.0, so V2 does not send them. Awaiting a live map |
| Obstacle photos | The official app shows a photo when the robot stored one for an obstacle | `obstacle_photos` when `is_ai_recognition_obstacle_supported` | `GET_PHOTO` with `img_id` and `type` 1. The library returns PNG or JPEG bytes | `GET /obstacle-photo/{id}`. The id must match the map's `photo_name` and cannot contain a slash or query | Click the marker in 2D or 3D. Markers without a photo id stay as they were | Implemented and unit-tested on the demo, which serves a stand-in PNG for the shoes marker. Awaiting hardware verification. The live camera stream is not implemented |
| Map backup and restore | Some firmware exposes it | Flag `is_support_backup_map` is reported | No trait. `manual_bak_map` would replace maps | Not sent | Flag only, inside capabilities | Requires further protocol investigation. Left unused because it can destroy maps |
| Filter, brushes, sensors | Typical | Consumables trait | Reset command | `reset_consumable` | Maintenance card | Already in V1 |
| Cleaning history and totals | Typical | `clean_summary` plus records the app stores while it is open | Summary fields include time, area, count, dust collections, last run, `avoid_count`, and `wash_count` | `/settings` summary, freshness, recap | History shows the last clean, and avoided-obstacle and mop-wash counts when the record has them | Already in V1 for the totals. The two extra counts are shown when present. Awaiting hardware verification. Room history is from local runs, not a separate robot room-stat command |
| Errors and firmware | Typical | Status error codes, `device_info.fv` | Existing status and About | About shows firmware, IP, SSID, RSSI | Status banner and About | Already in V1 |

## S7

Internal model `roborock.vacuum.a15`. These rows are the S7 stand-in plus what an S7-class vibrating-mop robot usually reports. The live S7 was not queried. If your S7 returns a flag the table marks unsupported, the UI will show that control.

| Feature | Official app | Device support | Library | Backend | Frontend | V2 status |
|---|---|---|---|---|---|---|
| SmartPlan | Not on the original S7 app generation | Expected flag false. Not owner-reported | Omitted unless `is_smart_clean_mode_set_supported` | Rejects `smart_mode` when it is not in the device list | Hidden when absent from `cleaning_options` | Implemented and unit-tested: water-slide off and the flag off does not add SmartPlan. Demo S7 returns 400 |
| Vacuum, vac+mop, mop, custom | Typical | Expected | Shake-mop water is mild / standard / intense, not the slide range | Same setters | Mode selector without SmartPlan | Implemented and unit-tested for the library water list. Awaiting hardware verification |
| Water slider codes 221–250 | No | Expected `is_water_slide_mode_supported` false | Early return does not run | Not offered | Not offered | Unsupported unless the live flag is true |
| Carpet boost | Typical | Expected | `GET/SET_CARPET_MODE` | Same preserve-fields update | Switch | Implemented, awaiting hardware verification |
| Carpet behavior and deep carpet | Not the Q Revo set | Expected commands absent | Reads return nothing and are cached as unsupported | Null settings | Hidden | Unsupported by the device or library until a live read succeeds |
| Dock empty, wash, dry, smart wash, dry time, cleaning solution | No auto-wash dock on a plain S7 | Expected traits null. `clean_fluid` is null on the S7 demo | Traits missing | Demo returns 400. A live miss becomes a null setting | Hidden, including the solution tank and the off-peak pause line | Unsupported by the device or library on this profile |
| Off-peak charging | Not typical for S7 | Expected trait missing | `valley_electricity_timer` absent | 400 on the demo | Hidden | Unsupported unless the trait exists |
| Child lock, light, DND, volume, find, spot, schedules | Typical | Expected | Same commands as the QX where the trait exists | Same actions | Shown when returned | Implemented. Spot and schedule delete awaiting hardware verification |
| Obstacle avoidance modes | Later Q-series feature | Expected flag false | Trait absent | Not called | Hidden | Unsupported unless the robot answers `GET_COLLISION_AVOID_STATUS` |
| Maps, zones, maintenance, history | Typical for the S7 map | Expected | Same V1 map stack. Obstacle photos appear only when the map includes a `photo_name` | Same | Same, without dock consumables when those keys are absent. A photo marker opens when the map has an id | Already in V1 for the map. Obstacle photos and the extra last-clean counts follow the same code as the QX and stay hidden when the robot does not send them. Dock strainer, dock brush, and dust bag are omitted on the S7 demo |
| Wash temperature, map backup, schedule create | Backup may exist as a flag on later firmware | Not assumed | No safe payload | Not sent | Hidden | Requires further protocol investigation |

## What V1 dropped

These were the gaps the audit treated as existing robot or library behavior, not new product ideas:

- SmartPlan was removed by the library's water-slide early return, and the old UI also hid `smart_mode` behind a Settings toggle.
- Carpet boost kept only the on/off bit. The calibration fields rode along unread.
- Smart wash and mop drying were switches. The interval and the dry time were in the same responses.
- Auto-empty power and auto-empty frequency are different commands. V1 exposed one of them.
- Off-peak charging, obstacle avoidance, spot, schedule list/delete, and per-room modes exist on the library traits and were not on the page.
- Capability flags were not sent to the UI, so one robot's dock could not be told apart from another's except by null traits. V2 still hides nulls, and it also publishes the flag snapshot.
