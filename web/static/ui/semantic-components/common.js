import { el, append, button, badge, note, formatLabel, withIcon } from "../design-system/primitives.js";
export { el, append, button, badge, note, formatLabel, withIcon };
export const block = () => el("div", "semantic-stack");
export const prose = (value) => el("p", "semantic-prose", value);
export const muted = (value) => el("p", "semantic-muted", value);
export function listText(values) {
    const ul = el("ul", "semantic-list");
    for (const v of values)
        ul.append(el("li", "", v));
    return ul;
}
export function tableWrap(caption, headers) {
    const wrapper = el("div", "semantic-table-wrap");
    wrapper.tabIndex = 0;
    wrapper.setAttribute("role", "region");
    wrapper.setAttribute("aria-label", caption);
    const table = el("table", "semantic-table");
    table.append(el("caption", "semantic-table-caption", caption));
    const head = el("thead");
    const row = el("tr");
    for (const header of headers) {
        const cell = el("th", "", header);
        cell.scope = "col";
        row.append(cell);
    }
    head.append(row);
    const body = el("tbody");
    table.append(head, body);
    wrapper.append(table);
    return { wrapper, body };
}
export function rowHeader(text) {
    const node = el("th", "", text);
    node.scope = "row";
    return node;
}
export function cell(value) {
    const node = el("td");
    node.append(value);
    return node;
}
export function availabilityText(value) {
    switch (value) {
        case "available": return "Available";
        case "unavailable": return "Unavailable";
        case "expired": return "Expired";
        case "pending": return "Pending";
        default: return "Availability not verified";
    }
}
export function itemControl(ref, ctx, label) {
    const declared = ctx.plan.items.get(ref);
    if (!declared)
        return muted("Reference unavailable");
    const item = declared.item;
    const title = label || item.label;
    const icon = (element) => withIcon(element, declared.type === "evidence" ? "evidence" : item.kind);
    if (declared.type === "evidence") {
        const evidence = declared.item;
        if (evidence.handle !== undefined && !["unavailable", "expired", "pending"].includes(evidence.availability || "unknown"))
            return icon(button(title, () => ctx.callbacks.openEvidence(ref, evidence.label, evidence.kind), "semantic-reference"));
        if (ctx.callbacks.canNavigate(ref) && evidence.handle === undefined)
            return icon(button(title, () => ctx.callbacks.navigateRef(ref), "semantic-reference"));
        return icon(el("span", "semantic-muted", title + " — " + availabilityText(evidence.availability)));
    }
    if (ctx.callbacks.canNavigate(ref))
        return icon(button(title, () => ctx.callbacks.navigateRef(ref), "semantic-reference"));
    return icon(el("span", "semantic-muted", title + " — No verified link"));
}
export function evidenceLinks(refs, ctx) {
    if (!refs?.length)
        return null;
    const root = el("div", "semantic-actions");
    root.append(el("span", "semantic-muted", "Supporting evidence"));
    for (const ref of refs)
        root.append(itemControl(ref, ctx));
    return root;
}
export function comparisonNote(c) {
    const node = el("div", "semantic-qualifier");
    if (c.status !== "comparable") {
        node.append(el("strong", "", c.status === "incomparable" ? "Not comparable" : "Comparability not established"), muted(c.reason || "No verified baseline or protocol."));
        return node;
    }
    node.append(el("strong", "", "Comparable observations"));
    if (c.scope)
        node.append(prose(c.scope));
    if (c.sample_size !== undefined)
        node.append(muted("Sample size: " + String(c.sample_size)));
    if (c.aggregation)
        node.append(muted("Aggregation: " + c.aggregation));
    if (c.protocol_id)
        node.append(muted("Protocol: " + c.protocol_id));
    return node;
}
export function actionControl(action, ctx) {
    const root = el("div", "semantic-action");
    const allowed = action.availability === "available" && ctx.callbacks.canDispatch(action) && !action.input_ref;
    const message = el("p", "semantic-muted");
    message.setAttribute("role", "status");
    const control = button(action.label, () => {
        if (!allowed || control.disabled)
            return;
        control.disabled = true;
        message.textContent = "Working…";
        Promise.resolve().then(() => ctx.callbacks.dispatchAction(action)).then(() => {
            message.textContent = "Request finished.";
        }).catch(() => { message.textContent = "Action failed. Check the current state before retrying."; }).finally(() => {
            control.disabled = !allowed;
        });
    }, "semantic-action-button");
    control.disabled = !allowed;
    root.append(control, message);
    if (!allowed) {
        message.textContent = action.disabled_reason || (action.input_ref ? "Complete the associated form." : "This action is not available for the selected resource.");
        message.id = ctx.domId + "-action-" + action.id + "-reason";
        control.setAttribute("aria-describedby", message.id);
    }
    return root;
}
