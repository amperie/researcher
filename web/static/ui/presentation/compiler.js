import { compilePlan } from "./plan.js";
import { renderModel, modelLabel, renderAction } from "../registry/renderers.js";
import { el, badge, note, formatLabel } from "../design-system/primitives.js";
export { compilePlan } from "./plan.js";
/** Render a known composition into a shell-owned host. The shell owns all
 * transport, navigation, resource selection and actual application actions.
 */
export function renderPresentation(host, response, callbacks) {
    host.replaceChildren();
    const root = el("div", "semantic-presentation");
    host.append(root);
    const document = response.presentation;
    const plan = compilePlan(document);
    const view = document?.view ?? "overview";
    const scope = String(response.scope.id).replace(/[^A-Za-z0-9_.:~-]/g, "_");
    const prefix = "semantic-" + scope + "-" + view;
    if (plan.fallback) {
        const unavailable = el("section", "semantic-unavailable");
        unavailable.setAttribute("role", "status");
        unavailable.append(el("h2", "", "Presentation unavailable"), note("Open original saved evidence if available."));
        root.append(unavailable);
        return;
    }
    if (document.state !== "ready") {
        const state = el("div", "semantic-state");
        state.setAttribute("role", "status");
        state.append(badge(formatLabel(document.state), document.state), note(document.state_reason ?? "Some evidence is unavailable."));
        root.append(state);
    }
    if (response.fallback && response.native_attempted)
        root.append(note("The native presentation is unavailable. Showing original saved evidence."));
    const unavailableSections = [...response.unavailable_sections, ...plan.issues];
    if (unavailableSections.length) {
        const failure = el("details", "semantic-disclosure semantic-unavailable");
        failure.append(el("summary", "", String(unavailableSections.length) + " unavailable presentation section(s)"));
        const list = el("ul", "semantic-list");
        for (const item of unavailableSections)
            list.append(el("li", "", item.reason));
        failure.append(list);
        root.append(failure);
    }
    const usedActions = new Set();
    for (const { section, model } of plan.sections) {
        const domId = prefix + "-" + section.id;
        const ctx = { plan, callbacks, domId, mode: section.options?.mode ?? "auto" };
        const label = modelLabel(model);
        if (model.type === "form")
            usedActions.add(model.action_ref);
        if (model.type === "intervention")
            for (const id of model.action_refs ?? [])
                usedActions.add(id);
        const cls = "semantic-section semantic-section--" + section.priority;
        let component;
        try {
            component = renderModel(model, ctx);
        }
        catch {
            component = note("This section could not be displayed. Inspect original saved evidence.");
            component.classList.add("semantic-unavailable");
        }
        component.dataset.semanticModel = model.type;
        if (section.disclosure === "on_demand") {
            const details = el("details", cls + " semantic-disclosure");
            details.id = domId;
            details.dataset.semanticIntent = section.intent;
            details.append(el("summary", "semantic-heading", label), component);
            root.append(details);
        }
        else {
            const panel = el("section", cls);
            panel.id = domId;
            panel.dataset.semanticIntent = section.intent;
            const heading = el("h2", "semantic-heading", label);
            heading.id = domId + "-heading";
            panel.setAttribute("aria-labelledby", heading.id);
            panel.append(heading, component);
            root.append(panel);
        }
    }
    // The same registered action appears once, in its intervention/form or the
    // shared actions group. No provider-declared action dispatches on render.
    const remaining = [...plan.actions.values()].filter(a => !usedActions.has(a.id));
    if (remaining.length) {
        const actions = el("section", "semantic-section semantic-actions");
        actions.setAttribute("aria-label", "Available actions");
        const ctx = { plan, callbacks, domId: prefix + "-actions", mode: "auto" };
        for (const a of remaining)
            actions.append(renderAction(a, ctx));
        root.append(actions);
    }
    if (!plan.sections.length)
        root.append(note("No presentation sections are available."));
}
