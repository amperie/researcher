/** Pure deterministic composition of an already server-validated declaration.
 *
 * Defensive catalog/identity/shape checks also protect the renderer from
 * stale or incompatible host responses. Scientific invariants, payload
 * limits and scope binding remain authoritative on the server.
 */
import { COMPONENT_CATALOG } from "../contracts/generated.js";
const obj = (v) => v !== null && typeof v === "object" && !Array.isArray(v);
const id = (v) => typeof v === "string" && v.length <= 160 && /^(?!\.{1,2}$)[A-Za-z0-9_.:~-]+$/.test(v) && !/[^A-Za-z0-9_.:~-]/.test(v);
const text = (v) => typeof v === "string" && v.trim().length > 0;
const finite = (v) => typeof v === "number" && Number.isFinite(v) && Math.abs(v) <= Number.MAX_SAFE_INTEGER;
const numeric = (v) => v === null || finite(v);
const array = (v, cap = 200) => Array.isArray(v) && v.length <= cap;
const has = (values, value) => typeof value === "string" && values.includes(value);
const priority = ["primary", "context", "advanced", "diagnostic"];
// Application-defined reading order within each priority, independent of
// provider ordering or array position. Stable section IDs resolve ties.
const reading = ["monitor_health", "resolve_intervention", "understand_objective",
    "compare_outcomes", "understand_finding", "evaluate_hypothesis", "compare_trials",
    "observe_trend", "understand_decision", "monitor_progress", "track_workflow",
    "inspect_evidence", "inspect_artifacts", "browse_resources",
    "explore_relationships", "explore_matrix", "configure", "inspect_diagnostics"];
const compareId = (a, b) => a < b ? -1 : a > b ? 1 : 0;
const modelCatalog = new Map(COMPONENT_CATALOG.components.map(c => [String(c.model), c]));
const intentCatalog = new Map(COMPONENT_CATALOG.components.map(c => [String(c.intent), c]));
const actionCatalog = new Map(COMPONENT_CATALOG.actions.map(c => [String(c.kind), c]));
function duplicateIds(list, key) {
    const seen = new Set(), duplicates = new Set();
    for (const entry of list) {
        if (!obj(entry) || !id(entry[key]))
            continue;
        const k = entry[key];
        if (seen.has(k))
            duplicates.add(k);
        seen.add(k);
    }
    return duplicates;
}
function validFormat(v) {
    return obj(v) && has(["count", "integer", "decimal", "fraction", "percent"], v.kind)
        && (v.precision === undefined || (Number.isInteger(v.precision) && finite(v.precision) && v.precision >= 0 && v.precision <= 12));
}
function validComparison(v) {
    return obj(v) && has(["comparable", "unknown", "incomparable"], v.status)
        && (v.status === "comparable" ? text(v.scope) && id(v.protocol_id) : text(v.reason));
}
function validObjective(v, format, denominator) {
    if (!obj(v) || !has(["maximize", "minimize", "unknown", "target"], v.kind))
        return false;
    if (v.kind !== "target")
        return v.target === undefined && v.target_range === undefined;
    if (Object.hasOwn(v, "target") === Object.hasOwn(v, "target_range"))
        return false;
    if (finite(v.target))
        return validMeasurement(v.target, format, denominator);
    return obj(v.target_range) && finite(v.target_range.min) && finite(v.target_range.max)
        && v.target_range.min <= v.target_range.max
        && validMeasurement(v.target_range.min, format, denominator)
        && validMeasurement(v.target_range.max, format, denominator);
}
function validMeasurement(value, format, denominator) {
    if (!numeric(value) || !validFormat(format))
        return false;
    const f = format;
    if (denominator !== undefined && (f.kind !== "count" || !finite(denominator)
        || !Number.isInteger(denominator) || denominator <= 0))
        return false;
    if (value === null)
        return true;
    const n = value;
    if (f.kind === "fraction")
        return n >= 0 && n <= 1 && denominator === undefined;
    if (f.kind === "count")
        return Number.isInteger(n) && n >= 0
            && (denominator === undefined || (finite(denominator) && Number.isInteger(denominator) && denominator > 0 && n <= denominator));
    if (f.kind === "integer")
        return Number.isInteger(n) && denominator === undefined;
    return denominator === undefined;
}
function validItem(v, resource) {
    if (!obj(v) || !id(v.ref) || !text(v.label) || !id(v.kind))
        return false;
    if (resource)
        return has(COMPONENT_CATALOG.resource_kinds, v.kind);
    return v.handle === undefined || (typeof v.handle === "string" && v.handle.length <= 256
        && /^(?!\.{1,2}$)[A-Za-z0-9_.-]+$/.test(v.handle) && !/[^A-Za-z0-9_.-]/.test(v.handle));
}
function objects(v, predicate, cap = 200) {
    return array(v, cap) && v.every(e => obj(e) && predicate(e));
}
function validBasicModel(m) {
    if (!id(m.id) || typeof m.type !== "string")
        return false;
    if (m.evidence_refs !== undefined && (!array(m.evidence_refs, 40) || !m.evidence_refs.every(id)))
        return false;
    const contract = modelCatalog.get(m.type);
    if (!contract || !contract.required.every(k => Object.hasOwn(m, k)))
        return false;
    switch (m.type) {
        case "objective": return text(m.text);
        case "finding":
        case "hypothesis":
            return text(m.text) && has(["proposed", "observed", "supported", "contradicted", "inconclusive", "verified", "unknown"], m.status)
                && (!has(["supported", "contradicted", "verified"], m.status) || (Array.isArray(m.evidence_refs) && m.evidence_refs.length > 0));
        case "decision": return text(m.text) && has(["proposed", "recorded", "approved", "rejected", "executed", "unknown"], m.status)
            && (m.status !== "executed" || (Array.isArray(m.evidence_refs) && m.evidence_refs.length > 0));
        case "status": return text(m.label) && text(m.status);
        case "progress": return text(m.status) && (m.completed === undefined
            ? m.total === undefined && text(m.reason)
            : finite(m.completed) && finite(m.total) && Number.isInteger(m.completed) && Number.isInteger(m.total)
                && m.completed >= 0 && m.total > 0 && m.completed <= m.total && (m.status !== "completed" || m.completed === m.total));
        case "intervention": return text(m.text) && text(m.status) && (m.action_refs === undefined || (array(m.action_refs, 40) && m.action_refs.every(id)));
        case "metric_comparison":
            return text(m.label) && id(m.metric_id) && (m.unit === null || text(m.unit)) &&
                validMeasurement(m.value, m.format, m.denominator) && validObjective(m.objective, m.format, m.denominator) &&
                validComparison(m.comparison) && (m.value !== null || text(m.missing_reason)) &&
                (m.baseline === undefined || (obj(m.baseline) && text(m.baseline.label) &&
                    validMeasurement(m.baseline.value, m.format, m.denominator))) &&
                (!(obj(m.comparison) && m.comparison.status === "comparable") ||
                    (finite(m.value) && obj(m.baseline) && finite(m.baseline.value) && text(m.unit)));
        case "comparison_table": {
            if (!validComparison(m.comparison) || !objects(m.columns, c => id(c.id) && text(c.label)
                && validFormat(c.format) && validObjective(c.objective, c.format, c.denominator), 30) || !array(m.columns, 30)
                || duplicateIds(m.columns, "id").size)
                return false;
            const cols = new Map(m.columns.filter(obj).map(c => [c.id, c]));
            return objects(m.rows, r => id(r.id) && text(r.label) && array(r.values, 30)
                && r.values.length === cols.size && duplicateIds(r.values, "column_id").size === 0
                && r.values.every(v => obj(v) && id(v.column_id) && cols.has(v.column_id)
                    && validMeasurement(v.value, cols.get(v.column_id)?.format, cols.get(v.column_id)?.denominator)));
        }
        case "series":
            return text(m.label) && obj(m.axis) && text(m.axis.label) && has(["numeric", "time", "ordinal", "category"], m.axis.kind)
                && validFormat(m.format) && validComparison(m.comparison)
                && objects(m.series, s => id(s.id) && text(s.label) && objects(s.points, p => (typeof p.x === "string" || finite(p.x)) && validMeasurement(p.value, m.format, m.denominator)), 24);
        case "graph": {
            if (!objects(m.nodes, n => id(n.id) && text(n.label)) || !array(m.nodes) || duplicateIds(m.nodes, "id").size)
                return false;
            const ids = new Set(m.nodes.filter(obj).map(n => n.id));
            return objects(m.edges, e => id(e.id) && text(e.label) && ids.has(e.source) && ids.has(e.target), 400);
        }
        case "matrix":
            return objects(m.rows, r => id(r.id) && text(r.label)) && objects(m.columns, c => id(c.id) && text(c.label), 30)
                && array(m.rows) && array(m.columns, 30) && array(m.values)
                && m.rows.length === m.values.length && m.values.every(r => array(r, 30) && r.length === m.columns.length && r.every(numeric));
        case "timeline": return objects(m.events, e => id(e.id) && text(e.label) && text(e.status) && typeof e.observed === "boolean");
        case "resource_list": return array(m.items) && m.items.every(v => validItem(v, true));
        case "artifact_list":
        case "evidence_list": return array(m.items) && m.items.every(v => validItem(v, false));
        case "form": return id(m.action_ref) && objects(m.fields, f => id(f.id) && text(f.label) && has(["text", "textarea", "integer", "number", "boolean", "select", "json"], f.kind), 50)
            && array(m.fields, 50) && m.fields.length > 0 && duplicateIds(m.fields, "id").size === 0;
        case "diagnostics": return objects(m.items, i => text(i.label) && (Object.hasOwn(i, "value") !== id(i.ref)));
        default: return false;
    }
}
function collectRefs(m) {
    const refs = [];
    if ("evidence_refs" in m && Array.isArray(m.evidence_refs))
        refs.push(...m.evidence_refs);
    if (m.type === "comparison_table") {
        for (const row of m.rows) {
            if (Array.isArray(row.evidence_refs))
                refs.push(...row.evidence_refs);
            for (const c of row.values)
                if (Array.isArray(c.evidence_refs))
                    refs.push(...c.evidence_refs);
        }
    }
    if (m.type === "series")
        for (const s of m.series)
            for (const p of s.points)
                if (Array.isArray(p.evidence_refs))
                    refs.push(...p.evidence_refs);
    if (m.type === "graph")
        for (const v of [...m.nodes, ...m.edges])
            if (Array.isArray(v.evidence_refs))
                refs.push(...v.evidence_refs);
    return refs;
}
/** Only the validated, rendered models or validated actions may surface an
 * evidence handle. The server still rechecks authorization and revision. */
export function reachableEvidence(plan, ref) {
    if (plan.fallback)
        return undefined;
    const declared = plan.items.get(ref);
    if (declared?.type !== "evidence")
        return undefined;
    for (const { model } of plan.sections) {
        if (collectRefs(model).includes(ref))
            return declared.item;
        if ((model.type === "evidence_list" || model.type === "artifact_list") && model.items.some(item => item.ref === ref))
            return declared.item;
        if (model.type === "timeline" && model.events.some(item => item.ref === ref))
            return declared.item;
        if (model.type === "diagnostics" && model.items.some(item => item.ref === ref))
            return declared.item;
    }
    for (const action of plan.actions.values())
        if (["open_artifact", "download_artifact", "open_resource", "open_record"].includes(action.kind) &&
            action.availability === "available" && action.target_ref === ref)
            return declared.item;
    return undefined;
}
export function compilePlan(input) {
    const issues = [];
    const models = new Map(), actions = new Map();
    let items = new Map();
    const sections = [];
    const result = (fallback) => ({ fallback, issues, sections, items, actions });
    if (!obj(input) || input.api !== COMPONENT_CATALOG.api || !obj(input.resource)
        || !id(input.resource.id) || !id(input.resource.revision) || !has(COMPONENT_CATALOG.resource_kinds, input.resource.kind)
        || !has(COMPONENT_CATALOG.views, input.view) || !text(input.title) || !has(COMPONENT_CATALOG.states, input.state)
        || (input.state !== "ready" ? !text(input.state_reason) : input.state_reason !== undefined && !text(input.state_reason))
        || !array(input.models, COMPONENT_CATALOG.limits.models) || !array(input.sections, COMPONENT_CATALOG.limits.sections)
        || !array(input.actions, COMPONENT_CATALOG.limits.actions)) {
        issues.push({ id: null, reason: "Presentation is unavailable or uses an unsupported declaration. Open original evidence." });
        return result(true);
    }
    const ambiguous = duplicateIds(input.models, "id");
    for (const model of input.models) {
        if (!obj(model) || !validBasicModel(model) || ambiguous.has(model.id)) {
            issues.push({ id: obj(model) && id(model.id) ? model.id : null, reason: "Unsupported or invalid semantic model." });
            continue;
        }
        models.set(model.id, model);
    }
    // Never pick an arbitrary first/last declaration for an ambiguous ref.
    const allRefs = new Map(), ownedItems = new Map();
    for (const m of input.models) {
        if (!obj(m) || !id(m.id) || !has(["artifact_list", "evidence_list", "resource_list"], m.type) || !array(m.items))
            continue;
        for (const item of m.items)
            if (obj(item) && id(item.ref)) {
                const owners = allRefs.get(item.ref) ?? [];
                owners.push(m.id);
                allRefs.set(item.ref, owners);
            }
    }
    const conflict = new Set([...allRefs.values()].filter(owners => owners.length > 1).flat());
    for (const mid of conflict) {
        models.delete(mid);
        issues.push({ id: mid, reason: "Ambiguous item reference; declaration omitted." });
    }
    for (const m of models.values()) {
        if (m.type === "resource_list")
            ownedItems.set(m.id, m.items.map(item => ({ type: "resource", item: item })));
        if (m.type === "evidence_list" || m.type === "artifact_list")
            ownedItems.set(m.id, m.items.map(item => ({ type: "evidence", item: item })));
    }
    const resetItems = () => {
        items = new Map();
        for (const [mid, list] of ownedItems)
            if (models.has(mid))
                for (const item of list)
                    items.set(item.item.ref, item);
    };
    resetItems();
    const actionDuplicates = duplicateIds(input.actions, "id");
    for (const a of input.actions) {
        const definition = obj(a) && typeof a.kind === "string" ? actionCatalog.get(a.kind) : undefined;
        if (!definition || !obj(a) || !id(a.id) || actionDuplicates.has(a.id) || !text(a.label)
            || a.resource_ref !== input.resource.id || !has(["available", "disabled"], a.availability)
            || (a.availability === "disabled" ? !text(a.disabled_reason) : a.disabled_reason !== undefined)
            || (definition.confirmation_required && a.confirmation !== true)) {
            issues.push({ id: obj(a) && id(a.id) ? a.id : null, reason: "Unsupported or unscoped action." });
            continue;
        }
        if (definition.target_required) {
            const target = id(a.target_ref) ? items.get(a.target_ref) : undefined;
            if (!target || (a.kind === "open_resource" ? target.type !== "resource" : target.type !== "evidence")) {
                issues.push({ id: a.id, reason: "Action target unavailable." });
                continue;
            }
        }
        else if (a.target_ref !== undefined) {
            issues.push({ id: a.id, reason: "Unsupported action target." });
            continue;
        }
        if (definition.input_required) {
            const target = id(a.input_ref) ? models.get(a.input_ref) : undefined;
            if (!target || target.type !== "form" || target.action_ref !== a.id) {
                issues.push({ id: a.id, reason: "Action form unavailable." });
                continue;
            }
        }
        else if (a.input_ref !== undefined) {
            issues.push({ id: a.id, reason: "Unsupported action input." });
            continue;
        }
        actions.set(a.id, a);
    }
    for (const m of [...models.values()]) {
        const refs = collectRefs(m);
        const bad = refs.some(ref => !id(ref) || items.get(ref)?.type !== "evidence")
            || (m.type === "timeline" && m.events.some(e => e.ref !== undefined && !items.has(e.ref)))
            || (m.type === "diagnostics" && m.items.some(i => i.ref !== undefined && !items.has(i.ref)))
            || (m.type === "intervention" && m.action_refs?.some(ref => !actions.has(ref)))
            || (m.type === "form" && actions.get(m.action_ref)?.input_ref !== m.id);
        if (bad) {
            models.delete(m.id);
            issues.push({ id: m.id, reason: "Referenced evidence or action is unavailable." });
        }
    }
    resetItems();
    const sectionDuplicates = duplicateIds(input.sections, "id");
    for (const section of input.sections) {
        if (!obj(section) || !id(section.id) || sectionDuplicates.has(section.id) || !id(section.model_ref)
            || !has(priority, section.priority) || !has(COMPONENT_CATALOG.disclosures, section.disclosure)
            || (section.priority === "primary" && section.disclosure !== "default")
            || (section.options !== undefined && (!obj(section.options) || Object.keys(section.options).some(k => k !== "mode")))) {
            issues.push({ id: obj(section) && id(section.id) ? section.id : null, reason: "Invalid section declaration." });
            continue;
        }
        const contract = typeof section.intent === "string" ? intentCatalog.get(section.intent) : undefined;
        const model = models.get(section.model_ref);
        const mode = obj(section.options) ? section.options.mode ?? "auto" : "auto";
        if (!contract || !model || model.type !== contract.model || !has(contract.modes, mode)) {
            issues.push({ id: section.id, reason: "Section type or display mode is unavailable." });
            continue;
        }
        if (model.type === "series" && mode === "line" && (model.comparison.status !== "comparable" || model.axis.kind === "category")) {
            issues.push({ id: section.id, reason: "An ordered comparable series is required for a line view." });
            continue;
        }
        const declared = section;
        // Application policy owns visibility of critical evidence limitations and
        // required interventions, even if provider metadata requests disclosure.
        // This is a layout override, not a change to the source status or model.
        const urgent = (model.type === "status" && ["failed", "blocked", "partial", "unavailable", "error", "stopped", "cancelled", "stale"].includes(model.status))
            || (model.type === "intervention" && model.status === "required");
        const effective = urgent ? { ...declared, priority: "primary", disclosure: "default" } : declared;
        sections.push({ section: effective, model });
    }
    sections.sort((a, b) => priority.indexOf(a.section.priority) - priority.indexOf(b.section.priority)
        || (a.section.disclosure === "default" ? 0 : 1) - (b.section.disclosure === "default" ? 0 : 1)
        || reading.indexOf(a.section.intent) - reading.indexOf(b.section.intent)
        || compareId(a.section.id, b.section.id));
    return result(!sections.length && (input.sections.length > 0 || input.state === "ready"));
}
