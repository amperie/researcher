# Researcher explorer

For a Windows deployment with encrypted connection settings, run `pwsh -File tools/start_explorer.ps1`. For a local example, run `python -m web` from the repository root and open http://127.0.0.1:8091.
The legacy `navigator.app:app` entry point serves the same UI.

## Linux

Run from the checkout as your normal user. If the virtual environment is missing, run
`uv venv --python 3.12` and `uv pip install -e ".[graph]"` first.

Both Linux launch modes listen on **0.0.0.0:8091** by default. Open
`http://<server-hostname>:8091` from your client. The API allows changes and
deletion without authentication. Restrict the port to trusted clients with your
firewall or set `EXPLORER_HOST=127.0.0.1` for local access.

Choose one launch mode per port.

- Run `./tools/install_explorer_service.sh` for automatic startup at boot.
  It uses sudo to install and enable `researcher-explorer.service`, then starts
  or restarts it as your user. Keep the checkout and virtual environment in place.
  For settings normally exported in your shell, put systemd-compatible
  `KEY=value` lines in the optional, git-ignored `.env.explorer` at the checkout
  root. Restrict its permissions with `chmod 600 .env.explorer`. Restart after edits.
- Run `./tools/start_explorer.sh` for a detached process that survives SSH
  disconnects. It inherits the shell environment, prints the stop command and
  appends to `logs/explorer.log`. Stop it before installing the service.
  Use `--foreground` for interactive debugging.

Set `EXPLORER_HOST` and `EXPLORER_PORT` in the service file's environment
(`.env.explorer`) or in your shell for manual launches.

```sh
systemctl status researcher-explorer
sudo journalctl -u researcher-explorer -f
sudo systemctl restart researcher-explorer
sudo systemctl disable --now researcher-explorer
```

## Using Explorer

Select a pipeline stage to inspect its outcome, changes, state and artifacts.
The progression list follows the selected loop. Copy link preserves the selection.

- New framework runs save stage snapshots in `dev/state/<profile>/history`.
  Repeated visits appear separately. Runs may be grouped by direction when campaign IDs are missing.
- Archives show saved evidence order. Missing transitions cannot be recovered.
- Record tools expose backend details. Record sections are not execution traces.
- Execution jobs require the optional execution SDK. Their pipeline includes pending stages.

State and artifacts may contain sensitive data.
Run `node navigator/browser_test.mjs` with Node 22 and Edge against a populated server
with a multi-loop run and a saved record. Set CHROME_BIN for another Chromium executable.

## Semantic workspace

The opt-in `/ui` route renders versioned, host-validated semantic presentations
through the shared component registry. The existing `/` workspace is still the
default and remains the rollback option. The new workspace implements the
saved-record inspector and handoff/proposal-seed editors, archive Ask with
source navigation, system inventory/diagnostics and scan-confirm-delete, plus
scoped lineage and evidence. On mobile, expand **Run tools** for original
evidence, state/changes, record tools, Ask and Copy link. Record sections
are not an execution timeline; state/changes require actual recorded stages.
The [UX audit](../docs/ux/06-final-audit.md) records tested parity and limitations;
no live deployment is implied.
No provider changes are required for legacy views. See the
[normative UX specification](../docs/ux-engineering.md) and the
[public semantic extension guide](../docs/extensibility/semantic-presentation.md).

To develop and test the semantic workspace from the repository root:

```sh
npm ci
npm run check:generated
npm run build:ui
npm run check:boundaries
npm run test:compiler
npx playwright install --with-deps chromium
npm run test:ui
```

The compiled browser modules are checked in so production deployment does not
need Node. Browser tests use isolated synthetic fixtures and never run research
experiments or access live providers. `PYTHON` selects the test Python environment
(with `.[graph,test]` installed), and `CHROME_BIN` optionally selects a local
Chromium executable. CI uses the Playwright-pinned Chromium and Liberation Sans
font. The visual snapshots are restored from tracked base64 text; deliberate
visual updates require generating, reviewing and explicitly capturing the
new screenshots with `python tools/ui_visual_baselines.py --capture`.

The browser test fixture executes actual local SDK/provider subprocesses,
journal/history and queue projections, isolated saved-record and artifact
services, and a synthetic archive answer; it does not invoke a paid AI
provider. Destructive maintenance tests affect only disposable fixture objects.
Explicitly verify any real storage, execution or provider integrations on your
own sanitized test deployment before switching defaults.
