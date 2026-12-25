import { el, block, prose } from "./common.js";
function control(field, id) {
    let input;
    if (field.kind === "textarea" || field.kind === "json") {
        const element = el("textarea");
        if (field.kind === "json")
            element.dataset.jsonEditor = "";
        element.rows = field.kind === "json" ? 6 : 3;
        element.value = field.kind === "json" && field.value !== undefined ? JSON.stringify(field.value, null, 2) ?? ""
            : typeof field.value === "string" ? field.value : "";
        input = element;
    }
    else if (field.kind === "select") {
        const select = el("select");
        if (!field.required || field.value === undefined || field.value === null) {
            const unset = el("option", "", "Choose an option");
            unset.value = "";
            select.append(unset);
        }
        for (const item of field.options ?? []) {
            const option = el("option", "", item.label);
            option.value = item.value;
            select.append(option);
        }
        select.value = typeof field.value === "string" ? field.value : "";
        input = select;
    }
    else {
        const element = el("input");
        if (field.kind === "boolean") {
            element.type = "checkbox";
            element.checked = field.value === true;
        }
        else if (field.kind === "integer" || field.kind === "number") {
            element.type = "number";
            element.step = field.kind === "integer" ? "1" : "any";
            element.value = typeof field.value === "number" ? String(field.value) : "";
        }
        else {
            element.type = "text";
            element.value = typeof field.value === "string" ? field.value : "";
        }
        input = element;
    }
    input.id = id;
    // A required boolean field asks for a choice, not necessarily true.
    input.required = field.required === true && field.kind !== "boolean";
    return input;
}
function read(field, input) {
    if (field.kind === "boolean" && input instanceof HTMLInputElement)
        return input.checked;
    if (!input.value.trim() && !field.required)
        return null;
    if (field.kind === "number" || field.kind === "integer") {
        const n = Number(input.value);
        if (!input.value.trim() || !Number.isFinite(n) || Math.abs(n) > Number.MAX_SAFE_INTEGER
            || (field.kind === "integer" && !Number.isInteger(n)))
            throw Error("Enter a valid " + field.kind + " for " + field.label + ".");
        return n;
    }
    if (field.kind === "json") {
        if (input.value.length > 65536)
            throw Error("JSON input is too large.");
        try {
            return JSON.parse(input.value);
        }
        catch {
            throw Error("Enter valid JSON for " + field.label + ".");
        }
    }
    if (field.kind === "select") {
        if (!field.options?.some(o => o.value === input.value))
            throw Error("Choose a supported " + field.label + ".");
    }
    if (field.required && !input.value.trim())
        throw Error("Enter " + field.label + ".");
    return input.value;
}
export function renderForm(m, ctx) {
    const root = block();
    if (m.description)
        root.append(prose(m.description));
    const action = ctx.plan.actions.get(m.action_ref);
    const allowed = !!action && action.availability === "available" && ctx.callbacks.canDispatch(action);
    const form = el("form", "semantic-form");
    const inputs = [];
    let advanced;
    for (const field of m.fields) {
        const id = ctx.domId + "-field-" + field.id;
        const row = el("div", "semantic-field");
        const label = el("label", "", field.label + (field.required ? " (required)" : ""));
        label.htmlFor = id;
        const input = control(field, id);
        input.disabled = !allowed;
        row.append(label, input);
        if (field.description || field.unit) {
            const hint = el("small", "semantic-muted", [field.description, field.unit].filter(Boolean).join(" · "));
            hint.id = id + "-hint";
            input.setAttribute("aria-describedby", hint.id);
            row.append(hint);
        }
        inputs.push({ field, input });
        if (field.advanced) {
            if (!advanced) {
                advanced = el("details", "semantic-disclosure");
                advanced.append(el("summary", "", "Advanced fields"));
                form.append(advanced);
            }
            advanced.append(row);
        }
        else
            form.append(row);
    }
    const submit = el("button", "semantic-primary", action?.label ?? "Action unavailable");
    submit.type = "submit";
    submit.disabled = !allowed;
    const feedback = el("p", "semantic-muted", allowed ? "" : action?.disabled_reason || "This form cannot invoke an action for the selected resource.");
    feedback.setAttribute("role", "status");
    feedback.id = ctx.domId + "-form-status";
    submit.setAttribute("aria-describedby", feedback.id);
    form.append(submit, feedback);
    root.append(form);
    // Native validation handles ordinary constraints; typed read below rejects
    // invalid numbers, JSON and unknown options before shell dispatch.
    form.addEventListener("submit", event => {
        event.preventDefault();
        if (!allowed || !action || submit.disabled)
            return;
        const payload = Object.create(null);
        try {
            for (const { field, input } of inputs)
                payload[field.id] = read(field, input);
        }
        catch (error) {
            feedback.textContent = error instanceof Error ? error.message : "Invalid form input.";
            return;
        }
        submit.disabled = true;
        feedback.textContent = "Submitting…";
        Promise.resolve().then(() => ctx.callbacks.dispatchAction(action, payload)).then(() => {
            feedback.textContent = "Request finished. Check the recorded response.";
        }).catch(() => {
            feedback.textContent = "Action failed. Review the current state before trying again.";
        }).finally(() => { submit.disabled = !allowed; });
    });
    return root;
}
