"""A soak run: many PCs, random work and a flaky network, seed after seed, for as long as you say. After every seed the test checks that every PC holds identical data,
nothing was lost, nothing was doubled and nothing was silently dropped (the same checks as tests/test_simulation.py).

    python tools/soak.py                 5 minutes, 5 PCs
    python tools/soak.py 30 20           30 minutes, 20 PCs (the plan's T16 asks for 20 devices)

A 48-hour run is the same command with 2880 minutes, left running on a spare computer.
"""
import os
import resource
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tests import test_simulation as S  # noqa: E402


def rss_mb() -> float:
    usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return usage / (1024 * 1024) if sys.platform == "darwin" else usage / 1024


def main() -> int:
    minutes = float(sys.argv[1]) if len(sys.argv) > 1 else 5
    pcs = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    S.ROLES = (S.ROLES * (pcs // len(S.ROLES) + 1))[:pcs]
    deadline, seed, runs, start_rss = time.time() + minutes * 60, 1000, 0, rss_mb()
    print(f"Soak: {pcs} PCs for {minutes:g} minutes...")
    while time.time() < deadline:
        case = S.Simulation("test_seed_7")
        case.setUp()
        try:
            case.run_simulation(seed, rounds=10 if pcs <= 5 else 6, p_before=0.2, p_after=0.2)
        finally:
            case.tearDown()
        runs, seed = runs + 1, seed + 1
        print(f"  seed {seed - 1} passed ({runs} runs, {(deadline - time.time()) / 60:.1f} min left, memory {rss_mb():.0f} MB)", flush=True)
    print(f"Soak finished: {runs} runs, no lost or doubled records. Memory {start_rss:.0f} MB -> {rss_mb():.0f} MB.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
