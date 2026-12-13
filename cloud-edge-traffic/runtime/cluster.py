import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import psutil

ROOT = Path(__file__).resolve().parents[1]


class Cluster:
    def __init__(self, cloud_url=None):
        self.cloud_url = cloud_url or "http://127.0.0.1:8000"
        self.external_cloud = bool(cloud_url)
        self.processes = {}
        self.logs = []
        self.edge_urls = {f"J{i}": f"http://127.0.0.1:{8100 + i}" for i in range(1, 5)}
        self.region_urls = {
            r: f"http://127.0.0.1:{8201 + i}" for i, r in enumerate(("RA", "RB", "RC", "RD"))
        }

    def spawn(self, name, args):
        folder = ROOT / "work" / "services"
        folder.mkdir(parents=True, exist_ok=True)
        log = (folder / f"{name}.log").open("a", encoding="utf-8")
        self.logs.append(log)
        env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        # Bypass Windows venv launcher: own the real service process, not its stub.
        self.processes[name] = subprocess.Popen(
            [sys._base_executable, "-B", *args],
            cwd=ROOT,
            stdout=log,
            stderr=log,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )

    def stop(self, process):
        try:
            children = psutil.Process(process.pid).children(recursive=True)
            for child in reversed(children):
                try:
                    child.terminate()
                except psutil.NoSuchProcess:
                    pass
            psutil.wait_procs(children, timeout=5)
        except psutil.NoSuchProcess:
            pass
        if process.poll() is None:
            process.terminate()
        process.wait(timeout=10)

    def cloud(self, enabled):
        if self.external_cloud:
            raise ValueError("remote cloud lifecycle is owned by its deployment")
        if not enabled:
            process = self.processes.pop("cloud", None)
            if process:
                self.stop(process)
        elif "cloud" not in self.processes or self.processes["cloud"].poll() is not None:
            self.spawn(
                "cloud",
                [
                    "-m",
                    "services.cloud.app",
                    "--database",
                    str(ROOT / "work" / "services" / "cloud.db"),
                ],
            )
            self.wait(self.cloud_url)

    def wait(self, url):
        for _ in range(80):
            try:
                with urllib.request.urlopen(url + "/health", timeout=0.3):
                    return
            except OSError:
                time.sleep(0.1)
        raise RuntimeError("Service failed to start: " + url)

    def start(self):
        # Never mistake an unrelated listener for a service launched by this checkout.
        ports = [
            int(url.rsplit(":", 1)[1]) for url in {**self.edge_urls, **self.region_urls}.values()
        ]
        if not self.external_cloud:
            ports.append(8000)
        for port in ports:
            with socket.socket() as probe:
                probe.settimeout(0.2)
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    raise RuntimeError(f"Port {port} is already occupied; stop that service first")
        if not self.external_cloud:
            self.cloud(True)
        else:
            self.wait(self.cloud_url)
        for junction, url in self.edge_urls.items():
            self.spawn(
                junction,
                [
                    "-m",
                    "services.edge.app",
                    "--port",
                    url.rsplit(":", 1)[1],
                    "--intersection-id",
                    junction,
                    "--cloud-url",
                    self.cloud_url,
                ],
            )
            self.wait(url)

        for region, url in self.region_urls.items():
            self.spawn(
                region,
                ["-m", "services.region.app", "--region", region, "--port", url.rsplit(":", 1)[1]],
            )
            self.wait(url)

    def close(self):
        for process in self.processes.values():
            if process.poll() is None:
                self.stop(process)
        self.processes.clear()
        for log in self.logs:
            log.close()

    def resources(self):
        rows = {}
        for name, process in self.processes.items():
            try:
                p = psutil.Process(process.pid)
                members = [p, *p.children(recursive=True)]
                cpu = sum(sum(child.cpu_times()[:2]) for child in members)
                rss = sum(child.memory_info().rss for child in members)
                rows[name] = {
                    "pid": process.pid,
                    "cpu_seconds": round(cpu, 4),
                    "rss_mb": round(rss / 1048576, 2),
                }
            except psutil.Error:
                rows[name] = {"status": "stopped"}
        p = psutil.Process()
        rows["runner"] = {
            "cpu_seconds": round(sum(p.cpu_times()[:2]), 4),
            "rss_mb": round(p.memory_info().rss / 1048576, 2),
        }
        for child in p.children(recursive=True):
            try:
                if child.name().lower() in ("sumo.exe", "sumo"):
                    rows["sumo"] = {
                        "cpu_seconds": round(sum(child.cpu_times()[:2]), 4),
                        "rss_mb": round(child.memory_info().rss / 1048576, 2),
                    }
            except psutil.Error:
                pass
        return rows
