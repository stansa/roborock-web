// The Settings tab.

import { api, devicePath } from "./api";
import { $, $opt, errorMessage, esc, fmtArea, fmtDuration, fmtWhen, human, icon } from "./dom";
import { HIDDEN_OPTS, OPT_LABEL } from "./labels";
import { blockedNote, doAction } from "./panels";
import { S } from "./state";
import { notifyEnabled, notifySupported, setNotify } from "./notify";
import { themeChoice } from "./theme";
import type { Choice, RoomMode, Settings } from "./types";
import { aiCardHtml, renderAiCard } from "./assist";

export async function loadSettings(): Promise<void> {
  const el = $("#settings");
  if (!S.settings) {
    el.innerHTML = [1, 2, 3, 4]
      .map(() => `<div class="card"><div class="skel" style="height:18px;width:40%"></div><div class="skel" style="height:40px;margin-top:18px"></div><div class="skel" style="height:40px;margin-top:12px"></div></div>`)
      .join("");
  }
  try {
    S.settings = await api<Settings>(devicePath("settings"));
    renderSettings();
  } catch (e) {
    el.innerHTML = `<div class="card">Couldn't load settings.<br><span class="muted">${esc(errorMessage(e))}</span></div>`;
  }
}

function connectionText(): string {
  const l = S.status?.links;
  if (!l) return S.status?.connected === false ? "Offline" : S.status?.local ? "Local network" : "Roborock cloud";
  const ways = [l.local ? `Home network${l.ip ? ` (${esc(l.ip)})` : ""}` : "", l.cloud ? "Roborock cloud" : ""].filter(Boolean);
  return ways.length ? ways.join(" and ") : "Offline";
}

const sw = (action: string, on: boolean | null | undefined) =>
  `<label class="switch"><input type="checkbox" data-switch="${action}" ${on ? "checked" : ""}><span></span></label>`;

const row = (iconName: string, title: string, sub: string | null, control: string) =>
  `<div class="row"><div class="row-main"><span class="row-icon">${icon(iconName)}</span><div><div class="row-title">${title}</div>${sub ? `<div class="row-sub">${sub}</div>` : ""}</div></div>${control}</div>`;

const choice = (action: string, opt: Choice, label: string) =>
  `<div class="seg small" role="group" aria-label="${label}" style="margin-top:10px">${opt.options.map((o) => `<button data-choice="${action}" data-value="${esc(o)}" class="${o === opt.value ? "active" : ""}" aria-pressed="${o === opt.value}">${esc(OPT_LABEL[o] || human(o))}</button>`).join("")}</div>`;

export function renderSettings(): void {
  const s = S.settings;
  if (!s) return;
  const cards: string[] = [];
  const offline = s.connected === false || S.status?.connected === false;
  if (offline) {
    cards.push(`<div class="card offline-card"><div class="card-head"><h3 class="card-title">${icon("wifi")}Can't reach your robot</h3></div>
      <p class="muted">Sound, do not disturb, dock and maintenance settings are read from the robot itself, so they'll be back here as soon as it's online again. Check that it's switched on and connected to Wi‑Fi.</p>
      <button class="btn-soft" data-act="reconnect" style="margin-top:14px">Reconnect</button></div>`);
  }

  // Robot
  let robot = "";
  if (s.volume != null) {
    robot += `<div class="row stack"><div class="row-main"><span class="row-icon">${icon("volume")}</span><div class="row-title">Voice volume</div></div>
      <div class="range-row"><input type="range" min="0" max="100" step="5" value="${s.volume}" id="vol"><output id="vol-out">${s.volume}</output>
      <button class="btn-soft" data-act="test_volume">Test</button></div></div>`;
  }
  if (s.child_lock != null) robot += row("lock", "Child lock", "Disables the buttons on the robot", sw("set_child_lock", s.child_lock));
  if (s.led != null) robot += row("light", "Status light", "The light ring on the robot", sw("set_led", s.led));
  if (s.flow_led != null) robot += row("light", "Light strip", null, sw("set_flow_led", s.flow_led));
  if (s.collision_avoid && !s.collision_avoid.options) {
    robot += row("ban", "Obstacle avoidance", "Slow down and steer around obstacles", sw("set_collision_avoid", s.collision_avoid.enabled));
  } else if (s.collision_avoid?.options) {
    robot += `<div class="row stack"><div class="row-main"><span class="row-icon">${icon("ban")}</span><div><div class="row-title">Obstacle avoidance</div><div class="row-sub">How eagerly it steers around things</div></div></div>${choice("set_collision_mode", s.collision_avoid, "Obstacle avoidance")}</div>`;
  }
  if (robot) cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("robot")}Robot</h3></div>${robot}</div>`);

  let carpet = "";
  if (s.carpet_boost != null) carpet += row("layers", "Carpet boost", "More suction when it detects carpet", sw("set_carpet_boost", s.carpet_boost));
  if (s.carpet_clean) carpet += `<div class="row stack"><div class="row-main"><span class="row-icon">${icon("layers")}</span><div><div class="row-title">Carpet behavior</div><div class="row-sub">Rise vacuums with the mop up. Avoid stays off. Ignore mops them. Cross drives over without cleaning.</div></div></div>${choice("set_carpet_clean", s.carpet_clean, "Carpet behavior")}</div>`;
  if (s.carpet_deep) carpet += row("layers", "Deep carpet cleaning", "A slower, closer pass on carpet", sw("set_carpet_deep", s.carpet_deep.enabled));
  if (carpet) cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("layers")}Carpet</h3></div>${carpet}</div>`);

  // Do not disturb
  if (s.dnd) {
    cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("moon")}Do not disturb</h3>${sw("dnd", s.dnd.enabled)}</div>
      <div class="note" style="margin:0">No cleaning, voice or auto-empty during these hours.</div>
      <div class="time-row"><label>From<input type="time" id="dnd-start" value="${esc(s.dnd.start)}"></label><label>Until<input type="time" id="dnd-end" value="${esc(s.dnd.end)}"></label></div></div>`);
  }

  if (s.offpeak) {
    cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("bolt")}Off-peak charging</h3>${sw("offpeak", s.offpeak.enabled)}</div>
      <div class="note" style="margin:0">Charge during these hours. The robot still tops up when it needs to clean.</div>
      <div class="time-row"><label>From<input type="time" id="offpeak-start" value="${esc(s.offpeak.start)}"></label><label>Until<input type="time" id="offpeak-end" value="${esc(s.offpeak.end)}"></label></div></div>`);
  }

  if (s.schedules) {
    const items = s.schedules.length
      ? s.schedules.map((item) => row("clock", esc(item.cron || "Schedule"), item.enabled ? "On" : "Off", `<button class="btn-soft" data-delete-schedule="${esc(String(item.id))}">Delete</button>`)).join("")
      : `<div class="note">No schedules on the robot. Add one in the Roborock app. This app can show and remove them.</div>`;
    cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("clock")}Schedules</h3></div>${items}</div>`);
  }

  // Dock
  let dock = "";
  if (s.dust_frequency) {
    if (s.dust_frequency.binary) {
      dock += row("trash", "Auto-empty", "Empty the dust bin when the robot docks", sw("set_dust_frequency", s.dust_frequency.value !== "off"));
    } else {
      dock += `<div class="row stack"><div class="row-main"><span class="row-icon">${icon("trash")}</span><div><div class="row-title">Auto-empty</div><div class="row-sub">How often the dock empties the dust bin</div></div></div>${choice("set_dust_frequency", s.dust_frequency, "Auto-empty frequency")}</div>`;
    }
  }
  if (s.dust_mode) dock += `<div class="row stack"><div class="row-main"><span class="row-icon">${icon("trash")}</span><div><div class="row-title">Emptying power</div><div class="row-sub">How hard the dock empties the dust bin</div></div></div>${choice("set_dust_mode", s.dust_mode, "Emptying power")}</div>`;
  if (s.wash_mode) dock += `<div class="row stack"><div class="row-main"><span class="row-icon">${icon("waves")}</span><div><div class="row-title">Mop washing</div><div class="row-sub">How thoroughly the dock washes the mop</div></div></div>${choice("set_wash_mode", s.wash_mode, "Mop washing")}</div>`;
  if (s.smart_wash) {
    dock += row("spark", "Smart mop washing", "Wash again during a clean, on this interval", sw("set_smart_wash", s.smart_wash.enabled));
    if (s.smart_wash.interval_options?.length) {
      dock += `<div class="seg small" role="group" aria-label="Mop wash interval" style="margin:0 0 8px 46px">${s.smart_wash.interval_options.map((seconds) => `<button data-wash-interval="${seconds}" class="${seconds === s.smart_wash?.interval ? "active" : ""}" aria-pressed="${seconds === s.smart_wash?.interval}">${Math.round(seconds / 60)} min</button>`).join("")}</div>`;
    }
  }
  if (s.mop_dryer) {
    dock += row("sun", "Auto mop drying", "Dry the mop with warm air after washing", sw("set_mop_dryer", s.mop_dryer.enabled));
    if (s.mop_dryer.dry_time_options?.length) {
      dock += `<div class="seg small" role="group" aria-label="Drying duration" style="margin:0 0 8px 46px">${s.mop_dryer.dry_time_options.map((seconds) => `<button data-dry-time="${seconds}" class="${seconds === s.mop_dryer?.dry_time ? "active" : ""}" aria-pressed="${seconds === s.mop_dryer?.dry_time}">${Math.round(seconds / 3600)} h</button>`).join("")}</div>`;
    }
  }
  if (dock) cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("dock")}Dock</h3></div>${dock}</div>`);

  const roomsCard = roomModesCard(s);
  if (roomsCard) cards.push(roomsCard);

  // Maintenance
  if (s.consumables?.length) {
    const items = s.consumables
      .map((c) => {
        const left = c.unit === "s" ? `${Math.round(c.left / 3600)} h left` : `${c.left} uses left`;
        const cls = c.percent < 10 ? "low" : c.percent < 30 ? "mid" : "";
        return `<div class="cons"><div class="cons-top"><b>${esc(c.name)}</b><span>${left} · ${c.percent}%<button data-reset="${esc(c.key)}" data-name="${esc(c.name)}">Reset</button></span></div><div class="bar ${cls}"><i style="width:${c.percent}%"></i></div></div>`;
      })
      .join("");
    cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("wrench")}Maintenance</h3></div>${items}<div class="note">Reset after you clean or replace a part.</div></div>`);
  }

  // Routines
  if (s.routines?.length) {
    cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("play")}Routines</h3></div>
      ${s.routines.map((r) => row("spark", esc(r.name), null, `<button class="btn-soft" data-routine="${r.id}">${icon("play")}Run</button>`)).join("")}</div>`);
  }

  // History
  if (s.summary) {
    const sm = s.summary;
    let hist = `<div class="big-stats">
      <div class="stat"><b>${sm.total_time != null ? Math.round(sm.total_time / 3600) + " h" : "–"}</b><span>Total time</span></div>
      <div class="stat"><b>${fmtArea(sm.total_area)}</b><span>Total area</span></div>
      <div class="stat"><b>${sm.count ?? "–"}</b><span>Cleanings</span></div></div>`;
    if (sm.last) {
      const extra =
        (sm.last.avoid_count != null ? `<dt>Obstacles avoided</dt><dd>${sm.last.avoid_count}</dd>` : "") +
        (sm.last.wash_count != null ? `<dt>Mop washes</dt><dd>${sm.last.wash_count}</dd>` : "");
      hist += `<dl class="kv"><dt>Last clean</dt><dd>${fmtWhen(sm.last.begin)}</dd><dt>Duration</dt><dd>${fmtDuration(sm.last.duration)}</dd><dt>Area</dt><dd>${fmtArea(sm.last.area)}</dd><dt>Finished</dt><dd>${sm.last.complete ? "Yes" : "No"}</dd>${extra}</dl>`;
    }
    hist += `<button class="btn-soft fx-wrapped-btn" data-fx="wrapped" data-days="30">${icon("spark")}Cleaning Wrapped</button>`; // web/wrapped.ts
    cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("history")}History</h3></div>${hist}</div>`);
  }

  if (notifySupported()) {
    cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("bell")}Notifications</h3></div>
      ${row("alert", "When it needs help", "A desktop notification when it gets stuck or the dock needs attention, while this page is open", sw("notify", notifyEnabled()))}</div>`);
  }
  cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("sun")}Appearance</h3></div>
    <div class="row stack"><div class="row-main"><span class="row-icon">${icon("contrast")}</span><div><div class="row-title">Theme</div><div class="row-sub">Auto follows your Mac's light or dark setting</div></div></div>${themeChoice()}</div></div>`);

  cards.push(aiCardHtml());

  // About
  const d = s.device ?? {};
  const n = s.network ?? {};
  cards.push(`<div class="card"><div class="card-head"><h3 class="card-title">${icon("info")}About</h3></div>
    <dl class="kv">
      <dt>Model</dt><dd>${esc(d.product || "–")}${d.model ? ` <span class="muted">${esc(d.model)}</span>` : ""}</dd>
      ${d.firmware ? `<dt>Firmware</dt><dd>${esc(d.firmware)}</dd>` : ""}
      ${n.ip ? `<dt>IP address</dt><dd>${esc(n.ip)}</dd>` : ""}
      ${n.ssid ? `<dt>Wi‑Fi</dt><dd>${esc(n.ssid)}${n.rssi ? ` · ${n.rssi} dBm` : ""}</dd>` : ""}
      <dt>Connection</dt><dd>${connectionText()}${blockedNote(S.status?.links)}</dd>
      <dt>Account</dt><dd>${esc(S.auth?.email || "–")}</dd>
    </dl>
    <div style="margin-top:18px;display:flex;gap:10px;flex-wrap:wrap">
      <button class="btn-soft" data-act="refresh-settings">Refresh</button>
      <button class="btn-soft" data-fx="tour">${icon("spark")}What's new</button>
      ${S.auth?.demo ? "" : `<button class="btn-soft danger" data-act="logout">${icon("logout")}Sign out</button>`}
    </div></div>`);

  $("#settings").innerHTML = cards.join("");
  void renderAiCard();

  const vol = $opt<HTMLInputElement>("#vol");
  if (vol) {
    vol.oninput = () => {
      $("#vol-out").textContent = vol.value;
    };
    vol.onchange = () => {
      doAction("set_volume", { value: Number(vol.value) }, { okMsg: "Volume saved" }).catch(() => {});
    };
  }
  const start = $opt<HTMLInputElement>("#dnd-start");
  const end = $opt<HTMLInputElement>("#dnd-end");
  if (start && end) {
    start.onchange = sendDnd;
    end.onchange = sendDnd;
  }
  const offStart = $opt<HTMLInputElement>("#offpeak-start");
  const offEnd = $opt<HTMLInputElement>("#offpeak-end");
  if (offStart && offEnd) {
    offStart.onchange = sendOffpeak;
    offEnd.onchange = sendOffpeak;
  }
}

function roomName(id: number): string {
  return S.map?.rooms.find((room) => room.id === id)?.name || `Room ${id}`;
}

function optionButtons(options: { code: number; name: string }[], selected: number | null | undefined): string {
  return options
    .filter((option) => !HIDDEN_OPTS.has(option.name))
    .map((option) => `<option value="${option.code}" ${option.code === selected ? "selected" : ""}>${esc(OPT_LABEL[option.name] || human(option.name))}</option>`)
    .join("");
}

function roomModesCard(s: Settings): string {
  const table = s.room_modes;
  const mode = S.status?.mode;
  if (!table || !mode) return "";
  const known = new Map(table.rooms.map((room) => [room.segment, room]));
  const ids = [...new Set([...(S.map?.rooms.map((room) => room.id) ?? []), ...table.rooms.map((room) => room.segment)])];
  if (!ids.length) return "";
  const rows = ids.map((id) => {
    const room = known.get(id);
    const fan = room?.fan ?? mode.fan;
    const water = room?.water ?? mode.water;
    const mop = room?.mop ?? mode.mop;
    const repeat = room?.repeat ?? 1;
    return `<div class="room-mode">
      <div class="row-title">${esc(roomName(id))}${room ? "" : ` <span class="muted">Home default</span>`}</div>
      <div class="room-mode-controls">
        <label>Suction<select data-room="${id}" data-field="fan">${optionButtons(mode.fan_options, fan)}</select></label>
        <label>Water<select data-room="${id}" data-field="water">${optionButtons(mode.water_options, water)}</select></label>
        <label>Route<select data-room="${id}" data-field="mop">${optionButtons(mode.mop_options, mop)}</select></label>
        ${table.repeat ? `<label>Passes<select data-room="${id}" data-field="repeat">${[1, 2, 3].map((n) => `<option value="${n}" ${n === repeat ? "selected" : ""}>${n}×</option>`).join("")}</select></label>` : ""}
        ${table.clean_then_mop ? `<label class="room-check">Vac then mop<input type="checkbox" data-room="${id}" data-field="clean_then_mop" ${room?.clean_then_mop ? "checked" : ""}></label>` : ""}
      </div>
    </div>`;
  }).join("");
  return `<div class="card"><div class="card-head"><h3 class="card-title">${icon("rooms")}Room cleaning</h3></div>
    <div class="note" style="margin-top:0">Used when Cleaning mode is Custom. Vacuum, Vac &amp; Mop, Mop and SmartPlan ignore these.</div>${rows}</div>`;
}

function sendOffpeak(): void {
  const s = S.settings;
  const toggle = $opt<HTMLInputElement>("[data-switch=offpeak]");
  const start = $opt<HTMLInputElement>("#offpeak-start");
  const end = $opt<HTMLInputElement>("#offpeak-end");
  if (!s?.offpeak || !toggle || !start || !end) return;
  const on = toggle.checked;
  s.offpeak = { enabled: on, start: start.value, end: end.value };
  doAction("set_offpeak", { ...s.offpeak }, { okMsg: on ? "Off-peak charging saved" : "Off-peak charging off" }).catch(() => {});
}

function sendDnd(): void {
  const s = S.settings;
  const toggle = $opt<HTMLInputElement>("[data-switch=dnd]");
  const start = $opt<HTMLInputElement>("#dnd-start");
  const end = $opt<HTMLInputElement>("#dnd-end");
  if (!s || !toggle || !start || !end) return;
  const on = toggle.checked;
  s.dnd = { enabled: on, start: start.value, end: end.value };
  doAction("set_dnd", { ...s.dnd }, { okMsg: on ? "Do not disturb saved" : "Do not disturb off" }).catch(() => {});
}

const CHOICE_KEY = {
  set_dust_mode: "dust_mode",
  set_wash_mode: "wash_mode",
  set_dust_frequency: "dust_frequency",
  set_carpet_clean: "carpet_clean",
  set_collision_mode: "collision_avoid",
} as const;

/** Pick an option like the auto-empty mode, showing it straight away. */
export async function setChoice(action: string, value: string): Promise<void> {
  const s = S.settings;
  const key = CHOICE_KEY[action as keyof typeof CHOICE_KEY];
  const opt = key ? s?.[key] : undefined;
  if (!opt || !("value" in opt)) return;
  const prev = opt.value;
  opt.value = value;
  renderSettings();
  try {
    await doAction(action, { value }, { okMsg: "Saved" });
  } catch {
    opt.value = prev;
    renderSettings();
  }
}

const SETTING_KEY: Record<string, "child_lock" | "led" | "flow_led" | "carpet_boost"> = {
  set_child_lock: "child_lock",
  set_led: "led",
  set_flow_led: "flow_led",
  set_carpet_boost: "carpet_boost",
};

document.addEventListener("change", async (e) => {
  const t = e.target;
  if (!(t instanceof HTMLInputElement) || !t.matches("[data-switch]")) return;
  const action = t.dataset.switch ?? "";
  if (action === "dnd") {
    sendDnd();
    return;
  }
  if (action === "offpeak") {
    sendOffpeak();
    return;
  }
  if (action === "notify") {
    t.checked = await setNotify(t.checked);
    return;
  }
  if (action === "set_dust_frequency" && S.settings?.dust_frequency?.binary) {
    const on = t.checked;
    try {
      await doAction("set_dust_frequency", { value: on ? "balanced" : "off" }, { okMsg: "Saved" });
      S.settings.dust_frequency.value = on ? "balanced" : "off";
    } catch {
      t.checked = !on;
    }
    return;
  }
  const on = t.checked;
  try {
    if (action === "set_smart_wash") await doAction(action, { enabled: on }, { okMsg: "Saved" });
    else await doAction(action, { on }, { okMsg: "Saved" });
    const s = S.settings;
    if (!s) return;
    const key = SETTING_KEY[action];
    if (key) s[key] = on;
    if (action === "set_mop_dryer" && s.mop_dryer) s.mop_dryer.enabled = on;
    if (action === "set_smart_wash" && s.smart_wash) s.smart_wash.enabled = on;
    if (action === "set_carpet_deep" && s.carpet_deep) s.carpet_deep.enabled = on;
    if (action === "set_collision_avoid" && s.collision_avoid) s.collision_avoid.enabled = on;
  } catch {
    t.checked = !on;
  }
});

document.addEventListener("click", async (e) => {
  const target = e.target;
  if (!(target instanceof HTMLElement)) return;
  const interval = target.closest<HTMLElement>("[data-wash-interval]");
  if (interval && S.settings?.smart_wash) {
    const seconds = Number(interval.dataset.washInterval);
    const prev = S.settings.smart_wash.interval;
    S.settings.smart_wash.interval = seconds;
    renderSettings();
    try {
      await doAction("set_smart_wash", { interval: seconds }, { okMsg: "Saved" });
    } catch {
      if (S.settings.smart_wash) S.settings.smart_wash.interval = prev;
      renderSettings();
    }
    return;
  }
  const dry = target.closest<HTMLElement>("[data-dry-time]");
  if (dry && S.settings?.mop_dryer) {
    const seconds = Number(dry.dataset.dryTime);
    const prev = S.settings.mop_dryer.dry_time;
    S.settings.mop_dryer.dry_time = seconds;
    renderSettings();
    try {
      await doAction("set_mop_dryer_time", { dry_time: seconds }, { okMsg: "Saved" });
    } catch {
      if (S.settings.mop_dryer) S.settings.mop_dryer.dry_time = prev;
      renderSettings();
    }
    return;
  }
  const remove = target.closest<HTMLElement>("[data-delete-schedule]");
  if (remove && S.settings?.schedules) {
    const id = remove.dataset.deleteSchedule ?? "";
    const prev = S.settings.schedules;
    S.settings.schedules = prev.filter((item) => String(item.id) !== id);
    renderSettings();
    try {
      await doAction("delete_schedule", { id }, { okMsg: "Schedule removed" });
    } catch {
      S.settings.schedules = prev;
      renderSettings();
    }
  }
});

document.addEventListener("change", async (e) => {
  const target = e.target;
  if (!(target instanceof HTMLSelectElement) && !(target instanceof HTMLInputElement)) return;
  if (!target.matches("[data-room]")) return;
  const id = Number(target.dataset.room);
  const card = target.closest(".room-mode");
  if (!card || !S.settings?.room_modes) return;
  const read = (field: string) => card.querySelector<HTMLSelectElement>(`select[data-field="${field}"]`)?.value;
  const check = card.querySelector<HTMLInputElement>('input[data-field="clean_then_mop"]');
  const body: Record<string, unknown> = {
    segment: id,
    fan: Number(read("fan")),
    water: Number(read("water")),
    mop: Number(read("mop")),
  };
  const repeat = read("repeat");
  if (repeat) body.repeat = Number(repeat);
  if (check) body.clean_then_mop = check.checked;
  try {
    await doAction("set_room_mode", body, { okMsg: "Room saved" });
    const rooms = S.settings.room_modes.rooms;
    const current = rooms.find((room) => room.segment === id);
    const next: RoomMode = {
      segment: id,
      fan: Number(body.fan),
      water: Number(body.water),
      mop: Number(body.mop),
      repeat: body.repeat == null ? current?.repeat : Number(body.repeat),
      clean_then_mop: check ? check.checked : current?.clean_then_mop,
    };
    if (current) Object.assign(current, next);
    else rooms.push(next);
  } catch {
    renderSettings();
  }
});
