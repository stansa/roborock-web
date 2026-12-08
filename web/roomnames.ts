// Name your rooms: while any room is still called "Room 16", a gentle card above the map offers
// to name them. Its panel lists the rooms with a box each; focusing one picks that room on the
// map so you can see which it is. With the AI assistant set up, it can suggest names from
// each room's size, shape, carpet, neighbours and the dock. Nothing is saved until Save.

import { api, devicePath } from "./api";
import { busyBtn, closest, errorMessage, esc, fmtArea, icon, toast } from "./dom";
import { refreshMapOverlays } from "./map/core";
import { stage } from "./map/elements";
import { roomCss } from "./map/paint";
import { doAction } from "./panels";
import { S } from "./state";
import type { Room } from "./types";

const DEFAULT_NAME = /^Room \d+$/;
const hintKey = () => `fx-names-hint:${S.duid}`;
const unnamed = (): Room[] => (S.map?.rooms ?? []).filter((r) => DEFAULT_NAME.test(r.name));

let hint: HTMLElement | null = null;
let panel: HTMLElement | null = null;
let picksBefore: number[] = [];

function dismissed(): boolean {
  try {
    return localStorage.getItem(hintKey()) === "1";
  } catch {
    return false;
  }
}

/** Keep the card in step with the map: there while rooms need names, gone once they have them. */
export function syncNamesHint(): void {
  const rooms = unnamed();
  const want = !!S.map && rooms.length > 0 && !dismissed() && !panel && !S.edit && S.tab === "home";
  if (!want) {
    hint?.remove();
    hint = null;
    return;
  }
  const dots = rooms.slice(0, 4).map((r) => `<i style="background:${roomCss(r.id) ?? "var(--accent)"}"></i>`).join("");
  const sub = rooms.length === 1 ? `${esc(rooms[0].name)} is still just a number` : `${rooms.length} rooms are still just numbers`;
  const html = `<span class="fx-nh-dots" aria-hidden="true">${dots}</span>
    <span class="fx-nh-text"><b>Give your rooms names</b><span>${sub}</span></span>
    <button class="fx-nh-go" data-names="open">Name them</button>
    <button class="fx-nh-x" data-names="dismiss" aria-label="Not now" title="Not now">${icon("x")}</button>`;
  if (!hint) {
    hint = document.createElement("div");
    hint.className = "fx-nh";
    hint.setAttribute("role", "region");
    hint.setAttribute("aria-label", "Room names");
    keepToItself(hint);
    stage.append(hint);
  }
  if (hint.dataset.html !== html) {
    hint.innerHTML = html;
    hint.dataset.html = html;
  }
}

function keepToItself(el: HTMLElement): void {
  // The map pans on drag and zooms on scroll: keep this card's own clicks and drags to itself.
  for (const ev of ["pointerdown", "mousedown", "wheel", "dblclick"]) el.addEventListener(ev, (e) => e.stopPropagation());
  el.addEventListener("click", (e) => {
    e.stopPropagation();
    void onClick(e);
  });
}

async function onClick(e: Event): Promise<void> {
  const b = closest<HTMLButtonElement>(e.target, "[data-names]");
  if (!b) return;
  switch (b.dataset.names) {
    case "open":
      return openNamer();
    case "dismiss":
      try {
        localStorage.setItem(hintKey(), "1");
      } catch {
        // storage blocked: it just goes away for now
      }
      hint?.remove();
      hint = null;
      toast("You can rename rooms any time in Edit map → Rooms");
      return;
    case "close":
      return closeNamer();
    case "suggest":
      return suggest(b);
  }
}

/* ---- the panel ---- */

export function openNamer(): void {
  const m = S.map;
  if (!m || panel) return;
  hint?.remove();
  hint = null;
  picksBefore = [...S.selected];
  // Rooms that still need a name first, then the rest by size.
  const rooms = [...m.rooms].sort((a, b) => Number(DEFAULT_NAME.test(b.name)) - Number(DEFAULT_NAME.test(a.name)) || (b.area ?? 0) - (a.area ?? 0));
  panel = document.createElement("form");
  panel.className = "fx-nm";
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-labelledby", "fx-nm-title");
  panel.innerHTML = `
    <div class="fx-nm-head">
      <h3 id="fx-nm-title">Name your rooms</h3>
      <button type="button" class="fx-nm-x" data-names="close" aria-label="Close">${icon("x")}</button>
    </div>
    <p class="fx-nm-lead">Pick a room's box to see it on the map.</p>
    <div class="fx-nm-list">
      ${rooms.map((r) => {
        const auto = DEFAULT_NAME.test(r.name);
        return `<label class="fx-nm-row" style="--room:${roomCss(r.id) ?? "var(--accent)"}">
          <i class="fx-nm-sw" aria-hidden="true"></i>
          <input data-nm-room="${r.id}" value="${auto ? "" : esc(r.name)}" placeholder="${esc(auto ? r.name : r.original)}" maxlength="30" autocomplete="off" spellcheck="false"
            aria-label="Name for ${esc(r.name)}${r.area ? `, ${fmtArea(r.area)}` : ""}">
          ${r.area ? `<span class="fx-nm-area">${fmtArea(r.area)}</span>` : ""}
        </label>`;
      }).join("")}
    </div>
    <div class="fx-nm-foot">
      <button type="button" class="fx-nm-ai" data-names="suggest" hidden>${icon("spark")}<span>Suggest names</span></button>
      <span class="fx-nm-gap"></span>
      <button type="button" class="btn-soft" data-names="close">Cancel</button>
      <button type="submit" class="fx-nm-save">Save</button>
    </div>`;
  keepToItself(panel);
  panel.addEventListener("focusin", (e) => {
    const input = closest<HTMLInputElement>(e.target, "[data-nm-room]");
    if (!input) return;
    S.selected = [Number(input.dataset.nmRoom)];
    refreshMapOverlays();
  });
  panel.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.stopPropagation();
      closeNamer();
    }
  });
  panel.addEventListener("submit", (e) => {
    e.preventDefault();
    void save();
  });
  stage.append(panel);
  requestAnimationFrame(() => panel?.classList.add("in"));
  panel.querySelector<HTMLInputElement>("[data-nm-room]")?.focus({ preventScroll: true });
  void api<{ configured: boolean }>("/api/ai")
    .then((a) => {
      const b = panel?.querySelector<HTMLButtonElement>("[data-names=suggest]");
      if (b) b.hidden = !a.configured;
    })
    .catch(() => {});
}

function closeNamer(): void {
  if (!panel) return;
  panel.remove();
  panel = null;
  S.selected = picksBefore.filter((id) => S.map?.rooms.some((r) => r.id === id));
  refreshMapOverlays();
  syncNamesHint();
}

async function suggest(b: HTMLButtonElement): Promise<void> {
  if (!panel) return;
  const label = b.querySelector("span");
  busyBtn(b, true);
  b.classList.add("thinking");
  if (label) label.textContent = "Thinking…";
  try {
    const res = await api<{ names: { id: number; name: string }[] }>(devicePath("ai/name-rooms"), { method: "POST" });
    let filled = 0;
    for (const { id, name } of res.names) {
      const input = panel?.querySelector<HTMLInputElement>(`[data-nm-room="${id}"]`);
      if (!input || input.value.trim()) continue; // never over what's typed or already named
      input.value = name;
      input.classList.remove("fx-nm-new");
      void input.offsetWidth;
      input.classList.add("fx-nm-new");
      filled++;
    }
    toast(filled ? `Suggested ${filled === 1 ? "a name" : `${filled} names`}. Change any you like, then Save` : "No new suggestions: every box already has a name");
  } catch (e) {
    toast(errorMessage(e), true);
  } finally {
    if (b.isConnected) {
      busyBtn(b, false);
      b.classList.remove("thinking");
      if (label) label.textContent = "Suggest names";
    }
  }
}

async function save(): Promise<void> {
  const m = S.map;
  if (!panel || !m) return;
  const button = panel.querySelector<HTMLButtonElement>(".fx-nm-save");
  const changes: { room: Room; name: string }[] = [];
  for (const input of panel.querySelectorAll<HTMLInputElement>("[data-nm-room]")) {
    const room = m.rooms.find((r) => r.id === Number(input.dataset.nmRoom));
    if (!room) continue;
    const name = input.value.split(/\s+/).filter(Boolean).join(" ").slice(0, 30);
    const auto = DEFAULT_NAME.test(room.name);
    if (name ? name !== room.name : !auto && room.nickname) changes.push({ room, name });
  }
  if (!changes.length) return closeNamer();
  if (button) busyBtn(button, true);
  try {
    for (const c of changes) await doAction("rename_room", { room: c.room.id, name: c.name }, { quiet: true });
    // Show the new names straight away; the next map confirms them.
    for (const c of changes) {
      c.room.name = c.name || c.room.original;
      c.room.nickname = !!c.name && c.name !== c.room.original;
    }
    toast(changes.length === 1 ? `Saved “${changes[0].name || changes[0].room.original}”` : `Saved ${changes.length} room names`);
    closeNamer();
  } catch {
    // toast shown
  } finally {
    if (button?.isConnected) busyBtn(button, false);
  }
}
