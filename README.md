# Labuuh Cargo

Desktop shipping system (PySide6, local encrypted SQLite, Cloudflare Worker + D1 for sync and licensing).
Plans live in the parent folder: `labuuh-cargo-desktop-plan.md`, `labuuh-cargo-phases.md`.

Status: **Phase 0 (prototype)**. Everything under `phase0/` is throwaway code that exists to prove risky ideas
on real hardware. Nothing here is the final application.

Run the Phase 0 tests:

    . .venv/bin/activate
    python -m unittest discover -s phase0 -p "test_*.py" -v
