import logging
import threading
import time
from datetime import datetime, timezone
from typing import List, Dict, Any
from state_store import _get_conn
from .sequences import SEQUENCE_STEPS, execute_sequence_step

logger = logging.getLogger("core.scheduler")

_scheduler_thread = None
_stop_event = threading.Event()


def tick_sequences() -> int:
    """Evaluate and advance all active sequence runs.
    Returns the number of sequence steps dispatched.
    """
    conn = _get_conn()
    dispatched = 0

    try:
        active_runs = conn.execute(
            "SELECT run_id, lead_id, sequence_id, current_step, started_at FROM sequence_run WHERE status = 'active'"
        ).fetchall()
    except Exception as e:
        logger.error(f"Error fetching active sequences: {e}")
        return 0

    now_utc = datetime.now(timezone.utc)

    for run_id, lead_id, sequence_id, current_step, started_at_str in active_runs:
        try:
            # Parse start time
            # Format could be isoformat or SQLite datetime
            started_clean = started_at_str.replace(" ", "T")
            if not started_clean.endswith("Z") and "+" not in started_clean:
                started_clean += "+00:00"
            started_dt = datetime.fromisoformat(started_clean)
            elapsed_days = (now_utc - started_dt).total_seconds() / 86400.0

            # Determine which step is due
            steps_ordered = list(SEQUENCE_STEPS.keys())  # ["S0", "S1", "S2", "S3", "S4", "S5", "d45"]
            for step_idx, step_name in enumerate(steps_ordered):
                delay = SEQUENCE_STEPS[step_name]["delay_days"]
                if elapsed_days >= delay:
                    # Check if step has already run
                    ran = conn.execute(
                        "SELECT 1 FROM sequence_event WHERE run_id = ? AND step = ?",
                        (run_id, step_idx)
                    ).fetchone()
                    if not ran:
                        ok = execute_sequence_step(run_id, step_name)
                        if ok:
                            dispatched += 1
                        break  # Advance one step at a time per tick
        except Exception as err:
            logger.error(f"Error evaluating sequence run {run_id}: {err}")

    return dispatched


def _scheduler_loop():
    logger.info("Sequence background scheduler loop started")
    while not _stop_event.is_set():
        try:
            tick_sequences()
        except Exception as e:
            logger.error(f"Scheduler tick error: {e}")
        _stop_event.wait(60.0)  # Minute tick
    logger.info("Sequence background scheduler loop stopped")


def start_scheduler():
    global _scheduler_thread
    if _scheduler_thread and _scheduler_thread.is_alive():
        return
    _stop_event.clear()
    _scheduler_thread = threading.Thread(target=_scheduler_loop, daemon=True, name="SequenceScheduler")
    _scheduler_thread.start()


def stop_scheduler():
    _stop_event.set()
    if _scheduler_thread:
        _scheduler_thread.join(timeout=2.0)
