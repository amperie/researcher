const exact = (value) => Object.is(value, -0) ? "-0" : String(value);
const precision = (value, format, fallback) => {
    const p = format.precision ?? fallback;
    return p === undefined ? exact(value) : value.toFixed(Math.max(0, Math.min(12, p)));
};
/** Explicit display formats only; precision never changes comparisons. */
export function formatMeasure(value, format, unit, denominator, missingReason) {
    if (value === null || !Number.isFinite(value))
        return { text: missingReason || "Not recorded", missing: true };
    const unitText = unit && unit !== "%" ? " " + unit : "";
    if (format.kind === "fraction") {
        if (value < 0 || value > 1)
            return { text: "Invalid fraction", raw: exact(value), missing: true };
        return { text: precision(value * 100, format, 2) + "%" + unitText, raw: "Fraction: " + exact(value), missing: false };
    }
    if (format.kind === "percent") {
        return { text: precision(value, format) + "%" + unitText, raw: "Recorded percent: " + exact(value), missing: false };
    }
    if (format.kind === "count") {
        if (!Number.isInteger(value) || value < 0)
            return { text: "Invalid count", raw: exact(value), missing: true };
        if (denominator !== undefined && Number.isInteger(denominator) && denominator > 0 && value <= denominator)
            return { text: exact(value) + " / " + exact(denominator) + " (" + precision(100 * value / denominator, format, 2) + "%)",
                raw: "Numerator: " + exact(value) + "; denominator: " + exact(denominator), missing: false };
        return { text: exact(value) + unitText, missing: false };
    }
    const rounded = precision(value, format);
    return { text: rounded + unitText, ...(rounded !== exact(value) ? { raw: "Recorded: " + exact(value) } : {}), missing: false };
}
export function objectiveLabel(objective) {
    switch (objective.kind) {
        case "maximize": return "Higher is better";
        case "minimize": return "Lower is better";
        case "target": return objective.target_range
            ? "Target range: " + exact(objective.target_range.min) + " to " + exact(objective.target_range.max)
            : objective.target !== undefined ? "Target: " + exact(objective.target) : "Target not recorded";
        default: return "Direction not recorded";
    }
}
function distance(value, objective) {
    if (objective.target_range) {
        const { min, max } = objective.target_range;
        return value < min ? min - value : value > max ? value - max : 0;
    }
    return objective.target !== undefined ? Math.abs(value - objective.target) : null;
}
const signed = (n, format, fallback) => {
    const rendered = precision(Object.is(n, -0) ? 0 : n, format, fallback);
    // A nonzero measured change must not be displayed as +/-0, especially
    // when the direction label correctly reports an improvement/decline.
    const visible = n !== 0 && Number(rendered) === 0 ? n.toExponential(3) : rendered;
    return (n > 0 ? "+" : "") + visible;
};
/** No ranking without measured comparable baseline and known direction. */
export function compareMetric(m) {
    const value = m.value, base = m.baseline?.value;
    if (m.comparison.status !== "comparable" || !m.comparison.protocol_id || !m.comparison.scope
        || value === null || base === null || base === undefined || !Number.isFinite(value) || !Number.isFinite(base) || m.unit === null)
        return null;
    const diff = value - base;
    const unsafeExactDiff = Number.isInteger(value) && Number.isInteger(base) && !Number.isSafeInteger(diff);
    let absolute = "Difference: ";
    if (unsafeExactDiff)
        absolute += "outside exact numeric range";
    else if (m.format.kind === "fraction")
        absolute += signed(diff * 100, m.format, 2) + " percentage points";
    else if (m.format.kind === "percent")
        absolute += signed(diff, m.format, 2) + " percentage points";
    else
        absolute += signed(diff, m.format, m.format.kind === "decimal" ? Math.max(3, m.format.precision ?? 0) : undefined) + (m.unit ? " " + m.unit : "");
    let direction = 0;
    let interpretation = "Direction not recorded; no improvement claim.";
    switch (m.objective.kind) {
        case "maximize":
        case "minimize":
            direction = value === base ? 0 : ((value > base) === (m.objective.kind === "maximize") ? 1 : -1);
            interpretation = direction > 0 ? "Better against the stated objective" : direction < 0 ? "Worse against the stated objective" : "Equal recorded values";
            break;
        case "target": {
            const v = distance(value, m.objective), b = distance(base, m.objective);
            if (v !== null && b !== null) {
                direction = v === b ? 0 : v < b ? 1 : -1;
                interpretation = direction > 0 ? "Closer to the stated target" : direction < 0 ? "Farther from the stated target" : "Equal distance from the stated target";
            }
            break;
        }
    }
    // Relative change is deliberately omitted for zero/negative baselines,
    // where it is ambiguous or undefined. Fraction/percent delta is pp.
    const relative = base > 0 && !unsafeExactDiff && Number.isFinite(diff / base * 100)
        ? "Relative change: " + signed(diff / base * 100, { kind: "decimal", precision: 2 }) + "% of positive baseline"
        : undefined;
    return { absolute, ...(relative !== undefined ? { relative } : {}), interpretation };
}
