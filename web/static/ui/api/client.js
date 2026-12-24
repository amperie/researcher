const BASE = "/api/presentation/v1";
const TIMEOUT_MS = 90_000;
export class ApiError extends Error {
    status;
    constructor(status, message) {
        super(message);
        this.status = status;
        this.name = "ApiError";
    }
}
function queryURL(path, params) {
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(params)) {
        if (value !== undefined && value !== "")
            search.set(key, String(value));
    }
    const q = search.toString();
    return q ? path + "?" + q : path;
}
function scopeParams(scope) {
    return { source: scope.source, namespace: scope.namespace, key: scope.key, profile: scope.profile };
}
function resourceParams(request) {
    return { ...scopeParams(request.scope), view: request.view, loop: request.loop, step: request.step };
}
function object(value) {
    return typeof value === "object" && value !== null && !Array.isArray(value);
}
export function sameScope(a, b) {
    return a.source === b.source && a.namespace === b.namespace && a.key === b.key && a.profile === b.profile;
}
async function requestJSON(path, params, signal) {
    if (signal?.aborted)
        throw signal.reason ?? new DOMException("Request aborted", "AbortError");
    const controller = new AbortController();
    const externalAbort = () => controller.abort(signal?.reason ?? new DOMException("Request aborted", "AbortError"));
    signal?.addEventListener("abort", externalAbort, { once: true });
    const timeout = window.setTimeout(() => controller.abort(new DOMException("Source request timed out", "TimeoutError")), TIMEOUT_MS);
    try {
        const response = await fetch(queryURL(path, params), {
            method: "GET", signal: controller.signal, cache: "no-store",
            headers: { Accept: "application/json" },
        });
        let data;
        try {
            data = await response.json();
        }
        catch {
            if (controller.signal.aborted)
                throw controller.signal.reason;
            throw new ApiError(response.status, "The source returned an unreadable response.");
        }
        if (!response.ok) {
            const detail = object(data) && typeof data.detail === "string" ? data.detail.slice(0, 400) : "";
            throw new ApiError(response.status, detail || `Source request failed (${response.status}).`);
        }
        return data;
    }
    finally {
        clearTimeout(timeout);
        signal?.removeEventListener("abort", externalAbort);
    }
}
function scopeMatches(response, scope) {
    return object(response) && object(response.scope)
        && sameScope(response.scope, scope)
        && (!scope.id || response.scope.id === scope.id);
}
async function resources(source, options = {}, signal) {
    const data = await requestJSON(BASE + "/resources", { source, ...options }, signal);
    if (!object(data) || !Array.isArray(data.runs) || !Array.isArray(data.alerts)) {
        throw new ApiError(422, "The source returned an invalid run list.");
    }
    return data;
}
async function resource(request, signal) {
    const data = await requestJSON(BASE + "/resource", resourceParams(request), signal);
    if (!object(data) || !scopeMatches(data, request.scope) || !object(data.presentation)
        || data.presentation.view !== request.view || typeof data.revision !== "string" || !/^[a-f0-9]{64}$/.test(data.revision)
        || !object(data.selection) || !Array.isArray(data.selection.loops)
        || !Array.isArray(data.links) || !Array.isArray(data.issues) || !Array.isArray(data.unavailable_sections)) {
        throw new ApiError(422, "The presentation does not match the requested resource or view.");
    }
    return data;
}
async function original(scope, signal) {
    const data = await requestJSON(BASE + "/original", scopeParams(scope), signal);
    if (!object(data) || !scopeMatches(data, scope) || !object(data.detail)) {
        throw new ApiError(422, "The original evidence does not match the selected resource.");
    }
    return data;
}
async function artifact(request, revision, ref, signal) {
    return requestJSON(BASE + "/artifact", { ...resourceParams(request), revision, ref }, signal);
}
export const api = { resources, resource, original, artifact };
