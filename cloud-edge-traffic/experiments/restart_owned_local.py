"""Restart only this checkout's idle local runtime; never touch another app."""

import json
import os
import subprocess
import sys
import urllib.request
from pathlib import Path

import psutil


def main():
    root_path = Path(__file__).resolve().parents[1]
    assert Path.cwd() == root_path
    with urllib.request.urlopen("http://127.0.0.1:8080/api/live", timeout=5) as response:
        assert json.load(response)["status"] != "running", "Keep the current native run"
    matches = []
    for process in psutil.process_iter(["cmdline", "cwd", "ppid"]):
        try:
            if "runtime.app" in (process.info["cmdline"] or []) and process.info["cwd"] == str(
                root_path
            ):
                matches.append(process)
        except psutil.Error:
            continue
    ids = {p.pid for p in matches}
    roots = [p for p in matches if p.ppid() not in ids]
    assert len(roots) == 1, "Ambiguous project process ownership"
    process = roots[0]
    children = process.children(recursive=True)
    for child in reversed(children):
        try:
            child.terminate()
        except psutil.NoSuchProcess:
            pass
    process.terminate()
    _, alive = psutil.wait_procs([process, *children], timeout=5)
    assert not alive, "Owned services have not stopped; keep their ports intact"
    for line in (root_path / "work/research.env").read_text(encoding="utf-8").splitlines():
        key, value = line.split("=", 1)
        os.environ[key] = value
    os.environ["PLANNING_BACKEND"] = "inline"
    print("Restarting only this local checkout", flush=True)
    raise SystemExit(subprocess.call([sys.executable, "-B", "-m", "runtime.app"], env=os.environ))


if __name__ == "__main__":
    main()
