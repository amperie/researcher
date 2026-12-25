/* Mechanically enforce the declarative UI dependency direction. This is a
 * development architecture check (not an adversarial JavaScript sandbox).
 * Host validation remains the runtime authority for provider declarations. */
const fs = require("node:fs");
const path = require("node:path");
const ts = require("typescript");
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
const executable = /\.(?:[cm]?[jt]sx?)$/;
const markup = new Set(["innerHTML", "outerHTML", "insertAdjacentHTML", "writeHTML", "setHTML", "setHTMLUnsafe", "srcdoc"]);
const runtimeCode = new Set(["eval", "Function", "require", "importScripts"]);
const sideEffects = new Set(["fetch", "XMLHttpRequest", "WebSocket", "EventSource", "sendBeacon", "localStorage", "sessionStorage", "indexedDB", "caches", "BroadcastChannel", "location", "history", "navigator", "window", "globalThis", "self"]);
const effectMembers = new Set([...sideEffects, "open", "assign", "replaceState", "pushState"]);
const activeTags = new Set(["script", "iframe", "object", "embed", "link", "base", "meta"]);
function literal(node) {
  if (!node) return "";
  if (ts.isStringLiteralLike(node)) return node.text;
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.PlusToken) {
    const l = literal(node.left), r = literal(node.right);
    return l && r ? l + r : "";
  }
  return "";
}
function checkBoundaries(root, publicRoot) {
  const errors = [];
  function files(dir, skip = () => false) {
    if (!fs.existsSync(dir)) return [];
    return fs.readdirSync(dir, { withFileTypes: true }).flatMap(entry => {
      const target = path.join(dir, entry.name);
      if (skip(target)) return [];
      if (entry.isSymbolicLink()) {
        errors.push(`UI symlink forbidden: ${target}`);
        return [];
      }
      return entry.isDirectory() ? files(target, skip) : [target];
    });
  }
  const sources = new Set();
  // Scan all potential runtime source rather than only the directories that
  // the checker knows. Tests and their fixtures don't ship to the browser.
  for (const file of files(root, target => target === path.join(root, "tests"))) {
    const rel = path.relative(root, file), layer = rel.split(path.sep)[0];
    if (rel === "playwright.config.ts" || !executable.test(rel)) continue;
    if (!runtime.has(layer) || !rel.endsWith(".ts") || rel.endsWith(".d.ts")) {
      errors.push(`${rel}: unsupported runtime source; use a registered TypeScript layer`);
      continue;
    }
    sources.add(file);
  }
  for (const file of sources) {
    const relative = path.relative(root, file);
    const layer = relative.split(path.sep)[0];
    const program = ts.createSourceFile(file, fs.readFileSync(file, "utf8"), ts.ScriptTarget.Latest, true);
    const fail = (node, message) => errors.push(`${relative}:${program.getLineAndCharacterOfPosition(node.getStart()).line + 1}: ${message}`);
    function checkSpecifier(node, specifier, typeOnly = false) {
      if (!specifier || !ts.isStringLiteralLike(specifier)) return fail(node, "import/export must use a fixed relative module");
      const value = specifier.text;
      if (!value.startsWith(".") || !value.endsWith(".js")) return fail(node, "runtime UI imports must use a fixed relative compiled .js module");
      const target = path.resolve(path.dirname(file), value.slice(0, -3) + ".ts");
      const destination = path.relative(root, target).split(path.sep)[0];
      if (!sources.has(target)) return fail(node, "import must resolve to registered TypeScript source");
      if (!permitted[layer].has(destination)) fail(node, `forbidden dependency ${layer} -> ${destination}`);
      if (layer === "semantic-components" && ["registry", "presentation"].includes(destination) && !typeOnly) {
        fail(node, "semantic-components may import only types from presentation/registry");
      }
    }
    function walk(node) {
      if (ts.isImportDeclaration(node)) checkSpecifier(node, node.moduleSpecifier, Boolean(node.importClause?.isTypeOnly));
      if (ts.isExportDeclaration(node) && node.moduleSpecifier) checkSpecifier(node, node.moduleSpecifier, node.isTypeOnly);
      if (ts.isImportEqualsDeclaration(node)) fail(node, "CommonJS/alias imports are forbidden; use explicit ES imports");
      if (ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword) fail(node, "dynamic module load forbidden");
      // Catch direct, aliased and destructured use of runtime-code/transport
      // globals (not just calls with their original name).
      if (ts.isIdentifier(node)) {
        if (runtimeCode.has(node.text)) fail(node, "runtime code/markup generation forbidden");
        if (pure.has(layer) && sideEffects.has(node.text)) fail(node, "pure renderer cannot use navigation, storage or transport globals");
      }
      if (ts.isPropertyAccessExpression(node) || ts.isElementAccessExpression(node)) {
        const member = ts.isPropertyAccessExpression(node) ? node.name.text : literal(node.argumentExpression);
        if (markup.has(member)) fail(node, "untrusted markup execution boundary");
        if (runtimeCode.has(member)) fail(node, "runtime code/markup generation forbidden");
        if (pure.has(layer) && effectMembers.has(member)) {
          // <details>.open is a DOM disclosure state, not a route action.
          if (member !== "open" || !ts.isPropertyAccessExpression(node)
              || (ts.isCallExpression(node.parent) && node.parent.expression === node)) {
            fail(node, "renderer/contract/design primitives must not perform navigation, storage or transport");
          }
        }
      }
      if (ts.isCallExpression(node) || ts.isNewExpression(node)) {
        const expression = node.expression;
        const name = ts.isIdentifier(expression) ? expression.text : ts.isPropertyAccessExpression(expression) ? expression.name.text : "";
        if (["write", "writeln", "importScripts"].includes(name)) fail(node, "runtime code/markup generation forbidden");
        const tag = name === "createElementNS" ? literal(node.arguments?.[1]) : ["el", "createElement"].includes(name) ? literal(node.arguments?.[0]) : "";
        if (activeTags.has(tag.toLowerCase())) fail(node, "executable/provider-controlled element forbidden");
      }
      ts.forEachChild(node, walk);
    }
    walk(program);
  }
  // A handwritten executable under served /static/ui could otherwise
  // sidestep both a TS build and the source-layer check.
  if (publicRoot) {
    for (const file of files(publicRoot)) {
      const rel = path.relative(publicRoot, file);
      if (executable.test(rel) && (!rel.endsWith(".js") || !sources.has(path.join(root, rel.slice(0, -3) + ".ts")))) {
        errors.push(`${rel}: served executable has no registered TypeScript source`);
      }
      if (rel.endsWith(".html")) {
        if (rel !== "index.html") {
          errors.push(`${rel}: unregistered UI entry document`);
          continue;
        }
        const contents = fs.readFileSync(file, "utf8");
        const scripts = [...contents.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script\s*>/gi)];
        const scriptTag = scripts[0]?.[1]?.trim().replace(/\s+/g, " ");
        if (scripts.length !== 1 || scriptTag !== 'type="module" src="/static/ui/shell/main.js"' || scripts[0]?.[2]?.trim()) {
          errors.push(`${rel}: only the registered shell module may execute`);
        }
        if (/\son[a-z]+\s*=|javascript\s*:|<\s*(?:iframe|object|embed|base)\b/i.test(contents)) {
          errors.push(`${rel}: unregistered executable markup`);
        }
      }
    }
  }
  return errors;
}
module.exports = { checkBoundaries };
if (require.main === module) {
  const errors = checkBoundaries(path.resolve(__dirname, "../ui"), path.resolve(__dirname, "../web/static/ui"));
  if (errors.length) {
    console.error(errors.join("\n"));
    process.exitCode = 1;
  } else console.log("Declarative UI dependency and inert-rendering boundaries passed");
}
