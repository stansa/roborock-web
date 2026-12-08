// Opens one obstacle photo the robot already stored. The bytes come from
// GET_PHOTO through the local server. This is not the live camera.

import { devicePath } from "./api";
import { toast } from "./dom";

let open: HTMLElement | null = null;
let url: string | null = null;

function closePhoto(): void {
  if (url) URL.revokeObjectURL(url);
  url = null;
  open?.remove();
  open = null;
  document.removeEventListener("keydown", onKey);
}

function onKey(e: KeyboardEvent): void {
  if (e.key === "Escape") closePhoto();
}

export async function showObstaclePhoto(id: string): Promise<void> {
  closePhoto();
  let res: Response;
  try {
    res = await fetch(devicePath(`obstacle-photo/${encodeURIComponent(id)}`));
  } catch {
    toast("Couldn't load that photo", true);
    return;
  }
  if (!res.ok) {
    toast("Couldn't load that photo", true);
    return;
  }
  const blob = await res.blob();
  if (!blob.size) {
    toast("Couldn't load that photo", true);
    return;
  }
  url = URL.createObjectURL(blob);
  const view = document.createElement("div");
  view.className = "photo-view";
  view.innerHTML =
    `<button type="button" aria-label="Close photo">Close</button>` +
    `<figure><img alt="Obstacle the robot photographed"><figcaption>Photo from the robot</figcaption></figure>`;
  const img = view.querySelector("img");
  if (img) img.src = url;
  view.addEventListener("click", (e) => {
    const target = e.target;
    if (target === view || (target instanceof Element && target.closest("button"))) closePhoto();
  });
  document.body.appendChild(view);
  open = view;
  document.addEventListener("keydown", onKey);
}
