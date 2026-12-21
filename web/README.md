# Researcher explorer

For a Windows deployment with encrypted connection settings, run `pwsh -File tools/start_explorer.ps1`. For a local example, run `python -m web` from the repository root and open http://127.0.0.1:8091.
The legacy `navigator.app:app` entry point serves the same UI.

Select a pipeline stage to inspect its outcome, changes, state and artifacts.
The progression list follows the selected loop. Copy link preserves the selection.

- New framework runs save stage snapshots in `dev/state/<profile>/history`.
  Repeated visits appear separately. Runs may be grouped by direction when campaign IDs are missing.
- Archives show saved evidence order. Missing transitions cannot be recovered.
- Record tools expose backend details. Record sections are not execution traces.
- Execution jobs require the optional execution SDK. Their pipeline includes pending stages.

Keep the explorer local. State and artifacts may contain sensitive data.
Run `node navigator/browser_test.mjs` with Node 22 and Edge against a populated server
with a multi-loop run and a saved record. Set CHROME_BIN for another Chromium executable.
