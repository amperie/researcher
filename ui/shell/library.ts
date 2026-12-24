/** Pure library normalization, grouping and task-oriented filters. */
import type { ResourceRow, ResourceScope } from "../contracts/host.js";

export interface LibraryEntry {
  id: string;
  scope: ResourceScope;
  row: ResourceRow;
  parent?: string;
  loop?: number;
  step?: number;
}

export interface Relationship {
  target: LibraryEntry;
  label: string;
  external: boolean;
}
export interface Library {
  entries: LibraryEntry[];
  byId: Map<string, LibraryEntry>;
  groups: Map<string, LibraryEntry[]>;
  roots: LibraryEntry[];
  relationships: Map<string, Relationship[]>;
  rootsById: Map<string, string>;
  depths: Map<string, number>;
}

export interface Filters {
  search: string;
  source: string;
  status: string;
  profile: string;
  year: string;
  campaign: string;
  machine: string;
  multi: boolean;
  metric: string;
  min: number | undefined;
  max: number | undefined;
}

const LIVE = new Set(["running", "queued", "cancelling"]);
const ATTENTION = new Set(["failed", "blocked", "cancelled", "partial", "stopped", "unknown", "unavailable", "error"]);
const FINISHED = new Set(["succeeded", "completed", "reviewed", "failed", "cancelled", "stopped"]);

export function statusLabel(status: unknown): string {
  return typeof status === "string" && status.trim() ? status.replace(/[_-]/g, " ") : "Unknown";
}
export function isLive(status: string): boolean { return LIVE.has(status); }
export function isAttention(status: string): boolean { return ATTENTION.has(status); }

export function string(value: unknown): string { return typeof value === "string" ? value : ""; }

export function entryProfile(entry: LibraryEntry): string {
  return entry.scope.profile || string(entry.row.legacy.profile) || string(entry.row.legacy.profile_name);
}

export function sourceKey(entry: LibraryEntry): string {
  return entry.scope.source + (entry.scope.namespace ? ":" + entry.scope.namespace : "");
}

export function sourceLabel(entry: LibraryEntry): string {
  if (entry.scope.source === "provider") {
    return entry.scope.namespace ? `Provider ${Number(entry.scope.namespace.replace("provider", "")) + 1}` : "Primary provider";
  }
  return { history: "Workflow history", journal: "Journal", execution: "Execution queue",
    archive: "Saved history", record: "Saved record" }[entry.scope.source];
}

function byFreshness(a: LibraryEntry, b: LibraryEntry): number {
  const rank = (entry: LibraryEntry) => entry.row.status === "running" ? 2 : isLive(entry.row.status) ? 1 : 0;
  return rank(b) - rank(a)
    || (Date.parse(string(b.row.last)) || 0) - (Date.parse(string(a.row.last)) || 0)
    || a.id.localeCompare(b.id);
}

function scopeOf(row: ResourceRow): ResourceScope {
  return { source: row.source, namespace: row.namespace, key: row.key, profile: row.profile,
    id: row.id, legacy_id: row.legacy_id };
}

function index(value: unknown): number | undefined {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : undefined;
}

function dict(value: unknown): Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

function scalar(value: unknown): string {
  return typeof value === "string" || typeof value === "number" || typeof value === "boolean" ? String(value) : "";
}

function values(value: unknown): string[] {
  const items = Array.isArray(value) ? value : [value];
  return items.filter((v): v is string | number => typeof v === "string" || typeof v === "number").map(String).filter(Boolean);
}

/** Exact IDs and explicit, unique associations only. No title matching. */
export function buildLibrary(rows: ResourceRow[]): Library {
  const byId = new Map<string, LibraryEntry>();
  for (const row of rows) {
    if (!row || typeof row.id !== "string" || byId.has(row.id) || !row.legacy || typeof row.legacy !== "object") continue;
    const scope = scopeOf(row);
    const entry: LibraryEntry = { id: row.id, scope, row };
    if (row.parent) entry.parent = row.parent;
    byId.set(entry.id, entry);
    for (const trial of Array.isArray(row.trials) ? row.trials : []) {
      if (!trial || typeof trial.id !== "string" || byId.has(trial.id)) continue;
      const loop = index(trial.loop), step = index(trial.step);
      if (loop === undefined || step === undefined) continue;
      byId.set(trial.id, { id: trial.id, scope, row: trial, parent: entry.id, loop, step });
    }
  }
  const entries = [...byId.values()].sort(byFreshness);
  const localIndex = new Map<string, LibraryEntry[]>();
  const campaigns = new Map<string, LibraryEntry[]>();
  const relationships = new Map<string, Relationship[]>();
  const relationshipKeys = new Map<string, Set<string>>();
  const externalDestinations = new Map<string, LibraryEntry[]>();
  function relate(from: LibraryEntry, target: LibraryEntry, label: string, external=false) {
    if(from.id===target.id)return;
    const found=relationships.get(from.id)||[];
    const keys=relationshipKeys.get(from.id)??new Set<string>();
    const key=JSON.stringify([target.id,label]);
    if(!keys.has(key)){keys.add(key);found.push({target,label,external});}
    relationshipKeys.set(from.id,keys);
    relationships.set(from.id,found);
  }
  function append(map: Map<string, LibraryEntry[]>, key: string, entry: LibraryEntry) {
    const result = map.get(key) || [];
    result.push(entry);
    map.set(key, result);
  }
  function namespace(entry: LibraryEntry): string {
    // The old workspace links built-in campaign/job/journal scopes via explicit
    // campaign IDs; providers remain in their own namespace, including primary.
    return entry.scope.source === "provider" ? "provider:" + entry.scope.namespace
      : ["history", "journal", "execution"].includes(entry.scope.source) ? "local" : entry.scope.source;
  }
  for (const entry of entries) {
    append(localIndex, namespace(entry) + "\0" + entry.row.legacy_id, entry);
    if (entryProfile(entry) && ["Campaign", "Research"].includes(entry.row.kind)) {
      for (const id of new Set([...values(entry.row.legacy.campaign_ids), ...values(entry.row.legacy.campaign_id)])) {
        append(campaigns, namespace(entry) + "\0" + entryProfile(entry) + "\0" + id, entry);
      }
    }
  }
  function unique(map: Map<string, LibraryEntry[]>, key: string): LibraryEntry | undefined {
    const found = map.get(key);
    return found?.length === 1 ? found[0] : undefined;
  }
  // Legacy relationships are explicit IDs from stored listings. Resolve within
  // the declared origin; an explicit archive reference may cross to archive,
  // never to an unrelated provider with the same display ID.
  function scopedTarget(key: string, profile: string): LibraryEntry | undefined {
    const matches = (localIndex.get(key) || []).filter(target => entryProfile(target) === profile);
    return matches.length === 1 ? matches[0] : undefined;
  }
  const sameOrigin=(entry:LibraryEntry,id:string,profile=entryProfile(entry)) =>
    id ? scopedTarget(namespace(entry)+"\0"+id,profile) : undefined;
  // Do not infer a cross-profile archive link when the link omitted profile.
  // A declared explicit target profile may intentionally differ from origin.
  const archiveTarget=(id:string,profile:string) =>
    id && profile ? scopedTarget("archive\0"+id,profile) : undefined;
  for(const entry of entries){
    const raw=entry.row.legacy;
    const links=(Array.isArray(raw.links)?raw.links:[]).map(dict);
    for(const explicit of links){
      const label=string(explicit.label)||"Related run";
      const profile=string(explicit.profile)||entryProfile(entry);
      const target=sameOrigin(entry,string(explicit.id),profile);
      const archive=archiveTarget(string(explicit.archive),profile);
      if(target&&(!profile||entryProfile(target)===profile)){
        relate(entry,target,label);
        relate(target,entry,"Related run");
      }
      if(archive&&archive.id!==target?.id){
        relate(entry,archive,label+" archive");
        relate(archive,entry,"Related run");
      }
    }
    for(const external of (Array.isArray(raw.external)?raw.external:[]).map(dict)){
      const archive=string(external.archive),profile=string(external.profile)||entryProfile(entry);
      if(!archive)continue;
      const prefix=entry.scope.source==="provider"&&entry.scope.namespace?entry.scope.namespace+"~":"";
      const matchingLink=links.find(link=>string(link.archive)===archive);
      const candidates=[sameOrigin(entry,prefix+"history-"+archive,profile),
        archiveTarget(archive,profile),
        sameOrigin(entry,string(matchingLink?.id),profile)].filter((target):target is LibraryEntry=>
          !!target&&target.id!==entry.id&&(!profile||entryProfile(target)===profile));
      const target=candidates[0];
      if(!target)continue;
      const role=string(external.role);
      relate(entry,target,role==="review"?"Review campaign":"Campaign",true);
      relate(target,entry,role==="review"?"Reviewed external results":role==="diagnostic"?"External diagnostics":"External results",true);
      if(!(externalDestinations.get(entry.id)||[]).some(candidate=>candidate.id===target.id))append(externalDestinations,entry.id,target);
      const campaignId=string(external.campaign_id);
      if(campaignId&&entryProfile(entry)){
        const campaignKey=namespace(entry)+"\0"+entryProfile(entry)+"\0"+campaignId;
        const aliases=campaigns.get(campaignKey)||[];
        if(!aliases.some(candidate=>candidate.id===target.id))append(campaigns,campaignKey,target);
      }
    }
  }
  for (const entry of entries) {
    const declaredParent = entry.parent ? byId.get(entry.parent) : undefined;
    if (declaredParent && declaredParent.id !== entry.id && namespace(declaredParent) === namespace(entry)
        && (entry.loop !== undefined && entry.scope === declaredParent.scope || entryProfile(declaredParent) === entryProfile(entry))) {
      if (entry.loop === undefined && entry.row.kind === "Trial") {
        const parent = declaredParent;
        const loop = index(entry.row.legacy.loop), step = index(entry.row.legacy.step);
        if (parent && loop !== undefined && step !== undefined) {
          entry.scope = parent.scope; entry.loop = loop; entry.step = step;
        }
      }
      continue;
    }
    delete entry.parent;
    const old = entry.row.legacy;
    let parent: LibraryEntry | undefined;
    const parentLink = (Array.isArray(old.links) ? old.links : []).map(dict).find(l => l.label === "Parent campaign");
    const parentId = string(old.parent) || string(parentLink?.id);
    if (parentId) parent = sameOrigin(entry, parentId);
    // Exact archive trace and explicit saved-record family keys, never a
    // textual/metric match. Do not mix namespaces by display title.
    if (!parent && entry.scope.source === "archive") {
      const candidate = scopedTarget("local\0history-" + entry.scope.key,entryProfile(entry));
      if (candidate && entryProfile(candidate) === entryProfile(entry)) parent = candidate;
    }
    if (!parent) parent=unique(externalDestinations,entry.id);
    const campaignId=scalar(old.campaign_id);
    if (!parent && entryProfile(entry) && campaignId) {
      parent = unique(campaigns, namespace(entry) + "\0" + entryProfile(entry) + "\0" + campaignId);
    }
    if (!parent && entry.scope.source === "record" && typeof old.family_key === "string") {
      const candidate = scopedTarget("local\0history-" + old.family_key,entryProfile(entry)) || scopedTarget("archive\0" + old.family_key,entryProfile(entry));
      if (candidate && entryProfile(candidate) === entryProfile(entry)) parent = candidate;
    }
    if (parent && parent.id !== entry.id) entry.parent = parent.id;
  }
  // Resolve the functional parent graph in linear time, cutting a cycle at
  // its first visited member. Deep or malformed trees remain readable.
  const rootsById=new Map<string,string>(),depths=new Map<string,number>();
  for(const entry of entries){
    if(rootsById.has(entry.id))continue;
    const path:LibraryEntry[]=[],indices=new Map<string,number>();
    let current:LibraryEntry|undefined=entry;
    while(current&&!rootsById.has(current.id)&&!indices.has(current.id)){
      indices.set(current.id,path.length);path.push(current);
      current=current.parent?byId.get(current.parent):undefined;
    }
    if(current&&indices.has(current.id)){
      // Cut the last traversed edge; the retained chain remains acyclic.
      delete path[path.length-1]!.parent;
    }
    for(let i=path.length-1;i>=0;i--){
      const member=path[i]!, parent=member.parent?byId.get(member.parent):undefined;
      if(parent&&rootsById.has(parent.id)){
        rootsById.set(member.id,rootsById.get(parent.id)!);
        depths.set(member.id,(depths.get(parent.id)??0)+1);
      }else{
        delete member.parent;rootsById.set(member.id,member.id);depths.set(member.id,0);
      }
    }
  }
  const groups = new Map<string, LibraryEntry[]>();
  const roots = [];
  for (const entry of entries) {
    if (entry.parent) {
      append(groups, entry.parent, entry);
      const parent=byId.get(entry.parent);
      if(parent){
        relate(entry,parent,"Parent campaign");
        const measured=entry.scope.source==="execution"&&entry.row.status==="succeeded"&&entry.row.legacy.requestMode==="full";
        relate(parent,entry,measured?"External results":"Related run",measured);
      }
    }
    else roots.push(entry);
  }
  return { entries, byId, groups, roots, relationships, rootsById, depths };
}

export function rootId(entry: LibraryEntry, library: Library): string {
  return library.rootsById.get(entry.id)??entry.id;
}

export function campaignRoots(library: Library): LibraryEntry[] {
  return library.roots.filter(entry => library.groups.has(entry.id) || ["Campaign","Research"].includes(entry.row.kind));
}

export function recordMetric(entry: LibraryEntry): { name: string; value: number | undefined } {
  if (entry.scope.source !== "record") return { name: "", value: undefined };
  const raw = entry.row.legacy.primary_metric_value;
  return { name: string(entry.row.legacy.primary_metric_name), value: typeof raw === "number" && Number.isFinite(raw) ? raw : undefined };
}

export function years(entry: LibraryEntry): string[] {
  const saved = values(entry.row.legacy.years);
  return saved.length ? saved : /^\d{4}/.test(string(entry.row.last)) ? [entry.row.last.slice(0, 4)] : [];
}

export function matches(entry: LibraryEntry, filters: Filters, library: Library): boolean {
  if (filters.source && !(filters.source.startsWith("kind:")
    ? entry.row.kind === filters.source.slice(5) || (filters.source === "kind:Campaign" && library.groups.has(entry.id))
    : sourceKey(entry) === filters.source)) return false;
  if (filters.status === "attention" && !isAttention(entry.row.status)) return false;
  if (filters.status === "live" && !isLive(entry.row.status)) return false;
  if (filters.status === "recorded" && entry.row.status !== "recorded") return false;
  if (filters.status === "finished" && !FINISHED.has(entry.row.status)) return false;
  if (filters.profile && entryProfile(entry) !== filters.profile) return false;
  if (filters.year && !years(entry).includes(filters.year)) return false;
  if (filters.campaign && rootId(entry, library) !== filters.campaign) return false;
  if (filters.machine && (entry.row.kind !== "Execution" || entryProfile(entry) !== filters.machine)) return false;
  if (filters.multi && !(typeof entry.row.legacy.count === "number" && entry.row.legacy.count > 1)) return false;
  const metric = recordMetric(entry);
  if (filters.metric && metric.name !== filters.metric) return false;
  if (filters.min !== undefined && (metric.value === undefined || metric.value < filters.min)) return false;
  if (filters.max !== undefined && (metric.value === undefined || metric.value > filters.max)) return false;
  if (filters.search) {
    const raw = entry.row.legacy;
    const parent = entry.parent ? library.byId.get(entry.parent) : undefined;
    const text = [entry.row.title, entryProfile(entry), entry.row.legacy_id, raw.subtitle, raw.coverage,
      parent?.row.title, raw.experiment_id, ...Object.values(dict(raw.display_fields))]
      .map(x=>Array.isArray(x)?x.map(scalar).join(" "):scalar(x)).join(" ").toLowerCase();
    if (!text.includes(filters.search.toLowerCase())) return false;
  }
  return true;
}
