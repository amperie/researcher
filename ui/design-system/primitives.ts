/** Shared inert DOM construction. Never interpret provider strings as markup. */
export function el<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string, text?: string): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}
export function append<T extends HTMLElement>(parent: T, ...children: (Node | string | null | undefined | false)[]): T {
  for (const child of children) if (child !== null && child !== undefined && child !== false) parent.append(child);
  return parent;
}
export function button(label: string, onClick: () => void, className?: string): HTMLButtonElement {
  const control = el("button", className, label);
  control.type = "button";
  control.addEventListener("click", onClick);
  return control;
}
const glyphs = new Map(Object.entries({
  campaign:"Campaign", research:"Campaign", run:"Study", study:"Study", trial:"Trial",
  plan:"Plan", proposal:"Plan", archive:"Archive", execution:"Execution", stage:"Stage",
  artifact:"Artifact", evidence:"Evidence", record:"Record", diagnostics:"Diagnostics"
}));
export function objectIcon(kind: string): SVGSVGElement {
  const ns="http://www.w3.org/2000/svg";
  const svg=document.createElementNS(ns,"svg"), use=document.createElementNS(ns,"use");
  svg.setAttribute("class","ui-object-icon");
  svg.setAttribute("aria-hidden","true");
  use.setAttribute("href","/static/run-icons.svg#"+(glyphs.get(kind.toLowerCase())??"Record"));
  svg.append(use);
  return svg;
}

export function withIcon<T extends HTMLElement>(element:T,kind:string):T {
  element.prepend(objectIcon(kind));
  return element;
}

export function formatLabel(value: string): string {
  const normalized = value.replace(/[_-]+/g, " ").trim();
  return normalized ? normalized.charAt(0).toUpperCase() + normalized.slice(1) : "Unknown";
}
const tones: Readonly<Record<string, string>> = Object.freeze({
  running: "live", queued: "live", pending: "live", online: "good", completed: "good", succeeded: "good", verified: "good",
  failed: "bad", error: "bad", offline: "bad", blocked: "warning", cancelled: "warning", stopped: "warning", partial: "warning",
  stale: "warning", required: "warning", unavailable: "warning", proposed: "neutral", recorded: "neutral", unknown: "neutral",
  good: "good", bad: "bad", warning: "warning", live: "live", neutral: "neutral"
});
export function badge(label: string, tone?: string): HTMLElement {
  const safeTone = tone && Object.hasOwn(tones, tone) ? tones[tone] : "neutral";
  return el("span", `ui-badge ui-badge--${safeTone}`, label);
}
export function note(text: string, className = "ui-note"): HTMLElement {
  return el("p", className, text);
}
