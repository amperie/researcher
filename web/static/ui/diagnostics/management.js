import { needsReader, readerPanel } from "../design-system/reader.js";
import { el, button, note, object, jsonPanel } from "./evidence.js";
import { asList, asString } from "./composers.js";
const countLabels = [
    ["orphan_chroma_records", "Chroma records"], ["orphan_neo4j_records", "Neo4j records"],
    ["orphan_artifact_metadata_records", "Artifact metadata records"], ["orphan_artifact_storage_objects", "Artifact storage objects"],
];
const deletedLabels = [
    ["chroma_records", "Chroma records"], ["neo4j_records", "Neo4j records"],
    ["artifact_metadata_records", "Artifact metadata records"], ["artifact_storage_objects", "Artifact storage objects"],
];
function status(text = "") {
    const result = el("p", text, "ui-tool-status");
    result.setAttribute("role", "status");
    return result;
}
function valueText(value) {
    return value === undefined || value === null || value === "" ? "Not recorded" : typeof value === "string" ? value : JSON.stringify(value) ?? "Not recorded";
}
function values(entries) {
    const dl = el("dl", undefined, "ui-tool-fields");
    for (const [key, val] of entries) {
        const body = el("dd");
        body.append(needsReader(val) ? readerPanel(val) : valueText(val));
        dl.append(el("dt", key), body);
    }
    return dl;
}
function details(label, data) {
    const item = el("details", undefined, "ui-tool-change");
    item.append(el("summary", label), jsonPanel(data, label));
    return item;
}
function errorText(error) { return error instanceof Error ? error.message : "Source unavailable."; }
export function systemPanel(access) {
    const root = el("div"), workerPanel = el("section", undefined, "ui-tool-panel");
    workerPanel.append(el("h3", "Workers"), note("Recorded inventory and reported state. No worker is started or modified here."));
    const workerStatus = status("Loading worker inventory…"), workers = el("div");
    const reloadWorkers = button("Refresh workers", () => { void loadWorkers(); });
    workerPanel.append(workerStatus, reloadWorkers, workers);
    async function loadWorkers() {
        reloadWorkers.disabled = true;
        workerStatus.textContent = "Loading worker inventory…";
        workers.replaceChildren();
        try {
            const result = await access.devices();
            if (!access.active())
                return;
            workerStatus.textContent = result.devices.length ? result.devices.length + (result.devices.length === 1 ? " worker reported." : " workers reported.") : "No workers reported.";
            for (const worker of result.devices) {
                const card = el("article", undefined, "ui-tool-change");
                card.append(el("strong", valueText(worker.name ?? worker.worker_id ?? worker.id)), values([
                    ["Status", worker.online === true ? "Online" : worker.online === false ? "Offline" : worker.status],
                    ["Stage", worker.stage || "No managed stage"], ["Last seen", worker.last_seen ?? worker.last_heartbeat],
                ]));
                workers.append(card);
            }
            if (result.devices.length)
                workers.append(details("Worker details", result.devices));
        }
        catch (error) {
            if (access.active())
                workerStatus.textContent = "Worker inventory unavailable. " + errorText(error);
        }
        finally {
            if (access.active())
                reloadWorkers.disabled = false;
        }
    }
    const diagnostics = el("section", undefined, "ui-tool-panel");
    const diagStatus = status("Backend diagnostics are loaded on request."), diagResult = el("div");
    const diagButton = button("Show diagnostics", () => { void loadDiagnostics(); });
    diagnostics.append(el("h3", "Backend diagnostics"), diagStatus, diagButton, diagResult);
    async function loadDiagnostics() {
        diagButton.disabled = true;
        diagStatus.textContent = "Loading backend diagnostics…";
        diagResult.replaceChildren();
        try {
            const data = await access.diagnostics();
            if (!access.active())
                return;
            const profiles = asList(data.profiles);
            diagStatus.textContent = profiles.length ? "Diagnostics received from " + profiles.length + (profiles.length === 1 ? " profile." : " profiles.") : "No profiles were reported.";
            diagResult.append(values([["MongoDB configuration", data.mongo_url]]));
            for (const profile of profiles) {
                const card = el("article", undefined, "ui-tool-change");
                card.append(el("strong", valueText(profile.profile_name)), values([
                    ["Profile", profile.loaded === true ? "Loaded" : profile.loaded === false ? "Unavailable" : "Unknown"],
                    ["Memory database", profile.memory_db], ["Graph backend", profile.graph_backend],
                    ["Experiment results", profile.experiment_result_count], ...Object.entries(object(profile.object_counts)),
                ]));
                for (const field of ["error", "count_error", "empty_reason"])
                    if (profile[field])
                        card.append(note(valueText(profile[field])));
                diagResult.append(card);
            }
            diagResult.append(details("Diagnostic JSON", data));
        }
        catch (error) {
            if (access.active())
                diagStatus.textContent = "Diagnostics unavailable. " + errorText(error);
        }
        finally {
            if (access.active())
                diagButton.disabled = false;
        }
    }
    const storage = el("section", undefined, "ui-tool-panel");
    storage.append(el("h3", "Orphaned storage"), note("Scan for unreferenced backend records and objects. A complete result is required before you can confirm deletion."));
    const storageStatus = status("No current scan."), results = el("div"), confirmation = el("div", undefined, "ui-tool-change");
    confirmation.hidden = true;
    let scan = null, pending = false;
    const scanButton = button("Scan for orphans", () => { void scanForOrphans(); });
    const reviewButton = button("Review deletion", () => {
        if (!scan || pending || !complete(scan) || !hasOrphans(scan))
            return;
        confirmation.hidden = false;
        check.checked = false;
        deleteButton.disabled = true;
        check.focus();
    });
    reviewButton.disabled = true;
    const confirmLabel = el("label", undefined, "ui-tool-check");
    const check = el("input");
    check.type = "checkbox";
    confirmLabel.append(check, el("span", "I have stopped writers and understand that deletion cannot be undone."));
    const deleteButton = button("Rescan and delete orphans", () => { void deleteConfirmed(); });
    deleteButton.classList.add("danger");
    deleteButton.disabled = true;
    check.addEventListener("change", () => { deleteButton.disabled = !check.checked || pending || !scan || !complete(scan) || !hasOrphans(scan); });
    const cancelButton = button("Cancel deletion", () => { confirmation.hidden = true; check.checked = false; deleteButton.disabled = true; reviewButton.focus(); });
    confirmation.append(el("h4", "Confirm irreversible deletion"), note("The host rescans before deletion. Counts can change between scan and deletion. The operation targets currently orphaned entries; active writers must be stopped."), confirmLabel, el("div", undefined, "ui-tool-controls"));
    confirmation.lastElementChild.append(cancelButton, deleteButton);
    const commands = el("div", undefined, "ui-tool-controls");
    commands.append(scanButton, reviewButton);
    storage.append(storageStatus, commands, results, confirmation);
    function complete(result) {
        return result.profiles.length > 0 && result.errors.length === 0 && result.profiles.every(profile => profile.complete === true);
    }
    function hasOrphans(result) { return countLabels.some(([key]) => Number(result.totals[key]) > 0); }
    async function scanForOrphans() {
        if (pending)
            return;
        pending = true;
        scan = null;
        check.checked = false;
        confirmation.hidden = true;
        scanButton.disabled = reviewButton.disabled = deleteButton.disabled = true;
        storageStatus.textContent = "Scanning backend projections and artifact storage…";
        results.replaceChildren();
        try {
            const result = await access.scan();
            if (!access.active())
                return;
            scan = result;
            if (!complete(result))
                storageStatus.textContent = "Scan incomplete. Orphan counts are not conclusive. Resolve reported errors and scan again before deleting.";
            else
                storageStatus.textContent = hasOrphans(result) ? "Scan complete. Review the currently orphaned entries before deleting." : "Scan complete. No orphaned entries found.";
            results.append(values(countLabels.map(([key, title]) => [title, result.totals[key]])), details("Scan details", result));
        }
        catch (error) {
            if (access.active())
                storageStatus.textContent = "Scan failed. Deletion is unavailable. " + errorText(error);
        }
        finally {
            pending = false;
            if (access.active()) {
                scanButton.disabled = false;
                reviewButton.disabled = !scan || !complete(scan) || !hasOrphans(scan);
            }
        }
    }
    async function deleteConfirmed() {
        if (pending || !scan || !complete(scan) || !hasOrphans(scan) || !check.checked || confirmation.hidden)
            return;
        pending = true;
        scan = null;
        scanButton.disabled = reviewButton.disabled = deleteButton.disabled = cancelButton.disabled = check.disabled = true;
        access.busy(true);
        storageStatus.textContent = "Rescanning and deleting orphaned entries…";
        try {
            const result = await access.delete(true);
            if (!access.active())
                return;
            storageStatus.textContent = result.errors.length || result.profiles.some(p => p.complete !== true)
                ? "Deletion returned errors or incomplete evidence. Review the report and scan again."
                : "Deletion report received. Scan again to verify storage.";
            results.replaceChildren(values(deletedLabels.map(([key, title]) => [title + " deleted", result.deleted[key]])), details("Deletion report", result));
        }
        catch (error) {
            if (access.active()) {
                storageStatus.textContent = "Deletion could not be confirmed. Scan again before attempting further changes. " + errorText(error);
                results.replaceChildren();
            }
        }
        finally {
            pending = false;
            if (access.active()) {
                access.busy(false);
                confirmation.hidden = true;
                check.checked = false;
                check.disabled = false;
                cancelButton.disabled = false;
                scanButton.disabled = false;
                scanButton.focus();
            }
        }
    }
    root.append(workerPanel, diagnostics, storage);
    void loadWorkers();
    return root;
}
export function archiveAskPanel(scope, selection, access) {
    const root = el("section", undefined, "ui-tool-panel");
    root.append(note("Ask the configured AI provider about this archive’s captured steps. Verify its answer against cited source evidence."));
    const form = el("form"), label = el("label", undefined, "ui-tool-field");
    const question = el("textarea");
    question.maxLength = 600;
    question.required = true;
    question.rows = 3;
    question.placeholder = "What was measured in this run?";
    label.append(el("span", "Question"), question);
    const submit = el("button", "Ask archive");
    submit.type = "submit";
    submit.classList.add("ui-primary");
    const answer = el("div"), result = status();
    form.append(label, submit);
    root.append(form, result, answer);
    let pending = false;
    form.addEventListener("submit", event => {
        event.preventDefault();
        if (pending || !question.value.trim() || !access.active())
            return;
        const asked = question.value.trim();
        pending = true;
        submit.disabled = true;
        question.disabled = true;
        result.textContent = "Reading saved steps…";
        answer.replaceChildren();
        void (async () => {
            try {
                const reply = await access.ask(asked);
                if (!access.active())
                    return;
                result.textContent = "Archive response received.";
                answer.append(el("h3", "Answer"), el("p", reply.answer), el("h4", "Source steps"));
                let count = 0;
                const seen = new Set();
                for (const source of reply.sources) {
                    const matched = selection.loops[source.loop]?.steps[source.step];
                    const key = source.loop + "." + source.step;
                    if (!matched || seen.has(key))
                        continue;
                    seen.add(key);
                    count++;
                    answer.append(button(asString(source.title) + " · " + matched.title, () => {
                        if (access.active())
                            void access.navigate({ ref: "archive-citation-" + key, kind: "stage", scope, loop: source.loop, step: source.step });
                    }));
                }
                if (!count)
                    answer.append(note("No matching source steps are available in the current archive view. Refresh and inspect saved evidence."));
            }
            catch (error) {
                if (access.active())
                    result.textContent = "Unable to answer. The saved evidence is still available. " + errorText(error);
            }
            finally {
                pending = false;
                if (access.active()) {
                    submit.disabled = question.disabled = false;
                }
            }
        })();
    });
    return root;
}
