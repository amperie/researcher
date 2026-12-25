/** Host-only evidence views. Never interpret saved strings as markup or URLs. */
import type { ResourceResponse } from "../contracts/host.js";

const PREVIEW_CHARS = 180_000;
const PAGE_ROWS = 50;

export function el<K extends keyof HTMLElementTagNameMap>(
  tag: K, text?: string, className?: string,
): HTMLElementTagNameMap[K] {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

export function button(text: string, onClick: () => void, className = "ui-tool-button"): HTMLButtonElement {
  const node = el("button", text, className);
  node.type = "button";
  node.addEventListener("click", onClick);
  return node;
}

export function object(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? value as Record<string, unknown> : {};
}

export function text(value: unknown, fallback = "Not recorded"): string {
  if (typeof value === "string") return value;
  if (value === undefined) return fallback;
  return JSON.stringify(value) ?? fallback;
}

export function note(message: string): HTMLParagraphElement {
  return el("p", message, "ui-tool-note");
}

function json(value: unknown): string {
  return JSON.stringify(value, null, 2) ?? "null";
}

/**
 * A preview is bounded, not a rewrite. Download uses the full received JSON.
 * Never interpret file names, values, code, URLs or markup from the payload.
 */
export function rawJSON(value: unknown, previewChars = PREVIEW_CHARS): HTMLElement {
  const result = el("div", undefined, "ui-tool-json");
  const encoded = json(value);
  const preview = el("pre", encoded.slice(0, previewChars), "ui-json-pre");
  preview.tabIndex = 0; preview.setAttribute("aria-label", "JSON preview");
  result.append(preview);
  if (encoded.length > previewChars) {
    result.append(note("Preview shortened for readability. Download JSON to inspect the complete response."));
  }
  return result;
}

export function safeDownloadName(label: string): string {
  const cleaned = label.normalize("NFKC").replace(/[^a-zA-Z0-9._-]+/g, "-")
    .replace(/^\.+/, "").slice(0, 100).replace(/\.+$/, "");
  if (!cleaned) return "evidence.json";
  return cleaned.toLowerCase().endsWith(".json") ? cleaned : cleaned + ".json";
}

export function downloadJSON(value: unknown, label: string): void {
  const url = URL.createObjectURL(new Blob([json(value)], { type: "application/json" }));
  const link = el("a");
  link.href = url;
  link.download = safeDownloadName(label);
  document.body.append(link);
  try { link.click(); }
  finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 2_000);
  }
}

export function stageEvidencePanel(value: unknown, label = "", depth = 0): HTMLElement {
  if (value === null || typeof value !== "object") {
    const source = typeof value === "string" ? value : json(value);
    const content = el(/code|source_code|log|traceback/i.test(label) ? "pre" : "div",
      source.length > 650 ? source.slice(0, 650) : source, "ui-evidence-prose");
    if (source.length <= 650) return content;
    const rest = el("details");
    rest.append(el("summary", "Show full text"));
    rest.addEventListener("toggle", () => {
      content.textContent = rest.open ? source : source.slice(0, 650);
    });
    const block = el("div");
    block.append(content, rest);
    return block;
  }
  if (depth >= 5) return rawJSON(value);
  const entries = Object.entries(value);
  if (!entries.length) return el("span", Array.isArray(value) ? "[]" : "{}");
  const list = el("dl", undefined, "ui-readable-fields");
  for (const [key, item] of entries.slice(0, 40)) {
    const title = Array.isArray(value) ? String(Number(key) + 1) : key.replace(/_/g, " ");
    const body = el("dd");
    body.append(stageEvidencePanel(item, key, depth + 1));
    list.append(el("dt", title), body);
  }
  if (entries.length > 40) list.append(el("dd", "Showing the first 40 entries. Raw JSON contains the complete record."));
  return list;
}
export function jsonPanel(value: unknown, label: string): HTMLElement {
  const panel = el("section", undefined, "ui-tool-panel");
  panel.append(button("Download JSON", () => downloadJSON(value, label)), rawJSON(value));
  return panel;
}

function predictionRows(value: unknown): unknown[] | null {
  if (Array.isArray(value)) return value;
  const data = object(value);
  if (Array.isArray(data.predictions)) return data.predictions;
  if (Array.isArray(data.rows)) return data.rows;
  return null;
}

function predictionCard(value: unknown, index: number): HTMLElement {
  const prediction = object(value);
  const item = el("article", undefined, "ui-prediction-card");
  const correctness = prediction.correct === true ? "Correct"
    : prediction.correct === false ? "Incorrect" : "Correctness not recorded";
  const heading = text(prediction.id, "Prediction " + (index + 1)).slice(0, 240);
  item.append(el("h3", heading), el("p", correctness, "ui-tool-status"));
  const fields = el("dl", undefined, "ui-tool-fields");
  const data = [
    ["Question", prediction.question ?? prediction.input],
    ["Expected", prediction.expected],
    ["Generated", prediction.generated ?? prediction.text],
  ] as const;
  for (const [name, field] of data) {
    const recorded = text(field);
    fields.append(el("dt", name), el("dd", recorded.length > 4_000 ? recorded.slice(0, 4_000) + "… (see original JSON)" : recorded));
  }
  item.append(fields);
  const original = el("details");
  original.append(el("summary", "Original prediction"), rawJSON(value, 12_000));
  item.append(original);
  return item;
}

function predictionPanel(value: unknown, label: string): HTMLElement {
  const rows = predictionRows(value);
  if (!rows) {
    const panel = el("section", undefined, "ui-tool-panel");
    panel.append(note("This prediction payload has no recognized row list. Inspect the original JSON."), jsonPanel(value, label));
    return panel;
  }
  const panel = el("section", undefined, "ui-tool-panel");
  const controls = el("div", undefined, "ui-tool-controls");
  const check = el("input");
  check.type = "checkbox";
  const filter = el("label", undefined, "ui-tool-check");
  filter.append(check, document.createTextNode(" Incorrect only"));
  const summary = el("p", undefined, "ui-tool-note");
  summary.setAttribute("aria-live", "polite");
  const results = el("div", undefined, "ui-prediction-list");
  const pageNav = el("div", undefined, "ui-tool-controls");
  let page = 0;
  const incorrect = rows.reduce<number>((count, row) => count + Number(object(row).correct === false), 0);
  const unknown = rows.reduce<number>((count, row) => count + Number(typeof object(row).correct !== "boolean"), 0);
  const refresh = () => {
    const count = check.checked ? incorrect : rows.length;
    const pageCount = Math.ceil(count / PAGE_ROWS);
    page = Math.max(0, Math.min(page, pageCount - 1));
    const start = page * PAGE_ROWS;
    let matched = 0;
    const visible: { row: unknown; index: number }[] = [];
    // Scan without allocating a second array of every row. A large bounded
    // payload still has only PAGE_ROWS mounted prediction cards.
    for (let index = 0; index < rows.length && visible.length < PAGE_ROWS; index += 1) {
      const row = rows[index];
      if (check.checked && object(row).correct !== false) continue;
      if (matched++ >= start) visible.push({ row, index });
    }
    results.replaceChildren(...visible.map(({ row, index }) => predictionCard(row, index)));
    if (!count) results.append(note(check.checked
      ? "No recorded incorrect predictions." : "No predictions recorded."));
    summary.textContent = count
      ? `Showing ${start + 1}–${start + visible.length} of ${count} ${check.checked ? "recorded incorrect" : "prediction"} rows.`
      : "0 matching rows.";
    prev.disabled = page <= 0;
    next.disabled = page >= pageCount - 1;
    pageStatus.textContent = pageCount ? `Page ${page + 1} of ${pageCount}` : "No pages";
    pageNav.hidden = pageCount <= 1;
  };
  const prev = button("Previous page", () => { page -= 1; refresh(); });
  const next = button("Next page", () => { page += 1; refresh(); });
  const pageStatus = el("span");
  pageStatus.setAttribute("aria-live", "polite");
  pageNav.append(prev, pageStatus, next);
  check.addEventListener("change", () => { page = 0; refresh(); });
  controls.append(button("Download JSON", () => downloadJSON(value, label)), filter);
  panel.append(controls, note(`${rows.length} recorded rows · ${incorrect} incorrect${unknown ? ` · ${unknown} correctness not recorded` : ""}`),
    summary, results, pageNav);
  // Full original payload is inspectable, including unrecognized columns.
  const original = el("details");
  original.append(el("summary", "Original prediction JSON"), rawJSON(value));
  panel.append(original);
  refresh();
  return panel;
}

export function artifactPanel(value: unknown, label: string, kind: string): HTMLElement {
  return kind.toLowerCase() === "predictions"
    ? predictionPanel(value, label) : jsonPanel(value, label);
}

type Stage = Record<string, unknown>;
interface SelectedStage { current: Stage; previous: Stage | null }

function stageAt(detail: Record<string, unknown>, loop: number, step: number): Stage | null {
  const loops = detail.loops;
  if (!Array.isArray(loops)) return null;
  const steps = object(loops[loop]).steps;
  if (!Array.isArray(steps)) return null;
  const stage = steps[step];
  if (typeof stage !== "object" || stage === null || Array.isArray(stage)) return null;
  return stage as Stage;
}

function sameStage(stage: Stage, captured: { title: string; stage: string; date: string }): boolean {
  return (typeof stage.title === "string" ? stage.title : "") === captured.title
    && (typeof stage.stage === "string" ? stage.stage : "") === captured.stage
    && (typeof stage.date === "string" ? stage.date : "") === captured.date;
}

/** The original endpoint reads current raw evidence. Do not retarget an old selection. */
export function selectedStage(detail: Record<string, unknown>, response: ResourceResponse): SelectedStage | null {
  const { loop, step, loops } = response.selection;
  if (loop === null || step === null) return null;
  const current = stageAt(detail, loop, step);
  const captured = loops[loop]?.steps[step];
  if (!current || !captured || !sameStage(current, captured)) return null;
  if (step > 0) {
    const previous = stageAt(detail, loop, step - 1);
    const expected = loops[loop]?.steps[step - 1];
    if (!previous || !expected || !sameStage(previous, expected)) return null;
    return { current, previous };
  }
  if (loop > 0) {
    const prevSteps = loops[loop - 1]?.steps;
    const prevIndex = (prevSteps?.length ?? 0) - 1;
    if (prevIndex >= 0) {
      const previous = stageAt(detail, loop - 1, prevIndex);
      const expected = prevSteps?.[prevIndex];
      if (!previous || !expected || !sameStage(previous, expected)) return null;
      return { current, previous };
    }
  }
  return { current, previous: null };
}

function snapshot(stage: Stage): Record<string, unknown> {
  const state = object(stage.state);
  return Object.keys(state).length ? state : object(stage.groups);
}

function headingFor(stage: Stage): string {
  return text(stage.title ?? stage.stage, "Saved stage");
}

export function statePanel(detail: Record<string, unknown>, stages: SelectedStage): HTMLElement {
  const panel = el("section", undefined, "ui-tool-panel");
  panel.append(el("h3", headingFor(stages.current)));
  const source = stages.current.source;
  if (source === "Stage snapshot") panel.append(note("Saved after this stage. Sensitive fields are excluded."));
  else if (source === "Execution event log") panel.append(note("Reconstructed from queue transitions. This is not a complete checkpoint."));
  else panel.append(note("Only captured fields from this source are shown."));
  const jobRequest = object(detail.job).request;
  if (jobRequest !== undefined) {
    const details = el("details");
    details.append(el("summary", "Current job settings"), rawJSON(jobRequest));
    panel.append(details);
  }
  const state = snapshot(stages.current);
  if (Object.keys(state).length) panel.append(jsonPanel(state, "stage-state"));
  else panel.append(note("No state snapshot was saved for this stage."));
  return panel;
}

function canonical(value: unknown): string | undefined {
  // Comparing JSON meaning does not treat key-order changes as scientific change.
  if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
  if (value !== null && typeof value === "object") {
    return "{" + Object.keys(object(value)).sort().map(key =>
      JSON.stringify(key) + ":" + canonical(object(value)[key])).join(",") + "}";
  }
  return JSON.stringify(value);
}

export function changesPanel(stages: SelectedStage): HTMLElement {
  const panel = el("section", undefined, "ui-tool-panel");
  panel.append(el("h3", headingFor(stages.current)));
  if (!stages.previous) {
    panel.append(note("No previous saved step is available for comparison."));
    return panel;
  }
  const before = snapshot(stages.previous);
  const after = snapshot(stages.current);
  panel.append(note(`Compared with ${headingFor(stages.previous)}. Fields not captured in a source may have been omitted; absence does not establish deletion.`));
  const fields = [...new Set([...Object.keys(before), ...Object.keys(after)])]
    .filter(key => !Object.hasOwn(before, key) || !Object.hasOwn(after, key) || canonical(before[key]) !== canonical(after[key]));
  if (!fields.length) {
    panel.append(note("No differences in comparable saved state fields."));
    return panel;
  }
  const download = { before, after };
  panel.append(button("Download both snapshots", () => downloadJSON(download, "saved-state-comparison")));
  for (const key of fields.slice(0, 100)) {
    const capturedBefore = Object.hasOwn(before, key);
    const capturedAfter = Object.hasOwn(after, key);
    const details = el("details", undefined, "ui-tool-change");
    details.append(el("summary", `${!capturedBefore ? "Newly captured" : !capturedAfter ? "Not captured" : "Changed"} · ${key}`));
    // Build potentially bulky before/after previews only when disclosed.
    details.addEventListener("toggle", () => {
      if (details.open && details.childElementCount === 1) {
        details.append(el("h4", "Before"), capturedBefore ? rawJSON(before[key]) : note("Not captured"),
          el("h4", "After"), capturedAfter ? rawJSON(after[key]) : note("Not captured"));
      }
    });
    panel.append(details);
  }
  if (fields.length > 100) panel.append(note(`Showing 100 of ${fields.length} changed fields. Download both snapshots to inspect all recorded fields.`));
  return panel;
}
