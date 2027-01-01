"""Try the whole system on ONE laptop, with no internet and nothing deployed.

    python tools/demo.py            # a local server + a demo company + two app windows (two "computers" at the same branch)
    python tools/demo.py --pcs 3    # three windows
    python tools/demo.py --empty    # no sample shipments

It starts the real Worker on this computer (a throw-away database), makes a demo company with five staff, puts a few sample shipments in, and opens the app
once per "computer", each with its own data folder, so you can watch a change made in one window appear in the other within a minute (or press Sync now).
Everything is deleted when you close the last window. Sign in with owner@demo.test (or manager@, counter@, warehouse@, accountant@ demo.test) and the password printed when it starts.
"""
import argparse
import os
import signal
import subprocess
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app_context import AppContext  # noqa: E402
from database.queries import customers, manifests, operations, payments, rates, shipments  # noqa: E402
from sync.cycle import run_cycle  # noqa: E402
from tests.cloud_fixture import PORT, URL, Cloud, admin_call, kill_strays  # noqa: E402

ROLES = ("owner", "manager", "counter", "warehouse", "accountant")
RECIPIENT_NAMES = ("Amina Hassan", "Abdi Warsame", "Hodan Yusuf", "Mohamed Ali Omar", "Fadumo Ahmed", "Ismail Duale", "Sagal Farah", "Yusuf Abdullahi", "Halima Nur", "Abdirahman Jama",
                   "Khadija Osman", "Ahmed Mohamud", "Ifrah Said", "Hassan Guled", "Nasra Ibrahim", "Omar Sheikh Ali")
RECIPIENT = {"name": "Amina Hassan", "phone": "+252 61 000 0000", "address": "Hodan district", "city": "Mogadishu", "country": "Somalia"}


def machine_id(n: int) -> str:
    return f"LBC-PC-DE00-{n:04X}"          # the server only accepts this format


DEMO_PASSWORD = "demo1234"


def seed(folder: Path, code: str, staff: dict) -> None:
    """Enrol the first computer and put a few shipments in, the way a counter clerk would."""
    ctx = AppContext(folder, machine_id=machine_id(1))
    ctx.enroll(URL, code)
    run_cycle(ctx)
    manager, counter = staff["manager"], staff["counter"]
    rates.set_rate(ctx.db, manager, "129.5")
    cid = customers.create_customer(ctx.db, counter, "Ali Mohamed", "0700 111 222")
    package = {"weight_g": 3200, "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": "Clothes", "fragile": False}
    for index, (carrier, tracking) in enumerate((("DHL", "DHL-1001"), ("DHL", "DHL-1002"), ("Aramex", "ARX-2001"), ("", ""))):
        made = shipments.create_shipment(ctx.db, counter, cid, {**RECIPIENT, "name": RECIPIENT_NAMES[(index + 1) % len(RECIPIENT_NAMES)]}, [package], [{"kind": "freight", "amount_minor": 450000}], "KES",
                                         year=ctx.year(), carrier=carrier, tracking_no=tracking)
        if index < 3:                                              # three are already packed and ready for a manifest
            for step in ("RECEIVED", "PACKED"):
                shipments.add_event(ctx.db, counter, made["id"], step)
    run_cycle(ctx)


def seed_training(folder: Path, staff: dict, machine: str = None) -> None:
    """Forty made-up shipments in every state, for training sessions and for trying every screen."""
    import random
    rng = random.Random(7)
    ctx = AppContext(folder, machine_id=machine or machine_id(1))
    counter, warehouse, manager = staff["counter"], staff["warehouse"], staff["manager"]
    year = ctx.year()
    package = lambda: {"weight_g": rng.randint(800, 9000), "length_mm": 400, "width_mm": 300, "height_mm": 250, "description": rng.choice(["Clothes", "Shoes", "Books", "Spare parts"]), "fragile": rng.random() < 0.2}  # noqa: E731
    people = [customers.create_customer(ctx.db, counter, f"{n} {s}", f"07{rng.randint(10000000, 99999999)}") for n, s in
              (("Ali", "Mohamed"), ("Fatuma", "Noor"), ("John", "Otieno"), ("Mary", "Wanjiru"), ("Hassan", "Abdi"), ("Grace", "Achieng"), ("Omar", "Farah"), ("Esther", "Kamau"))]
    made = []
    for i in range(40):
        currency = "USD" if i % 6 == 0 else "KES"
        charge = rng.choice([45000, 90000, 150000, 280000]) if currency == "KES" else rng.choice([4000, 9000, 15000])
        country = rng.choice(["Somalia", "Somalia", "Uganda", "Tanzania", "United Arab Emirates"])
        sid = shipments.create_shipment(ctx.db, counter, rng.choice(people), {"name": RECIPIENT_NAMES[i % len(RECIPIENT_NAMES)], "phone": "+252 61 000 0000", "address": "Main road", "city": "Mogadishu", "country": country},
                                        [package() for _ in range(rng.randint(1, 3))], [{"kind": "freight", "amount_minor": charge}], currency, year=year, carrier=rng.choice(["DHL", "Aramex", "FedEx"]), tracking_no=f"TRN{1000 + i}")["id"]
        made.append((sid, currency, charge))
        if i % 3:
            payments.record_payment(ctx.db, counter, sid, charge if i % 2 else charge // 2, currency, rng.choice(["cash", "mpesa"]), year=year)
    for n, (sid, _, _) in enumerate(made):
        stage = n % 8
        if stage >= 1:
            operations.receive(ctx.db, warehouse, sid)
        if stage >= 2:
            packed = shipments.get_shipment(ctx.db, sid)
            operations.pack(ctx.db, warehouse, sid, [{k: p[k] for k in ("id", "weight_g", "length_mm", "width_mm", "height_mm")} for p in packed["packages"]], "Packed for training")
        if stage == 7:
            operations.hold(ctx.db, warehouse, sid, "Customer asked to wait")
    for carrier in ("DHL", "Aramex"):
        ready = manifests.ready_for(ctx.db, carrier)[:3]
        if ready:
            man = manifests.create(ctx.db, warehouse, carrier, year=year)
            for s in ready:
                manifests.add_shipment(ctx.db, warehouse, man["id"], s["id"])
            manifests.seal(ctx.db, warehouse, man["id"])
            if carrier == "DHL":
                manifests.dispatch(ctx.db, warehouse, man["id"], "Courier Joe", "ID 123", packages_counted=man_count(ctx, man["id"]))
                for s in ready[:1]:
                    operations.confirm_delivery(ctx.db, counter, s["id"], "Amina Hassan", rates.business_date(), "Practice delivery")
    run_cycle(ctx)


def man_count(ctx, manifest_id: str) -> int:
    return manifests.get_manifest(ctx.db, manifest_id)["packages"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pcs", type=int, default=2, help="how many app windows (computers) to open")
    parser.add_argument("--empty", action="store_true", help="do not add sample shipments")
    parser.add_argument("--training", action="store_true", help="40 made-up shipments in every state, for training (docs/TRAINING-KIT.md)")
    args = parser.parse_args()

    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))      # a stop request also shuts the server down cleanly
    cloud = Cloud()
    work = Path(tempfile.mkdtemp(prefix="lbc_demo_"))
    processes = []
    try:
        print("Starting the local server (about 20 seconds)...")
        cloud.start()
        admin_call("POST", "tenants", {"id": "DEMO", "name": "Demo Cargo Ltd", "max_devices_per_branch": 20})
        branch = admin_call("POST", "branches", {"tenant_id": "DEMO", "code": "NBO", "name": "Nairobi"})[1]["branch_id"]
        from licensing.accounts import make_pin_hash
        staff = {r: admin_call("POST", "users", {"tenant_id": "DEMO", "branch_id": branch, "name": f"Demo {r.title()}", "role": r, "email": f"{r}@demo.test",
                                                 "pin_hash": make_pin_hash(DEMO_PASSWORD), "must_change_pin": 0})[1]["user_id"] for r in ROLES}
        expires = (date.today() + timedelta(days=60)).isoformat()
        codes = [admin_call("POST", "enrolment-codes", {"tenant_id": "DEMO", "branch_id": branch, "licence_expires_at": expires})[1]["code"] for _ in range(args.pcs)]
        if not args.empty:
            print("Adding sample shipments...")
            seed(work / "pc1", codes[0], staff)
            if args.training:
                print("Adding training data...")
                seed_training(work / "pc1", staff)
        for n in range(args.pcs):
            env = {**os.environ, "LBC_DATA_DIR": str(work / f"pc{n + 1}"), "LBC_SERVER": URL, "LBC_MACHINE_ID": machine_id(n + 1), "LBC_ENROL_CODE": codes[n]}
            processes.append(subprocess.Popen([sys.executable, str(ROOT / "app.py")], env=env, cwd=ROOT))
        print(f"\n{args.pcs} app window(s) are open. Sign in with an email below and the password {DEMO_PASSWORD}:\n  " + "\n  ".join(f"{r}@demo.test" for r in ROLES) + f"\nServer: {URL}   Data: {work}\nClose every window to finish.")
        for p in processes:
            p.wait()
    except KeyboardInterrupt:
        pass
    finally:
        for p in processes:
            if p.poll() is None:
                p.terminate()
        cloud.stop()
        kill_strays()
    return 0


if __name__ == "__main__":
    sys.exit(main())
