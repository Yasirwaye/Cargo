"""Starts the prototype Worker on this computer with a fresh local D1 database, for the tests."""
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from phase0.common import WORK

CLOUD = Path(__file__).resolve().parents[1] / "cloud"   # phase0/cloud, the prototype Worker
PORT = 8799
URL = f"http://127.0.0.1:{PORT}"


NPX = shutil.which("npx") or "npx"   # npx.cmd on Windows


def run(*args):
    return subprocess.run([NPX, "wrangler", *args], cwd=CLOUD, capture_output=True, text=True, timeout=120)


def kill_strays():
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/IM", "workerd.exe"], capture_output=True)
    else:
        subprocess.run(["pkill", "-f", "workerd"], capture_output=True)


def port_is_answering() -> bool:
    try:
        urllib.request.urlopen(URL + "/health", timeout=1)
        return True
    except OSError:
        return False


def wait_for_port_to_be_free(seconds: float = 20) -> None:
    deadline = time.time() + seconds
    while port_is_answering() and time.time() < deadline:
        time.sleep(0.5)


class LocalWorker:
    def __init__(self, devices: list, variables: dict = None):
        """devices: (machine_id, tenant_id, branch_id) tuples to register as ACTIVE."""
        self.devices, self.state, self.process, self.variables = devices, WORK / "worker_state", None, variables or {}

    def start(self):
        self.state = WORK / f"worker_state-{os.getpid()}-{time.time_ns()}"   # always a new folder (Windows keeps files open)
        self.state.mkdir(parents=True)
        wait_for_port_to_be_free()
        seed = (CLOUD / "schema.sql").read_text() + "\n" + "\n".join(
            f"INSERT INTO devices (machine_id, tenant_id, branch_id) VALUES ('{m}', '{t}', '{b}');" for m, t, b in self.devices)
        seed_file = self.state / "seed.sql"
        seed_file.write_text(seed)
        out = run("d1", "execute", "DB", "--local", "--persist-to", str(self.state), "--file", str(seed_file))
        if out.returncode:
            raise RuntimeError(f"could not create the local database: {out.stdout[-500:]} {out.stderr[-500:]}")
        self.log = open(self.state / "worker.log", "w")
        self.process = subprocess.Popen([NPX, "wrangler", "dev", "--local", "--ip", "127.0.0.1", "--port", str(PORT),
                                         "--persist-to", str(self.state),
                                         *[arg for k, v in self.variables.items() for arg in ("--var", f"{k}:{v}")]], cwd=CLOUD, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(120):
            try:
                with urllib.request.urlopen(URL + "/health", timeout=1):
                    return
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        raise RuntimeError("The Worker did not start: " + (self.state / "worker.log").read_text()[-800:])

    def stop(self):
        if self.process:
            if sys.platform == "win32":      # npx.cmd starts node, which starts workerd: stop the whole tree
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(self.process.pid)], capture_output=True)
            else:
                self.process.terminate()
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        if getattr(self, "log", None):
            self.log.close()
        kill_strays()   # wrangler starts child processes; make sure the port is free
        wait_for_port_to_be_free()

    def query(self, sql: str) -> list:
        sql = " ".join(sql.split())      # Windows' npx.cmd cuts a command at the first line break
        out = run("d1", "execute", "DB", "--local", "--persist-to", str(self.state), "--json", "--command", sql)
        import json
        return json.loads(out.stdout)[0]["results"]
