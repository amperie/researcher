import { el, button, note, object } from "./evidence.js";
export function asString(value, fallback = "") {
    return typeof value === "string" ? value : fallback;
}
export function asList(value) {
    return Array.isArray(value) ? value.filter(item => item !== null && typeof item === "object" && !Array.isArray(item)) : [];
}
function snippets(value) {
    return asList(value).map(s => ({ title: asString(s.title, "Snippet"), body: asString(s.body), selected: s.selected !== false }));
}
function parseTemplate(input) {
    try {
        const parsed = JSON.parse(input);
        return parsed !== null && typeof parsed === "object" && !Array.isArray(parsed) && Object.keys(parsed).length
            ? parsed : null;
    }
    catch {
        return null;
    }
}
function editorField(label, value, multiline = false) {
    const field = el("label", undefined, "ui-tool-field");
    field.append(el("span", label, "ui-tool-field-label"));
    const control = multiline ? el("textarea") : el("input");
    if (control instanceof HTMLInputElement)
        control.type = "text";
    control.value = value;
    field.append(control);
    return { control, field };
}
export async function copyText(value, container) {
    if (!value.trim())
        return false;
    try {
        if (navigator.clipboard?.writeText) {
            await navigator.clipboard.writeText(value);
            return true;
        }
    }
    catch { /* local-browser fallback */ }
    if (!container.isConnected)
        return false;
    const origin = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const helper = el("textarea");
    helper.value = value;
    helper.readOnly = true;
    helper.setAttribute("aria-label", "Copy text");
    container.append(helper);
    helper.select();
    let copied = false;
    try {
        copied = document.execCommand("copy");
    }
    catch { /* manual selection remains available */ }
    helper.remove();
    origin?.focus({ preventScroll: true });
    return copied;
}
function previewHandoff(edit) {
    const parts = [];
    if (edit.title)
        parts.push("Title: " + edit.title);
    if (edit.launch_direction || edit.suggested_direction)
        parts.push("Next direction: " + (edit.launch_direction || edit.suggested_direction));
    if (edit.rationale)
        parts.push("Why this is worth pursuing: " + edit.rationale);
    if (edit.user_notes)
        parts.push("User notes: " + edit.user_notes);
    return withSnippets(parts, edit.snippets);
}
function previewSeed(edit, validTemplate) {
    const parts = [];
    if (edit.title)
        parts.push("Title: " + edit.title);
    if (edit.research_direction)
        parts.push("Research direction: " + edit.research_direction);
    parts.push("Proposal template:\n" + (validTemplate ? JSON.stringify(edit.proposal_template, null, 2) : "[enter a non-empty JSON object]"));
    if (edit.planning_notes)
        parts.push("Planning notes: " + edit.planning_notes);
    return withSnippets(parts, edit.snippets);
}
function withSnippets(parts, items) {
    const selected = items.filter(s => s.selected && s.body.trim());
    if (selected.length) {
        parts.push("Source context:");
        for (const s of selected)
            parts.push("[" + s.title + "]\n" + s.body);
    }
    return parts.join("\n\n").trim();
}
function ownedSaved(items, key) {
    return asList(items).filter(item => item.source_experiment_record_id === key && typeof item.record_id === "string" && item.record_id);
}
export function composer(mode, data, scopeKey, access) {
    const isHandoff = mode === "handoff";
    const label = isHandoff ? "handoff" : "proposal seed";
    const root = el("section", undefined, "ui-tool-panel");
    root.append(el("h3", isHandoff ? "Next direction handoff" : "Proposal seed"), note(isHandoff
        ? "Edit the next direction and choose source snippets. Save a linked handoff, then copy its CLI command. Nothing is launched here."
        : "Edit a proposal template as a non-empty JSON object and select source context. Save a linked seed; no run is launched here."));
    const bundle = object(data);
    let draft = { ...object(bundle.draft), record_id: "", copy_command: "" };
    let saved = ownedSaved(bundle.saved, scopeKey);
    let current = saved[0] ?? draft;
    let dirty = false;
    let pending = false;
    let unconfirmedSave = false;
    const status = el("p", "", "ui-tool-status");
    status.setAttribute("role", "status");
    const panel = el("div", undefined, "ui-tool-panel");
    const listPanel = el("section", undefined, "ui-tool-panel");
    root.append(status, panel, listPanel);
    function change(item, message) {
        if (pending || (dirty && !window.confirm("Discard unsaved edits?")))
            return;
        current = item;
        dirty = false;
        status.textContent = message;
        render();
    }
    function renderList() {
        listPanel.replaceChildren(el("h3", isHandoff ? "Saved handoffs" : "Saved proposal seeds"));
        if (!saved.length) {
            listPanel.append(note("No saved " + label + "s yet."));
            return;
        }
        for (const item of saved) {
            const card = el("article", undefined, "ui-tool-change");
            const title = asString(item.title) || asString(item.record_id);
            card.append(el("strong", title), note(asString(isHandoff ? item.launch_direction : item.research_direction) || "Direction not recorded"), note(asString(item.updated_at) || "Update time not recorded"));
            const controls = el("div", undefined, "ui-tool-controls");
            const load = button("Load " + title, () => change(item, "Loaded saved " + label + "."));
            const copy = button("Copy CLI command for " + title, () => {
                void copyText(asString(item.copy_command), root).then(copied => {
                    if (access.active())
                        status.textContent = copied ? "Saved CLI command copied." : "Copy unavailable. Load this item to select the command manually.";
                });
            });
            load.disabled = pending;
            copy.disabled = pending || !asString(item.copy_command);
            controls.append(load, copy);
            card.append(controls);
            listPanel.append(card);
        }
    }
    function render() {
        panel.replaceChildren();
        const form = el("form");
        const fieldset = el("fieldset");
        fieldset.append(el("legend", current.record_id ? "Edit saved " + label : "New " + label + " draft"));
        const itemId = asString(current.record_id);
        const title = editorField("Title", asString(current.title));
        const direction = editorField(isHandoff ? "Launch direction" : "Research direction", isHandoff ? (asString(current.launch_direction) || asString(current.suggested_direction)) : asString(current.research_direction), true);
        fieldset.append(title.field, direction.field);
        const suggested = isHandoff ? editorField("Suggested direction", asString(current.suggested_direction) || asString(current.launch_direction), true) : null;
        const rationale = isHandoff ? editorField("Rationale", asString(current.rationale), true) : null;
        const notes = editorField(isHandoff ? "User notes" : "Planning notes", asString(isHandoff ? current.user_notes : current.planning_notes), true);
        const template = isHandoff ? null : editorField("Proposal template (JSON)", JSON.stringify(object(current.proposal_template), null, 2), true);
        if (template)
            template.control.dataset.jsonEditor = "";
        if (suggested && rationale)
            fieldset.append(suggested.field, rationale.field);
        if (template)
            fieldset.append(template.field);
        fieldset.append(notes.field);
        const choices = snippets(current.snippets).map(snippet => {
            const item = el("div", undefined, "ui-tool-change");
            const label = el("label", undefined, "ui-tool-check");
            const selected = el("input");
            selected.type = "checkbox";
            selected.checked = snippet.selected;
            label.append(selected, el("span", "Include " + snippet.title));
            const body = editorField(snippet.title + " text", snippet.body, true);
            item.append(label, body.field);
            return { item, selected, body: body.control, title: snippet.title };
        });
        fieldset.append(el("h4", "Source snippets"));
        if (!choices.length)
            fieldset.append(note("No source snippets available."));
        for (const item of choices)
            fieldset.append(item.item);
        const preview = el("pre", undefined, "ui-json-pre");
        preview.tabIndex = 0;
        preview.setAttribute("aria-label", "Prompt preview");
        const command = editorField("Saved CLI command", asString(current.copy_command), true);
        command.control.readOnly = true;
        const controls = el("div", undefined, "ui-tool-controls");
        const save = el("button", isHandoff ? "Save handoff" : "Save proposal seed");
        save.type = "submit";
        save.classList.add("ui-primary");
        const copyPrompt = button("Copy prompt", () => {
            void copyText(preview.textContent ?? "", root).then(copied => {
                if (access.active())
                    status.textContent = copied ? "Prompt preview copied." : "Copy unavailable. Select the preview text manually.";
            });
        });
        const copyCommand = button("Copy CLI command", () => {
            if (dirty || !asString(current.copy_command))
                return;
            void copyText(asString(current.copy_command), root).then(copied => {
                if (access.active())
                    status.textContent = copied ? "CLI command copied." : "Copy unavailable. Select the command field manually.";
            });
        });
        const reset = button("New from run", () => change(draft, "Loaded a fresh draft from the current run."));
        controls.append(save, copyPrompt, copyCommand, reset);
        fieldset.append(el("h4", "Prompt preview"), preview, command.field, controls);
        form.append(fieldset);
        panel.append(form);
        function readSnippets() {
            return choices.map(s => ({ title: s.title, body: s.body.value.trim(), selected: s.selected.checked }));
        }
        function readHandoff() {
            return { record_id: itemId, title: title.control.value.trim(), launch_direction: direction.control.value.trim(),
                suggested_direction: suggested?.control.value.trim() ?? "", rationale: rationale?.control.value.trim() ?? "",
                user_notes: notes.control.value.trim(), snippets: readSnippets() };
        }
        function readSeed(proposalTemplate) {
            return { record_id: itemId, title: title.control.value.trim(), research_direction: direction.control.value.trim(),
                proposal_template: proposalTemplate, planning_notes: notes.control.value.trim(), snippets: readSnippets() };
        }
        function update() {
            const parsed = parseTemplate(template?.control.value ?? "");
            preview.textContent = isHandoff ? previewHandoff(readHandoff()) : previewSeed(readSeed(parsed ?? {}), !!parsed);
            save.disabled = pending || unconfirmedSave || (isHandoff ? !direction.control.value.trim() : !parsed);
            command.control.value = dirty ? "" : asString(current.copy_command);
            copyCommand.disabled = pending || dirty || !asString(current.copy_command);
            copyPrompt.disabled = pending || !preview.textContent;
            if (template)
                template.control.setAttribute("aria-invalid", parsed ? "false" : "true");
        }
        form.addEventListener("input", () => {
            dirty = true;
            status.textContent = unconfirmedSave ? "Previous save could not be confirmed. Reopen the record before retrying." : "Unsaved edits. Save before copying the CLI command.";
            update();
        });
        form.addEventListener("submit", event => {
            event.preventDefault();
            if (pending || !access.active() || save.disabled)
                return;
            const parsed = parseTemplate(template?.control.value ?? "");
            if (!isHandoff && !parsed)
                return;
            if (itemId && !saved.some(s => s.record_id === itemId)) {
                status.textContent = "This saved item no longer matches the selected record. Reopen the inspector.";
                return;
            }
            const handoffEdit = isHandoff ? readHandoff() : null;
            const seedEdit = !isHandoff && parsed ? readSeed(parsed) : null;
            pending = true;
            fieldset.disabled = true;
            renderList();
            access.busy(true);
            status.textContent = "Saving " + label + "…";
            void (async () => {
                let succeeded = false;
                try {
                    if (handoffEdit) {
                        const result = await access.saveHandoff(handoffEdit);
                        if (!access.active())
                            return;
                        current = result.handoff;
                        saved = result.saved_handoffs;
                    }
                    else if (seedEdit) {
                        const result = await access.saveSeed(seedEdit);
                        if (!access.active())
                            return;
                        current = result.proposal_seed;
                        saved = result.saved_proposal_seeds;
                        if (result.draft)
                            draft = { ...result.draft, record_id: "", copy_command: "" };
                    }
                    if (!access.active())
                        return;
                    dirty = false;
                    succeeded = true;
                    status.textContent = "Saved " + label + ". The exact CLI command is ready to copy.";
                }
                catch (error) {
                    if (!access.active())
                        return;
                    unconfirmedSave = true;
                    status.textContent = "Save could not be confirmed. Reopen the record to verify before retrying. " + (error instanceof Error ? error.message : "");
                }
                finally {
                    pending = false;
                    if (access.active()) {
                        access.busy(false);
                        if (succeeded)
                            render();
                        else {
                            fieldset.disabled = false;
                            update();
                            renderList();
                        }
                    }
                }
            })();
        });
        update();
        renderList();
    }
    render();
    return root;
}
