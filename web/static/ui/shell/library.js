const LIVE = new Set(["running", "queued", "cancelling"]);
const ATTENTION = new Set(["failed", "blocked", "cancelled", "partial", "stopped", "unknown", "unavailable", "error"]);
const FINISHED = new Set(["succeeded", "completed", "reviewed", "failed", "cancelled", "stopped"]);
export function statusLabel(status) {
    return typeof status === "string" && status.trim() ? status.replace(/[_-]/g, " ") : "Unknown";
}
export function isLive(status) { return LIVE.has(status); }
export function isAttention(status) { return ATTENTION.has(status); }
export function string(value) { return typeof value === "string" ? value : ""; }
export function entryProfile(entry) {
    return entry.scope.profile || string(entry.row.legacy.profile) || string(entry.row.legacy.profile_name);
}
export function sourceKey(entry) {
    return entry.scope.source + (entry.scope.namespace ? ":" + entry.scope.namespace : "");
}
export function sourceLabel(entry) {
    if (entry.scope.source === "provider") {
        return entry.scope.namespace ? `Provider ${Number(entry.scope.namespace.replace("provider", "")) + 1}` : "Primary provider";
    }
    return { history: "Workflow history", journal: "Journal", execution: "Execution queue",
        archive: "Saved history", record: "Saved record" }[entry.scope.source];
}
function byFreshness(a, b) {
    const rank = (entry) => entry.row.status === "running" ? 2 : isLive(entry.row.status) ? 1 : 0;
    return rank(b) - rank(a)
        || (Date.parse(string(b.row.last)) || 0) - (Date.parse(string(a.row.last)) || 0)
        || a.id.localeCompare(b.id);
}
function scopeOf(row) {
    return { source: row.source, namespace: row.namespace, key: row.key, profile: row.profile,
        id: row.id, legacy_id: row.legacy_id };
}
function index(value) {
    return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : undefined;
}
function dict(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value) ? value : {};
}
function values(value) {
    const items = Array.isArray(value) ? value : [value];
    return items.filter((v) => typeof v === "string" || typeof v === "number").map(String).filter(Boolean);
}
/** Exact IDs and explicit, unique associations only. No title matching. */
export function buildLibrary(rows) {
    const byId = new Map();
    for (const row of rows) {
        if (!row || typeof row.id !== "string" || byId.has(row.id) || !row.legacy || typeof row.legacy !== "object")
            continue;
        const scope = scopeOf(row);
        const entry = { id: row.id, scope, row };
        if (row.parent)
            entry.parent = row.parent;
        byId.set(entry.id, entry);
        for (const trial of Array.isArray(row.trials) ? row.trials : []) {
            if (!trial || typeof trial.id !== "string" || byId.has(trial.id))
                continue;
            const loop = index(trial.loop), step = index(trial.step);
            if (loop === undefined || step === undefined)
                continue;
            byId.set(trial.id, { id: trial.id, scope, row: trial, parent: entry.id, loop, step });
        }
    }
    const entries = [...byId.values()].sort(byFreshness);
    const localIndex = new Map();
    const campaigns = new Map();
    function append(map, key, entry) {
        const result = map.get(key) || [];
        result.push(entry);
        map.set(key, result);
    }
    function namespace(entry) {
        // The old workspace links built-in campaign/job/journal scopes via explicit
        // campaign IDs; providers remain in their own namespace, including primary.
        return entry.scope.source === "provider" ? "provider:" + entry.scope.namespace
            : ["history", "journal", "execution"].includes(entry.scope.source) ? "local" : entry.scope.source;
    }
    for (const entry of entries) {
        append(localIndex, namespace(entry) + "\0" + entry.row.legacy_id, entry);
        if (["Campaign", "Research"].includes(entry.row.kind)) {
            for (const id of new Set([...values(entry.row.legacy.campaign_ids), ...values(entry.row.legacy.campaign_id)])) {
                append(campaigns, namespace(entry) + "\0" + id, entry);
            }
        }
    }
    function unique(map, key) {
        const found = map.get(key);
        return found?.length === 1 ? found[0] : undefined;
    }
    for (const entry of entries) {
        if (entry.parent && byId.has(entry.parent) && entry.parent !== entry.id) {
            if (entry.loop === undefined && entry.row.kind === "Trial") {
                const parent = byId.get(entry.parent);
                const loop = index(entry.row.legacy.loop), step = index(entry.row.legacy.step);
                if (parent && loop !== undefined && step !== undefined) {
                    entry.scope = parent.scope;
                    entry.loop = loop;
                    entry.step = step;
                }
            }
            continue;
        }
        delete entry.parent;
        const old = entry.row.legacy;
        let parent;
        const parentLink = (Array.isArray(old.links) ? old.links : []).map(dict).find(l => l.label === "Parent campaign");
        const parentId = string(old.parent) || string(parentLink?.id);
        if (parentId)
            parent = unique(localIndex, namespace(entry) + "\0" + parentId);
        // Exact archive trace and explicit saved-record family keys, never a
        // textual/metric match. Do not mix namespaces by display title.
        if (!parent && entry.scope.source === "archive") {
            const candidate = unique(localIndex, "local\0history-" + entry.scope.key);
            if (candidate && entryProfile(candidate) === entryProfile(entry))
                parent = candidate;
        }
        if (!parent && old.campaign_id !== undefined) {
            parent = unique(campaigns, namespace(entry) + "\0" + String(old.campaign_id));
        }
        if (!parent && entry.scope.source === "record" && typeof old.family_key === "string") {
            const candidate = unique(localIndex, "local\0history-" + old.family_key) || unique(localIndex, "archive\0" + old.family_key);
            if (candidate && entryProfile(candidate) === entryProfile(entry))
                parent = candidate;
        }
        if (parent && parent.id !== entry.id)
            entry.parent = parent.id;
    }
    // Malformed link cycles must not remove otherwise readable resources.
    for (const entry of entries) {
        let next = entry.parent;
        const seen = new Set([entry.id]);
        while (next) {
            if (seen.has(next)) {
                delete entry.parent;
                break;
            }
            seen.add(next);
            next = byId.get(next)?.parent;
        }
    }
    const groups = new Map();
    const roots = [];
    for (const entry of entries) {
        if (entry.parent)
            append(groups, entry.parent, entry);
        else
            roots.push(entry);
    }
    return { entries, byId, groups, roots };
}
export function rootId(entry, library) {
    const seen = new Set();
    let current = entry;
    while (current.parent && !seen.has(current.parent)) {
        const parent = library.byId.get(current.parent);
        if (!parent)
            break;
        seen.add(current.id);
        current = parent;
    }
    return current.id;
}
export function campaignRoots(library) {
    return library.roots.filter(entry => library.groups.has(entry.id) || ["Campaign", "Research"].includes(entry.row.kind));
}
export function recordMetric(entry) {
    if (entry.scope.source !== "record")
        return { name: "", value: undefined };
    const raw = entry.row.legacy.primary_metric_value;
    return { name: string(entry.row.legacy.primary_metric_name), value: typeof raw === "number" && Number.isFinite(raw) ? raw : undefined };
}
export function years(entry) {
    const saved = values(entry.row.legacy.years);
    return saved.length ? saved : /^\d{4}/.test(string(entry.row.last)) ? [entry.row.last.slice(0, 4)] : [];
}
export function matches(entry, filters, library) {
    if (filters.source && !(filters.source.startsWith("kind:")
        ? entry.row.kind === filters.source.slice(5) || (filters.source === "kind:Campaign" && library.groups.has(entry.id))
        : sourceKey(entry) === filters.source))
        return false;
    if (filters.status === "attention" && !isAttention(entry.row.status))
        return false;
    if (filters.status === "live" && !isLive(entry.row.status))
        return false;
    if (filters.status === "recorded" && entry.row.status !== "recorded")
        return false;
    if (filters.status === "finished" && !FINISHED.has(entry.row.status))
        return false;
    if (filters.profile && entryProfile(entry) !== filters.profile)
        return false;
    if (filters.year && !years(entry).includes(filters.year))
        return false;
    if (filters.campaign && rootId(entry, library) !== filters.campaign)
        return false;
    if (filters.machine && (entry.row.kind !== "Execution" || entryProfile(entry) !== filters.machine))
        return false;
    if (filters.multi && !(typeof entry.row.legacy.count === "number" && entry.row.legacy.count > 1))
        return false;
    const metric = recordMetric(entry);
    if (filters.metric && metric.name !== filters.metric)
        return false;
    if (filters.min !== undefined && (metric.value === undefined || metric.value < filters.min))
        return false;
    if (filters.max !== undefined && (metric.value === undefined || metric.value > filters.max))
        return false;
    if (filters.search) {
        const raw = entry.row.legacy;
        const parent = entry.parent ? library.byId.get(entry.parent) : undefined;
        const text = [entry.row.title, entryProfile(entry), entry.row.legacy_id, raw.subtitle, raw.coverage,
            parent?.row.title, raw.experiment_id, ...Object.values(dict(raw.display_fields))]
            .map(x => x === null || x === undefined ? "" : String(x)).join(" ").toLowerCase();
        if (!text.includes(filters.search.toLowerCase()))
            return false;
    }
    return true;
}
