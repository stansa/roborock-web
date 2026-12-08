// "What's new": a short coach-mark tour of the newer features. A spotlight moves from the Ask
// button, to Suspects, to the fun layers, to Freshness, with a small card beside each. Shown
// once (remembered in this browser), skippable, and back any time from Settings → About.

import { api } from "./api";
import { $, $opt, closest, icon } from "./dom";
import { S } from "./state";

const SEEN_KEY = "seen-tour-v1";

interface Step {
  icon: string;
  title: string;
  text: string;
  targets: () => Element[];
  enter?: () => void;
  leave?: () => void;
}

let steps: Step[] = [];
let at = 0;
let root: HTMLElement | null = null;
let returnFocus: HTMLElement | null = null;
let openedLayers = false;

const mac = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
const visible = (el: Element | null): el is HTMLElement => {
  if (!(el instanceof HTMLElement) || el.closest("[hidden]")) return false;
  const r = el.getBoundingClientRect();
  return r.width > 0 && r.height > 0;
};

export function tourSeen(): boolean {
  try {
    return localStorage.getItem(SEEN_KEY) === "1";
  } catch {
    return true; // storage blocked: don't show it on every visit
  }
}

function markSeen(): void {
  try {
    localStorage.setItem(SEEN_KEY, "1");
  } catch {
    // storage blocked
  }
}

export const tourOpen = (): boolean => !!root;

/** Start the tour. From Settings, it goes to the map first. */
export async function startTour(): Promise<void> {
  if (root) return;
  if (S.tab !== "home") {
    $opt<HTMLButtonElement>('[data-tab="home"]')?.click();
    await new Promise((r) => setTimeout(r, 350)); // let the map settle into place
  }
  let ai = true;
  try {
    ai = (await api<{ configured: boolean }>("/api/ai")).configured;
  } catch {
    // assume it's there
  }
  steps = buildSteps(ai);
  returnFocus = document.activeElement instanceof HTMLElement ? document.activeElement : null;
  root = document.createElement("div");
  root.className = "fx-tour";
  root.innerHTML = `
    <div class="fx-tour-block"></div>
    <div class="fx-tour-spot" aria-hidden="true"></div>
    <div class="fx-tour-card" role="dialog" aria-modal="true" aria-labelledby="fx-tour-title" aria-describedby="fx-tour-text">
      <span class="fx-tour-arrow" aria-hidden="true"></span>
      <div class="fx-tour-top">
        <span class="fx-tour-ic"></span>
        <span class="fx-tour-count"></span>
        <button class="fx-tour-skip" data-tour="skip">Skip</button>
      </div>
      <h3 id="fx-tour-title"></h3>
      <p id="fx-tour-text"></p>
      <div class="fx-tour-foot">
        <div class="fx-tour-dots" aria-hidden="true">${steps.map(() => "<i></i>").join("")}</div>
        <button class="btn-soft fx-tour-back" data-tour="back">Back</button>
        <button class="fx-tour-next" data-tour="next">Next</button>
      </div>
    </div>`;
  document.body.append(root);
  // The tour's own clicks and keys stay in the tour (the map and menus behind it keep still).
  root.addEventListener("click", (e) => {
    e.stopPropagation();
    const b = closest<HTMLButtonElement>(e.target, "[data-tour]");
    if (!b) return;
    if (b.dataset.tour === "skip") endTour();
    else if (b.dataset.tour === "back") go(at - 1);
    else if (at >= steps.length - 1) endTour();
    else go(at + 1);
  });
  root.addEventListener("pointerdown", (e) => e.stopPropagation());
  root.addEventListener("keydown", (e) => {
    e.stopPropagation();
    if (e.key === "Escape") endTour();
    else if (e.key === "ArrowRight" && at < steps.length - 1) go(at + 1);
    else if (e.key === "ArrowLeft" && at > 0) go(at - 1);
    else if (e.key === "Tab") {
      const items = [...root!.querySelectorAll<HTMLButtonElement>(".fx-tour-card button")].filter((x) => x.offsetParent !== null);
      const i = items.indexOf(document.activeElement as HTMLButtonElement);
      e.preventDefault();
      items[(i + (e.shiftKey ? -1 : 1) + items.length) % items.length]?.focus();
    }
  });
  addEventListener("resize", place);
  addEventListener("scroll", place, true);
  go(0);
}

export function endTour(): void {
  if (!root) return;
  steps[at]?.leave?.();
  markSeen();
  removeEventListener("resize", place);
  removeEventListener("scroll", place, true);
  const el = root;
  root = null;
  el.classList.remove("in");
  setTimeout(() => el.remove(), 220);
  returnFocus?.focus({ preventScroll: true });
}

function buildSteps(ai: boolean): Step[] {
  const layersPop = () => $("#layers-pop");
  return [
    {
      icon: "spark",
      title: "Just ask",
      text: `Press <kbd>${mac ? "⌘" : "Ctrl"} K</kbd> or <b>Ask</b> and say what you'd like, like “vacuum the kitchen twice”. Nothing moves until you press Run.${ai ? "" : " Add an API key in Settings → AI assistant to turn it on."}`,
      targets: () => [$opt('[data-ai="open"]')].filter(visible),
    },
    {
      icon: "box",
      title: "Meet the suspects",
      text: "Things that come and go on your floor, like a laundry basket or a bag, found from spots the robot usually reaches but sometimes can't.",
      targets: () => [$opt('#view-modes [data-view="suspects"]')].filter(visible),
    },
    {
      icon: "layers",
      title: "Just for fun",
      text: "Candy mode, a robot face, dust bunnies, Christmas and sounds. Switch them on in Layers whenever you like.",
      targets: () => {
        const pop = layersPop();
        if (pop.hidden) return [$opt("#layers-btn")].filter(visible);
        const titles = [...pop.querySelectorAll(".pop-title")];
        const fun = titles[titles.length - 1];
        const out: Element[] = fun ? [fun] : [];
        for (let el = fun?.nextElementSibling; el; el = el.nextElementSibling) out.push(el);
        return out.filter(visible);
      },
      enter: () => {
        const pop = layersPop();
        if (pop.hidden && visible($opt("#layers-btn"))) {
          $("#layers-btn").click(); // opens it with the switches up to date
          openedLayers = true;
        }
      },
      leave: () => {
        if (openedLayers) layersPop().hidden = true;
        openedLayers = false;
      },
    },
    {
      icon: "history",
      title: "How fresh is your floor?",
      text: "Freshness shows when each room and spot was last cleaned. Replay the last 30 days on the map, and open <b>Your month</b> for your Cleaning Wrapped.",
      targets: () => [$opt('#view-modes [data-view="fresh"]')].filter(visible),
    },
  ];
}

function go(i: number): void {
  if (!root || i < 0 || i >= steps.length) return;
  steps[at]?.leave?.();
  at = i;
  const s = steps[at];
  s.enter?.();
  const card = root.querySelector<HTMLElement>(".fx-tour-card")!;
  card.querySelector(".fx-tour-ic")!.innerHTML = icon(s.icon);
  card.querySelector(".fx-tour-count")!.textContent = `${at + 1} of ${steps.length}`;
  card.querySelector("#fx-tour-title")!.textContent = s.title;
  card.querySelector("#fx-tour-text")!.innerHTML = s.text;
  card.querySelectorAll(".fx-tour-dots i").forEach((d, k) => d.classList.toggle("on", k === at));
  const back = card.querySelector<HTMLButtonElement>("[data-tour=back]")!;
  back.hidden = at === 0;
  const next = card.querySelector<HTMLButtonElement>("[data-tour=next]")!;
  next.innerHTML = at === steps.length - 1 ? `${icon("check")}Got it` : `Next${arrow()}`;
  card.classList.remove("swap");
  void card.offsetWidth; // restart the little fade for the new text
  card.classList.add("swap");
  // Bring the target into view first (phones scroll), then measure.
  s.targets()[0]?.scrollIntoView({ block: "nearest", inline: "nearest" });
  requestAnimationFrame(() => {
    place();
    next.focus({ preventScroll: true });
  });
  setTimeout(place, 260); // again once a menu it opened has finished sliding in
}

const arrow = () => `<svg class="i" viewBox="0 0 24 24"><path d="M5 12h14M13 6l6 6-6 6"/></svg>`;

/** Put the spotlight round the step's target, and the card beside it. */
function place(): void {
  if (!root) return;
  const spot = root.querySelector<HTMLElement>(".fx-tour-spot")!;
  const card = root.querySelector<HTMLElement>(".fx-tour-card")!;
  const arrowEl = root.querySelector<HTMLElement>(".fx-tour-arrow")!;
  const rects = steps[at].targets().map((el) => el.getBoundingClientRect());
  const vw = innerWidth;
  const vh = innerHeight;
  const cw = card.offsetWidth;
  const ch = card.offsetHeight;
  const gap = 14;
  const m = 12;
  if (!rects.length) {
    // Nothing to point at (a phone hides it, say): just the card, in the middle.
    root.classList.add("no-target");
    card.style.left = `${Math.max(m, (vw - cw) / 2)}px`;
    card.style.top = `${Math.max(m, (vh - ch) / 2)}px`;
    arrowEl.hidden = true;
    appear();
    return;
  }
  root.classList.remove("no-target");
  const pad = 6;
  const box = {
    l: Math.min(...rects.map((r) => r.left)) - pad,
    t: Math.min(...rects.map((r) => r.top)) - pad,
    r: Math.max(...rects.map((r) => r.right)) + pad,
    b: Math.max(...rects.map((r) => r.bottom)) + pad,
  };
  Object.assign(spot.style, { left: `${box.l}px`, top: `${box.t}px`, width: `${box.r - box.l}px`, height: `${box.b - box.t}px` });

  // Below, above, left or right of the target, whichever has room first.
  const cx = (box.l + box.r) / 2;
  const cy = (box.t + box.b) / 2;
  const clampX = (x: number) => Math.max(m, Math.min(vw - cw - m, x));
  const clampY = (y: number) => Math.max(m, Math.min(vh - ch - m, y));
  let side: "below" | "above" | "left" | "right";
  let left: number;
  let top: number;
  if (vh - box.b >= ch + gap + m) [side, left, top] = ["below", clampX(cx - cw / 2), box.b + gap];
  else if (box.t >= ch + gap + m) [side, left, top] = ["above", clampX(cx - cw / 2), box.t - gap - ch];
  else if (box.l >= cw + gap + m) [side, left, top] = ["left", box.l - gap - cw, clampY(cy - ch / 2)];
  else [side, left, top] = ["right", Math.min(vw - cw - m, box.r + gap), clampY(cy - ch / 2)];
  card.style.left = `${left}px`;
  card.style.top = `${top}px`;
  card.dataset.side = side;
  arrowEl.hidden = false;
  if (side === "below" || side === "above") {
    arrowEl.style.left = `${Math.max(18, Math.min(cw - 18, cx - left))}px`;
    arrowEl.style.top = "";
  } else {
    arrowEl.style.top = `${Math.max(18, Math.min(ch - 18, cy - top))}px`;
    arrowEl.style.left = "";
  }
  appear();
}

/** The first time it's placed, fade in where it is (later steps glide over). */
function appear(): void {
  if (!root || root.classList.contains("placed")) return;
  void root.offsetWidth;
  root.classList.add("placed", "in");
}

/** Show the tour by itself once, when the map is up and nothing else is open. */
export function maybeAutoTour(): void {
  if (root || tourSeen() || S.tab !== "home" || !S.map || document.hidden) return;
  if ($("#app-view").hidden || document.querySelector(".wr-backdrop:not([hidden]), .assist-backdrop:not([hidden])") || S.edit) return;
  void startTour();
}
