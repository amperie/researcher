/** Host-facing requests: fixed endpoints, scoped keys, explicit cancellation. */
import type {
  ListingSource, OriginalResponse, ResourceListing, ResourceRequest,
  ResourceResponse, ResourceRow, ResourceScope,
} from "../contracts/host.js";
import type { ArchiveAnswer, DeviceInventory, HandoffEdit, HandoffSaveResult, JsonMap, OrphanDeletion, OrphanScan, RecordBundle, SeedEdit, SeedSaveResult } from "../contracts/management.js";

const BASE = "/api/presentation/v1";
const TIMEOUT_MS = 90_000;

export class ApiError extends Error {
  constructor(public readonly status: number, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

type QueryValue = string | number | boolean | undefined;
export interface ListOptions {
  live?: boolean;
  refresh?: boolean;
  profile?: string;
  limit?: number;
  cursor?: string;
}

function queryURL(path: string, params: Record<string, QueryValue>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const q = search.toString();
  return q ? path + "?" + q : path;
}

function scopeParams(scope: ResourceScope): Record<string, QueryValue> {
  return { source: scope.source, namespace: scope.namespace, key: scope.key, profile: scope.profile };
}

function resourceParams(request: ResourceRequest): Record<string, QueryValue> {
  return { ...scopeParams(request.scope), view: request.view, loop: request.loop, step: request.step };
}

function object(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function sameScope(a: ResourceScope, b: ResourceScope): boolean {
  return a.source === b.source && a.namespace === b.namespace && a.key === b.key && a.profile === b.profile;
}

async function requestJSON(path: string, params: Record<string, QueryValue>, signal?: AbortSignal, post?: { body?: object }): Promise<unknown> {
  if (signal?.aborted) throw signal.reason ?? new DOMException("Request aborted", "AbortError");
  const controller = new AbortController();
  const externalAbort = () => controller.abort(signal?.reason ?? new DOMException("Request aborted", "AbortError"));
  signal?.addEventListener("abort", externalAbort, { once: true });
  const timeout = window.setTimeout(() => controller.abort(new DOMException("Source request timed out", "TimeoutError")), TIMEOUT_MS);
  try {
    const response = await fetch(queryURL(path, params), {
      method: post ? "POST" : "GET", signal: controller.signal, cache: "no-store",
      headers: { Accept: "application/json", ...(post?.body ? { "Content-Type": "application/json" } : {}) },
      ...(post?.body ? { body: JSON.stringify(post.body) } : {}),
    });
    let data: unknown;
    try {
      data = await response.json();
    } catch {
      if (controller.signal.aborted) throw controller.signal.reason;
      throw new ApiError(response.status, "The source returned an unreadable response.");
    }
    if (!response.ok) {
      const detail = object(data) && typeof data.detail === "string" ? data.detail.slice(0, 400) : "";
      throw new ApiError(response.status, detail || `Source request failed (${response.status}).`);
    }
    return data;
  } finally {
    clearTimeout(timeout);
    signal?.removeEventListener("abort", externalAbort);
  }
}

function scopeMatches(response: unknown, scope: ResourceScope): boolean {
  return object(response) && validPublicScope(response.scope)
    && sameScope(response.scope, scope)
    && (!scope.id || response.scope.id === scope.id);
}

function validPublicScope(value: unknown): value is ResourceScope {
  if(!object(value)||!["source","key","namespace","profile","id","legacy_id"].every(key=>typeof value[key]==="string")
    || !segment(value.key as string)||!/^scope-[a-f0-9]{64}$/.test(value.id as string))return false;
  const {source,namespace,profile,key,legacy_id}=value as unknown as ResourceScope;
  if(!["provider","history","journal","execution","archive","record"].includes(source))return false;
  if(source==="provider"){
    if(profile||(namespace&&!/^provider(?:0|[1-9][0-9]*)$/.test(namespace)))return false;
    return legacy_id===(namespace?namespace+"~"+key:key);
  }
  if(namespace||(source==="record"?!segment(profile):!!profile))return false;
  const prefix=source==="history"?"history-":source==="journal"?"journal-":source==="execution"?"job-":"";
  return key.startsWith(prefix)&&legacy_id===(source==="record"?`record-${profile}-${key}`:key);
}

function validResourceLink(value:unknown, request:ResourceRequest): value is ResourceResponse["links"][number]{
  if(!object(value)||typeof value.ref!=="string"||!value.ref||!validPublicScope(value.scope))return false;
  const target=value.scope;
  // An approved resource link is still bound to its own provider namespace,
  // record profile, or the exact stage of the selected non-provider resource.
  const current=request.scope;
  if(current.source!==target.source||current.namespace!==target.namespace||current.profile!==target.profile)return false;
  if(current.source!=="provider"&&current.source!=="record"&&!sameScope(current,target))return false;
  if(value.kind==="stage")return index(value.loop)&&index(value.step);
  return value.kind==="resource"&&value.loop===undefined&&value.step===undefined;
}

function semanticResourceId(scope:ResourceScope):string{
  return /^(?!\.{1,2}$)[A-Za-z0-9_.:~-]{1,160}$/.test(scope.key)?scope.key:scope.id;
}

function validListedRow(value: unknown, listing: ListingSource): value is ResourceRow {
  if (!object(value) || !object(value.legacy)
    || !["id","legacy_id","key","namespace","profile","title","status","kind","last"].every(key=>typeof value[key]==="string")
    || !value.id || !value.legacy_id || !segment(value.key as string)
    || (value.parent !== undefined && typeof value.parent !== "string")) return false;
  const allowed = listing === "workspace" ? ["provider","history","journal","execution"] : [listing];
  if (typeof value.source !== "string" || !allowed.includes(value.source)) return false;
  if (value.source === "provider") {
    if (value.profile || (value.namespace && !/^provider(?:0|[1-9][0-9]*)$/.test(value.namespace as string))) return false;
  } else if (value.namespace || (value.source === "record" ? !segment(value.profile as string) : !!value.profile)) return false;
  return true;
}

async function resources(source: ListingSource, options: ListOptions = {}, signal?: AbortSignal): Promise<ResourceListing> {
  const data = await requestJSON(BASE + "/resources", { source, ...options }, signal);
  if (!object(data) || !Array.isArray(data.runs) || !Array.isArray(data.alerts)) {
    throw new ApiError(422, "The source returned an invalid run list.");
  }
  // Quarantine malformed host rows rather than allowing one bad item to
  // break source merging, filters or navigation for independent healthy rows.
  // Reserve all valid root IDs before inspecting their child IDs so a
  // malformed/duplicated trial cannot displace a real root resource.
  const roots: ResourceRow[] = [], ids = new Set<string>();
  let invalidRows = 0, invalidTrials = 0;
  for (const row of data.runs) {
    if (!validListedRow(row,source) || ids.has(row.id) || row.loop !== undefined || row.step !== undefined) {
      invalidRows++; continue;
    }
    ids.add(row.id); roots.push(row);
  }
  const runs = roots.map(row=>{
    const trials: ResourceRow[] = [];
    if (row.trials !== undefined && !Array.isArray(row.trials)) invalidTrials++;
    for (const trial of (Array.isArray(row.trials) ? row.trials : [])) {
      if (!validListedRow(trial,source) || ids.has(trial.id) || !sameScope(trial,row)
        || trial.parent !== row.id || !index(trial.loop) || !index(trial.step)
        || trial.trials !== undefined) {
        invalidTrials++; continue;
      }
      ids.add(trial.id); trials.push(trial);
    }
    return {...row,trials};
  });
  const alerts = data.alerts.filter((value):value is string=>typeof value==="string");
  if(invalidRows || invalidTrials) alerts.push("The source returned malformed or duplicate run/trial entries; those entries were ignored.");
  return {runs, alerts, ...(typeof data.next_cursor==="string"||data.next_cursor===null ? {next_cursor:data.next_cursor} : {})};
}

async function resource(request: ResourceRequest, signal?: AbortSignal): Promise<ResourceResponse> {
  const data = await requestJSON(BASE + "/resource", resourceParams(request), signal);
  if (!object(data) || !scopeMatches(data, request.scope) || !validPublicScope(data.scope) || !object(data.presentation)
    || data.presentation.view !== request.view || typeof data.presentation.title!=="string"
    || !object(data.presentation.resource)||data.presentation.resource.id!==semanticResourceId(data.scope)
    || typeof data.revision !== "string" || !/^[a-f0-9]{64}$/.test(data.revision)
    || !validSelection(data.selection, request)
    || !["fallback","native_attempted","original_evidence_available"].every(key=>typeof data[key]==="boolean")
    || !Array.isArray(data.links) || !Array.isArray(data.issues) || !Array.isArray(data.unavailable_sections)) {
    throw new ApiError(422, "The presentation does not match the requested resource or view.");
  }
  // Optional metadata must never strand a healthy presentation. Ignore
  // malformed or ambiguous links (even if one competitor is well-formed)
  // and retain the original evidence and valid siblings.
  const counts=new Map<string,number>();
  for(const link of data.links)if(object(link)&&typeof link.ref==="string")counts.set(link.ref,(counts.get(link.ref)??0)+1);
  const links=data.links.filter(link=>validResourceLink(link,request)&&counts.get(link.ref)===1);
  const rawRecords=Array.isArray(data.record_links)?data.record_links:[];
  const record_links=rawRecords.filter(link=>validPublicScope(link)&&link.source==="record");
  const issues=data.issues.filter(issue=>object(issue)&&typeof issue.path==="string"&&typeof issue.message==="string");
  const unavailable_sections=data.unavailable_sections.filter(item=>object(item)&&(item.id===null||typeof item.id==="string")&&typeof item.reason==="string");
  const correctLegacy=typeof data.legacy_link==="string"&&data.legacy_link.startsWith("/#")&&
    new URLSearchParams(data.legacy_link.slice(2)).get("run")===data.scope.legacy_id;
  if(links.length!==data.links.length||record_links.length!==rawRecords.length||
    (data.record_links!==undefined&&!Array.isArray(data.record_links))||issues.length!==data.issues.length||
    unavailable_sections.length!==data.unavailable_sections.length||!correctLegacy){
    issues.push({path:"/",message:"Malformed or ambiguous host metadata was ignored; valid evidence remains available."});
  }
  return {...data,links,record_links,issues,unavailable_sections,legacy_link:correctLegacy?data.legacy_link:"/"} as unknown as ResourceResponse;

}

async function original(scope: ResourceScope, signal?: AbortSignal): Promise<OriginalResponse> {
  const data = await requestJSON(BASE + "/original", scopeParams(scope), signal);
  if (!object(data) || !scopeMatches(data, scope) || !object(data.detail)) {
    throw new ApiError(422, "The original evidence does not match the selected resource.");
  }
  return data as unknown as OriginalResponse;
}

async function artifact(request: ResourceRequest, revision: string, ref: string, signal?: AbortSignal): Promise<unknown> {
  return requestJSON(BASE + "/artifact", { ...resourceParams(request), revision, ref }, signal);
}

function index(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}
function validSelection(value: unknown, request: ResourceRequest): boolean {
  if (!object(value) || !Array.isArray(value.loops) || typeof value.explicit !== "boolean") return false;
  if (!value.loops.every(loop => object(loop) && typeof loop.title === "string" && Array.isArray(loop.steps)
    && loop.steps.every(step => object(step) && ["title", "status", "stage", "date"].every(k => typeof step[k] === "string")))) return false;
  if (request.loop !== undefined && value.loop !== request.loop) return false;
  if (request.step !== undefined && value.step !== request.step) return false;
  if (value.loop === null) return value.step === null && !value.loops.length;
  if (!index(value.loop) || value.loop >= value.loops.length) return false;
  const steps = value.loops[value.loop].steps;
  return value.step === null ? steps.length === 0 : index(value.step) && value.step < steps.length;
}
function segment(value: string): boolean {
  return typeof value === "string" && value.length > 0 && value.length <= 512 &&
    value !== "." && value !== ".." && !/[\/\\\x00-\x1f\x7f]/.test(value);
}
function recordPath(scope: ResourceScope): string {
  if (scope.source !== "record" || scope.namespace !== "" || !segment(scope.profile) || !segment(scope.key))
    throw new ApiError(422, "A saved record requires an exact profile and record key.");
  return "/api/runs/" + encodeURIComponent(scope.profile) + "/" + encodeURIComponent(scope.key);
}
function maps(value: unknown): value is JsonMap[] {
  return Array.isArray(value) && value.every(object);
}
function invalid(): never {
  throw new ApiError(422, "The existing service returned an invalid response.");
}
async function recordBundle(scope: ResourceScope, signal?: AbortSignal): Promise<RecordBundle> {
  const data = await requestJSON(recordPath(scope), {}, signal);
  if (!object(data) || data.profile_name !== scope.profile || !object(data.run) || !object(data.run.record)
    || data.run.record.record_id !== scope.key || !object(data.run.summary) || !object(data.backend)) return invalid();
  return data as unknown as RecordBundle;
}
function stringFields(value: JsonMap, keys: string[]): boolean {
  return keys.every(key => typeof value[key] === "string");
}
function snippets(value: unknown): boolean {
  return maps(value) && value.every(item => stringFields(item, ["title", "body"]) && typeof item.selected === "boolean");
}
function summaryFields(value: unknown, key: string, mode: "handoff" | "seed"): value is JsonMap {
  return object(value) && value.source_experiment_record_id === key
    && stringFields(value, ["record_id", "title", "copy_command", "prompt_preview", "updated_at"])
    && segment(value.record_id as string) && !!(value.copy_command as string).trim()
    && snippets(value.snippets)
    && (mode === "handoff"
      ? stringFields(value, ["launch_direction", "suggested_direction", "rationale", "user_notes"])
      : stringFields(value, ["research_direction", "planning_notes"])
        && object(value.proposal_template) && Object.keys(value.proposal_template).length > 0);
}
// The current saved result must be independently represented in the returned
// list. Compare structured values, not object member insertion order.
function equalJSON(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (Array.isArray(a) && Array.isArray(b)) return a.length === b.length && a.every((item, i) => equalJSON(item, b[i]));
  return object(a) && object(b) && Object.keys(a).length === Object.keys(b).length
    && Object.keys(a).every(key => Object.hasOwn(b, key) && equalJSON(a[key], b[key]));
}
function confirmedSave(result: unknown, list: unknown, editId: string, key: string, mode: "handoff" | "seed"): boolean {
  if (!summaryFields(result, key, mode) || !maps(list)
      || !list.every(item => summaryFields(item, key, mode))
      || (editId !== "" && result.record_id !== editId)) return false;
  if (new Set(list.map(item => item.record_id)).size !== list.length) return false;
  return list.some(item => item.record_id === result.record_id && equalJSON(item, result));
}
function validSeedDraft(value: unknown, scope: ResourceScope): boolean {
  return object(value) && value.source_experiment_record_id === scope.key && value.profile_name === scope.profile
    && value.record_id === "" && stringFields(value, ["title", "research_direction", "planning_notes", "prompt_preview"])
    && object(value.proposal_template) && snippets(value.snippets);
}
async function saveHandoff(scope: ResourceScope, edit: HandoffEdit, signal?: AbortSignal): Promise<HandoffSaveResult> {
  const data = await requestJSON(recordPath(scope) + "/handoffs", {}, signal, { body: edit });
  if (!object(data) || !confirmedSave(data.handoff, data.saved_handoffs, edit.record_id, scope.key, "handoff")) return invalid();
  return data as unknown as HandoffSaveResult;
}
async function saveSeed(scope: ResourceScope, edit: SeedEdit, signal?: AbortSignal): Promise<SeedSaveResult> {
  const data = await requestJSON(recordPath(scope) + "/proposal-seeds", {}, signal, { body: edit });
  if (!object(data) || !confirmedSave(data.proposal_seed, data.saved_proposal_seeds, edit.record_id, scope.key, "seed")
    || (Object.hasOwn(data, "draft") && !validSeedDraft(data.draft, scope))) return invalid();
  return data as unknown as SeedSaveResult;
}
async function askArchive(scope: ResourceScope, question: string, signal?: AbortSignal): Promise<ArchiveAnswer> {
  if (scope.source !== "archive" || scope.namespace !== "" || scope.profile !== "" || !segment(scope.key))
    throw new ApiError(422, "Ask is only available for the selected archive.");
  if (!question.trim() || question.length > 600) throw new ApiError(422, "Enter a question of 1–600 characters.");
  const data = await requestJSON("/runs/" + encodeURIComponent(scope.key) + "/ask", {}, signal, { body: { question } });
  if (!object(data) || typeof data.answer !== "string" || !Array.isArray(data.sources)
    || !data.sources.every(s => object(s) && index(s.loop) && index(s.step) && typeof s.title === "string")) return invalid();
  return data as unknown as ArchiveAnswer;
}
async function devices(signal?: AbortSignal): Promise<DeviceInventory> {
  const data = await requestJSON("/workspace/devices", {}, signal);
  if (!maps(data)) return invalid();
  return { devices: data };
}
async function diagnostics(signal?: AbortSignal): Promise<JsonMap> {
  const data = await requestJSON("/api/diagnostics", {}, signal);
  if (!object(data) || !maps(data.profiles)) return invalid();
  return data;
}
const orphanKeys = ["orphan_chroma_records", "orphan_neo4j_records", "orphan_artifact_metadata_records", "orphan_artifact_storage_objects"];
const deleteKeys = ["chroma_records", "neo4j_records", "artifact_metadata_records", "artifact_storage_objects"];
function validCounts(value: unknown, keys: string[]): boolean {
  return object(value) && keys.every(key => index(value[key]));
}
function validOrphanReport(data: unknown, mode: "scan" | "delete"): boolean {
  if (!object(data) || data.mode !== mode || !object(data.totals) || !validCounts(data.totals, orphanKeys)
    || !maps(data.profiles) || !data.profiles.length || !Array.isArray(data.errors)) return false;
  const profiles = data.profiles;
  if (!profiles.every(profile => typeof profile.profile_name === "string" && !!profile.profile_name.trim()
    && typeof profile.complete === "boolean" && Array.isArray(profile.errors)
    && (mode === "delete" || profile.complete === (profile.errors.length === 0))
    && (profile.complete === true || profile.errors.length > 0)
    && validCounts(profile.counts, orphanKeys)
    && (mode !== "delete" || validCounts(profile.deleted, deleteKeys)))) return false;
  if (new Set(profiles.map(p => p.profile_name)).size !== profiles.length) return false;
  const sum = (field: string, key: string) => profiles.reduce((total, p) => total + Number((p[field] as JsonMap)[key]), 0);
  const totals = data.totals;
  if (!orphanKeys.every(key => sum("counts", key) === totals[key])) return false;
  if (!equalJSON(data.errors, profiles.flatMap(profile => profile.errors as unknown[]))) return false;
  if (mode === "delete") {
    if (!object(data.deleted) || !validCounts(data.deleted, deleteKeys)) return false;
    const deleted = data.deleted;
    if (!deleteKeys.every(key => sum("deleted", key) === deleted[key])) return false;
    if (profiles.some(profile => profile.complete === false && deleteKeys.some(key => (profile.deleted as JsonMap)[key] !== 0))) return false;
  }
  return true;
}
async function scanOrphans(signal?: AbortSignal): Promise<OrphanScan> {
  const data = await requestJSON("/api/admin/orphans/scan", {}, signal, {});
  if (!validOrphanReport(data, "scan")) return invalid();
  return data as unknown as OrphanScan;
}
async function deleteOrphans(confirm: true, signal?: AbortSignal): Promise<OrphanDeletion> {
  if (confirm !== true) throw new ApiError(422, "Orphan deletion requires explicit confirmation.");
  const data = await requestJSON("/api/admin/orphans/delete", {}, signal, { body: { confirm } });
  if (!validOrphanReport(data, "delete")) return invalid();
  return data as unknown as OrphanDeletion;
}

export const api = { resources, resource, original, artifact, recordBundle, saveHandoff, saveSeed, askArchive, devices, diagnostics, scanOrphans, deleteOrphans };
