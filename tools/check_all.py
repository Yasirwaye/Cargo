"""Check the WHOLE system in one go and say plainly what passed and what did not.

    python tools/check_all.py             everything (about 6 minutes)
    python tools/check_all.py --quick     without the slow parts (Phase 0 prototype tests and the 10,000-shipment timing)
    python tools/check_all.py --server    also check the deployed test server (needs the internet and your owner token)

Exit code 0 means everything passed. Run it after any change, and before a release.
"""
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
SERVER = "https://labuuh-cargo-test.yasirwaye.workers.dev"


def run(title: str, command: list, must_contain: str = None) -> tuple:
    start = time.time()
    print(f"\n=== {title}", flush=True)
    result = subprocess.run(command, cwd=ROOT, env=ENV, capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    names = [line for line in output.splitlines() if line.startswith(("FAIL:", "ERROR:"))]
    tail = "\n".join((names + ["..."] if names else []) + output.splitlines()[-6:])
    ok = result.returncode == 0 and (must_contain is None or must_contain in output)
    print(tail, flush=True)
    print(f"--- {'PASSED' if ok else 'FAILED'} in {time.time() - start:.0f}s", flush=True)
    return title, ok


def stop_strays() -> None:
    subprocess.run(["pkill", "-f", "workerd"], capture_output=True)
    time.sleep(2)


def main() -> int:
    quick, server = "--quick" in sys.argv, "--server" in sys.argv
    py = sys.executable
    results = []
    stop_strays()
    results.append(run("The cloud database and the app's database have the same shape", [py, "tools/build_cloud_schema.py", "--check"]))
    results.append(run("The program starts (what the installer build runs)", [py, "app.py", "--selftest"], '"selftest": "ok"'))
    results.append(run("The phone page's script runs in a fake browser", ["node", "tests/js/viewer_page_smoke.js", "cloud/src/viewer.html"], "viewer page smoke ok"))
    results.append(run("The owner console's script runs in a fake browser", ["node", "tests/js/admin_page_smoke.js", "cloud/src/dashboard.html"], "admin page smoke ok"))
    results.append(run("All automated tests of the app, server, screens, printing, reports, security, recovery (each starts a real local server)",
                       [py, "-m", "unittest", "discover", "-s", "tests", "-t", "."]))
    stop_strays()
    if not quick:
        results.append(run("The Phase 0 prototype tests", [py, "-m", "unittest", "discover", "-s", "phase0", "-t", ".", "-p", "test_*.py"]))
        results.append(run("Speed with 10,000 shipments", [py, "tools/perf.py", "10000"], "All fast enough."))
        stop_strays()
    if server:
        results.append(run("The deployed test server (makes and deletes a throw-away company)", [py, "tools/cloud_measure.py", SERVER, "--smoke"]))
    print("\n" + "=" * 70)
    for title, ok in results:
        print(("  PASSED  " if ok else "  FAILED  ") + title.split(" (")[0])
    failed = [t for t, ok in results if not ok]
    print("\nEVERYTHING PASSED." if not failed else f"\n{len(failed)} CHECK(S) FAILED: look at the lines above marked FAILED.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
