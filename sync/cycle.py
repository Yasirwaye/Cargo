"""One background sync cycle: refresh the licence, then send and fetch changes. No screens, so it can be tested directly."""
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timedelta

from sync import outbox, problems
from sync.http import ClockWrong, Locked, Offline, Refused

logger = logging.getLogger("labuuh.cycle")


@dataclass
class CycleResult:
    online: bool = False
    pending: int = 0
    oldest_pending_age: float = None   # seconds
    last_sync_at: str = ""
    locked: bool = False
    clock_wrong: bool = False
    rejected: int = 0
    pulled: int = 0
    error: str = ""
    upgrade_required: bool = False


def run_cycle(ctx) -> CycleResult:
    result = CycleResult()
    problems.tidy(ctx.db)
    ctx.licence.refresh()
    state = ctx.licence.current()
    if ctx.licence.last_problem == "clock":
        result.clock_wrong = True
        result.error = "This computer's date or time is wrong."
    try:
        if result.clock_wrong:
            pass                                              # nothing can be sent until the clock is right; the header says so
        elif state.can["create"]:
            report = ctx.engine.sync(ctx.year())
            result.rejected, result.pulled = len(report.rejected), report.pulled
        else:
            with ctx.db.get_db() as conn:
                waiting = outbox.pending_count(conn)
            if waiting:                                       # locked: work made BEFORE the lock is still accepted by the server, work made after is refused
                try:
                    result.rejected = len(ctx.engine.push().rejected)
                except Locked:
                    pass
            if state.can["view"]:
                result.pulled = ctx.engine.pull()             # read-only level: new data still arrives
        result.online = ctx.licence.last_problem != "offline"
    except Locked:
        result.online, result.locked = True, True           # the server says locked: the PC keeps its changes
    except ClockWrong as error:
        result.clock_wrong, result.error = True, str(error)
    except (Offline, Refused) as error:
        result.error = str(error)
        result.upgrade_required = isinstance(error, Refused) and error.status == 426
    except Exception as error:  # noqa: BLE001  a bug here must never close the app
        logger.exception("Sync cycle failed")
        result.error = f"Unexpected problem: {error}"
    with ctx.db.get_db() as conn:
        result.pending = outbox.pending_count(conn)
        result.oldest_pending_age = outbox.oldest_pending_age_seconds(conn)
        row = conn.execute("SELECT value FROM sync_state WHERE key = 'last_sync_at'").fetchone()
    result.last_sync_at = row["value"] if row else ""
    return result


def nairobi_clock(iso: str) -> str:
    """HH:MM in Nairobi time (UTC+3) from a database timestamp, which is in UTC."""
    try:
        return (datetime.strptime(iso[:19], "%Y-%m-%dT%H:%M:%S") + timedelta(hours=3)).strftime("%H:%M")
    except ValueError:
        return iso[11:16]


def describe(result: CycleResult, now: float = None) -> tuple:
    """(text, colour name) for the header. The colours warn as unsent changes get older: 1 hour, 8 hours, 24 hours."""
    if result.clock_wrong:
        return "Check this computer's date and time", "DANGER"
    if result.upgrade_required:
        return f"Update needed, {result.pending} waiting", "DANGER"
    if result.locked:
        return f"Locked, {result.pending} waiting", "DANGER"
    age = result.oldest_pending_age or 0
    if not result.online:
        if not result.pending:
            return "Offline", "TEXT_MUTED"
        colour = "DANGER" if age >= 24 * 3600 else "WARNING" if age >= 8 * 3600 else "WARNING_SOFT" if age >= 3600 else "TEXT_MUTED"
        return f"Offline, {result.pending} waiting", colour
    if result.pending:
        return f"Syncing, {result.pending} waiting", "WARNING_SOFT"
    stamp = nairobi_clock(result.last_sync_at) if result.last_sync_at else "now"
    return f"Synced {stamp}", "SUCCESS"
