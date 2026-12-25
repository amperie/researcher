"use strict";
const fs = require("node:fs");
const request = JSON.parse(fs.readFileSync(0, "utf8"));
if (request.api !== "researcher/1" || request.method !== "summarize") {
  throw new Error("Unsupported request");
}
const values = request.params.state.values;
if (!Array.isArray(values) || values.length === 0 || !values.every(Number.isFinite)) {
  throw new Error("values must contain finite numbers");
}
const mean = values.reduce((a, b) => a + b, 0) / values.length;
const result = {
  mean,
  _view: {
    title: "Independent sample summary",
    metrics: { mean },
    summary: "Mean over eight deterministic fixture values."
  }
};
process.stdout.write(JSON.stringify({api: "researcher/1", result}) + "\n");
