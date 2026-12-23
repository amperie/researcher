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
