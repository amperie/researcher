import "./json-display.js";
import { objectIcon } from "../design-system/primitives.js";
import { api, sameScope } from "../api/client.js";
import { createTools } from "../diagnostics/tools.js";
import { renderPresentation } from "../presentation/render.js";
import { compilePlan, reachableEvidence } from "../presentation/plan.js";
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
let staleDetailNotice = "";
let revealSelected = false;
let selectedRevealed = false;
function preferences() {
    try {
        const raw = localStorage.getItem("researcher.semantic.navigation.v1")
            || localStorage.getItem("researcher.navigation.v1");
        const parsed = raw ? JSON.parse(raw) : {};
        const open = Object.create(null);
        if (parsed.open && typeof parsed.open === "object" && !Array.isArray(parsed.open))
            for (const [key, value] of Object.entries(parsed.open))
                if (typeof value === "boolean")
                    open[key] = value;
        return { all: parsed.all === true, open };
    }
    catch {
        return { all: false, open: Object.create(null) };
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
const writeMarker = "researcher.semantic.pending-write.v1";
function showInterruptedWrite() {
    try {
        const marker = sessionStorage.getItem(writeMarker);
        if (!marker)
            return;
        const target = el("ui-write-notice");
        target.hidden = false;
        target.replaceChildren(node("p", "ui-alert", "A prior write may have completed before this page was left. Verify the saved record or rescan storage before retrying. Previous scope: " + marker), button("Dismiss write warning", () => { target.hidden = true; try {
            sessionStorage.removeItem(writeMarker);
        }
        catch { /* optional storage */ } }));
    }
    catch { /* optional storage */ }
}
const tools = createTools(dialog, api, {
    isTrial: (scope, loop, step) => library.entries.some(entry => entry.row.kind === "Trial" &&
        sameScope(entry.scope, scope) && entry.loop === loop && entry.step === step),
    openLink: (link) => navigateLink(link),
    showStatus: message => notice(message),
    writePending: pending => {
        try {
            if (pending)
                sessionStorage.setItem(writeMarker, location.hash || "System storage");
            else
                sessionStorage.removeItem(writeMarker);
        }
        catch { /* optional storage */ }
    },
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
function runIcon(entry) {
    const kind = (!entry.parent && library.groups.has(entry.id)) || entry.row.kind === "Research" ? "Campaign" : entry.row.kind;
    return objectIcon(kind);
}
function rowLink(entry, selectedId) {
    const a = node("a", "ui-row");
    a.href = resourceHref(requestFor(entry));
    a.dataset.rowId = entry.id;
    if (selectedId === entry.id)
        a.setAttribute("aria-current", "page");
    const title = node("span", "ui-row-title", titleText(entry));
    title.title = titleText(entry);
    const metadata = node("span", "ui-row-meta");
    const raw = entry.row.legacy;
    const labels = { Study: entry.parent ? "Run" : "Standalone study", Archive: "Saved history", Plan: "Saved plan" };
    const kindName = !entry.parent && library.groups.has(entry.id) ? "Campaign" : Array.isArray(raw.external) && raw.external.length ? "External results" : labels[entry.row.kind] || entry.row.kind || sourceLabel(entry);
    const kind = node("span", undefined, kindName + (raw.number ? " " + raw.number : ""));
    const status = node("span", "ui-status", statusLabel(entry.row.status));
    status.dataset.tone = isLive(entry.row.status) ? "live" : isAttention(entry.row.status) ? "attention" : "recorded";
    kind.prepend(runIcon(entry));
    const heading = node("span", "ui-row-meta");
    heading.append(kind);
    const profile = entryProfile(entry);
    if (profile)
        metadata.append(node("span", undefined, profile));
    // A visible provider origin disambiguates identical human titles/IDs.
    metadata.append(node("span", undefined, sourceLabel(entry)));
    const date = dateLabel(string(entry.row.last));
    if (date)
        heading.append(node("span", undefined, date));
    metadata.append(status);
    a.append(heading, title, metadata);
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
    const recent = hits.slice(0, cap);
    const selected = findSelected();
    if (!filtered && selected && !recent.some(entry => entry.id === selected.id) && hits.some(entry => entry.id === selected.id))
        recent.push(selected);
    if (revealSelected && !selectedRevealed && selected && !filtered) {
        let ancestor = selected.parent;
        while (ancestor) {
            navPrefs.open[ancestor] = true;
            ancestor = library.byId.get(ancestor)?.parent;
        }
        // A direct deep link overrides collapsed branch state only once. Later
        // polling will not reopen a branch the operator explicitly collapses.
        const root = (() => { let item = selected; while (item.parent) {
            const parent = library.byId.get(item.parent);
            if (!parent)
                break;
            item = parent;
        } return item; })();
        const category = library.groups.has(root.id) || ["Campaign", "Research"].includes(root.row.kind) ? "campaigns" :
            ["Study", "Execution"].includes(root.row.kind) ? "standalone" : "unlinked";
        navPrefs.open[category] = true;
    }
    const retained = new Set(recent.map(e => e.id));
    // A very deep provider hierarchy is not a usable nested control. Keep
    // every run searchable and navigable, with exact relationships available
    // in its detail, and avoid recursive DOM construction/overflow.
    const deepTree = !navPrefs.all && recent.some(e => (library.depths.get(e.id) ?? 0) > 20);
    if (!navPrefs.all && !deepTree) {
        for (const id of [...retained]) {
            let p = library.byId.get(id)?.parent;
            while (p && !retained.has(p)) {
                retained.add(p);
                p = library.byId.get(p)?.parent;
            }
        }
    }
    const focused = runList.contains(document.activeElement) ? document.activeElement.dataset : undefined;
    const sidebar = el("ui-library");
    const scrollOwner = matchMedia("(min-width: 901px)").matches ? runList : sidebar;
    const focusedRow = focused?.rowId, focusedBranch = focused?.branch, offset = scrollOwner.scrollTop;
    const parts = [];
    if (navPrefs.all || deepTree) {
        if (deepTree)
            parts.push(node("p", "ui-muted", "This run hierarchy is too deep for a readable tree. Showing matching runs; exact relationships remain available in each run."));
        for (const e of recent)
            parts.push(rowLink(e, selected?.id));
    }
    else {
        function treeEntry(entry) {
            if (!retained.has(entry.id))
                return undefined;
            const trialNumber = (child) => Number(child.row.legacy.number || /^Attempt\s+(\d+)\b/i.exec(titleText(child))?.[1]) || Infinity;
            const children = [...(library.groups.get(entry.id) || [])].sort((a, b) => trialNumber(a) - trialNumber(b))
                .map(treeEntry).filter((n) => n !== undefined);
            if (!children.length)
                return rowLink(entry, selected?.id);
            const group = node("div", "ui-family");
            const expanded = filtered || openPreference(entry.id, children.some(c => c instanceof HTMLElement && (c.matches("[aria-current='page']") || !!c.querySelector("[aria-current='page']"))) || (library.groups.get(entry.id) || []).some(c => c.id === selected?.id || isLive(c.row.status)), entry.row.legacy_id);
            group.append(rowLink(entry, selected?.id), branch(entry.id, "Runs & records", children, expanded));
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
        parts.push(button("Show more runs", () => {
            const added = hits.slice(cap, cap + 80);
            cap += 80;
            renderLibrary();
            const visible = added.map(entry => runList.querySelector(`[data-row-id="${CSS.escape(entry.id)}"]`))
                .find(row => row && row.getClientRects().length > 0);
            (visible ?? runList.querySelector(".ui-show-more") ?? search).focus();
        }, "ui-show-more"));
    runList.replaceChildren(...parts);
    if (focusedRow)
        (runList.querySelector(`[data-row-id="${CSS.escape(focusedRow)}"]`) || runList.querySelector("a[data-row-id]") || search).focus({ preventScroll: true });
    else if (focusedBranch)
        runList.querySelector(`summary[data-branch="${CSS.escape(focusedBranch)}"]`)?.focus({ preventScroll: true });
    scrollOwner.scrollTop = offset;
    if (revealSelected && !selectedRevealed && selected && !filtered && scrollOwner.getBoundingClientRect().height > 0) {
        const active = runList.querySelector("[aria-current='page']");
        if (active) {
            const rowBounds = active.getBoundingClientRect(), bounds = scrollOwner.getBoundingClientRect();
            if (rowBounds.top < bounds.top)
                scrollOwner.scrollTop += rowBounds.top - bounds.top - 10;
            else if (rowBounds.bottom > bounds.bottom)
                scrollOwner.scrollTop += rowBounds.bottom - bounds.bottom + 10;
            // Later independent listings may insert rows above the selected run.
            selectedRevealed = ![...sources.values()].some(source => source.loading);
        }
    }
    const countLabel = hits.length === 1 ? "1 run" : `${hits.length} runs`;
    el("ui-library-status").textContent = countLabel + (hits.length > cap ? ` (showing ${recent.length})` : "");
    el("ui-tree").setAttribute("aria-pressed", String(!navPrefs.all));
    el("ui-all").setAttribute("aria-pressed", String(navPrefs.all));
}
function clearFilters() {
    for (const input of [search, sourceFilter, statusFilter, profileFilter, yearFilter, campaignFilter, machineFilter, metricFilter, metricMin, metricMax])
        input.value = "";
    multiFilter.checked = false;
    cap = 80;
    updateFilters();
    renderLibrary();
    el("ui-metric-note").hidden = true;
}
function readLegacy(target) {
    if (!target.legacyId)
        return undefined;
    const namespace = target.legacyId.match(/^(provider\d+)~/)?.[1];
    const candidates = library.entries.filter(e => e.row.legacy_id === target.legacyId
        && (!namespace || e.scope.source === "provider" && e.scope.namespace === namespace));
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
        const legacy = !sources.get("workspace")?.error && readLegacy(pendingRoute);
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
            emptyWorkspace("Linked run unavailable", `The legacy run "${missing}" was not found. Select an available run or retry the sources.`);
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
            const executionUnavailable = listed.alerts.includes("Execution queue unavailable");
            s.rows = [...rows, ...s.rows.filter(r => !ids.has(r.id) && (r.source !== "execution" || executionUnavailable))];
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
function setToolVisibility(available) {
    el("ui-resource-actions").hidden = !available;
    const disclosure = document.getElementById("ui-tools-disclosure");
    if (disclosure)
        disclosure.hidden = !available;
}
const relationships = node("section", "ui-relationships");
relationships.id = "ui-relationships";
relationships.hidden = true;
relationships.setAttribute("aria-label", "Run relationships");
el("ui-meta").after(relationships);
let relationshipSignature = "";
function clearMetadata() {
    el("ui-meta").replaceChildren();
    notices.replaceChildren();
    relationshipSignature = "";
    relationships.replaceChildren();
    relationships.hidden = true;
    const legacy = el("ui-legacy");
    legacy.href = "/";
    legacy.removeAttribute("title");
}
function emptyWorkspace(title, message) {
    heading.textContent = title;
    clearMetadata();
    content.replaceChildren(node("p", "ui-empty", message));
    el("ui-tabs").hidden = true;
    el("ui-stage-select").hidden = true;
    setToolVisibility(false);
    main.setAttribute("aria-busy", "false");
    setBrowsing(true);
    renderLibrary();
}
function loadingView(request) {
    const row = findSelected();
    heading.textContent = row ? titleText(row) : "Loading selected run…";
    clearMetadata();
    content.replaceChildren(node("p", "ui-loading", "Loading presentation…"));
    el("ui-tabs").hidden = false;
    selectedView(request.view);
    el("ui-stage-select").hidden = true;
    setToolVisibility(false);
    main.setAttribute("aria-busy", "true");
}
function stageRequest(loop, step, view) {
    if (!currentRequest)
        return undefined;
    return { scope: currentRequest.scope, view: view ?? (currentRequest.view === "workflow" ? "overview" : currentRequest.view), loop,
        ...(step === undefined ? {} : { step }) };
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
        const part = data.selection.loops[index];
        if (part) {
            const next = stageRequest(index, part.steps.length ? 0 : undefined);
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
    if (req.view === "workflow" && data.selection.kind !== "record_sections" && li !== null) {
        const map = node("details", "ui-workflow-map");
        map.open = true;
        map.append(node("summary", undefined, "Researcher workflow"));
        const rail = node("div", "ui-stage-rail");
        rail.setAttribute("aria-label", "Stages of the selected loop");
        const timeline = data.presentation.models.find(m => m.type === "timeline");
        const entries = steps.map((s, index) => ({ key: s.stage, label: s.stage || s.title, index, status: s.status }));
        if (timeline?.type === "timeline") {
            // Insert declared, unobserved stages without conflating them with snapshot evidence.
            for (const [i, event] of timeline.events.entries()) {
                if (!event.observed && !entries.some(s => s.key === event.id)) {
                    entries.splice(i, 0, { key: event.id, label: event.id, index: -1, status: "No evidence" });
                }
            }
        }
        for (const [i, stage] of entries.entries()) {
            const recorded = stage.index >= 0;
            const label = stage.label.replace(/[_-]+/g, " ");
            const card = button(label.charAt(0).toUpperCase() + label.slice(1), () => {
                const request = stageRequest(li, stage.index, "workflow");
                if (request)
                    void navigate(request, { push: true, focus: false, stageEvidence: true });
            }, "ui-stage-card");
            card.disabled = !recorded;
            card.setAttribute("aria-current", String(recorded && stage.index === si));
            card.append(node("small", undefined, recorded ? "1 event · " + (stage.status || "recorded") : "No evidence"));
            if (i)
                rail.append(node("span", "ui-stage-arrow", recorded && entries[i - 1].index >= 0 ? "→" : ""));
            rail.append(card);
        }
        map.append(rail);
        host.prepend(map);
    }
}
function linkFor(data, ref) {
    return data.links.find(l => l.ref === ref && (l.kind === "stage" || l.kind === "resource") && l.scope);
}
function navigateLink(link) {
    const req = { scope: link.scope, view: link.ref.startsWith("archive-citation") ? "evidence" : "overview" };
    if (link.kind === "stage") {
        if (link.loop === undefined || link.step === undefined)
            return;
        req.loop = link.loop;
        req.step = link.step;
    }
    void navigate(req, { push: true, focus: true });
}
function scopeActionContext(ctx) {
    const plan = compilePlan(ctx.response.presentation);
    const active = () => ctx.response === response && requestMatches(currentRequest, ctx.request);
    const actionAllowed = (action) => {
        const declared = plan.actions.get(action.id);
        if (!active() || !declared || declared.availability !== "available" || declared.kind !== action.kind
            || declared.resource_ref !== action.resource_ref || declared.target_ref !== action.target_ref)
            return false;
        if (action.kind === "open_resource" || action.kind === "open_record")
            return !!action.target_ref && !!linkFor(ctx.response, action.target_ref);
        if (action.kind === "open_artifact") {
            const item = action.target_ref ? reachableEvidence(plan, action.target_ref) : undefined;
            return !!item?.handle && !["unavailable", "expired", "pending"].includes(item.availability ?? "");
        }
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
    renderRelationships(row);
    renderManagement(data);
}
function renderRelationships(row) {
    const all = row ? library.relationships.get(row.id) || [] : [];
    const byTarget = new Map();
    for (const rel of all) {
        const current = byTarget.get(rel.target.id);
        if (!current || rel.external && !current.external)
            byTarget.set(rel.target.id, rel);
    }
    const links = [...byTarget.values()];
    const sig = JSON.stringify(links.map(({ target, label, external }) => [target.id, titleText(target), label, external]));
    if (sig === relationshipSignature)
        return;
    relationshipSignature = sig;
    relationships.hidden = !links.length;
    if (!links.length) {
        relationships.replaceChildren();
        return;
    }
    const heading = node("h2", undefined, "Related runs");
    const items = node("ul");
    for (const relation of links) {
        const req = requestFor(relation.target);
        const link = node("a", undefined, relation.label + ": " + titleText(relation.target));
        link.prepend(runIcon(relation.target));
        link.href = resourceHref(req);
        link.title = sourceLabel(relation.target);
        link.addEventListener("click", event => {
            if (event.button !== 0 || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey)
                return;
            event.preventDefault();
            void navigate(req, { push: true, focus: true });
        });
        const item = node("li");
        item.append(link);
        items.append(item);
    }
    const explanation = links.some(link => link.external) ? [node("p", "ui-muted", "External measurements are linked from stored records. A review link does not establish which implementation ran.")] : [];
    relationships.replaceChildren(heading, ...explanation, items);
}
function linkedRecord(data) {
    if (data.scope.source === "record")
        return undefined;
    // A candidate only becomes clickable when the independent record listing
    // verifies the same profile and ID. Do not link by names or inferred families.
    const active = findSelected();
    const profile = active ? entryProfile(active) : "";
    if (!profile || sources.get("record")?.error)
        return undefined;
    for (const candidate of data.record_links || []) {
        if (candidate.source !== "record" || candidate.profile !== profile)
            continue;
        const record = library.entries.find(row => sameScope(row.scope, candidate) && row.scope.id === candidate.id && !row.row.legacy.read_only);
        if (record)
            return record;
    }
    return undefined;
}
function renderManagement(data) {
    const record = el("ui-record-tools");
    const own = data.scope.source === "record";
    record.hidden = !own && !linkedRecord(data);
    record.textContent = own ? "Record tools" : "Inspect record";
    el("ui-ask").hidden = data.scope.source !== "archive" || !data.original_evidence_available;
}
function renderCurrent(data, req, stale) {
    const entry = findSelected();
    heading.textContent = entry ? titleText(entry) : data.presentation.title;
    if (entry)
        heading.prepend(runIcon(entry));
    renderMetadata(data, req);
    renderNotices(data, stale);
    el("ui-tabs").hidden = false;
    selectedView(req.view);
    renderSelection(data, req);
    setToolVisibility(true);
    el("ui-original").disabled = !data.original_evidence_available;
    const canStage = data.original_evidence_available && data.selection.kind !== "record_sections" && data.selection.loop !== null && data.selection.step !== null;
    el("ui-changes").disabled = !canStage;
    el("ui-state").disabled = !canStage;
    renderManagement(data);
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
function renderNotices(data, stale) {
    const messages = [];
    if (currentNavigationNotice)
        messages.push(node("p", "ui-alert", currentNavigationNotice));
    if (stale)
        messages.push(node("p", "ui-alert", stale));
    if (data.native_attempted && data.fallback)
        messages.push(node("p", "ui-alert", "Native presentation was unavailable. Showing normalized original evidence."));
    if (data.presentation.state !== "ready" && typeof data.presentation.state_reason === "string" && data.presentation.state_reason)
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
}
async function navigate(request, options = {}) {
    const background = options.background === true && requestMatches(currentRequest, request) && !!response;
    if (background && dialog.open)
        return;
    if (!background && tools.hasPendingWrite()) {
        tools.warnPendingNavigation();
        return;
    }
    if (!background) {
        const selectionChanged = !currentRequest || !sameScope(currentRequest.scope, request.scope) || currentRequest.loop !== request.loop || currentRequest.step !== request.step;
        // The implicit initial run selection must not close globally opened
        // System tools while the independent listing finishes. All deliberate
        // resource navigation still invalidates and closes resource dialogs.
        if (!(options.showBrowse && !currentRequest && dialog.open))
            tools.close();
        response = undefined;
        oldPane = options.pane;
        currentNavigationNotice = options.push ? "" : currentNavigationNotice;
        currentRequest = request;
        didInitialSelection = true;
        pendingRoute = undefined;
        staleDetailNotice = "";
        if (selectionChanged) {
            revealSelected = !options.showBrowse;
            selectedRevealed = false;
        }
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
            if (staleDetailNotice) {
                staleDetailNotice = "";
                renderNotices(response);
            }
            return;
        }
        staleDetailNotice = "";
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
        if (options.stageEvidence)
            void tools.openOriginal({ request: canonical, response: data }, "stage");
        if (options.pane === "changes" || options.pane === "state")
            tools.openOriginal({ request: canonical, response: data }, options.pane);
        else if (options.openRecord && canonical.scope.source === "record")
            void tools.openRecord({ request: canonical, response: data });
    }
    catch (error) {
        if (epoch !== detailEpoch || controller.signal.aborted || closed || !requestMatches(currentRequest, request))
            return;
        if (background && response && currentRequest) {
            staleDetailNotice = "Live evidence could not refresh. Showing the last known presentation. " + errorMessage(error);
            renderNotices(response, staleDetailNotice);
            return;
        }
        heading.textContent = findSelected() ? titleText(findSelected()) : "Run unavailable";
        notices.replaceChildren(node("p", "ui-alert", errorMessage(error)));
        content.replaceChildren(node("p", "ui-empty", "This resource could not be loaded. Other sources remain available."), button("Retry selected run", () => void navigate(request, { replace: true, focus: false, ...(options.pane ? { pane: options.pane } : {}) })));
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
        await Promise.allSettled([...LIST_SOURCES.map(s => loadSource(s, false, true)), ...(detail ? [navigate(detail, { background: !!response, focus: false, ...(!response && oldPane ? { pane: oldPane } : {}) })] : [])]);
    }
    finally {
        fullRefresh = false;
        sourceNotices();
    }
}
function routeChanged() {
    if (location.hash === lastHash)
        return;
    if (tools.hasPendingWrite()) {
        // Back/forward cannot silently discard an in-flight mutation. Restore
        // the exact active scope without aborting the request or replacing its editor.
        history.pushState(null, "", location.pathname + location.search + lastHash);
        tools.warnPendingNavigation();
        return;
    }
    lastHash = location.hash;
    const target = parseHash(lastHash);
    tools.close();
    detailController?.abort();
    detailEpoch++;
    currentRequest = undefined;
    response = undefined;
    oldPane = undefined;
    currentNavigationNotice = "";
    staleDetailNotice = "";
    pendingRoute = undefined;
    if (target.invalid) {
        didInitialSelection = true;
        emptyWorkspace("Invalid link", target.invalid);
        return;
    }
    if (target.request) {
        void navigate(target.request, { focus: true, ...(target.legacyPane ? { pane: target.legacyPane } : {}) });
        return;
    }
    if (target.legacyId) {
        pendingRoute = target;
        emptyWorkspace("Locating linked run…", "Waiting for the run sources.");
        considerInitial();
        return;
    }
    pendingRoute = undefined;
    didInitialSelection = true;
    emptyWorkspace("Select a run", "Choose a run from the library.");
    setBrowsing(true, true);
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
document.querySelector("a.ui-skip")?.addEventListener("click", event => {
    event.preventDefault();
    if (currentRequest)
        setBrowsing(false);
    main.tabIndex = -1;
    main.focus();
});
const disclosure = document.getElementById("ui-tools-disclosure");
if (disclosure)
    disclosure.open = matchMedia("(min-width: 901px)").matches;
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
el("ui-record-tools").addEventListener("click", () => {
    const ctx = currentContext();
    if (!ctx)
        return;
    if (ctx.request.scope.source === "record") {
        void tools.openRecord(ctx);
        return;
    }
    const linked = linkedRecord(ctx.response);
    if (linked)
        void navigate(requestFor(linked), { push: true, focus: true, openRecord: true });
});
el("ui-ask").addEventListener("click", () => {
    const ctx = currentContext();
    if (ctx && ctx.request.scope.source === "archive")
        void tools.openAsk(ctx);
});
const system = el("ui-system");
system.disabled = false;
system.addEventListener("click", () => void tools.openSystem());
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
window.addEventListener("beforeunload", event => {
    if (tools.hasPendingWrite()) {
        event.preventDefault();
        event.returnValue = "";
    }
});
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
    showInterruptedWrite();
    pollTimer = window.setInterval(() => void poll(), 15_000);
    void refreshAll();
} });
async function start() {
    showInterruptedWrite();
    const target = parseHash(location.hash);
    // Mark each source pending BEFORE any can complete.
    for (const state of sources.values())
        state.loading = true;
    if (target.invalid) {
        didInitialSelection = true;
        emptyWorkspace("Invalid link", target.invalid);
    }
    else if (target.request)
        void navigate(target.request, { focus: false, ...(target.legacyPane ? { pane: target.legacyPane } : {}) });
    else if (target.legacyId)
        pendingRoute = target;
    await Promise.allSettled(LIST_SOURCES.map(s => loadSource(s, false)));
    considerInitial();
}
void start();
