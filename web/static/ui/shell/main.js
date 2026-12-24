import { api, sameScope } from "../api/client.js";
import { createTools } from "../diagnostics/tools.js";
import { renderPresentation } from "../presentation/render.js";
import { buildLibrary, campaignRoots, entryProfile, isAttention, isLive, matches, recordMetric, sourceKey, sourceLabel, statusLabel, string, years, } from "./library.js";
import { parseHash, requestHash, resourceHref } from "./navigation.js";
function el(id) {
    const element = document.getElementById(id);
    if (!element)
        throw new Error("Missing workspace element: " + id);
    return element;
}
function node(tag, css, text) {
    const element = document.createElement(tag);
    if (css)
        element.className = css;
    if (text !== undefined)
        element.textContent = text;
    return element;
}
function button(text, action, css) {
    const b = node("button", css, text);
    b.type = "button";
    b.addEventListener("click", action);
    return b;
}
function errorMessage(error) {
    return error instanceof Error ? error.message : "The source could not be reached.";
}
function dateLabel(date) {
    const d = Date.parse(date);
    return Number.isFinite(d) ? new Date(d).toLocaleString(undefined, { month: "short", day: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "";
}
function titleText(row) { return string(row.row.title) || "Untitled run"; }
const main = el("ui-main");
const heading = el("ui-title");
const content = el("ui-content");
const notices = el("ui-notice");
const runList = el("ui-run-list");
const dialog = el("ui-dialog");
const search = el("ui-search");
const sourceFilter = el("ui-source-filter");
const statusFilter = el("ui-status-filter");
const profileFilter = el("ui-profile-filter");
const yearFilter = el("ui-year-filter");
const campaignFilter = el("ui-campaign-filter");
const machineFilter = el("ui-machine-filter");
const metricFilter = el("ui-metric-filter");
const metricMin = el("ui-metric-min"), metricMax = el("ui-metric-max");
const multiFilter = el("ui-multi-filter");
const refreshButton = el("ui-refresh");
const browseButton = el("ui-browse");
const tabButtons = [...el("ui-tabs").querySelectorAll("button[data-view]")];
const LIST_SOURCES = ["workspace", "archive", "record"];
const sources = new Map(LIST_SOURCES.map(name => [
    name, { rows: [], alerts: [], error: "", loading: false, epoch: 0, updated: 0 },
]));
const LABELS = { workspace: "Workspace", archive: "Saved history", record: "Saved records" };
let library = buildLibrary([]);
let currentRequest;
let response;
let detailController;
let detailEpoch = 0;
let pendingRoute;
let lastHash = location.hash;
let didInitialSelection = false;
let fullRefresh = false;
let pollRunning = false;
let cap = 80;
let closed = false;
let oldPane;
let currentNavigationNotice = "";
function preferences() {
    try {
        const raw = localStorage.getItem("researcher.semantic.navigation.v1")
            || localStorage.getItem("researcher.navigation.v1");
        const parsed = raw ? JSON.parse(raw) : {};
        return { all: parsed.all === true, open: typeof parsed.open === "object" && parsed.open ? parsed.open : {} };
    }
    catch {
        return { all: false, open: {} };
    }
}
const navPrefs = preferences();
function persistNav() {
    try {
        localStorage.setItem("researcher.semantic.navigation.v1", JSON.stringify(navPrefs));
    }
    catch { /* storage optional */ }
}
function currentContext() {
    return currentRequest && response && sameScope(currentRequest.scope, response.scope)
        ? { request: currentRequest, response } : undefined;
}
function notice(message) { notices.replaceChildren(node("p", "ui-alert", message)); }
const tools = createTools(dialog, api, {
    openLink: (link) => navigateLink(link),
    showStatus: message => notice(message),
});
function findSelected() {
    if (!currentRequest)
        return undefined;
    const req = currentRequest;
    return library.entries.find(e => sameScope(e.scope, req.scope) && e.loop === req.loop && e.step === req.step)
        ?? library.entries.find(e => sameScope(e.scope, req.scope) && e.loop === undefined && e.step === undefined);
}
function requestFor(entry, view = "overview") {
    const req = { scope: entry.scope, view };
    if (entry.loop !== undefined)
        req.loop = entry.loop;
    if (entry.step !== undefined)
        req.step = entry.step;
    return req;
}
function isSelected(entry) {
    return !!currentRequest && sameScope(entry.scope, currentRequest.scope)
        && (entry.loop !== undefined || entry.step !== undefined
            ? entry.loop === currentRequest.loop && entry.step === currentRequest.step
            : currentRequest.loop === undefined && currentRequest.step === undefined);
}
function filters() {
    return {
        search: search.value.trim(), source: sourceFilter.value, status: statusFilter.value,
        profile: profileFilter.value, year: yearFilter.value, campaign: campaignFilter.value,
        machine: machineFilter.value, multi: multiFilter.checked, metric: metricFilter.value,
        min: metricMin.value !== "" && Number.isFinite(metricMin.valueAsNumber) ? metricMin.valueAsNumber : undefined,
        max: metricMax.value !== "" && Number.isFinite(metricMax.valueAsNumber) ? metricMax.valueAsNumber : undefined,
    };
}
function anyFilter(f) {
    return !!(f.search || f.source || f.status || f.profile || f.year || f.campaign || f.machine || f.multi
        || f.metric || f.min !== undefined || f.max !== undefined);
}
function setOptions(select, placeholder, choices) {
    const old = select.value;
    const map = new Map();
    for (const [key, label] of choices)
        if (key)
            map.set(key, label);
    if (old && !map.has(old))
        map.set(old, old + " (not in current list)");
    const options = [new Option(placeholder, ""), ...Array.from(map.entries()).sort((a, b) => a[1].localeCompare(b[1])).map(([key, label]) => new Option(label, key))];
    select.replaceChildren(...options);
    select.value = old;
}
function updateFilters() {
    const distinct = (vals) => vals.filter(Boolean).map(v => [v, v]);
    setOptions(sourceFilter, "All sources", [
        ...library.entries.map(e => [sourceKey(e), sourceLabel(e)]),
        ...library.entries.map(e => ["kind:" + e.row.kind, "Kind: " + e.row.kind]),
    ]);
    setOptions(profileFilter, "All profiles", distinct(library.entries.map(entryProfile)));
    setOptions(yearFilter, "All years", distinct(library.entries.flatMap(years)));
    setOptions(campaignFilter, "All campaigns", campaignRoots(library).map(e => [e.id, titleText(e)]));
    setOptions(machineFilter, "All machines", distinct(library.entries.filter(e => e.row.kind === "Execution").map(entryProfile)));
    const applicable = library.entries.filter(e => !profileFilter.value || entryProfile(e) === profileFilter.value);
    setOptions(metricFilter, "Any metric", distinct(applicable.map(e => recordMetric(e).name)));
    el("ui-metric-note").hidden = !metricFilter.value && !metricMin.value && !metricMax.value;
}
let noticeSignature = "";
function sourceNotices() {
    const all = [...sources].filter(([, s]) => s.error || s.alerts.length);
    const target = el("ui-source-notices");
    const signature = JSON.stringify(all.map(([name, s]) => [name, s.error, s.alerts]));
    if (signature !== noticeSignature) {
        noticeSignature = signature;
        const wasOpen = target.querySelector("details")?.open ?? false;
        if (!all.length)
            target.replaceChildren();
        else {
            const details = node("details", "ui-alert");
            details.append(node("summary", undefined, `${all.length} source${all.length === 1 ? " needs" : "s need"} attention`));
            for (const [name, s] of all) {
                const section = node("section");
                section.append(node("strong", undefined, LABELS[name]));
                if (s.error)
                    section.append(node("p", undefined, s.error));
                for (const warning of s.alerts)
                    section.append(node("p", undefined, warning));
                section.append(button("Retry " + LABELS[name].toLowerCase(), () => void loadSource(name, false)));
                details.append(section);
            }
            details.open = wasOpen;
            target.replaceChildren(details);
        }
    }
    const loading = [...sources.values()].filter(s => s.loading).length;
    const latest = Math.max(0, ...[...sources.values()].map(s => s.updated));
    el("ui-freshness").textContent = loading ? "Loading sources…" : all.length ? "Some sources unavailable"
        : latest ? "Updated " + new Date(latest).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" }) : "No source response";
    refreshButton.disabled = fullRefresh;
}
function openPreference(key, fallback, legacyKey) {
    return navPrefs.open[key] ?? (legacyKey ? navPrefs.open[legacyKey] : undefined) ?? fallback;
}
function branch(key, label, children, open) {
    const d = node("details", "ui-tree-group");
    d.dataset.branch = key;
    d.open = open;
    const summary = node("summary", undefined, label);
    summary.dataset.branch = key;
    d.append(summary, ...children);
    d.addEventListener("toggle", () => {
        if (d.isConnected && !anyFilter(filters())) {
            navPrefs.open[key] = d.open;
            persistNav();
        }
    });
    return d;
}
function rowLink(entry) {
    const a = node("a", "ui-row");
    a.href = resourceHref(requestFor(entry));
    a.dataset.rowId = entry.id;
    if (isSelected(entry))
        a.setAttribute("aria-current", "page");
    const title = node("span", "ui-row-title", titleText(entry));
    title.title = titleText(entry);
    const metadata = node("span", "ui-row-meta");
    const kind = node("span", undefined, string(entry.row.kind) || sourceLabel(entry));
    const status = node("span", "ui-status", statusLabel(entry.row.status));
    status.dataset.tone = isLive(entry.row.status) ? "live" : isAttention(entry.row.status) ? "attention" : "recorded";
    metadata.append(kind, status);
    const profile = entryProfile(entry);
    if (profile)
        metadata.append(node("span", undefined, profile));
    // A visible provider origin disambiguates identical human titles/IDs.
    metadata.append(node("span", undefined, sourceLabel(entry)));
    const date = dateLabel(string(entry.row.last));
    if (date)
        metadata.append(node("span", undefined, date));
    a.append(title, metadata);
    a.addEventListener("click", event => {
        if (event.button !== 0 || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey)
            return;
        event.preventDefault();
        void navigate(requestFor(entry), { push: true, focus: true });
    });
    return a;
}
function renderLibrary() {
    const f = filters(), filtered = anyFilter(f);
    const hits = library.entries.filter(e => matches(e, f, library));
    const retained = new Set(hits.slice(0, cap).map(e => e.id));
    if (!navPrefs.all) {
        for (const id of [...retained]) {
            let p = library.byId.get(id)?.parent;
            while (p && !retained.has(p)) {
                retained.add(p);
                p = library.byId.get(p)?.parent;
            }
        }
    }
    const focused = runList.contains(document.activeElement) ? document.activeElement.dataset : undefined;
    const focusedRow = focused?.rowId, focusedBranch = focused?.branch, offset = runList.scrollTop;
    const parts = [];
    if (navPrefs.all) {
        for (const e of hits.slice(0, cap))
            parts.push(rowLink(e));
    }
    else {
        function treeEntry(entry) {
            if (!retained.has(entry.id))
                return undefined;
            const children = (library.groups.get(entry.id) || []).map(treeEntry).filter((n) => n !== undefined);
            if (!children.length)
                return rowLink(entry);
            const group = node("div", "ui-family");
            const expanded = filtered || openPreference(entry.id, children.some(c => c instanceof HTMLElement && (c.matches("[aria-current='page']") || !!c.querySelector("[aria-current='page']"))) || (library.groups.get(entry.id) || []).some(c => isSelected(c) || isLive(c.row.status)), entry.row.legacy_id);
            group.append(rowLink(entry), branch(entry.id, "Related runs", children, expanded));
            return group;
        }
        const campaigns = [], standalone = [], unlinked = [];
        for (const r of library.roots) {
            const child = treeEntry(r);
            if (!child)
                continue;
            if (library.groups.has(r.id) || ["Campaign", "Research"].includes(r.row.kind))
                campaigns.push(child);
            else if (["Study", "Execution"].includes(r.row.kind))
                standalone.push(child);
            else
                unlinked.push(child);
        }
        for (const [key, label, children] of [["campaigns", "Campaigns", campaigns], ["standalone", "Standalone runs", standalone], ["unlinked", "Unlinked records", unlinked]]) {
            if (children.length)
                parts.push(branch(key, label, children, filtered || openPreference(key, key !== "unlinked" || children.some(c => c instanceof HTMLElement && (c.matches("[aria-current='page']") || !!c.querySelector("[aria-current='page']"))))));
        }
    }
    if (!hits.length) {
        const message = filtered ? "No runs match these filters." : ([...sources.values()].some(s => s.loading) ? "Loading run sources…" : "No runs are available from the current sources.");
        parts.push(node("p", "ui-empty", message));
        if (filtered)
            parts.push(button("Clear filters", clearFilters));
    }
    if (hits.length > cap)
        parts.push(button("Show more runs", () => { cap += 80; renderLibrary(); }, "ui-show-more"));
    runList.replaceChildren(...parts);
    if (focusedRow)
        (runList.querySelector(`[data-row-id="${CSS.escape(focusedRow)}"]`) || runList.querySelector("a[data-row-id]") || search).focus({ preventScroll: true });
    else if (focusedBranch)
        runList.querySelector(`summary[data-branch="${CSS.escape(focusedBranch)}"]`)?.focus({ preventScroll: true });
    runList.scrollTop = offset;
    const countLabel = hits.length === 1 ? "1 run" : `${hits.length} runs`;
    el("ui-library-status").textContent = countLabel + (hits.length > cap ? ` (showing ${cap})` : "");
    el("ui-tree").setAttribute("aria-pressed", String(!navPrefs.all));
    el("ui-all").setAttribute("aria-pressed", String(navPrefs.all));
}
function clearFilters() {
    for (const input of [search, sourceFilter, statusFilter, profileFilter, yearFilter, campaignFilter, machineFilter, metricFilter, metricMin, metricMax])
        input.value = "";
    multiFilter.checked = false;
    cap = 80;
    renderLibrary();
    el("ui-metric-note").hidden = true;
}
function readLegacy(target) {
    if (!target.legacyId)
        return undefined;
    const candidates = library.entries.filter(e => e.row.legacy_id === target.legacyId);
    // Historical workspace resolver precedence is local execution/history/journal
    // before unprefixed provider. For new explicit hashes, no such ambiguity exists.
    const precedence = ["execution", "history", "journal", "provider", "archive", "record"];
    candidates.sort((a, b) => precedence.indexOf(a.scope.source) - precedence.indexOf(b.scope.source));
    if (candidates.length > 1)
        currentNavigationNotice = "This legacy link has multiple matching sources. It follows the old workspace routing priority; use a scoped link to select another source.";
    return candidates[0];
}
function sourceSettled() { return [...sources.values()].every(s => !s.loading); }
function considerInitial() {
    if (currentRequest)
        return;
    if (pendingRoute?.legacyId) {
        // A primary provider key may collide with a local workspace key. Wait for
        // workspace resolution before choosing an old hash; never retarget silently.
        if (sources.get("workspace")?.loading)
            return;
        const legacy = readLegacy(pendingRoute);
        if (legacy) {
            const req = requestFor(legacy, pendingRoute.view);
            if (pendingRoute.loop !== undefined)
                req.loop = pendingRoute.loop;
            if (pendingRoute.step !== undefined)
                req.step = pendingRoute.step;
            const pane = pendingRoute.legacyPane;
            pendingRoute = undefined;
            void navigate(req, { replace: true, focus: false, ...(pane ? { pane } : {}) });
            return;
        }
        if (sourceSettled()) {
            const missing = pendingRoute.legacyId;
            pendingRoute = undefined;
            heading.textContent = "Linked run unavailable";
            content.replaceChildren(node("p", "ui-empty", `The legacy run "${missing}" was not found. Select an available run or retry the sources.`));
            didInitialSelection = true;
        }
    }
    else if (!didInitialSelection && sourceSettled()) {
        didInitialSelection = true;
        const first = library.entries.find(e => e.loop === undefined);
        if (first)
            void navigate(requestFor(first), { replace: true, focus: false, showBrowse: true });
    }
}
function mergeLibrary() {
    library = buildLibrary([...sources.values()].flatMap(s => s.rows));
    updateFilters();
    renderLibrary();
    sourceNotices();
    considerInitial();
    if (currentRequest && response && sameScope(currentRequest.scope, response.scope))
        renderMetadata(response, currentRequest);
}
async function loadSource(name, live, refresh = false) {
    const s = sources.get(name);
    if (!s)
        return;
    if (live && s.loading)
        return;
    s.controller?.abort();
    const controller = new AbortController();
    s.controller = controller;
    const epoch = ++s.epoch;
    s.loading = true;
    sourceNotices();
    try {
        const listed = await api.resources(name, { ...(live ? { live: true } : {}), ...(refresh && name === "archive" ? { refresh: true } : {}) }, controller.signal);
        if (epoch !== s.epoch || controller.signal.aborted || closed)
            return;
        const rows = Array.isArray(listed.runs) ? listed.runs : [];
        if (live && name === "workspace") {
            const ids = new Set(rows.map(r => r.id));
            s.rows = [...rows, ...s.rows.filter(r => !ids.has(r.id) && (r.source !== "execution" || listed.alerts.length > 0))];
        }
        else
            s.rows = rows;
        s.alerts = listed.alerts.filter((v) => typeof v === "string");
        s.error = "";
        s.updated = Date.now();
    }
    catch (error) {
        if (epoch !== s.epoch || controller.signal.aborted || closed)
            return;
        s.error = errorMessage(error);
        if (s.rows.length)
            s.error += "; keeping the last loaded run list.";
    }
    finally {
        if (epoch === s.epoch) {
            s.loading = false;
            mergeLibrary();
        }
    }
}
function setBrowsing(browsing, focus = false) {
    document.body.dataset.browsing = String(browsing);
    browseButton.setAttribute("aria-expanded", String(browsing));
    browseButton.textContent = browsing && currentRequest ? "Back to selected run" : "Browse runs";
    if (focus)
        (browsing ? el("ui-library-heading") : heading).focus();
}
function requestMatches(a, b) {
    return !!a && sameScope(a.scope, b.scope) && a.view === b.view && a.loop === b.loop && a.step === b.step;
}
function updateHash(request, mode, pane) {
    const hash = requestHash(request, pane);
    if (location.hash !== hash) {
        if (mode === "push")
            history.pushState(null, "", hash);
        else
            history.replaceState(null, "", hash);
    }
    lastHash = location.hash;
}
function selectedView(view) {
    for (const tab of tabButtons) {
        if (tab.dataset.view === view)
            tab.setAttribute("aria-current", "page");
        else
            tab.removeAttribute("aria-current");
    }
}
function loadingView(request) {
    const row = findSelected();
    heading.textContent = row ? titleText(row) : "Loading selected run…";
    el("ui-meta").replaceChildren();
    notices.replaceChildren();
    content.replaceChildren(node("p", "ui-loading", "Loading presentation…"));
    el("ui-tabs").hidden = false;
    selectedView(request.view);
    el("ui-stage-select").hidden = true;
    el("ui-resource-actions").hidden = true;
    main.setAttribute("aria-busy", "true");
}
function stageRequest(loop, step, view = "overview") {
    if (!currentRequest)
        return undefined;
    return { scope: currentRequest.scope, view, loop, step };
}
function renderSelection(data, req) {
    const host = el("ui-stage-select");
    const show = data.selection.loops.length > 0 && (req.view !== "overview" || data.selection.explicit);
    host.hidden = !show;
    if (!show) {
        host.replaceChildren();
        return;
    }
    const li = data.selection.loop, si = data.selection.step;
    const loopLabel = node("label", undefined, data.selection.kind === "record_sections" ? "Saved sections" : "Loop");
    const loop = node("select");
    loop.id = "ui-loop";
    loop.setAttribute("aria-label", loopLabel.textContent || "Loop");
    data.selection.loops.forEach((part, i) => loop.add(new Option(`${i + 1} · ${part.title || "Saved loop"}`, String(i))));
    if (li !== null)
        loop.value = String(li);
    loop.addEventListener("change", () => {
        const index = Number(loop.value);
        const stage = data.selection.loops[index]?.steps[0];
        if (stage) {
            const next = stageRequest(index, 0);
            if (next)
                void navigate(next, { push: true, focus: false, restoreControl: "ui-loop" });
        }
    });
    loopLabel.append(loop);
    const stepLabel = node("label", undefined, data.selection.kind === "record_sections" ? "Section" : "Stage");
    const steps = li === null ? [] : data.selection.loops[li]?.steps || [];
    const stepSelect = node("select");
    stepSelect.id = "ui-step";
    stepSelect.setAttribute("aria-label", stepLabel.textContent || "Stage");
    steps.forEach((step, i) => stepSelect.add(new Option(`${i + 1} · ${step.title || step.stage || "Saved stage"}`, String(i))));
    if (si !== null)
        stepSelect.value = String(si);
    stepSelect.disabled = !steps.length;
    stepSelect.addEventListener("change", () => {
        if (li === null)
            return;
        const n = stageRequest(li, Number(stepSelect.value));
        if (n)
            void navigate(n, { push: true, focus: false, restoreControl: "ui-step" });
    });
    stepLabel.append(stepSelect);
    const previous = button("Previous", () => { if (li !== null && si !== null && si > 0) {
        const n = stageRequest(li, si - 1);
        if (n)
            void navigate(n, { push: true, focus: false, restoreControl: "ui-prev" });
    } });
    previous.id = "ui-prev";
    previous.disabled = si === null || si <= 0;
    const next = button("Next", () => { if (li !== null && si !== null && si + 1 < steps.length) {
        const n = stageRequest(li, si + 1);
        if (n)
            void navigate(n, { push: true, focus: false, restoreControl: "ui-next" });
    } });
    next.id = "ui-next";
    next.disabled = si === null || si + 1 >= steps.length;
    const whole = button("Whole run", () => { if (currentRequest)
        void navigate({ scope: currentRequest.scope, view: currentRequest.view }, { push: true, focus: false }); });
    whole.disabled = !data.selection.explicit;
    host.replaceChildren(loopLabel, stepLabel, previous, next, whole);
}
function linkFor(data, ref) {
    return data.links.find(l => l.ref === ref && (l.kind === "stage" || l.kind === "resource") && l.scope);
}
function navigateLink(link) {
    const req = { scope: link.scope, view: "overview" };
    if (link.kind === "stage") {
        if (link.loop === undefined || link.step === undefined)
            return;
        req.loop = link.loop;
        req.step = link.step;
    }
    void navigate(req, { push: true, focus: true });
}
function scopeActionContext(ctx) {
    const active = () => ctx.response === response && requestMatches(currentRequest, ctx.request);
    const actionAllowed = (action) => {
        const declared = ctx.response.presentation.actions.find(a => a.id === action.id);
        if (!active() || !declared || declared.availability !== "available" || declared.kind !== action.kind
            || declared.resource_ref !== action.resource_ref || declared.target_ref !== action.target_ref)
            return false;
        if (action.kind === "open_resource" || action.kind === "open_record")
            return !!action.target_ref && !!linkFor(ctx.response, action.target_ref);
        if (action.kind === "open_artifact")
            return !!action.target_ref && ctx.response.presentation.models.some(m => (m.type === "artifact_list" || m.type === "evidence_list") && m.items.some(i => i.ref === action.target_ref && !!i.handle
                && i.availability !== "unavailable" && i.availability !== "expired" && i.availability !== "pending"));
        return action.kind === "copy_link" || action.kind === "refresh";
    };
    return {
        openEvidence(ref, label, kind = "json") { if (active())
            tools.openArtifact(ref, label, kind, ctx); },
        canNavigate(ref) { return active() && !!linkFor(ctx.response, ref); },
        navigateRef(ref) { const link = active() ? linkFor(ctx.response, ref) : undefined; if (link)
            navigateLink(link); },
        canDispatch: actionAllowed,
        dispatchAction(action) {
            if (!actionAllowed(action))
                return;
            if (action.kind === "open_artifact" && action.target_ref)
                tools.openArtifact(action.target_ref, action.label, "json", ctx);
            else if ((action.kind === "open_resource" || action.kind === "open_record") && action.target_ref) {
                const link = linkFor(ctx.response, action.target_ref);
                if (link)
                    navigateLink(link);
            }
            else if (action.kind === "copy_link")
                void copyCurrentLink();
            else if (action.kind === "refresh")
                void refreshAll();
        },
    };
}
function renderMetadata(data, req) {
    const meta = el("ui-meta");
    const row = findSelected();
    const sourceName = row ? sourceLabel(row) : req.scope.source === "provider" ? (req.scope.namespace || "Primary provider") : req.scope.source;
    const fields = [node("span", undefined, sourceName)];
    if (row) {
        const st = node("span", "ui-status", statusLabel(row.row.status));
        st.dataset.tone = isAttention(row.row.status) ? "attention" : isLive(row.row.status) ? "live" : "recorded";
        fields.push(st);
        const profile = entryProfile(row);
        if (profile)
            fields.push(node("span", undefined, profile));
        const date = dateLabel(string(row.row.last));
        if (date)
            fields.push(node("span", undefined, "Last recorded " + date));
    }
    if (data.selection.kind === "record_sections")
        fields.push(node("span", undefined, "Saved record · section order"));
    meta.replaceChildren(...fields);
}
function renderCurrent(data, req, stale) {
    heading.textContent = data.presentation.title;
    renderMetadata(data, req);
    const messages = [];
    if (currentNavigationNotice)
        messages.push(node("p", "ui-alert", currentNavigationNotice));
    if (stale)
        messages.push(node("p", "ui-alert", stale));
    if (data.native_attempted && data.fallback)
        messages.push(node("p", "ui-alert", "Native presentation was unavailable. Showing normalized original evidence."));
    if (data.presentation.state !== "ready" && data.presentation.state_reason)
        messages.push(node("p", "ui-alert", data.presentation.state_reason));
    if (data.issues.length || data.unavailable_sections.length) {
        const details = node("details", "ui-issues");
        details.append(node("summary", undefined, "Presentation notes"));
        for (const item of data.issues)
            details.append(node("p", undefined, item.message));
        for (const item of data.unavailable_sections)
            details.append(node("p", undefined, item.reason));
        messages.push(details);
    }
    notices.replaceChildren(...messages);
    el("ui-tabs").hidden = false;
    selectedView(req.view);
    renderSelection(data, req);
    el("ui-resource-actions").hidden = false;
    el("ui-original").disabled = !data.original_evidence_available;
    const canStage = data.original_evidence_available && data.selection.loop !== null && data.selection.step !== null;
    el("ui-changes").disabled = !canStage;
    el("ui-state").disabled = !canStage;
    // Record and archive write/query tools are added in the compatibility migration.
    el("ui-record-tools").hidden = true;
    el("ui-ask").hidden = true;
    el("ui-legacy").href = data.legacy_link;
    el("ui-legacy").title = "The legacy workspace uses its original run identifiers and routing priority.";
    try {
        renderPresentation(content, data, scopeActionContext({ request: req, response: data }));
    }
    catch (error) {
        content.replaceChildren(node("p", "ui-alert", "This presentation could not be displayed. Original evidence remains available when captured."));
    }
    main.setAttribute("aria-busy", "false");
}
async function navigate(request, options = {}) {
    const background = options.background === true && requestMatches(currentRequest, request) && !!response;
    if (background && dialog.open)
        return;
    if (!background) {
        tools.close();
        response = undefined;
        oldPane = options.pane;
        currentNavigationNotice = options.push ? "" : currentNavigationNotice;
        currentRequest = request;
        didInitialSelection = true;
        pendingRoute = undefined;
        if (options.push)
            updateHash(request, "push", options.pane);
        else if (options.replace)
            updateHash(request, "replace", options.pane);
        loadingView(request);
        renderLibrary();
        if (!options.showBrowse)
            setBrowsing(false, options.focus === true);
    }
    detailController?.abort();
    const controller = new AbortController();
    detailController = controller;
    const epoch = ++detailEpoch;
    try {
        const data = await api.resource(request, controller.signal);
        if (epoch !== detailEpoch || controller.signal.aborted || closed || !requestMatches(currentRequest, request))
            return;
        const canonical = { ...request, scope: data.scope };
        if (background && dialog.open)
            return;
        if (background && response && response.revision === data.revision && JSON.stringify(response) === JSON.stringify(data)) {
            currentRequest = canonical;
            return;
        }
        currentRequest = canonical;
        response = data;
        renderCurrent(data, canonical);
        renderLibrary();
        if (options.restoreControl) {
            const control = document.getElementById(options.restoreControl);
            if (control?.disabled)
                heading.focus();
            else
                control?.focus({ preventScroll: true });
        }
        if (options.pane === "changes" || options.pane === "state")
            tools.openOriginal({ request: canonical, response: data }, options.pane);
    }
    catch (error) {
        if (epoch !== detailEpoch || controller.signal.aborted || closed || !requestMatches(currentRequest, request))
            return;
        if (background && response && currentRequest) {
            notice("Live evidence could not refresh. Showing the last known presentation. " + errorMessage(error));
            return;
        }
        heading.textContent = findSelected() ? titleText(findSelected()) : "Run unavailable";
        notices.replaceChildren(node("p", "ui-alert", errorMessage(error)));
        content.replaceChildren(node("p", "ui-empty", "This resource could not be loaded. Other sources remain available."), button("Retry selected run", () => void navigate(request, { replace: true, focus: false })));
        main.setAttribute("aria-busy", "false");
    }
}
async function copyCurrentLink() {
    if (!currentRequest)
        return;
    const url = new URL("/ui" + requestHash(currentRequest, oldPane), location.origin).href;
    try {
        if (navigator.clipboard?.writeText)
            await navigator.clipboard.writeText(url);
        else {
            const input = node("textarea");
            input.value = url;
            document.body.append(input);
            input.select();
            const copied = document.execCommand("copy");
            input.remove();
            if (!copied)
                throw new Error("Copy unavailable");
        }
        notice("Scoped run link copied.");
    }
    catch {
        notice("Copy unavailable. The current browser address is the scoped run link.");
    }
}
async function refreshAll() {
    if (fullRefresh)
        return;
    fullRefresh = true;
    sourceNotices();
    try {
        const detail = currentRequest;
        await Promise.allSettled([...LIST_SOURCES.map(s => loadSource(s, false, true)), ...(detail ? [navigate(detail, { background: !!response, focus: false })] : [])]);
    }
    finally {
        fullRefresh = false;
        sourceNotices();
    }
}
function routeChanged() {
    if (location.hash === lastHash)
        return;
    lastHash = location.hash;
    const target = parseHash(lastHash);
    tools.close();
    detailController?.abort();
    detailEpoch++;
    currentRequest = undefined;
    response = undefined;
    if (target.request) {
        void navigate(target.request, { focus: true, ...(target.legacyPane ? { pane: target.legacyPane } : {}) });
        return;
    }
    if (target.legacyId) {
        pendingRoute = target;
        considerInitial();
        return;
    }
    pendingRoute = undefined;
    didInitialSelection = true;
    heading.textContent = "Select a run";
    content.replaceChildren(node("p", "ui-empty", "Choose a run from the library."));
    el("ui-tabs").hidden = true;
    el("ui-stage-select").hidden = true;
    el("ui-resource-actions").hidden = true;
    main.setAttribute("aria-busy", "false");
    setBrowsing(true, true);
    renderLibrary();
}
for (const input of [search, sourceFilter, statusFilter, profileFilter, yearFilter, campaignFilter, machineFilter, metricFilter, metricMin, metricMax, multiFilter]) {
    input.addEventListener("input", () => {
        if (input === profileFilter) {
            metricFilter.value = "";
            metricMin.value = "";
            metricMax.value = "";
            updateFilters();
        }
        cap = 80;
        el("ui-metric-note").hidden = !metricFilter.value && !metricMin.value && !metricMax.value;
        renderLibrary();
    });
}
el("ui-clear").addEventListener("click", clearFilters);
el("ui-tree").addEventListener("click", () => { navPrefs.all = false; persistNav(); renderLibrary(); });
el("ui-all").addEventListener("click", () => { navPrefs.all = true; persistNav(); renderLibrary(); });
browseButton.addEventListener("click", () => setBrowsing(document.body.dataset.browsing !== "true", true));
refreshButton.addEventListener("click", () => void refreshAll());
for (const tab of tabButtons)
    tab.addEventListener("click", () => {
        if (!currentRequest)
            return;
        const view = tab.dataset.view;
        if (view === currentRequest.view)
            return;
        const req = { ...currentRequest, view };
        void navigate(req, { push: true, focus: false });
    });
el("ui-copy-link").addEventListener("click", () => void copyCurrentLink());
el("ui-original").addEventListener("click", () => { const ctx = currentContext(); if (ctx)
    tools.openOriginal(ctx); });
function openPane(mode) {
    const ctx = currentContext();
    if (ctx) {
        oldPane = mode;
        updateHash(ctx.request, "push", mode);
        tools.openOriginal(ctx, mode);
    }
}
el("ui-changes").addEventListener("click", () => openPane("changes"));
el("ui-state").addEventListener("click", () => openPane("state"));
dialog.addEventListener("close", () => {
    if (!dialog.open && oldPane && currentRequest && parseHash(location.hash).legacyPane === oldPane) {
        oldPane = undefined;
        updateHash(currentRequest, "replace");
    }
});
window.addEventListener("hashchange", routeChanged);
window.addEventListener("popstate", routeChanged);
async function poll() {
    if (fullRefresh || pollRunning || closed)
        return;
    pollRunning = true;
    const req = currentRequest, before = findSelected()?.row.last, beforeStatus = findSelected()?.row.status;
    try {
        await loadSource("workspace", true);
        if (req && response && requestMatches(currentRequest, req)) {
            const selected = findSelected();
            if (selected && ((selected.row.last !== before && (isLive(selected.row.status) || !!beforeStatus && isLive(beforeStatus))) || isLive(selected.row.status) && req.loop === undefined))
                await navigate(req, { background: true, focus: false });
        }
    }
    finally {
        pollRunning = false;
    }
}
let pollTimer = window.setInterval(() => void poll(), 15_000);
window.addEventListener("pagehide", () => { closed = true; clearInterval(pollTimer); detailController?.abort(); for (const s of sources.values())
    s.controller?.abort(); tools.close(); });
window.addEventListener("pageshow", event => { if (event.persisted) {
    closed = false;
    pollTimer = window.setInterval(() => void poll(), 15_000);
    void refreshAll();
} });
async function start() {
    const target = parseHash(location.hash);
    // Mark each source pending BEFORE any can complete.
    for (const state of sources.values())
        state.loading = true;
    if (target.request)
        void navigate(target.request, { focus: false, ...(target.legacyPane ? { pane: target.legacyPane } : {}) });
    else if (target.legacyId)
        pendingRoute = target;
    await Promise.allSettled(LIST_SOURCES.map(s => loadSource(s, false)));
    considerInitial();
}
void start();
