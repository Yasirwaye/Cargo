"""Phase 0 trial against the DEPLOYED prototype Worker: measures CPU and wall time per request as Cloudflare itself reports them.

    python -m phase0.sync.cloud_trial https://labuuh-cargo-proto.<account>.workers.dev
Uses only invented data and the invented computers C-A, C-B and C-LATE seeded in the prototype database.
"""
import json
import statistics
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from phase0.common import WORK, metric, scratch
from phase0.encryption import keystore
from phase0.lock import lockstate
from phase0.sync.client import Computer, Offline

CLOUD = Path(__file__).resolve().parents[1] / "cloud"
PUBLIC_HEX = (WORK / "test_signing_pub.hex").read_text().strip()
KEY = keystore.new_key()
LOG = []   # (label, method, path, status, client_ms)


class Timed(Computer):
    label = ""

    def _call(self, method, path, body=None, headers=None, timeout=20):
        start = time.perf_counter()
        status = 200
        try:
            return super()._call(method, path, body, headers, timeout)
        except Offline as error:
            status = int(str(error).split()[-1]) if "answered" in str(error) else 0
            raise
        finally:
            LOG.append((self.label, method, path.split("?")[0], status, (time.perf_counter() - start) * 1000))


def raw(label, method, base, path, body=None, headers=None):
    request = urllib.request.Request(base + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={"Content-Type": "application/json", "User-Agent": "LabuuhCargo/0.0-proto", **(headers or {})})
    start = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=20) as reply:
            status, data = reply.status, json.loads(reply.read() or b"{}")
    except urllib.error.HTTPError as error:
        status, data = error.code, (json.loads(error.read() or b"{}") if error.headers.get("content-type", "").startswith("application/json") else {})
    LOG.append((label, method, path.split("?")[0], status, (time.perf_counter() - start) * 1000))
    return status, data


def scenario(base: str) -> dict:
    folder = scratch("cloud_trial")
    a, b = Timed(folder, KEY, "C-A", base), Timed(folder, KEY, "C-B", base)
    findings = {}
    a.label = b.label = "blocks"
    a.ensure_numbers()
    b.ensure_numbers()

    a.label = "push 10 changes"
    for _ in range(5):
        a.create_shipment(a.create_customer("t"))
    a.push()
    a.label = "push 50 changes (customer+shipment)"
    for _ in range(25):
        a.create_shipment(a.create_customer("t"))
    a.push()
    sids = [r[0] for r in a.conn.execute("SELECT id FROM shipments")]
    a.label = "push 50 payments"
    for i in range(50):
        a.add_payment(sids[i % len(sids)], 1000 + i, "KES" if i % 2 else "USD", "cash")
    a.push()
    a.label = "push 50 status events"
    for sid in sids[:25]:
        a.add_event(sid, "RECEIVED")
        a.add_event(sid, "PACKED")
    a.push()
    a.label = "push 50 conflicting weight edits"
    for sid in sids[:25]:
        a.update_shipment(sid, weight_g=1111)
        a.update_shipment(sid, notes="n")
    a.push()

    b.label = "pull (up to 200 changes)"
    b.pull()
    findings["b_received"] = {t: b.count(t) for t in ("customers", "shipments", "payments", "shipment_events")}
    findings["identical"] = a.digest() == b.digest() or (a.pull() and a.digest() == b.digest())

    # resend the first 50 payloads: every one must be recognised as already done
    payloads = [json.loads(p) for (p,) in a.conn.execute("SELECT payload FROM outbox ORDER BY n LIMIT 50")]
    status, data = raw("resend 50 (all duplicates)", "POST", base, "/api/v1/push", {"mutations": payloads}, {"X-Machine-Id": "C-A"})
    findings["resend_all_duplicates"] = status == 200 and all(r.get("duplicate") for r in data["results"])

    # the test-only header must be ignored in production (TEST_MODE is off)
    status, _ = raw("test header ignored", "POST", base, "/api/v1/push", {"mutations": []}, {"X-Machine-Id": "C-A", "X-Test-Drop-After-Commit": "1"})
    findings["test_header_ignored_in_production"] = status == 200
    findings["admin_test_routes_absent"] = raw("admin route", "POST", base, "/admin/test/license", {"machine_id": "C-A", "expires_at": "2099-01-01"})[0] in (401, 404)

    # licence signed by the edge, verified here with the public key only
    status, data = raw("licence", "GET", base, "/api/v1/license", None, {"X-Machine-Id": "C-A"})
    state = lockstate.evaluate(data["token"], "C-A", PUBLIC_HEX, time.time(), 0.0, __import__("datetime").date(2027, 6, 1))
    findings["edge_signed_licence_verifies"] = (status, state.name) == (200, "ACTIVE")
    status, data = raw("licence expired", "GET", base, "/api/v1/license", None, {"X-Machine-Id": "C-LATE"})
    findings["expired_computer_is_locked"] = lockstate.evaluate(data["token"], "C-LATE", PUBLIC_HEX, time.time(), 0.0, __import__("datetime").date.today()).name == "LOCKED"
    status, data = raw("locked push", "POST", base, "/api/v1/push", {"mutations": []}, {"X-Machine-Id": "C-LATE"})
    findings["locked_push_refused"] = (status, data.get("locked")) == (403, True)

    # phone viewer on the real edge
    status, data = raw("viewer login", "POST", base, "/api/v1/view/login", {"viewer_id": "boss", "pin": "4821"})
    token = data.get("token", "")
    auth = {"Authorization": "Bearer " + token}
    status, data = raw("viewer search", "GET", base, "/api/v1/view/shipments?q=LBC", None, auth)
    findings["viewer_reads"] = status == 200 and len(data.get("shipments", [])) > 0
    findings["viewer_write_refused"] = all(raw("viewer write", m, base, p, {"x": 1}, auth)[0] in (401, 405)
                                           for m, p in (("POST", "/api/v1/view/shipments"), ("PUT", "/api/v1/view/shipments"), ("DELETE", "/api/v1/view/shipments"),
                                                        ("POST", "/api/v1/push"), ("POST", "/api/v1/blocks")))
    findings["viewer_wrong_pin_refused"] = raw("viewer wrong pin", "POST", base, "/api/v1/view/login", {"viewer_id": "boss", "pin": "0000"})[0] == 401
    return findings


def read_tail(path: Path) -> list:
    text, decoder, events, i = path.read_text(), json.JSONDecoder(), [], 0
    while i < len(text):
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            break
        obj, i = decoder.raw_decode(text, i)
        events.append(obj)
    return events


def main() -> int:
    base = sys.argv[1].rstrip("/")
    tail_file = WORK / "tail_trial.jsonl"
    with open(tail_file, "w") as out:
        tail = subprocess.Popen(["npx", "wrangler", "tail", "labuuh-cargo-proto", "--config", "wrangler.deploy.jsonc", "--format", "json"],
                                cwd=CLOUD, stdout=out, stderr=subprocess.DEVNULL, env={**__import__("os").environ, "WRANGLER_HIDE_BANNER": "true"})
        time.sleep(12)  # let the live log attach
        findings = scenario(base)
        time.sleep(10)
        tail.terminate()
        tail.wait(timeout=10)
    events = [e for e in read_tail(tail_file) if "request" in e.get("event", {})]
    by_path = {}
    for e in events:
        url = e["event"]["request"]["url"]
        key = (e["event"]["request"]["method"], "/" + url.split("/", 3)[3].split("?")[0])
        by_path.setdefault(key, []).append(e)
    print(f"\nrequests seen by Cloudflare: {len(events)}   requests sent: {len(LOG)}")
    print(f"{'what':42} {'status':>6} {'client ms':>10} {'CPU ms (Cloudflare)':>20} {'wall ms':>8}")
    ordered = sorted((e for e in events), key=lambda e: e["eventTimestamp"])
    sent = [row for row in LOG]
    if len(ordered) == len(sent):
        for (label, method, path, status, ms), e in zip(sent, ordered):
            print(f"{label[:42]:42} {status:>6} {ms:>10.0f} {e['cpuTime']:>20} {e['wallTime']:>8}")
        cpu = {label: max(e["cpuTime"] for (l, *_), e in zip(sent, ordered) if l == label) for label in {r[0] for r in sent}}
        worst = max(e["cpuTime"] for e in ordered)
        metric("P0-5", "worst CPU time of any request on Cloudflare (free limit is 10 ms)", worst, "ms")
        for label in ("push 10 changes", "push 50 changes (customer+shipment)", "push 50 payments", "push 50 status events", "push 50 conflicting weight edits", "pull (up to 200 changes)", "licence", "viewer search"):
            if label in cpu:
                metric("P0-5", f"CPU time, {label}", cpu[label], "ms")
        errors = [e for e in ordered if e["outcome"] != "ok"]
        metric("P0-5", "requests that did not finish normally (e.g. limit exceeded)", len(errors))
        for e in errors:
            print("  NOT OK:", e["outcome"], e["event"]["request"]["url"])
    else:
        print("The counts differ, so the rows cannot be paired; grouped by route instead:")
        for key, items in sorted(by_path.items()):
            print(f"  {key[0]:5} {key[1]:28} n={len(items):3} max CPU {max(i['cpuTime'] for i in items)} ms   outcomes {sorted({i['outcome'] for i in items})}")
    print("\nchecks:")
    for name, ok in findings.items():
        print(f"  {'PASS' if ok is True or (isinstance(ok, dict)) else 'FAIL'}  {name}  {ok if isinstance(ok, dict) else ''}")
    return 0 if all(v is True or isinstance(v, dict) for v in findings.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
