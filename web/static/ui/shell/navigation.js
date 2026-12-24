const SOURCES = new Set(["provider", "history", "journal", "execution", "archive", "record"]);
const VIEWS = new Set(["overview", "workflow", "evidence", "diagnostics"]);
function integer(value) {
    if (value === null || !/^\d+$/.test(value))
        return undefined;
    const n = Number(value);
    return Number.isSafeInteger(n) && n >= 0 && n <= 1_000_000 ? n : undefined;
}
export function parseHash(hash) {
    const params = new URLSearchParams(hash.replace(/^#/, ""));
    if (["source", "key", "namespace", "profile", "run", "view", "pane"].some(name => params.getAll(name).length > 1)) {
        return { view: "overview", invalid: "Invalid resource scope. The link contains ambiguous parameters." };
    }
    const rawView = params.get("view");
    const rawPane = params.get("pane");
    const legacyPane = rawView === "changes" || rawView === "state" || rawView === "files"
        ? rawView : rawPane === "changes" || rawPane === "state" || rawPane === "files" ? rawPane : undefined;
    const legacyRun = params.has("run") && !params.has("source");
    const view = legacyRun && rawView === "evidence" ? "overview" : VIEWS.has(rawView)
        ? rawView
        : legacyPane === "files" ? "evidence" : legacyPane ? "diagnostics" : "overview";
    const loop = integer(params.get("loop"));
    const step = integer(params.get("step"));
    if ((params.has("loop") && (loop === undefined || params.getAll("loop").length !== 1))
        || (params.has("step") && (step === undefined || params.getAll("step").length !== 1))) {
        return { view, invalid: "Invalid workflow selection: the loop and stage must be non-negative whole numbers." };
    }
    const target = { view, ...(loop === undefined ? {} : { loop }), ...(step === undefined ? {} : { step }), ...(legacyPane ? { legacyPane } : {}) };
    const source = params.get("source");
    const key = params.get("key");
    if (source && SOURCES.has(source) && key) {
        const namespace = params.get("namespace") || "";
        const profile = params.get("profile") || "";
        const legacyId = source === "provider" && namespace ? namespace + "~" + key
            : source === "record" ? `record-${profile}-${key}` : key;
        const scope = { source, namespace, key, profile, id: "", legacy_id: legacyId };
        target.request = { scope, view, ...(loop === undefined ? {} : { loop }), ...(step === undefined ? {} : { step }) };
    }
    else if (params.has("source")) {
        target.invalid = "Invalid resource scope. Choose an available run or use a valid scoped link.";
    }
    else {
        const legacyId = params.get("run");
        if (legacyId)
            target.legacyId = legacyId;
    }
    return target;
}
export function requestHash(request, legacyPane) {
    const { scope, view, loop, step } = request;
    const params = new URLSearchParams({
        source: scope.source, key: scope.key, view,
    });
    if (scope.namespace)
        params.set("namespace", scope.namespace);
    if (scope.profile)
        params.set("profile", scope.profile);
    if (loop !== undefined)
        params.set("loop", String(loop));
    if (step !== undefined)
        params.set("step", String(step));
    if (legacyPane)
        params.set("pane", legacyPane);
    return "#" + params.toString();
}
export function resourceHref(request) {
    return "/ui" + requestHash(request);
}
