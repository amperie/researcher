import { el, append, button, badge, block, prose, muted, tableWrap, rowHeader, cell, evidenceLinks, itemControl, withIcon, availabilityText, formatLabel } from "./common.js";
const NS = "http://www.w3.org/2000/svg";
function svg(tag, attrs, text) {
    const node = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs))
        node.setAttribute(k, String(v));
    if (text !== undefined)
        node.textContent = text;
    return node;
}
function graphDiagram(m, ctx) {
    // A compact diagram is meaningful only at bounded density. The complete
    // edge/node table remains available regardless of the visualization mode.
    if (m.nodes.length > 12 || m.edges.length > 24 || !m.nodes.length)
        return null;
    const root = el("div", "semantic-graph");
    const width = 760, height = 420, cx = width / 2, cy = height / 2;
    const positions = new Map();
    for (let i = 0; i < m.nodes.length; i++) {
        const n = m.nodes[i];
        const angle = -Math.PI / 2 + 2 * Math.PI * i / Math.max(1, m.nodes.length);
        positions.set(n.id, m.nodes.length === 1 ? { x: cx, y: cy } : { x: cx + 256 * Math.cos(angle), y: cy + 145 * Math.sin(angle) });
    }
    const diagram = svg("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": "Recorded relationships; exact node and edge listing below" });
    diagram.append(svg("title", {}, "Recorded relationship graph"));
    const markerId = ctx.domId + "-arrow";
    const defs = svg("defs", {}), marker = svg("marker", { id: markerId, viewBox: "0 0 10 10", refX: 8, refY: 5, markerWidth: 6, markerHeight: 6, orient: "auto-start-reverse" });
    marker.append(svg("path", { d: "M 0 0 L 10 5 L 0 10 z", fill: "#455c73" }));
    defs.append(marker);
    diagram.append(defs);
    for (const edge of m.edges) {
        const a = positions.get(edge.source), b = positions.get(edge.target);
        if (!a || !b)
            continue;
        if (edge.source === edge.target) {
            const path = svg("path", { d: `M ${a.x - 10} ${a.y - 10} q -32 -33 0 -38 q 32 4 15 27`, stroke: "#455c73", fill: "none", "marker-end": `url(#${markerId})` });
            path.append(svg("title", {}, edge.label));
            diagram.append(path);
            continue;
        }
        const d = Math.hypot(b.x - a.x, b.y - a.y) || 1;
        const dx = (b.x - a.x) / d, dy = (b.y - a.y) / d;
        const line = svg("line", { x1: a.x + dx * 18, y1: a.y + dy * 18, x2: b.x - dx * 20, y2: b.y - dy * 20, stroke: "#455c73", "stroke-width": 1.4, "marker-end": `url(#${markerId})` });
        line.append(svg("title", {}, edge.label));
        diagram.append(line);
        // Compact edge labels are secondary to the exact relation table.
        if (m.edges.length <= 8) {
            const label = edge.label.length > 20 ? edge.label.slice(0, 19) + "…" : edge.label;
            diagram.append(svg("text", { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 - 4, "text-anchor": "middle", "font-size": 11, fill: "currentColor" }, label));
        }
    }
    for (const node of m.nodes) {
        const p = positions.get(node.id);
        const group = svg("g", {});
        group.append(svg("title", {}, node.label), svg("circle", { cx: p.x, cy: p.y, r: 16, fill: "#e8f5f2", stroke: "#116b61", "stroke-width": 2 }));
        const label = node.label.length > 25 ? node.label.slice(0, 24) + "…" : node.label;
        group.append(svg("text", { x: p.x, y: p.y + 33, "text-anchor": "middle", "font-size": 13, fill: "currentColor" }, label));
        diagram.append(group);
    }
    root.append(diagram);
    return root;
}
export function renderGraph(m, ctx) {
    const root = block();
    if (m.description)
        root.append(prose(m.description));
    const diagram = ctx.mode === "list" ? null : graphDiagram(m, ctx);
    if (diagram)
        root.append(diagram);
    else if (ctx.mode !== "list")
        root.append(muted("Node and edge list shown for readability."));
    const nodes = new Map(m.nodes.map(n => [n.id, n]));
    const { wrapper, body } = tableWrap("Relationship details", ["Source", "Relation", "Target"]);
    for (const edge of m.edges) {
        const row = el("tr");
        const relation = cell(edge.label);
        if (edge.description)
            relation.append(muted(edge.description));
        append(relation, evidenceLinks(edge.evidence_refs, ctx));
        row.append(rowHeader(nodes.get(edge.source)?.label ?? "Unknown node"), relation, cell(nodes.get(edge.target)?.label ?? "Unknown node"));
        body.append(row);
    }
    if (m.edges.length)
        root.append(wrapper);
    else
        root.append(muted("No relationships recorded."));
    const details = el("details", "semantic-disclosure");
    details.open = !diagram;
    details.append(el("summary", "", "Nodes (" + String(m.nodes.length) + ")"));
    const list = el("ul", "semantic-list");
    for (const node of m.nodes) {
        const item = el("li", "semantic-list-item");
        item.append(withIcon(el("strong", "", node.label), node.kind || "record"));
        if (node.kind)
            item.append(muted(formatLabel(node.kind)));
        if (node.description)
            item.append(prose(node.description));
        append(item, evidenceLinks(node.evidence_refs, ctx));
        list.append(item);
    }
    details.append(list);
    root.append(details);
    append(root, evidenceLinks(m.evidence_refs, ctx));
    return root;
}
export function renderTimeline(m, ctx) {
    const root = block();
    if (m.description)
        root.append(prose(m.description));
    if (!m.events.length)
        root.append(muted("No recorded events."));
    const list = el("ol", "semantic-timeline");
    for (const event of m.events) {
        const item = el("li", "semantic-event");
        if (event.ref && ctx.callbacks.canNavigate(event.ref))
            item.append(withIcon(button(event.label, () => ctx.callbacks.navigateRef(event.ref), "semantic-reference"), "stage"));
        else
            item.append(withIcon(el("strong", "", event.label), "stage"));
        item.append(badge(formatLabel(event.status), event.status));
        item.append(muted(event.observed ? "Recorded event" : "Planned or not observed"));
        if (event.time)
            item.append(muted(event.time));
        if (event.loop !== undefined || event.attempt !== undefined)
            item.append(muted([event.loop !== undefined ? "Loop " + event.loop : "", event.attempt !== undefined ? "Attempt " + event.attempt : ""].filter(Boolean).join(" · ")));
        if (event.detail)
            item.append(prose(event.detail));
        if (event.ref && !ctx.callbacks.canNavigate(event.ref))
            item.append(itemControl(event.ref, ctx, "Inspect evidence"));
        list.append(item);
    }
    root.append(list);
    append(root, evidenceLinks(m.evidence_refs, ctx));
    return root;
}
export function renderEvidence(m, ctx) {
    const root = block();
    if (!m.items.length)
        root.append(muted("No supporting evidence recorded."));
    const list = el("ul", "semantic-list");
    for (const item of m.items) {
        const li = el("li", "semantic-list-item");
        li.append(itemControl(item.ref, ctx), muted(formatLabel(item.kind) + " · " + availabilityText(item.availability)));
        if (item.description)
            li.append(prose(item.description));
        if (item.source)
            li.append(muted("Source: " + item.source));
        if (item.reason)
            li.append(muted(item.reason));
        list.append(li);
    }
    root.append(list);
    return root;
}
export function renderArtifacts(m, ctx) {
    const root = block();
    if (!m.items.length)
        root.append(muted("No artifacts were attached."));
    const list = el("ul", "semantic-list semantic-artifacts");
    for (const item of m.items) {
        const li = el("li", "semantic-list-item");
        li.append(withIcon(el("strong", "", item.label), "artifact"), muted(formatLabel(item.kind) + " · " + availabilityText(item.availability)));
        if (item.description)
            li.append(prose(item.description));
        if (item.source)
            li.append(muted("Source: " + item.source));
        if (item.reason)
            li.append(muted(item.reason));
        // Use a scoped ref, never the provider-supplied handle or a path.
        li.append(itemControl(item.ref, ctx, "Open " + item.label));
        list.append(li);
    }
    root.append(list);
    return root;
}
export function renderResources(m, ctx) {
    const root = block();
    if (!m.items.length)
        root.append(muted("No related resources recorded."));
    const list = el("ul", "semantic-list");
    for (const item of m.items) {
        const li = el("li", "semantic-list-item");
        li.append(itemControl(item.ref, ctx), muted(formatLabel(item.kind)));
        if (item.status)
            li.append(badge(formatLabel(item.status), item.status));
        if (item.description)
            li.append(prose(item.description));
        list.append(li);
    }
    root.append(list);
    return root;
}
export function renderDiagnostics(m, ctx) {
    const root = block();
    if (!m.items.length)
        root.append(muted("No diagnostic values recorded."));
    for (const item of m.items) {
        if (item.ref !== undefined) {
            const row = el("div", "semantic-list-item");
            row.append(el("strong", "", item.label), itemControl(item.ref, ctx, "Inspect original evidence"));
            root.append(row);
        }
        else {
            const disclosure = el("details", "semantic-disclosure");
            disclosure.append(withIcon(el("summary", "", item.label), "diagnostics"));
            // Values are inert text. Never recurse into data for links/actions.
            const raw = typeof item.value === "string" ? item.value : JSON.stringify(item.value, null, 2) ?? "Not recorded";
            disclosure.append(el("pre", "semantic-diagnostic", raw));
            root.append(disclosure);
        }
    }
    return root;
}
