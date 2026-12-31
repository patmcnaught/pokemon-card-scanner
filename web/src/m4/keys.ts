// Configurable review shortcuts. Single keys (plus Ctrl/Cmd+Z) so each can be mapped to a
// Razer Naga side button or a Stream Deck key later without device software.

export type ActionName =
  | "accept"
  | "option1"
  | "option2"
  | "option3"
  | "option4"
  | "option5"
  | "normal"
  | "holo"
  | "reverse"
  | "first"
  | "unlimited"
  | "toggleSide"
  | "zoom"
  | "skip"
  | "bulk"
  | "verify"
  | "prev"
  | "next"
  | "undo"
  | "highlightUp"
  | "highlightDown"
  | "search"
  | "fullRes"
  | "inspect"
  | "overlay"
  | "centering";

export const ACTION_LABELS: Record<ActionName, string> = {
  accept: "Accept highlighted choice",
  option1: "Choose option 1",
  option2: "Choose option 2",
  option3: "Choose option 3",
  option4: "Choose option 4",
  option5: "Choose option 5",
  normal: "Finish: Normal",
  holo: "Finish: Holofoil",
  reverse: "Finish: Reverse holofoil",
  first: "Edition: 1st Edition",
  unlimited: "Edition: Unlimited",
  toggleSide: "Toggle front / back",
  zoom: "Zoom",
  skip: "Skip card",
  bulk: "Mark for bulk review",
  verify: "Flag for verification (photo)",
  prev: "Previous card",
  next: "Next card",
  undo: "Undo last action",
  highlightUp: "Highlight previous option",
  highlightDown: "Highlight next option",
  search: "Focus catalog search",
  fullRes: "Full-resolution original",
  inspect: "Front and back side by side",
  overlay: "Show or hide condition overlays",
  centering: "Centering inspector (front and back)",
};

export const DEFAULT_KEYS: Record<ActionName, string> = {
  accept: "Enter",
  option1: "1",
  option2: "2",
  option3: "3",
  option4: "4",
  option5: "5",
  normal: "n",
  holo: "h",
  reverse: "r",
  first: "f",
  unlimited: "u",
  toggleSide: " ",
  zoom: "z",
  skip: "s",
  bulk: "b",
  verify: "v",
  prev: "ArrowLeft",
  next: "ArrowRight",
  undo: "Mod+z",
  highlightUp: "ArrowUp",
  highlightDown: "ArrowDown",
  search: "/",
  fullRes: "o",
  inspect: "i",
  overlay: "d",
  centering: "c",
};

// semantic option codes from the API -> action
export const OPTION_ACTION: Record<string, ActionName> = {
  "1": "option1",
  "2": "option2",
  "3": "option3",
  "4": "option4",
  "5": "option5",
  N: "normal",
  H: "holo",
  R: "reverse",
  F: "first",
  U: "unlimited",
};

const STORE = "pcs.review.keys.v1";

export function loadKeys(): Record<ActionName, string> {
  try {
    return { ...DEFAULT_KEYS, ...JSON.parse(localStorage.getItem(STORE) || "{}") };
  } catch {
    return { ...DEFAULT_KEYS };
  }
}

export function saveKeys(k: Record<ActionName, string>) {
  localStorage.setItem(STORE, JSON.stringify(k));
}

export function eventKey(e: KeyboardEvent): string {
  const k = e.key.length === 1 ? e.key.toLowerCase() : e.key;
  return (e.metaKey || e.ctrlKey ? "Mod+" : "") + k;
}

export function keyLabel(k: string): string {
  if (k === " ") return "Space";
  if (k.startsWith("Mod+")) return (navigator.platform.includes("Mac") ? "⌘" : "Ctrl+") + k.slice(4).toUpperCase();
  if (k.startsWith("Arrow")) return { ArrowLeft: "←", ArrowRight: "→", ArrowUp: "↑", ArrowDown: "↓" }[k] || k;
  return k.length === 1 ? k.toUpperCase() : k;
}

export function isTyping(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  if (!t) return false;
  const tag = t.tagName;
  return tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT" || t.isContentEditable;
}

export function resolve(e: KeyboardEvent, keys: Record<ActionName, string>): ActionName | null {
  const k = eventKey(e);
  for (const [a, v] of Object.entries(keys) as [ActionName, string][]) {
    if (v === k || (v.length === 1 && v === k.toLowerCase())) return a;
  }
  return null;
}

// Centering inspector shortcuts (their own set: the inspector is a modal over Review and
// Grading). Arrow keys always move the selected guide (Shift: 10 px, Alt: 0.1 px) or pan.
export type InspectorAction =
  | "guides"
  | "loupe"
  | "zoomIn"
  | "zoomOut"
  | "zoomFit"
  | "outerSet"
  | "innerSet"
  | "nextGuide"
  | "prevGuide"
  | "switchSide"
  | "mode"
  | "reviewNext"
  | "reviewPrev"
  | "autoDetect"
  | "nextUnmeasured"
  | "verify";

export const INSPECTOR_LABELS: Record<InspectorAction, string> = {
  guides: "Show or hide guides",
  loupe: "Magnifying loupe",
  zoomIn: "Zoom in",
  zoomOut: "Zoom out",
  zoomFit: "Fit whole card",
  outerSet: "Select outer (card edge) guides",
  innerSet: "Select inner (printed border) guides",
  nextGuide: "Next guide",
  prevGuide: "Previous guide",
  switchSide: "Switch active side (front / back)",
  mode: "Image mode (normal, grayscale, edges, sharpened)",
  reviewNext: "Edge and corner review: next stop",
  reviewPrev: "Edge and corner review: previous stop",
  autoDetect: "Automatic detection again (clears this side's manual guides)",
  nextUnmeasured: "Next edge that needs a person (not measured automatically)",
  verify: "Verify this side's guides as a calibration reference",
};

export const INSPECTOR_DEFAULTS: Record<InspectorAction, string> = {
  guides: "d",
  loupe: "l",
  zoomIn: "=",
  zoomOut: "-",
  zoomFit: "0",
  outerSet: "1",
  innerSet: "2",
  nextGuide: "]",
  prevGuide: "[",
  switchSide: " ",
  mode: "m",
  reviewNext: "r",
  reviewPrev: "e",
  autoDetect: "a",
  nextUnmeasured: "n",
  verify: "v",
};

const ISTORE = "pcs.inspector.keys.v1";

export function loadInspectorKeys(): Record<InspectorAction, string> {
  try {
    return { ...INSPECTOR_DEFAULTS, ...JSON.parse(localStorage.getItem(ISTORE) || "{}") };
  } catch {
    return { ...INSPECTOR_DEFAULTS };
  }
}

export function saveInspectorKeys(k: Record<InspectorAction, string>) {
  localStorage.setItem(ISTORE, JSON.stringify(k));
}

export function resolveIn<T extends string>(e: KeyboardEvent, keys: Record<T, string>): T | null {
  const k = eventKey(e);
  for (const [a, v] of Object.entries(keys) as [T, string][]) {
    if (v === k || (v.length === 1 && v === k.toLowerCase()) || (v === "=" && k === "+")) return a;
  }
  return null;
}
