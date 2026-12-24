const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const {checkBoundaries} = require("../../tools/check_ui_boundaries.cjs");
function fixture(t) {
  const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "ui-boundary-"));
  t.after(() => fs.rmSync(tmp, {recursive: true, force: true}));
  const root = path.join(tmp, "ui"), publicRoot = path.join(tmp, "static");
  const write = (base, rel, content) => {
    const p = path.join(base, rel);
    fs.mkdirSync(path.dirname(p), {recursive: true});
    fs.writeFileSync(p, content);
  };
  const src = (rel, content) => write(root, rel, content);
  const pub = (rel, content) => write(publicRoot, rel, content);
  const check = () => checkBoundaries(root, publicRoot);
  src("contracts/types.ts", "export type Model={title:string};");
  src("api/client.ts", 'export const request=()=>fetch("/api");');
  src("presentation/types.ts", "export type Context={id:string};");
  src("semantic-components/view.ts", 'import type {Context} from "../presentation/types.js"; export const render=(context:Context)=>context.id;');
  src("shell/main.ts", 'import {request} from "../api/client.js"; request();');
  pub("shell/main.js", 'import {request} from "../api/client.js"; request();');
  pub("index.html", '<script type="module" src="/static/ui/shell/main.js"></script>');
  return {src, pub, check};
}
test("registered source, permitted shell API and type-only component dependency pass", t => {
  const f = fixture(t);
  f.src("semantic-components/disclosure.ts", 'const d=document.createElement("details"); d.open=false; d.textContent="Recorded value";');
  assert.deepEqual(f.check(), []);
});
test("pure layer cannot import API or presentation compiler code, even via export", t => {
  const f = fixture(t);
  f.src("semantic-components/forbidden.ts", 'export {request} from "../api/client.js"; import {Context} from "../presentation/types.js";');
  assert.match(f.check().join("\n"), /forbidden dependency semantic-components -> api/);
  assert.match(f.check().join("\n"), /only types from presentation/);
});
test("import must resolve to one registered source; require and dynamic imports forbidden", t => {
  const f = fixture(t);
  f.src("shell/bypass.ts", 'import "./missing.js"; import bad=require("x"); const run=require; import("./plugin.js");');
  const errors = f.check().join("\n");
  assert.match(errors, /resolve to registered TypeScript source/);
  assert.match(errors, /CommonJS/);
  assert.match(errors, /runtime code\/markup generation/);
  assert.match(errors, /dynamic module load/);
});
test("bare, aliased, computed and destructured APIs fail pure boundary", t => {
  const f = fixture(t);
  for (const [i, code] of [
    'const send=fetch; send("/api");',
    'const {sendBeacon: beacon}=navigator; beacon("/api", "x");',
    'const store=localStorage; store.setItem("x","y");',
    'const move=location; move.assign("/next");',
    'document["defaultView"]["fe"+"tch"]("/api");',
    'const {fetch:request}=globalThis; request("/api");',
    'const win=window; win.open("/bad");',
  ].entries()) {
    f.src("semantic-components/bypass.ts", code);
    assert(f.check().length, `case ${i} falsely passed: ${code}`);
  }
});
test("generated runtime and unregistered files cannot sidestep source checks", t => {
  const f = fixture(t);
  f.src("semantic-components/hidden.js", "fetch('/api')");
  f.src("plugin-ui/hack.ts", "export {}");
  f.pub("plugin-ui/hack.js", "fetch('/api')");
  const errors=f.check().join("\n").replaceAll("\\", "/");
  assert.match(errors, /semantic-components\/hidden.js: unsupported runtime source/);
  assert.match(errors, /plugin-ui\/hack.ts: unsupported runtime source/);
  assert.match(errors, /plugin-ui\/hack.js: served executable has no registered TypeScript source/);
});
test("markup and executable elements forbidden, including second HTML entry", t => {
  const f = fixture(t);
  f.src("semantic-components/markup.ts", 'node["inner"+"HTML"]="<script>evil</script>"; document.createElement("script"); const build=Function;');
  f.pub("index.html", '<script type="module" src="/static/ui/shell/main.js"></script><script>alert(1)</script><button onclick="alert(2)">Action</button>');
  f.pub("other.html", '<script src="/other.js"></script>');
  const errors=f.check().join("\n").replaceAll("\\", "/");
  assert.match(errors, /untrusted markup execution boundary/);
  assert.match(errors, /executable\/provider-controlled element/);
  assert.match(errors, /runtime code\/markup generation/);
  assert.match(errors, /only the registered shell module/);
  assert.match(errors, /unregistered executable markup/);
  assert.match(errors, /unregistered UI entry document/);
});
