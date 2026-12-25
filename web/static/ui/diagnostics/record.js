import { needsReader, readerPanel } from "../design-system/reader.js";
/** Saved record inspector backed by existing typed host operations. */
import { withIcon } from "../design-system/primitives.js";
import { el, button, note, object, jsonPanel } from "./evidence.js";
import { asString, asList, composer, copyText } from "./composers.js";
function text(value) {
    return value === undefined || value === null || value === "" ? "Not recorded"
        : typeof value === "string" ? value : JSON.stringify(value) ?? "Not recorded";
}
function fields(values) {
    const dl = el("dl", undefined, "ui-tool-fields");
    for (const [label, value] of values) {
        const body = el("dd");
        body.append(needsReader(value) ? readerPanel(value) : text(value));
        dl.append(el("dt", label), body);
    }
    return dl;
}
function externalLink(value, label) {
    if (typeof value !== "string")
        return null;
    try {
        const url = new URL(value);
        if (!["http:", "https:"].includes(url.protocol) || url.username || url.password)
            return null;
        const node = el("a", label);
        node.href = url.href;
        node.target = "_blank";
        node.rel = "noopener noreferrer";
        return node;
    }
    catch {
        return null;
    }
}
function disclosure(title, value) {
    const item = el("details", undefined, "ui-tool-change");
    item.append(el("summary", title), jsonPanel(value, title));
    return item;
}
function rowList(data, label, build) {
    const root = el("div");
    const rows = asList(data);
    if (!rows.length)
        root.append(note("No " + label + " recorded."));
    for (const [index, row] of rows.entries())
        root.append(build(row, index));
    return root;
}
function graphView(graph, title) {
    const root = el("section", undefined, "ui-tool-panel"), value = object(graph);
    root.append(el("h3", title));
    if (value.backend_enabled === false)
        root.append(note("Graph backend disabled."));
    if (value.error)
        root.append(note("Graph unavailable: " + text(value.error)));
    root.append(el("h4", "Relationships"));
    root.append(rowList(value.edges, "relationships", edge => {
        return el("p", [text(edge.source_key), text(edge.relation_type ?? edge.edge_type), text(edge.target_key)].join(" → "));
    }));
    root.append(el("h4", "Nodes"));
    root.append(rowList(value.nodes, "nodes", item => {
        return el("p", text(item.name ?? item.key ?? item.node_key) + " · " + text(item.entity_type ?? item.node_type));
    }));
    return root;
}
function summaryView(data) {
    const root = el("section", undefined, "ui-tool-panel");
    const run = data.run, summary = run.summary, record = run.record;
    root.append(el("h3", "Summary"), fields([
        ["Profile", data.profile_name], ["Record ID", record.record_id], ["Experiment ID", summary.experiment_id],
        ["Assessment", summary.assessment], ["Hypothesis supported", summary.hypothesis_supported],
        ["Primary metric", summary.primary_metric_name ? text(summary.primary_metric_name) + " = " + text(summary.primary_metric_value) : undefined],
        ["Created at", summary.created_at], ["MLflow run", summary.mlflow_run_id],
        ...Object.entries(object(summary.display_fields)),
    ]));
    const tracking = externalLink(summary.mlflow_ui_url, "Open MLflow run");
    if (tracking)
        root.append(tracking);
    for (const item of asList(run.text_panels)) {
        const details = el("details", undefined, "ui-tool-change");
        const title = asString(item.title, "Saved details"), preview = readerPanel(item.body);
        details.append(el("summary", title), preview);
        root.append(details);
    }
    const steps = asList(run.next_steps);
    if (steps.length) {
        root.append(el("h4", "Proposed next steps"));
        for (const item of steps) {
            const title = asString(item.title, "Proposed step");
            const card = el("article", undefined, "ui-tool-change");
            const status = el("p", "", "ui-tool-status");
            status.setAttribute("role", "status");
            card.append(el("h4", title), fields([
                ["Record ID", item.record_id], ["Priority", item.priority], ["Research direction", item.research_direction],
                ["Suggested direction", item.suggested_direction], ["Rationale", item.rationale],
            ]));
            if (asString(item.copy_command))
                card.append(button("Copy CLI command for " + title, () => {
                    void copyText(asString(item.copy_command), root).then(ok => { if (status.isConnected)
                        status.textContent = ok ? "CLI command copied." : "Copy unavailable."; });
                }), status);
            root.append(card);
        }
    }
    root.append(el("h4", "Related records"), rowList(object(data.backend.mongo).related_records, "related records", item => {
        const card = el("article", undefined, "ui-tool-change");
        card.append(withIcon(el("strong", text(item.title ?? item.record_id)), "Record"), note(text(item.kind ?? item.object_type)), note(text(item.record_id)));
        return card;
    }));
    return root;
}
function artifactView(data) {
    const root = el("section", undefined, "ui-tool-panel");
    root.append(el("h3", "Saved artifacts"), rowList(object(data.backend.mongo).artifacts, "artifacts", item => {
        const card = el("article", undefined, "ui-tool-change");
        card.append(el("strong", text(item.description ?? item.artifact_type ?? item.file_name)), fields([
            ["Artifact type", item.artifact_type], ["File", item.file_name ?? item.artifact_id], ["Storage backend", item.storage_backend],
            ["Bucket", item.storage_bucket], ["Key", item.storage_key], ["Recorded URI", item.uri],
        ]));
        const link = externalLink(item.uri, "Open recorded artifact URL");
        if (link)
            card.append(link);
        else
            card.append(note("No browser-opening HTTP(S) URL recorded. Inspect the metadata below."));
        card.append(disclosure("Original metadata", item));
        return card;
    }));
    return root;
}
function familyView(data) {
    const root = el("section", undefined, "ui-tool-panel"), family = object(data.run.family);
    root.append(el("h3", "Run family"), fields([["Family ID", family.family_id], ["Root direction", family.root_research_direction]]));
    root.append(rowList(family.runs, "family runs", item => {
        const card = el("article", undefined, "ui-tool-change"), selected = item.record_id === data.run.record.record_id;
        card.append(withIcon(el("strong", text(item.proposal_name ?? item.title ?? item.record_id) + (selected ? " · Selected record" : "")), "Record"), fields([
            ["Record ID", item.record_id], ["Created at", item.created_at], ["Research direction", item.research_direction],
            ["Assessment", item.assessment], ["Primary metric", item.primary_metric_name ? text(item.primary_metric_name) + " = " + text(item.primary_metric_value) : undefined],
            ["Source next step", item.source_next_step_title],
        ]));
        const link = externalLink(item.mlflow_ui_url, "Open MLflow run");
        if (link)
            card.append(link);
        return card;
    }));
    root.append(graphView(family.graph, "Family graph"));
    return root;
}
export function chromaStatus(chroma) {
    const projection = object(chroma);
    if (!Object.hasOwn(projection, "record"))
        return "Not checked";
    const record = projection.record;
    if (Object.hasOwn(object(record), "error"))
        return "Unavailable: " + text(object(record).error);
    return record ? "Present" : "Missing";
}
function backendView(data) {
    const root = el("section", undefined, "ui-tool-panel"), backend = data.backend;
    root.append(el("h3", "Storage projections"), fields([
        ["Mongo memory record", data.run.record.record_id], ["Related records", asList(object(backend.mongo).related_records).length],
        ["Chroma entry", chromaStatus(backend.chroma)],
        ["Neo4j graph", object(backend.neo4j).backend_enabled === true ? "Enabled" : object(backend.neo4j).backend_enabled === false ? "Disabled" : "Not checked"],
        ["Artifact references", asList(object(backend.mongo).artifacts).length],
    ]));
    const tracking = externalLink(object(backend.mlflow).ui_url, "Open MLflow run");
    if (tracking)
        root.append(tracking);
    root.append(graphView(backend.neo4j, "Backend graph"));
    return root;
}
export function recordInspector(data, access) {
    const root = el("div", undefined, "ui-tool-panel");
    const nav = el("div", undefined, "ui-tool-controls");
    nav.setAttribute("role", "group");
    nav.setAttribute("aria-label", "Record sections");
    const panelRoot = el("div");
    const entries = [{ title: "Summary", panel: summaryView(data) }];
    const controls = [];
    const editorAccess = {
        ...access, busy(value) { access.busy(value); for (const control of controls)
            control.disabled = value; },
    };
    const handoff = object(data.run.handoff), seed = object(data.run.proposal_seed);
    const readOnly = data.profile_name === "Unassigned" || data.run.record.read_only === true;
    if (!readOnly && Object.hasOwn(handoff, "draft"))
        entries.push({ title: "Handoff", panel: composer("handoff", handoff, text(data.run.record.record_id), editorAccess) });
    if (!readOnly && Object.hasOwn(seed, "draft"))
        entries.push({ title: "Proposal seed", panel: composer("seed", seed, text(data.run.record.record_id), editorAccess) });
    if (readOnly)
        root.append(note("Historical record without assigned owner. Read-only; editing actions are unavailable."));
    const dataPanel = el("section", undefined, "ui-tool-panel");
    dataPanel.append(el("h3", "Original saved record bundle"), note("Diagnostic JSON, based on the current persisted record and backend projections."), jsonPanel(data, "saved-record"));
    entries.push({ title: "Artifacts", panel: artifactView(data) }, { title: "Family", panel: familyView(data) }, { title: "Graph and storage", panel: backendView(data) }, { title: "JSON", panel: dataPanel });
    function select(index) {
        entries.forEach((entry, i) => { entry.panel.hidden = i !== index; controls[i]?.setAttribute("aria-pressed", String(i === index)); });
    }
    for (const [index, entry] of entries.entries()) {
        const b = button(entry.title, () => select(index));
        controls.push(b);
        nav.append(b);
        panelRoot.append(entry.panel);
    }
    root.append(nav, panelRoot);
    select(0);
    return root;
}
