"""Runs the real Phase 1 Worker on this computer with a fresh local copy of the cloud database, for the tests."""
import base64
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

ROOT = Path(__file__).resolve().parents[1]
CLOUD = ROOT / "cloud"
WORK = ROOT / "tests" / "_work"
PORT = 8788
URL = f"http://127.0.0.1:{PORT}"

# a throwaway licence-signing key for the tests only
SIGNING_KEY = Ed25519PrivateKey.generate()
SIGNING_PUBLIC_HEX = SIGNING_KEY.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw).hex()
ADMIN_TOKEN = "test-owner-token-not-for-production"
SIGNING_PRIVATE_B64 = base64.b64encode(SIGNING_KEY.private_bytes(serialization.Encoding.DER, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())).decode()


NPX = shutil.which("npx") or "npx"   # on Windows this is npx.cmd


def wrangler(*args, timeout=90):
    return subprocess.run([NPX, "wrangler", *args], cwd=CLOUD, capture_output=True, text=True, timeout=timeout, env={**os.environ, "WRANGLER_HIDE_BANNER": "true"})


def kill_strays() -> None:
    """wrangler leaves its engine running when it is stopped."""
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/F", "/IM", "workerd.exe"], capture_output=True)
    else:
        subprocess.run(["pkill", "-f", "workerd"], capture_output=True)


def q(value) -> str:
    """A SQL literal, for building test data."""
    if value is None:
        return "NULL"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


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


class Cloud:
    def __init__(self, variables: dict = None):
        self.state = WORK / "cloud_state"
        self.variables = {"LICENSE_KEY": SIGNING_PRIVATE_B64, "LICENSE_PUBLIC_KEY": SIGNING_PUBLIC_HEX, "VIEWER_SECRET": "test-viewer-secret-not-for-production",
                          "ADMIN_TOKEN_HASH": hashlib.sha256(ADMIN_TOKEN.encode()).hexdigest(), **(variables or {})}
        self.process = None

    def start(self):
        self.state = WORK / f"cloud_state-{os.getpid()}-{time.time_ns()}"   # always a new folder: Windows keeps files open after a stop
        self.state.mkdir(parents=True)
        wait_for_port_to_be_free()
        if port_is_answering():
            raise RuntimeError(f"Port {PORT} is already answering: an earlier Worker was not stopped.")
        everything = self.state / "all-migrations.sql"
        everything.write_text("\n".join(f.read_text(encoding="utf-8") for f in sorted((CLOUD / "migrations").glob("[0-9][0-9][0-9][0-9]_*.sql"))))
        out = wrangler("d1", "execute", "DB", "--local", "--persist-to", str(self.state), "--file", str(everything))
        if out.returncode:
            raise RuntimeError(f"could not create the local cloud database: {out.stdout[-600:]} {out.stderr[-600:]}")
        self.log = open(self.state / "worker.log", "w")
        self.process = subprocess.Popen([NPX, "wrangler", "dev", "--local", "--ip", "127.0.0.1", "--port", str(PORT), "--persist-to", str(self.state),
                                         *[a for k, v in self.variables.items() for a in ("--var", f"{k}:{v}")]],
                                        cwd=CLOUD, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(160):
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
        kill_strays()
        wait_for_port_to_be_free()
        shutil.rmtree(getattr(self, "state", ""), ignore_errors=True)          # each run used about 12 MB and nothing removed it: hundreds of runs filled a disk

    def execute(self, sql: str) -> None:
        file = self.state / f"run-{time.time_ns()}.sql"
        file.write_text(sql)
        out = wrangler("d1", "execute", "DB", "--local", "--persist-to", str(self.state), "--file", str(file))
        file.unlink(missing_ok=True)
        if out.returncode:
            raise RuntimeError(f"SQL failed: {out.stdout[-600:]} {out.stderr[-600:]}\n{sql[:300]}")

    def query(self, sql: str) -> list:
        sql = " ".join(sql.split())      # Windows' npx.cmd cuts a command at the first line break
        out = wrangler("d1", "execute", "DB", "--local", "--persist-to", str(self.state), "--json", "--command", sql)
        if out.returncode:
            raise RuntimeError(f"query failed: {out.stdout[-600:]} {out.stderr[-600:]}")
        return json.loads(out.stdout)[0]["results"]

    # ---- test data ----------------------------------------------------------------------------------------------
    def company(self, tenant: str, branch: str = "NBO", users: dict = None, prefix: str = "LBC", max_devices: int = 4, extra_branches: dict = None) -> None:
        """users: {id: role}. Branch ids are '<tenant>-<code>'."""
        sql = [f"INSERT INTO tenants (id, name, reference_prefix, max_devices_per_branch, created_at) VALUES ({q(tenant)}, {q('Company ' + tenant)}, {q(prefix)}, {max_devices}, '2026-01-01T00:00:00Z');"]
        for code, name in {branch: "Nairobi", **(extra_branches or {})}.items():
            bid = f"{tenant}-{code}"
            sql.append(f"INSERT INTO branches (id, tenant_id, branch_id, code, name) VALUES ({q(bid)}, {q(tenant)}, {q(bid)}, {q(code)}, {q(name)});")
        for uid, role in (users or {}).items():
            sql.append(f"INSERT INTO users (id, tenant_id, branch_id, name, role, created_at) VALUES ({q(uid)}, {q(tenant)}, {q(tenant + '-' + branch)}, {q(uid)}, {q(role)}, '2026-01-01T00:00:00Z');")
        self.execute("\n".join(sql))

    def code_sql(self, tenant: str, branch: str, plain: str, licence_expires: str = "2099-12-31", valid_until: str = "2099-01-01T00:00:00Z") -> str:
        digest = hashlib.sha256(plain.upper().encode()).hexdigest()
        return f"INSERT INTO enrolment_codes (code_hash, tenant_id, branch_id, label, licence_expires_at, expires_at) VALUES ({q(digest)}, {q(tenant)}, {q(tenant + '-' + branch)}, 'test PC', {q(licence_expires)}, {q(valid_until)});"

    def code(self, tenant: str, branch: str, plain: str, **options) -> str:
        self.execute(self.code_sql(tenant, branch, plain, **options))
        return plain

    def codes(self, tenant: str, branch: str, how_many: int) -> list:
        """Many one-time codes in a single database call (each call takes about two seconds)."""
        plain = [f"CODE-{tenant}-{n:04d}" for n in range(1, how_many + 1)]
        self.execute("\n".join(self.code_sql(tenant, branch, p) for p in plain))
        return plain


def admin_call(method: str, path: str, body: dict = None, token: str = ADMIN_TOKEN):
    """The owner dashboard's API. Returns (status, json)."""
    import urllib.error
    request = urllib.request.Request(URL + "/admin/api/" + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "LabuuhCargo/test"})
    try:
        with urllib.request.urlopen(request) as reply:
            return reply.status, json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")
