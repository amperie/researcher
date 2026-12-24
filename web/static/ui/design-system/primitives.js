/** Shared inert DOM construction. Never interpret provider strings as markup. */
export function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className)
        node.className = className;
    if (text !== undefined)
        node.textContent = text;
    return node;
}
export function append(parent, ...children) {
    for (const child of children)
        if (child !== null && child !== undefined && child !== false)
            parent.append(child);
    return parent;
}
export function button(label, onClick, className) {
    const control = el("button", className, label);
    control.type = "button";
    control.addEventListener("click", onClick);
    return control;
}
export function formatLabel(value) {
    const normalized = value.replace(/[_-]+/g, " ").trim();
    return normalized ? normalized.charAt(0).toUpperCase() + normalized.slice(1) : "Unknown";
}
const tones = Object.freeze({
    running: "live", queued: "live", pending: "live", online: "good", completed: "good", succeeded: "good", verified: "good",
    failed: "bad", error: "bad", offline: "bad", blocked: "warning", cancelled: "warning", stopped: "warning", partial: "warning",
    stale: "warning", required: "warning", unavailable: "warning", proposed: "neutral", recorded: "neutral", unknown: "neutral",
    good: "good", bad: "bad", warning: "warning", live: "live", neutral: "neutral"
});
export function badge(label, tone) {
    const safeTone = tone && Object.hasOwn(tones, tone) ? tones[tone] : "neutral";
    return el("span", `ui-badge ui-badge--${safeTone}`, label);
}
export function note(text, className = "ui-note") {
    return el("p", className, text);
}
