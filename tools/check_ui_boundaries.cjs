/* Mechanically enforce the declarative UI dependency direction. */
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
const root = path.resolve(__dirname, "../ui");
const runtime = new Set(["contracts", "design-system", "semantic-components", "registry", "presentation", "api", "diagnostics", "shell"]);
const permitted = {
  contracts: new Set(["contracts"]),
  "design-system": new Set(["contracts", "design-system"]),
  "semantic-components": new Set(["contracts", "design-system", "semantic-components", "presentation", "registry"]),
  registry: new Set(["contracts", "design-system", "semantic-components", "registry", "presentation"]),
  presentation: new Set(["contracts", "design-system", "presentation", "registry"]),
  api: new Set(["contracts", "api"]),
  diagnostics: new Set(["contracts", "design-system", "presentation", "diagnostics", "api"]),
  shell: runtime,
};
const pure = new Set(["contracts", "design-system", "semantic-components", "registry", "presentation"]);
const errors = [];
function files(dir) {
  if (!fs.existsSync(dir)) return [];
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
    const target = path.join(dir, entry.name);
    return entry.isDirectory() ? files(target) : target.endsWith(".ts") ? [target] : [];
  });
}
for (const layer of runtime) for (const file of files(path.join(root, layer))) {
  const program = ts.createSourceFile(file, fs.readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true);
  const fail = (node, message) => errors.push(`${path.relative(root, file)}:${program.getLineAndCharacterOfPosition(node.getStart()).line + 1}: ${message}`);
  function checkSpecifier(node, specifier, typeOnly = false) {
    if (!specifier || !ts.isStringLiteralLike(specifier)) return fail(node, "import/export must use a fixed relative module");
    const value = specifier.text;
    if (!value.startsWith(".")) return fail(node, "runtime UI must remain self-contained; no external executable module");
    const destination = path.relative(root, path.resolve(path.dirname(file), value)).split(path.sep)[0];
    if (!permitted[layer].has(destination)) fail(node, `forbidden dependency ${layer} -> ${destination}`);
    // Components may refer to shared renderer interfaces/type declarations but
    // must not call back into registry/compiler, which owns their construction.
    if (layer === "semantic-components" && ["registry", "presentation"].includes(destination) && !typeOnly) {
      fail(node, "semantic-components may import only types from presentation/registry");
    }
  }
  function walk(node) {
    if (ts.isImportDeclaration(node)) checkSpecifier(node, node.moduleSpecifier, Boolean(node.importClause?.isTypeOnly));
    if (ts.isExportDeclaration(node) && node.moduleSpecifier) checkSpecifier(node, node.moduleSpecifier, node.isTypeOnly);
    if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) fail(node, "dynamic module load forbidden");
    if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node)) {
      const member = ts.isPropertyAccessExpression(node) ? node.name.text : ts.isStringLiteral(node.argumentExpression) ? node.argumentExpression.text : "";
      if (["innerHTML", "outerHTML", "insertAdjacentHTML", "writeHTML", "setHTML", "setHTMLUnsafe", "srcdoc"].includes(member)) fail(node, "untrusted markup execution boundary");
      if (pure.has(layer) && (["fetch", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "localStorage", "sessionStorage"].includes(member) || (["open", "location"].includes(member) && ts.isIdentifier(node.expression) && ["window", "document", "globalThis"].includes(node.expression.text)))) fail(node, "renderer/contract/design primitives must not perform navigation, storage or transport");
    }
    if (ts.isCallExpression(node) || ts.isNewExpression(node)) {
      const expression = node.expression;
      const name = ts.isIdentifier(expression) ? expression.text : ts.isPropertyAccessExpression(expression) ? expression.name.text : "";
      if (["eval", "Function", "write", "writeln", "importScripts"].includes(name)) fail(node, "runtime code/markup generation forbidden");
      if (pure.has(layer) && ["fetch", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon"].includes(name)) fail(node, "pure renderer cannot perform transport");
    }
    ts.forEachChild(node, walk);
  }
  walk(program);
}
if (errors.length) { console.error(errors.join("\n")); process.exitCode = 1; }
else console.log("Declarative UI dependency and inert-rendering boundaries passed");
