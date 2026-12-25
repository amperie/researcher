import { el, append, block, prose, muted, tableWrap, rowHeader, cell, comparisonNote, evidenceLinks, formatLabel } from "./common.js";
import { formatMeasure, objectiveLabel, compareMetric } from "./format.js";
function measureContent(measure, emphasis = false) {
    const root = el("div", emphasis ? "semantic-metric-value" : "semantic-stack");
    root.append(el(emphasis ? "strong" : "span", emphasis ? "semantic-value" : measure.missing ? "semantic-muted" : "", measure.text));
    if (measure.raw)
        root.append(el("small", "semantic-raw", measure.raw));
    return root;
}
function measureLabel(label, measure) {
    const root = el("div", "semantic-stack");
    root.append(el("span", "semantic-muted", label), measureContent(measure, true));
    return root;
}
export function renderMetric(m, ctx) {
    const root = block();
    const grid = el("div", "semantic-metric-grid");
    const value = formatMeasure(m.value, m.format, m.unit, m.denominator, m.missing_reason);
    if (m.unit === null)
        root.append(muted("Unit not recorded"));
    root.append(muted(objectiveLabel(m.objective)));
    if (ctx.mode === "table") {
        const { wrapper, body } = tableWrap(m.label, ["Measure", "Recorded value"]);
        const r = el("tr");
        r.append(rowHeader("Current value"), cell(measureContent(value)));
        body.append(r);
        if (m.baseline) {
            const b = el("tr");
            b.append(rowHeader(m.baseline.label), cell(measureContent(formatMeasure(m.baseline.value, m.format, m.unit, m.denominator, m.baseline.missing_reason))));
            body.append(b);
        }
        else
            root.append(muted("Baseline not recorded"));
        root.append(wrapper);
    }
    else {
        grid.append(measureLabel("Current value", value));
        if (m.baseline)
            grid.append(measureLabel(m.baseline.label, formatMeasure(m.baseline.value, m.format, m.unit, m.denominator, m.baseline.missing_reason)));
        root.append(grid);
        if (!m.baseline)
            root.append(muted("Baseline not recorded"));
    }
    const change = compareMetric(m);
    if (change) {
        const d = el("div", "semantic-delta");
        d.append(el("strong", "", change.absolute), prose(change.interpretation));
        if (change.relative)
            d.append(muted(change.relative));
        root.append(d);
    }
    root.append(comparisonNote(m.comparison));
    if (m.description)
        root.append(prose(m.description));
    if (m.interval) {
        // A count estimate's uncertainty may have fractional endpoints.
        const fmt = m.format.kind === "count" || m.format.kind === "integer" ? { kind: "decimal" } : m.format;
        const lower = formatMeasure(m.interval.lower, fmt, m.unit).text, upper = formatMeasure(m.interval.upper, fmt, m.unit).text;
        root.append(prose(m.interval.label + ": " + lower + " to " + upper));
        if (m.interval.method)
            root.append(muted("Interval method: " + m.interval.method));
    }
    append(root, evidenceLinks(m.evidence_refs, ctx));
    return root;
}
export function renderComparisonTable(m, ctx) {
    const root = block();
    root.append(comparisonNote(m.comparison));
    if (m.description)
        root.append(prose(m.description));
    const { wrapper, body } = tableWrap("Recorded trial values", ["Trial", ...m.columns.map(c => c.label + " · " + (c.unit ?? "unit not recorded") + " · " + objectiveLabel(c.objective))]);
    for (const trial of m.rows) {
        const row = el("tr");
        const first = rowHeader(trial.label);
        if (trial.status)
            first.append(el("small", "semantic-muted", " " + formatLabel(trial.status)));
        append(first, evidenceLinks(trial.evidence_refs, ctx));
        row.append(first);
        for (const col of m.columns) {
            const value = trial.values.find(v => v.column_id === col.id);
            const td = cell(measureContent(formatMeasure(value?.value ?? null, col.format, col.unit, col.denominator, value?.missing_reason)));
            append(td, evidenceLinks(value?.evidence_refs, ctx));
            row.append(td);
        }
        body.append(row);
    }
    root.append(wrapper);
    append(root, evidenceLinks(m.evidence_refs, ctx));
    return root;
}
const ns = "http://www.w3.org/2000/svg";
const svgEl = (tag, attrs, text) => {
    const node = document.createElementNS(ns, tag);
    for (const [k, v] of Object.entries(attrs))
        node.setAttribute(k, String(v));
    if (text !== undefined)
        node.textContent = text;
    return node;
};
const STROKES = ["#116b61", "#245a96", "#9b2932", "#8a4909", "#6342a0", "#455c73"];
const DASHES = ["", "6 4", "2 4", "9 3 2 3", "10 5", "3 3"];
function lineData(m) {
    if (m.comparison.status !== "comparable" || m.axis.kind === "category" || !m.series.length)
        return null;
    const ordinalLabels = new Map();
    const labels = new Map();
    const points = [];
    for (const s of m.series) {
        const series = [];
        let previous;
        for (const p of s.points) {
            let n;
            if (m.axis.kind === "time")
                n = typeof p.x === "string" ? Date.parse(p.x) : NaN;
            else if (m.axis.kind === "ordinal" && typeof p.x === "string") {
                if (!ordinalLabels.has(p.x))
                    ordinalLabels.set(p.x, ordinalLabels.size);
                n = ordinalLabels.get(p.x);
            }
            else
                n = typeof p.x === "number" ? p.x : NaN;
            if (!Number.isFinite(n) || (previous !== undefined && n <= previous))
                return null;
            previous = n;
            labels.set(n, String(p.x));
            series.push({ x: n, y: p.value });
        }
        points.push(series);
    }
    return { points, labels: [...labels].map(([v, text]) => ({ v, text })).sort((a, b) => a.v - b.v) };
}
function lineChart(m) {
    const data = lineData(m);
    if (!data || m.series.length > 12)
        return null;
    const all = data.points.flat();
    const measured = all.filter(p => typeof p.y === "number" && Number.isFinite(p.y));
    if (measured.length < 2)
        return null;
    const minX = Math.min(...all.map(p => p.x)), maxX = Math.max(...all.map(p => p.x));
    const vals = measured.map(p => p.y);
    const minY = Math.min(...vals), maxY = Math.max(...vals);
    if (minX === maxX)
        return null;
    const root = el("div", "semantic-chart");
    const width = 740, height = 260, left = 96, top = 20, right = 24, bottom = 46;
    const x = (n) => left + (n - minX) / (maxX - minX) * (width - left - right);
    const y = (n) => top + (maxY === minY ? .5 : (maxY - n) / (maxY - minY)) * (height - top - bottom);
    const plot = svgEl("svg", { viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": m.label + " on " + m.axis.label + "; exact values in data tables below" });
    plot.append(svgEl("title", {}, m.label + " — " + m.axis.label));
    const ticks = maxY === minY ? [minY] : Array.from({ length: 4 }, (_, i) => minY + (maxY - minY) * i / 3);
    for (const v of ticks) {
        const py = y(v);
        plot.append(svgEl("line", { x1: left, x2: width - right, y1: py, y2: py, stroke: "#dce3eb" }));
        // Tick positions may fall between integral observations. They are
        // numeric axis labels, not new integer/count measurements.
        const tickFormat = m.format.kind === "count" || m.format.kind === "integer"
            ? { kind: "decimal", precision: 2 } : { ...m.format, precision: Math.min(m.format.precision ?? 2, 4) };
        const label = formatMeasure(v, tickFormat, null).text;
        plot.append(svgEl("text", { x: left - 8, y: py + 4, "text-anchor": "end", "font-size": 11, fill: "currentColor" }, label));
    }
    plot.append(svgEl("line", { x1: left, x2: width - right, y1: height - bottom, y2: height - bottom, stroke: "currentColor" }));
    const labels = data.labels;
    const chosen = [labels[0], labels[Math.floor((labels.length - 1) / 2)], labels.at(-1)].filter((v, i, a) => v && a.findIndex(x => x?.v === v.v) === i);
    for (const label of chosen) {
        if (!label)
            continue;
        const anchor = label.v === minX ? "start" : label.v === maxX ? "end" : "middle";
        // Full ordered x values are in the accompanying table.
        const text = label.text.length > 24 ? label.text.slice(0, 23) + "…" : label.text;
        plot.append(svgEl("text", { x: x(label.v), y: height - bottom + 16, "text-anchor": anchor, "font-size": 11, fill: "currentColor" }, text));
    }
    plot.append(svgEl("text", { x: width / 2, y: height - 5, "text-anchor": "middle", "font-size": 12, fill: "currentColor" }, m.axis.label));
    const legend = el("ul", "semantic-chart-legend");
    for (let i = 0; i < data.points.length; i++) {
        const pts = data.points[i], series = m.series[i];
        const color = STROKES[i % STROKES.length], dash = series.reference ? "5 4" : DASHES[i % DASHES.length];
        let path = "";
        let prior = false;
        for (const p of pts) {
            if (p.y === null || !Number.isFinite(p.y)) {
                prior = false;
                continue;
            }
            path += (prior ? " L" : " M") + x(p.x) + " " + y(p.y);
            prior = true;
            plot.append(svgEl("circle", { cx: x(p.x), cy: y(p.y), r: 3, fill: color }));
        }
        if (path)
            plot.append(svgEl("path", { d: path, fill: "none", stroke: color, "stroke-width": 2, "stroke-dasharray": dash }));
        const li = el("li");
        const key = svgEl("svg", { viewBox: "0 0 32 12", width: 32, height: 12, "aria-hidden": "true" });
        key.append(svgEl("line", { x1: 0, x2: 32, y1: 6, y2: 6, stroke: color, "stroke-width": 3, "stroke-dasharray": dash }));
        li.append(key, document.createTextNode(series.label + (series.reference ? " (reference)" : "")));
        legend.append(li);
    }
    root.append(muted(m.label + " · " + (m.unit ?? "unit not recorded")), plot, legend, muted("Gaps are missing observations, not zero. Ordered values and exact readings below."));
    return root;
}
export function renderSeries(m, ctx) {
    const root = block();
    root.append(comparisonNote(m.comparison));
    if (m.description)
        root.append(prose(m.description));
    const chart = ctx.mode === "table" ? null : lineChart(m);
    if (chart)
        root.append(chart);
    else if (ctx.mode !== "table")
        root.append(muted("A comparable ordered line view is unavailable; recorded values are shown as tables."));
    for (const s of m.series) {
        const container = el("details", "semantic-disclosure");
        container.open = !chart || m.series.length === 1;
        container.append(el("summary", "", s.label + (s.reference ? " (reference)" : "") + " — values"));
        const { wrapper, body } = tableWrap(s.label, [m.axis.label, m.label + " · " + (m.unit ?? "unit not recorded")]);
        for (const point of s.points) {
            const row = el("tr");
            const value = cell(measureContent(formatMeasure(point.value, m.format, m.unit, m.denominator, point.missing_reason)));
            append(value, evidenceLinks(point.evidence_refs, ctx));
            row.append(rowHeader(String(point.x)), value);
            body.append(row);
        }
        container.append(wrapper);
        root.append(container);
    }
    append(root, evidenceLinks(m.evidence_refs, ctx));
    return root;
}
export function renderMatrix(m, ctx) {
    const root = block();
    if (m.description)
        root.append(prose(m.description));
    const numbers = m.values.flat().filter((n) => n !== null && Number.isFinite(n));
    const min = numbers.length ? Math.min(...numbers) : 0, max = numbers.length ? Math.max(...numbers) : 0;
    if (numbers.length)
        root.append(muted("Recorded scale: " + min + " to " + max + " " + (m.unit ?? "(unit not recorded)")));
    if (m.missing_reason)
        root.append(prose("Missing entries: " + m.missing_reason));
    const { wrapper, body } = tableWrap("Recorded matrix", ["Row", ...m.columns.map(c => c.label)]);
    wrapper.classList.add("semantic-matrix");
    m.rows.forEach((r, i) => {
        const row = el("tr");
        row.append(rowHeader(r.label));
        for (const n of m.values[i] ?? []) {
            const td = cell(n === null ? "Not recorded" : String(n) + (m.unit ? " " + m.unit : ""));
            if (n !== null && numbers.length && ctx.mode !== "table") {
                const fraction = max === min ? .5 : (n - min) / (max - min);
                td.style.backgroundColor = `rgba(17, 107, 97, ${0.035 + 0.16 * fraction})`;
            }
            row.append(td);
        }
        body.append(row);
    });
    root.append(wrapper);
    append(root, evidenceLinks(m.evidence_refs, ctx));
    return root;
}
