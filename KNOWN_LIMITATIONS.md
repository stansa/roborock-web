# Known limitations

## Not run on the robots

This workspace has Python 3.14.10 and no robot login in `data/`. The QX Revo Max and the S7 were not connected. Every new control is implemented and covered by unit tests or the demo API, and still awaiting hardware verification, unless a row in [FEATURE_COMPATIBILITY.md](FEATURE_COMPATIBILITY.md) says otherwise.

You previously confirmed that appending `WaterModes.SMART_MODE` fixed SmartPlan on the QX Revo Max. V2 applies that same rule in `compat/clean_modes.py`. That confirmation was not repeated from this tree.

## Do these checks on the QX before trusting them

1. SmartPlan appears in the cleaning-mode selector and a run starts with fan 110, water 209, mop 306. The official app should agree that SmartPlan is selected.
2. Carpet behavior. V2 sends `carpet_clean_mode` 0 rise, 1 avoid, 2 ignore, 3 cross. Change one value and read it back in the official app before using the others. Older notes for S-series firmware use a different order.
3. Carpet boost off and on. Suction-on-carpet should change, and the official app should not lose its carpet calibration.
4. Smart wash interval and dry time. Turning the interval to 10 minutes must leave smart wash on. Setting dry time to 2 hours must not force drying on if you had switched it off.
5. Off-peak hours, obstacle avoidance, spot, and deleting one schedule.
6. One room's suction, water, and route while Custom is selected. Vacuum, Vac & Mop, Mop, and SmartPlan ignore that table, matching the official app.
7. Start empty, then Stop empty while the dock is emptying. Start wash, then Stop wash while it is washing.
8. If the map shows a photo on an obstacle, open it here and compare it with the official app. The demo shoes photo is a stand-in image, not a robot photo.

On the S7, confirm that dock wash, dry, auto-empty, SmartPlan, and off-peak stay hidden. If one of them appears, the robot returned that setting and the control is real.

## Left unimplemented on purpose

- Wash-water temperature. The flag and the command names exist. python-roborock 7.38.0 has no request or response model. V2 does not invent the payload.
- Map backup and restore. The flag can be reported. Sending it can replace maps. There is no trait to round-trip a backup safely.
- Creating a schedule. `SET_TIMER` is model-specific. V2 lists timers and can delete one.
- Writing no-carpet zones. They are drawn. Saving walls and zones still warns that a save can drop them, because the save payload does not include that block.
- Renaming a room in the Roborock cloud. Nicknames stay in `data/room_names.json`.
- Editing furniture, curtains, thresholds, removed areas, or low spaces. When the map contains those blocks they are drawn. python-roborock 7.38.0 has the command names (`save_furnitures`, `service.save_sill`, `app_set_door_sill_blocks`) and no request model, so V2 does not invent a save.
- Live camera and voice. Obstacle photos use the stored `GET_PHOTO` image. The camera password, TURN, and WebRTC pipeline are not implemented.
- Remote driving and skip-current-area. The command names exist. python-roborock 7.38.0 has no send helper or payload for them.
- Carpet-first, hot-wash temperature, dry-interval timer, identify-furniture, dirty-replenish, and smart-cliff. Each has a feature flag or a command name. None has a request model in python-roborock 7.38.0, so none is offered as a switch. A robot that does not report the flag would not see it anyway.
- Status the library already decodes is shown, and only when the value is present: cleaning solution, low water, mop off the robot, an unsaved map, locating, mapping, and charging paused for off-peak hours. Off-peak pause also requires `is_supported_valley_electricity`. SmartPlan still requires `is_smart_clean_mode_set_supported`.

## Demo versus the wire

The QX demo's water chips are the named levels, not slider codes 221–250. A live water-slide robot fills those chips from `get_water_modes()` after the SmartPlan patch. The patch keeps the slide range and appends SmartPlan only when `is_smart_clean_mode_set_supported` is true.

## Environment on this Mac

- Python 3.14.10 and Node.js 26.14.0 are installed with Homebrew. The app virtualenv uses that Python. Tests passed there with python-roborock 7.38.0: 42 passed. `tsc --noEmit` and the UI build passed.
- `start.command` still prefers Python 3.14, then 3.13, 3.12, and 3.11, and it refuses to build the UI if `node` does not start.
- The browser UI was not clicked through. API behavior was checked with FastAPI's test client.

## Other limits carried from V1

- Roborock rate-limits email codes.
- Direct LAN control needs Local Network permission for the terminal app on macOS.
- `--host 0.0.0.0` has no password.
- History colours the map only for runs captured while this app is open, or for runs whose path was stored. The robot's own summary has totals without that path.
- The AI assistant can propose the original clean, dock, and mode actions. It cannot change dock, carpet, or off-peak settings.
