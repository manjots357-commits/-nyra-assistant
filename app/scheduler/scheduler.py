"""
Cyber Task Scheduler — cron-like automation for recurring tasks.

Runs tasks at specified intervals or times. Tasks are stored in a JSON
file and executed by a background thread.

Features:
  - Schedule one-time tasks (run at specific datetime)
  - Schedule recurring tasks (every N minutes/hours)
  - Daily scheduled tasks (run at specific time every day)
  - List / cancel / pause tasks
  - Task history (last run, next run, status)

All user-facing strings are in Punjabi (Majha dialect).

Architecture:
  - Tasks stored in data/scheduled_tasks.json
  - Background daemon thread checks every 30 seconds
  - Task actions: run_command (Cyber voice command), open_app, open_url,
    send_notification, run_script
"""
from __future__ import annotations

import json
import time
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional, Callable
from dataclasses import dataclass, field, asdict
from enum import Enum

from app.core.config import settings
from app.core.logging_setup import get_logger

logger = get_logger("scheduler")

TASKS_FILE = settings.data_dir / "scheduled_tasks.json"


class TaskType(str, Enum):
    ONCE = "once"           # Run once at a specific time
    INTERVAL = "interval"   # Run every N seconds
    DAILY = "daily"         # Run at specific time every day


class TaskAction(str, Enum):
    COMMAND = "command"           # Execute a Cyber voice command
    OPEN_APP = "open_app"        # Open an application
    OPEN_URL = "open_url"        # Open a URL
    NOTIFICATION = "notification" # Show/speak a notification
    SCRIPT = "script"            # Run a Python script


@dataclass
class ScheduledTask:
    id: str
    name: str
    task_type: str              # TaskType value
    action: str                 # TaskAction value
    action_data: str            # The command/app/url/message/script
    enabled: bool = True
    # Schedule fields
    run_at: Optional[str] = None          # ISO datetime for ONCE tasks
    interval_seconds: int = 0             # For INTERVAL tasks
    daily_time: Optional[str] = None      # HH:MM for DAILY tasks
    # Runtime state
    last_run: Optional[str] = None
    next_run: Optional[str] = None
    run_count: int = 0
    created_at: str = ""


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------

def _load_tasks() -> list[dict]:
    """Load all scheduled tasks from disk."""
    if not TASKS_FILE.exists():
        return []
    try:
        return json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    except Exception as exc:
        logger.warning("Tasks file load failed: %s", exc)
        return []


def _save_tasks(tasks: list[dict]) -> None:
    """Save all tasks to disk."""
    TASKS_FILE.parent.mkdir(parents=True, exist_ok=True)
    TASKS_FILE.write_text(json.dumps(tasks, indent=2, default=str), encoding="utf-8")


def _generate_id() -> str:
    """Generate a short unique task ID."""
    import hashlib
    return hashlib.md5(str(time.time()).encode()).hexdigest()[:8]


def _compute_next_run(task: dict) -> Optional[str]:
    """Compute the next run time for a task."""
    task_type = task.get("task_type", "")
    now = datetime.now()

    if task_type == TaskType.ONCE:
        run_at = task.get("run_at")
        if run_at:
            target = datetime.fromisoformat(run_at)
            if target > now:
                return target.isoformat()
        return None  # Already passed

    elif task_type == TaskType.INTERVAL:
        interval = task.get("interval_seconds", 0)
        if interval <= 0:
            return None
        last = task.get("last_run")
        if last:
            base = datetime.fromisoformat(last)
        else:
            base = now
        return (base + timedelta(seconds=interval)).isoformat()

    elif task_type == TaskType.DAILY:
        daily_time = task.get("daily_time", "")
        if not daily_time:
            return None
        try:
            hour, minute = map(int, daily_time.split(":"))
        except ValueError:
            return None
        target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return target.isoformat()

    return None


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def create_task(
    name: str,
    task_type: str,
    action: str,
    action_data: str,
    run_at: Optional[str] = None,
    interval_seconds: int = 0,
    daily_time: Optional[str] = None,
) -> str:
    """
    Create a new scheduled task.

    Args:
        name: Human-readable task name
        task_type: "once", "interval", or "daily"
        action: "command", "open_app", "open_url", "notification", "script"
        action_data: The command/app/url/message to execute
        run_at: ISO datetime for one-time tasks
        interval_seconds: Seconds between runs for interval tasks
        daily_time: "HH:MM" for daily tasks

    Returns Punjabi confirmation string.
    """
    tasks = _load_tasks()

    task_id = _generate_id()
    task = {
        "id": task_id,
        "name": name,
        "task_type": task_type,
        "action": action,
        "action_data": action_data,
        "enabled": True,
        "run_at": run_at,
        "interval_seconds": interval_seconds,
        "daily_time": daily_time,
        "last_run": None,
        "next_run": None,
        "run_count": 0,
        "created_at": datetime.now().isoformat(),
    }
    task["next_run"] = _compute_next_run(task)

    tasks.append(task)
    _save_tasks(tasks)

    next_str = task["next_run"] or "N/A"
    return (
        f"Task bana ditta: '{name}' (ID: {task_id})\n"
        f"  Type: {task_type}\n"
        f"  Action: {action} → {action_data}\n"
        f"  Next run: {next_str}"
    )


def list_tasks() -> str:
    """
    List all scheduled tasks.
    Returns Punjabi-formatted string.
    """
    tasks = _load_tasks()

    if not tasks:
        return "Koi scheduled task nai ae ajehi."

    lines = [f"Kul {len(tasks)} scheduled tasks:"]
    for t in tasks:
        status = "ON" if t.get("enabled", True) else "OFF"
        next_run = t.get("next_run", "N/A")
        if next_run and next_run != "N/A":
            try:
                nr = datetime.fromisoformat(next_run)
                next_run = nr.strftime("%d-%b %I:%M %p")
            except ValueError:
                pass
        lines.append(
            f"  [{status}] {t['name']} (ID: {t['id']})\n"
            f"       Type: {t.get('task_type', '?')} | "
            f"Action: {t.get('action', '?')} → {t.get('action_data', '?')[:40]}\n"
            f"       Next: {next_run} | Runs: {t.get('run_count', 0)}"
        )

    return "\n".join(lines)


def cancel_task(task_id: str) -> str:
    """Cancel (delete) a scheduled task by ID."""
    tasks = _load_tasks()
    original_len = len(tasks)
    tasks = [t for t in tasks if t.get("id") != task_id]

    if len(tasks) == original_len:
        return f"Task ID '{task_id}' nai labheya."

    _save_tasks(tasks)
    return f"Task '{task_id}' cancel kar ditta."


def toggle_task(task_id: str) -> str:
    """Enable/disable a scheduled task."""
    tasks = _load_tasks()

    for t in tasks:
        if t.get("id") == task_id:
            t["enabled"] = not t.get("enabled", True)
            status = "ON" if t["enabled"] else "OFF"
            _save_tasks(tasks)
            return f"Task '{t['name']}' hun {status} ae."

    return f"Task ID '{task_id}' nai labheya."


def get_due_tasks() -> list[dict]:
    """
    Get all tasks that are due to run now.
    Returns list of task dicts.
    """
    tasks = _load_tasks()
    now = datetime.now()
    due = []

    for t in tasks:
        if not t.get("enabled", True):
            continue
        next_run = t.get("next_run")
        if not next_run:
            continue
        try:
            nr = datetime.fromisoformat(next_run)
            if nr <= now:
                due.append(t)
        except ValueError:
            continue

    return due


def mark_task_run(task_id: str) -> None:
    """Mark a task as having just run and compute next run."""
    tasks = _load_tasks()

    for t in tasks:
        if t.get("id") == task_id:
            t["last_run"] = datetime.now().isoformat()
            t["run_count"] = t.get("run_count", 0) + 1

            # For one-time tasks, disable after running
            if t.get("task_type") == TaskType.ONCE:
                t["enabled"] = False
                t["next_run"] = None
            else:
                t["next_run"] = _compute_next_run(t)

            _save_tasks(tasks)
            return

    logger.warning("Task %s not found for mark_run", task_id)


def get_tasks_raw() -> list[dict]:
    """Get all tasks as raw dicts for dashboard use."""
    return _load_tasks()


# ---------------------------------------------------------------------------
# Scheduler daemon
# ---------------------------------------------------------------------------

_scheduler_thread: Optional[threading.Thread] = None
_scheduler_running = False
_task_executor: Optional[Callable] = None


def start_scheduler(executor: Optional[Callable] = None) -> str:
    """
    Start the background scheduler daemon.

    Args:
        executor: Optional callback that receives (action, action_data)
                  and executes the task action. If None, tasks are
                  just logged as executed.

    Returns Punjabi status string.
    """
    global _scheduler_thread, _scheduler_running, _task_executor

    if _scheduler_running:
        return "Scheduler pehlan to chal reha ae."

    _task_executor = executor
    _scheduler_running = True
    _scheduler_thread = threading.Thread(target=_scheduler_loop, daemon=True)
    _scheduler_thread.start()

    task_count = len(_load_tasks())
    return f"Scheduler shuru ho gaya. {task_count} tasks loaded."


def stop_scheduler() -> str:
    """Stop the background scheduler daemon."""
    global _scheduler_running

    if not _scheduler_running:
        return "Scheduler pehlan to band ae."

    _scheduler_running = False
    return "Scheduler band kar ditta."


def _scheduler_loop():
    """Background loop that checks for due tasks every 30 seconds."""
    global _scheduler_running

    logger.info("Scheduler daemon started")
    while _scheduler_running:
        try:
            due_tasks = get_due_tasks()
            for task in due_tasks:
                _execute_task(task)
        except Exception as exc:
            logger.error("Scheduler loop error: %s", exc)

        # Sleep in small increments so we can stop quickly
        for _ in range(30):
            if not _scheduler_running:
                break
            time.sleep(1)

    logger.info("Scheduler daemon stopped")


def _execute_task(task: dict) -> None:
    """Execute a single scheduled task."""
    task_id = task.get("id", "?")
    action = task.get("action", "")
    action_data = task.get("action_data", "")

    logger.info("Executing task %s: %s → %s", task_id, action, action_data)

    try:
        if _task_executor:
            _task_executor(action, action_data)
        else:
            # Default: just log
            logger.info("Task %s would execute: %s(%s)", task_id, action, action_data)

        mark_task_run(task_id)
        logger.info("Task %s completed (run #%d)", task_id, task.get("run_count", 0) + 1)

    except Exception as exc:
        logger.error("Task %s execution failed: %s", task_id, exc)
        # Still mark as run to prevent infinite retries
        mark_task_run(task_id)
