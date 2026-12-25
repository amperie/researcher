import { el as element, button } from "./primitives.js";
function el(tag, text, css) {
    return element(tag, css, text);
}
export function stageEvidencePanel(value, label = "", depth = 0, budget = { fields: 200 }) {
    if (value === null || typeof value !== "object") {
        const source = typeof value === "string" ? value : JSON.stringify(value) ?? "null";
        const content = el(/code|source_code|log|traceback/i.test(label) ? "pre" : "div", source.length > 650 ? source.slice(0, 650) : source, "ui-evidence-prose");
        if (source.length <= 650)
            return content;
        const rest = el("details");
        rest.append(el("summary", "Show full text"));
        rest.addEventListener("toggle", () => {
            content.textContent = rest.hasAttribute("open") ? source : source.slice(0, 650);
        });
        const block = el("div");
        block.append(content, rest);
        return block;
    }
    if (depth >= 5)
        return el("span", "Inspect this nested value in Raw JSON.");
    const entries = Object.entries(value);
    if (!entries.length)
        return el("span", Array.isArray(value) ? "[]" : "{}");
    const list = el("dl", undefined, "ui-readable-fields");
    let shown = 0;
    for (const [key, item] of entries.slice(0, 40)) {
        if (budget.fields <= 0)
            break;
        budget.fields--;
        shown++;
        const title = Array.isArray(value) ? String(Number(key) + 1) : key.replace(/_/g, " ");
        const body = el("dd");
        body.append(stageEvidencePanel(item, key, depth + 1, budget));
        list.append(el("dt", title), body);
    }
    if (entries.length > shown)
        list.append(el("dd", "More entries are available in Raw JSON."));
    return list;
}
export function needsReader(value) {
    return (typeof value === "object" && value !== null) || (typeof value === "string" &&
        (value.length > 280 || value.includes("\n") || /^\s*[\[{]/.test(value)));
}
export function readerPanel(value) {
    const panel = el("section", undefined, "ui-reader");
    const controls = el("div", undefined, "ui-tool-controls");
    const content = el("div");
    const status = el("span");
    status.setAttribute("role", "status");
    const encoded = () => JSON.stringify(value, null, 2) ?? "null";
    const readable = button("Readable", () => show(false));
    const raw = button("Raw JSON", () => show(true));
    const copy = button("Copy original", () => {
        const field = el("textarea");
        field.value = typeof value === "string" ? value : encoded();
        field.readOnly = true;
        field.setAttribute("aria-label", "Original text to copy");
        panel.append(field);
        field.select();
        if (document.execCommand("copy")) {
            field.remove();
            copy.focus();
            status.textContent = "Copied original";
        }
        else {
            status.textContent = "Select and copy the original text below.";
            field.addEventListener("blur", () => field.remove(), { once: true });
        }
    });
    function show(asJson) {
        readable.setAttribute("aria-pressed", String(!asJson));
        raw.setAttribute("aria-pressed", String(asJson));
        if (asJson) {
            const source = encoded();
            const pre = el("pre", source.slice(0, 180000), "ui-json-pre");
            pre.setAttribute("aria-label", "JSON preview");
            content.replaceChildren(pre);
            if (source.length > 180000)
                content.append(el("p", "Preview shortened. Copy original for the full value."));
        }
        else {
            let display = value;
            if (typeof value === "string" && /^\s*[\[{]/.test(value)) {
                try {
                    display = JSON.parse(value);
                }
                catch { /* Keep the recorded text. */ }
            }
            content.replaceChildren(stageEvidencePanel(display));
        }
    }
    controls.append(readable, raw, copy, status);
    panel.append(controls, content);
    show(false);
    return panel;
}
