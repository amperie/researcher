import { objectIcon } from "../design-system/primitives.js";
import { compilePlan, reachableEvidence } from "../presentation/plan.js";
import { ApiError } from "../api/client.js";
import { copyText } from "./composers.js";
import { recordInspector } from "./record.js";
import { archiveAskPanel, systemPanel } from "./management.js";
import { artifactPanel, button, changesPanel, el, jsonPanel, note, selectedStage, rawJSON, downloadJSON, stageEvidencePanel, statePanel } from "./evidence.js";
function sameScope(a, b) {
    return a.source === b.source && a.namespace === b.namespace && a.key === b.key
        && a.profile === b.profile && a.id === b.id && a.legacy_id === b.legacy_id;
}
function validateContext(ctx) {
    const selection = ctx.response.selection;
    return sameScope(ctx.request.scope, ctx.response.scope)
        && ctx.request.view === ctx.response.presentation.view
        && /^[a-f0-9]{64}$/.test(ctx.response.revision)
        && (ctx.request.loop === undefined || ctx.request.loop === selection.loop)
        && (ctx.request.step === undefined || ctx.request.step === selection.step);
}
function failure(error) {
    if (error instanceof ApiError) {
        if (error.status === 409)
            return "The presentation changed. Close this preview and refresh the selected resource before opening its evidence.";
        if (error.status === 404)
            return "The source could not resolve this evidence. It may have been removed or be unavailable on this host.";
        if (error.status === 413)
            return "The evidence exceeds this host's preview size limit.";
        return "Evidence request failed. " + error.message;
    }
    if (error instanceof DOMException && error.name === "TimeoutError")
        return "The evidence source did not respond within the request timeout.";
    return "Evidence unavailable. Retry when the source is ready.";
}
export function createTools(dialog, api, callbacks) {
    let epoch = 0;
    let controller;
    let origin = null;
    let body;
    let writePending = false;
    function invalidate() {
        epoch += 1;
        writePending = false;
        controller?.abort();
        controller = undefined;
    }
    function restoreFocus() {
        if (origin?.isConnected)
            origin.focus({ preventScroll: true });
        origin = null;
    }
    function warnPendingNavigation() {
        if (writePending && !body.querySelector(".ui-write-pending-warning")) {
            const warning = status("A write is still pending. Wait for its result before navigating away.");
            warning.classList.add("ui-write-pending-warning");
            body.prepend(warning);
        }
    }
    function close() {
        invalidate();
        if (dialog.open)
            dialog.close();
        restoreFocus();
    }
    dialog.addEventListener("cancel", event => {
        event.preventDefault();
        if (!writePending)
            close();
    });
    // Covers programmatic close outside this controller without a stale update.
    dialog.addEventListener("close", () => {
        if (!dialog.open) {
            invalidate();
            restoreFocus();
        }
    });
    function begin(title, context) {
        if (!dialog.open)
            origin = document.activeElement instanceof HTMLElement
                ? document.activeElement : null;
        invalidate();
        const current = epoch;
        controller = new AbortController();
        const signal = controller.signal;
        const heading = el("h2", title, "ui-tool-title");
        heading.id = "ui-tool-title";
        heading.tabIndex = -1;
        const header = el("header", undefined, "ui-tool-header");
        const dismiss = button("Close", () => { if (!writePending)
            close(); }, "ui-tool-close");
        header.append(heading, dismiss);
        body = el("section", undefined, "ui-tool-body");
        dialog.replaceChildren(header, body);
        dialog.setAttribute("aria-labelledby", heading.id);
        if (context) {
            const trail = el("p", `${context.response.presentation.title} · ${context.response.scope.source}`, "ui-tool-context");
            body.append(trail);
        }
        if (!dialog.open)
            dialog.showModal();
        heading.focus({ preventScroll: true });
        const active = () => epoch === current && dialog.open && !signal.aborted;
        return { signal, active, busy: (value) => { if (active()) {
                writePending = value;
                dismiss.disabled = value;
                callbacks.writePending?.(value);
                if (!value)
                    body.querySelector(".ui-write-pending-warning")?.remove();
            } } };
    }
    function status(message) {
        const result = el("p", message, "ui-tool-status");
        result.setAttribute("role", "status");
        return result;
    }
    async function openArtifact(ref, label, kind, context) {
        const item = validateContext(context) ? reachableEvidence(compilePlan(context.response.presentation), ref) : undefined;
        const session = begin(item?.label ?? label, context);
        if (!validateContext(context) || !item) {
            body.append(status("This evidence is not declared by the selected presentation."));
            return;
        }
        if (item.description)
            body.append(note(item.description));
        if (item.source)
            body.append(note("Source: " + item.source));
        if (!item.handle || ["unavailable", "expired", "pending"].includes(item.availability ?? "")) {
            body.append(status(item.reason ?? "The source has no available preview for this evidence."));
            return;
        }
        const pending = status("Loading evidence…");
        body.append(pending);
        try {
            // The host re-resolves this exact public ref against the complete scope,
            // view, requested selection, and server-generated revision token.
            const value = await api.artifact(context.request, context.response.revision, ref, session.signal);
            if (!session.active())
                return;
            pending.remove();
            body.append(artifactPanel(value, item.label, item.kind || kind));
        }
        catch (error) {
            if (!session.active())
                return;
            pending.textContent = failure(error);
            if (!pending.isConnected)
                body.append(pending);
            if (!(error instanceof ApiError && error.status === 409)) {
                body.append(button("Retry", () => { void openArtifact(ref, label, kind, context); }));
            }
        }
    }
    async function openOriginal(context, mode = "original") {
        const heading = mode === "stage" ? "Stage evidence" : mode === "state" ? "Saved state" : mode === "changes" ? "Recorded changes" : "Original evidence";
        const session = begin(heading, context);
        if (!validateContext(context) || !context.response.original_evidence_available) {
            body.append(status("Original evidence is unavailable for this presentation."));
            return;
        }
        body.append(note("Reading the current original evidence from its recorded source. It may be newer than the presentation you opened."));
        const pending = status("Loading original evidence…");
        body.append(pending);
        try {
            const original = await api.original(context.request.scope, session.signal);
            if (!session.active())
                return;
            pending.remove();
            if (!sameScope(original.scope, context.response.scope)) {
                body.append(status("The original source no longer matches the selected resource."));
                return;
            }
            if (mode === "original") {
                body.append(jsonPanel(original.detail, "original-evidence"));
                return;
            }
            if (context.response.scope.source === "record") {
                body.append(status("Saved record sections are not temporal stage snapshots. Inspect original evidence instead."), button("Original evidence", () => { void openOriginal(context); }));
                return;
            }
            const stages = selectedStage(original.detail, context.response);
            if (!stages) {
                body.append(status("The selected stage could not be matched to current original evidence. Refresh the resource before comparing snapshots."), button("Original evidence", () => { void openOriginal(context); }));
                return;
            }
            if (mode === "stage") {
                const step = stages.current;
                const title = el("h3", String(step.title || step.stage));
                const { loop, step: index } = context.response.selection;
                if (loop !== null && index !== null && callbacks.isTrial?.(context.response.scope, loop, index))
                    title.prepend(objectIcon("Trial"));
                body.append(title);
                if (typeof step.summary === "string")
                    body.append(note(step.summary));
                const controls = el("div", undefined, "ui-tool-controls");
                const content = el("div");
                const feedback = el("span");
                feedback.setAttribute("role", "status");
                const readable = button("Readable", () => show(false));
                const raw = button("Raw JSON", () => show(true));
                const copy = button("Copy original", async () => {
                    feedback.textContent = await copyText(JSON.stringify(step, null, 2), body)
                        ? "Copied stage record" : "Copy unavailable. Use Download JSON.";
                });
                controls.append(readable, raw, copy, feedback);
                function show(asJson) {
                    readable.setAttribute("aria-pressed", String(!asJson));
                    raw.setAttribute("aria-pressed", String(asJson));
                    content.replaceChildren();
                    if (asJson) {
                        content.append(button("Download JSON", () => downloadJSON(step, "stage-record")), rawJSON(step));
                        return;
                    }
                    for (const [field, label] of [["decision", "Decision"], ["prompt", "Prompt"], ["output", "Output"]]) {
                        if (step[field] !== undefined)
                            content.append(el("h4", label), stageEvidencePanel(step[field]));
                    }
                    const full = el("details");
                    full.append(el("summary", "Complete stage record"));
                    full.addEventListener("toggle", () => {
                        if (full.open && full.childElementCount === 1)
                            full.append(stageEvidencePanel(step));
                    });
                    content.append(full);
                }
                body.append(controls, content);
                show(false);
                return;
            }
            body.append(mode === "state" ? statePanel(original.detail, stages) : changesPanel(stages));
        }
        catch (error) {
            if (!session.active())
                return;
            pending.textContent = failure(error);
            if (!pending.isConnected)
                body.append(pending);
            body.append(button("Retry", () => { void openOriginal(context, mode); }));
        }
    }
    async function openRecord(context) {
        const session = begin("Saved record inspector", context);
        dialog.querySelector(".ui-tool-title")?.prepend(objectIcon("Record"));
        if (!validateContext(context) || context.request.scope.source !== "record") {
            body.append(status("A verified saved record is required."));
            return;
        }
        const scope = context.request.scope;
        const pending = status("Loading saved record and backend projections…");
        body.append(pending);
        try {
            const data = await api.recordBundle(scope, session.signal);
            if (!session.active())
                return;
            pending.remove();
            body.append(recordInspector(data, {
                ...session,
                saveHandoff: edit => api.saveHandoff(scope, edit, session.signal),
                saveSeed: edit => api.saveSeed(scope, edit, session.signal),
            }));
        }
        catch (error) {
            if (!session.active())
                return;
            pending.textContent = "Saved record unavailable. " + (error instanceof Error ? error.message : "");
            if (!pending.isConnected)
                body.append(pending);
            body.append(button("Retry", () => { void openRecord(context); }));
        }
    }
    function openSystem() {
        const session = begin("System and storage");
        body.append(systemPanel({
            ...session, devices: () => api.devices(session.signal), diagnostics: () => api.diagnostics(session.signal),
            scan: () => api.scanOrphans(session.signal), delete: confirm => api.deleteOrphans(confirm, session.signal),
        }));
    }
    function openAsk(context) {
        const session = begin("Ask archive", context);
        if (!validateContext(context) || context.request.scope.source !== "archive") {
            body.append(status("Ask requires a verified archive."));
            return;
        }
        const scope = context.request.scope;
        body.append(archiveAskPanel(scope, context.response.selection, {
            ...session, ask: question => api.askArchive(scope, question, session.signal),
            navigate: link => { close(); return callbacks.openLink(link); },
        }));
    }
    return { close, hasPendingWrite: () => writePending, warnPendingNavigation, openArtifact, openOriginal, openRecord, openSystem, openAsk };
}
