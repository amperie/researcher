"""Run the historical browser smoke against a disposable actual Explorer."""
from argparse import ArgumentParser
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--chrome", default=os.getenv("CHROME_BIN"),
                        help="Chromium-compatible executable (or wrapper)")
    args = parser.parse_args()
    chrome = args.chrome or shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome:
        parser.error("Install Chromium or set CHROME_BIN")
    with TemporaryDirectory(prefix="researcher-browser-smoke-") as temp:
        root = Path(temp)
        home, dev, journals, profiles, queue = [root / n for n in ("home", "dev", "journals", "profiles", "queue")]
        for folder in (home, dev, journals, profiles, queue):
            folder.mkdir()
        mapping = home / ".config/researcher/storage.json"
        mapping.parent.mkdir(parents=True)
        mapping.write_text(json.dumps({str(ROOT/"dev"):str(dev)}))
        env = {k: v for k,v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "LANG", "LC_ALL", "LD_LIBRARY_PATH", "TEMP", "TMP", "TMPDIR")}
        env.update(HOME=str(home), DEV_ROOT=str(dev), RESEARCHER_JOURNALS=str(journals),
                   RESEARCHER_PROFILES=str(profiles), RESEARCHER_EXECUTION_HOME=str(queue),
                   RESEARCHER_EXPLORERS="", RESEARCHER_PRIMARY_EXPLORER="", CHROME_BIN=chrome,
                   NO_PROXY="127.0.0.1,localhost", no_proxy="127.0.0.1,localhost")
        subprocess.run([sys.executable,"-S","-m","researcher",str(ROOT/"examples/mae.json"),
                        "--db",str(journals/"example.db")],cwd=ROOT,env=env,check=True,
                       stdout=subprocess.DEVNULL)
        # Pick an ephemeral local port. Bind race is harmless in the disposable
        # smoke: the readiness check fails rather than reaching a remote server.
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        log = root/"web.log"
        with log.open("wb") as stream:
            app=subprocess.Popen([sys.executable,"-m","uvicorn","web.app:app","--host","127.0.0.1",
                                  "--port",str(port)],cwd=ROOT,env=env,stdout=stream,stderr=subprocess.STDOUT)
            try:
                deadline=time.monotonic()+40
                while True:
                    if app.poll() is not None or time.monotonic()>deadline:
                        raise RuntimeError("Disposable Explorer failed to start")
                    try:
                        with urlopen(url+"/workspace/runs",timeout=1) as response:
                            data=json.load(response)
                        if any(row["id"]=="journal-example" for row in data["runs"]):
                            break
                    except (OSError, ValueError, KeyError):
                        pass
                    time.sleep(.2)
                subprocess.run(["node",str(ROOT/"navigator/browser_test.mjs"),url],
                               cwd=ROOT,env=env,check=True,timeout=120)
            except BaseException:
                print(log.read_text(errors="replace"),file=sys.stderr)
                raise
            finally:
                if app.poll() is None:
                    app.terminate()
                    try:
                        app.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        app.kill();app.wait()


if __name__=="__main__":
    main()
