# Labuuh Cargo

Desktop shipping system (PySide6, local encrypted SQLite, Cloudflare Worker + D1 for sync and licensing).
Plans live in the parent folder: `labuuh-cargo-desktop-plan.md`, `labuuh-cargo-phases.md`.

Status: **Phase 0 (prototype) finishing on Windows; Phase 1 (Foundation) started.**
`phase0/` is throwaway code that proved the risky ideas. The real code is in `database/`, `sync/`, `licensing/`, `cloud/` and `tests/`.
Progress reports: `docs/PHASE0-PROGRESS.md`, `docs/PHASE1-PROGRESS.md`.

Run the tests (needs Python 3.11 and Node; run `npm ci` once):

    . .venv/bin/activate
    python -m unittest discover -s tests -t . -v                      # Phase 1
    python -m unittest discover -s phase0 -t . -p "test_*.py"         # Phase 0 prototype
