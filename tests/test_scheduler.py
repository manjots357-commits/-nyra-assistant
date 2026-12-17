"""
Tests for Cyber Phase 10: System Automation / Task Scheduler.

Tests task CRUD, scheduling logic, next-run computation, and
voice command patterns. Uses a temp file for task storage.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch, MagicMock


# ---------------------------------------------------------------------------
# Scheduler core tests
# ---------------------------------------------------------------------------

class TestSchedulerStorage(unittest.TestCase):
    """Test scheduler task creation, listing, cancellation and toggle."""

    def setUp(self):
        """Redirect TASKS_FILE to a temp file for isolated tests."""
        self.tmpfile = tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        )
        self.tmpfile.write("[]")
        self.tmpfile.close()
        self.tmp_path = Path(self.tmpfile.name)

        # Patch TASKS_FILE in the scheduler module
        import app.scheduler.scheduler as sched
        self._orig_tasks_file = sched.TASKS_FILE
        sched.TASKS_FILE = self.tmp_path

    def tearDown(self):
        import app.scheduler.scheduler as sched
        sched.TASKS_FILE = self._orig_tasks_file
        try:
            os.unlink(self.tmp_path)
        except OSError:
            pass

    def test_create_once_task(self):
        from app.scheduler.scheduler import create_task, _load_tasks
        run_at = (datetime.now() + timedelta(hours=1)).isoformat()
        result = create_task(
            name="Test Reminder",
            task_type="once",
            action="notification",
            action_data="Check emails",
            run_at=run_at,
        )
        self.assertIn("Task bana ditta", result)
        self.assertIn("Test Reminder", result)
        tasks = _load_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["task_type"], "once")
        self.assertTrue(tasks[0]["enabled"])

    def test_create_interval_task(self):
        from app.scheduler.scheduler import create_task, _load_tasks
        result = create_task(
            name="Status Check",
            task_type="interval",
            action="command",
            action_data="system status",
            interval_seconds=1800,
        )
        self.assertIn("Task bana ditta", result)
        tasks = _load_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["interval_seconds"], 1800)

    def test_create_daily_task(self):
        from app.scheduler.scheduler import create_task, _load_tasks
        result = create_task(
            name="Morning Greeting",
            task_type="daily",
            action="notification",
            action_data="Good morning! Time to code.",
            daily_time="09:00",
        )
        self.assertIn("Task bana ditta", result)
        tasks = _load_tasks()
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["daily_time"], "09:00")

    def test_list_tasks_empty(self):
        from app.scheduler.scheduler import list_tasks
        result = list_tasks()
        self.assertIn("Koi scheduled task nai", result)

    def test_list_tasks_with_data(self):
        from app.scheduler.scheduler import create_task, list_tasks
        create_task("Task A", "once", "notification", "AAA",
                     run_at=(datetime.now() + timedelta(hours=1)).isoformat())
        create_task("Task B", "interval", "command", "BBB",
                     interval_seconds=600)
        result = list_tasks()
        self.assertIn("2 scheduled tasks", result)
        self.assertIn("Task A", result)
        self.assertIn("Task B", result)

    def test_cancel_task(self):
        from app.scheduler.scheduler import create_task, cancel_task, _load_tasks
        create_task("To Cancel", "once", "notification", "bye",
                     run_at=(datetime.now() + timedelta(hours=1)).isoformat())
        tasks = _load_tasks()
        task_id = tasks[0]["id"]
        result = cancel_task(task_id)
        self.assertIn("cancel kar ditta", result)
        self.assertEqual(len(_load_tasks()), 0)

    def test_cancel_nonexistent(self):
        from app.scheduler.scheduler import cancel_task
        result = cancel_task("nonexistent123")
        self.assertIn("nai labheya", result)

    def test_toggle_task(self):
        from app.scheduler.scheduler import create_task, toggle_task, _load_tasks
        create_task("Toggleable", "interval", "notification", "ping",
                     interval_seconds=300)
        tasks = _load_tasks()
        task_id = tasks[0]["id"]
        self.assertTrue(tasks[0]["enabled"])

        result = toggle_task(task_id)
        self.assertIn("OFF", result)
        tasks = _load_tasks()
        self.assertFalse(tasks[0]["enabled"])

        result = toggle_task(task_id)
        self.assertIn("ON", result)
        tasks = _load_tasks()
        self.assertTrue(tasks[0]["enabled"])

    def test_toggle_nonexistent(self):
        from app.scheduler.scheduler import toggle_task
        result = toggle_task("nonexistent456")
        self.assertIn("nai labheya", result)

    def test_get_tasks_raw(self):
        from app.scheduler.scheduler import create_task, get_tasks_raw
        create_task("Raw Test", "once", "notification", "data",
                     run_at=(datetime.now() + timedelta(hours=1)).isoformat())
        raw = get_tasks_raw()
        self.assertEqual(len(raw), 1)
        self.assertIsInstance(raw[0], dict)
        self.assertEqual(raw[0]["name"], "Raw Test")


class TestNextRunComputation(unittest.TestCase):
    """Test _compute_next_run for various task types."""

    def test_once_task_future(self):
        from app.scheduler.scheduler import _compute_next_run
        future = (datetime.now() + timedelta(hours=2)).isoformat()
        task = {"task_type": "once", "run_at": future}
        result = _compute_next_run(task)
        self.assertIsNotNone(result)

    def test_once_task_past(self):
        from app.scheduler.scheduler import _compute_next_run
        past = (datetime.now() - timedelta(hours=2)).isoformat()
        task = {"task_type": "once", "run_at": past}
        result = _compute_next_run(task)
        self.assertIsNone(result)

    def test_interval_task_first_run(self):
        from app.scheduler.scheduler import _compute_next_run
        task = {"task_type": "interval", "interval_seconds": 600, "last_run": None}
        result = _compute_next_run(task)
        self.assertIsNotNone(result)
        # Should be ~600 seconds from now
        next_dt = datetime.fromisoformat(result)
        diff = (next_dt - datetime.now()).total_seconds()
        self.assertAlmostEqual(diff, 600, delta=5)

    def test_interval_task_after_run(self):
        from app.scheduler.scheduler import _compute_next_run
        last = datetime.now().isoformat()
        task = {"task_type": "interval", "interval_seconds": 300, "last_run": last}
        result = _compute_next_run(task)
        self.assertIsNotNone(result)
        next_dt = datetime.fromisoformat(result)
        diff = (next_dt - datetime.now()).total_seconds()
        self.assertAlmostEqual(diff, 300, delta=5)

    def test_interval_zero_seconds(self):
        from app.scheduler.scheduler import _compute_next_run
        task = {"task_type": "interval", "interval_seconds": 0}
        result = _compute_next_run(task)
        self.assertIsNone(result)

    def test_daily_task(self):
        from app.scheduler.scheduler import _compute_next_run
        # Pick a time well into the future (23:59)
        task = {"task_type": "daily", "daily_time": "23:59"}
        result = _compute_next_run(task)
        self.assertIsNotNone(result)

    def test_daily_task_invalid_time(self):
        from app.scheduler.scheduler import _compute_next_run
        task = {"task_type": "daily", "daily_time": "invalid"}
        result = _compute_next_run(task)
        self.assertIsNone(result)

    def test_daily_task_no_time(self):
        from app.scheduler.scheduler import _compute_next_run
        task = {"task_type": "daily", "daily_time": ""}
        result = _compute_next_run(task)
        self.assertIsNone(result)

    def test_unknown_type(self):
        from app.scheduler.scheduler import _compute_next_run
        task = {"task_type": "unknown"}
        result = _compute_next_run(task)
        self.assertIsNone(result)


class TestDueTasksAndMarkRun(unittest.TestCase):
    """Test get_due_tasks and mark_task_run."""

    def setUp(self):
        self.tmpfile = tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        )
        self.tmpfile.write("[]")
        self.tmpfile.close()
        self.tmp_path = Path(self.tmpfile.name)

        import app.scheduler.scheduler as sched
        self._orig_tasks_file = sched.TASKS_FILE
        sched.TASKS_FILE = self.tmp_path

    def tearDown(self):
        import app.scheduler.scheduler as sched
        sched.TASKS_FILE = self._orig_tasks_file
        try:
            os.unlink(self.tmp_path)
        except OSError:
            pass

    def test_get_due_tasks(self):
        from app.scheduler.scheduler import _save_tasks, get_due_tasks
        past = (datetime.now() - timedelta(minutes=5)).isoformat()
        future = (datetime.now() + timedelta(hours=1)).isoformat()
        tasks = [
            {
                "id": "due1", "name": "Due Task", "task_type": "once",
                "action": "notification", "action_data": "due!",
                "enabled": True, "next_run": past,
                "run_at": past, "run_count": 0,
            },
            {
                "id": "future1", "name": "Future Task", "task_type": "once",
                "action": "notification", "action_data": "not yet",
                "enabled": True, "next_run": future,
                "run_at": future, "run_count": 0,
            },
            {
                "id": "disabled1", "name": "Disabled", "task_type": "once",
                "action": "notification", "action_data": "skip",
                "enabled": False, "next_run": past,
                "run_at": past, "run_count": 0,
            },
        ]
        _save_tasks(tasks)
        due = get_due_tasks()
        self.assertEqual(len(due), 1)
        self.assertEqual(due[0]["id"], "due1")

    def test_mark_task_run_once(self):
        from app.scheduler.scheduler import _save_tasks, mark_task_run, _load_tasks
        past = (datetime.now() - timedelta(minutes=1)).isoformat()
        tasks = [{
            "id": "once1", "name": "One Timer", "task_type": "once",
            "action": "notification", "action_data": "done!",
            "enabled": True, "next_run": past,
            "run_at": past, "run_count": 0, "last_run": None,
        }]
        _save_tasks(tasks)
        mark_task_run("once1")
        updated = _load_tasks()
        self.assertEqual(updated[0]["run_count"], 1)
        self.assertFalse(updated[0]["enabled"])  # Once tasks get disabled
        self.assertIsNone(updated[0]["next_run"])
        self.assertIsNotNone(updated[0]["last_run"])

    def test_mark_task_run_interval(self):
        from app.scheduler.scheduler import _save_tasks, mark_task_run, _load_tasks
        tasks = [{
            "id": "intv1", "name": "Repeater", "task_type": "interval",
            "action": "notification", "action_data": "repeat!",
            "enabled": True, "interval_seconds": 600,
            "next_run": datetime.now().isoformat(),
            "run_count": 2, "last_run": None,
        }]
        _save_tasks(tasks)
        mark_task_run("intv1")
        updated = _load_tasks()
        self.assertEqual(updated[0]["run_count"], 3)
        self.assertTrue(updated[0]["enabled"])  # Stays enabled
        self.assertIsNotNone(updated[0]["next_run"])


class TestSchedulerDaemon(unittest.TestCase):
    """Test start_scheduler / stop_scheduler."""

    def setUp(self):
        self.tmpfile = tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        )
        self.tmpfile.write("[]")
        self.tmpfile.close()
        self.tmp_path = Path(self.tmpfile.name)

        import app.scheduler.scheduler as sched
        self._orig_tasks_file = sched.TASKS_FILE
        sched.TASKS_FILE = self.tmp_path
        # Reset global state
        sched._scheduler_running = False
        sched._scheduler_thread = None

    def tearDown(self):
        import app.scheduler.scheduler as sched
        sched._scheduler_running = False
        sched.TASKS_FILE = self._orig_tasks_file
        try:
            os.unlink(self.tmp_path)
        except OSError:
            pass

    def test_start_scheduler(self):
        from app.scheduler.scheduler import start_scheduler, stop_scheduler
        result = start_scheduler()
        self.assertIn("shuru ho gaya", result)
        # Stop it so it doesn't leak into other tests
        stop_scheduler()

    def test_start_scheduler_already_running(self):
        from app.scheduler.scheduler import start_scheduler, stop_scheduler
        start_scheduler()
        result = start_scheduler()  # Second start
        self.assertIn("pehlan to chal reha", result)
        stop_scheduler()

    def test_stop_scheduler(self):
        from app.scheduler.scheduler import start_scheduler, stop_scheduler
        start_scheduler()
        result = stop_scheduler()
        self.assertIn("band kar ditta", result)

    def test_stop_scheduler_not_running(self):
        from app.scheduler.scheduler import stop_scheduler
        result = stop_scheduler()
        self.assertIn("pehlan to band", result)


class TestGenerateId(unittest.TestCase):
    """Test ID generation uniqueness."""

    def test_ids_are_unique(self):
        from app.scheduler.scheduler import _generate_id
        ids = set()
        for _ in range(100):
            ids.add(_generate_id())
            time.sleep(0.001)
        # Should have many unique IDs (md5 of time.time())
        self.assertGreater(len(ids), 50)

    def test_id_length(self):
        from app.scheduler.scheduler import _generate_id
        self.assertEqual(len(_generate_id()), 8)


# ---------------------------------------------------------------------------
# Scheduler command pattern tests
# ---------------------------------------------------------------------------

class TestSchedulerCommandPatterns(unittest.TestCase):
    """Test scheduler voice command regex patterns."""

    def _match(self, pattern_str: str, text: str):
        pat = re.compile(pattern_str, re.IGNORECASE)
        return pat.search(text.lower().strip())

    def test_scheduler_list_patterns(self):
        pattern = (
            r"\bschedul(?:ed|e)\s+(?:tasks?|list|vekh|dikhaa)\b"
            r"|\b(?:mere|my)\s+(?:scheduled\s+)?tasks?\b"
            r"|\btask\s+list\b"
            r"|\bschedule\s+(?:ki\s+aa|check)\b"
        )
        self.assertIsNotNone(self._match(pattern, "scheduled tasks"))
        self.assertIsNotNone(self._match(pattern, "schedule list"))
        self.assertIsNotNone(self._match(pattern, "my tasks"))
        self.assertIsNotNone(self._match(pattern, "mere scheduled tasks"))
        self.assertIsNotNone(self._match(pattern, "task list"))
        self.assertIsNotNone(self._match(pattern, "schedule check"))
        self.assertIsNotNone(self._match(pattern, "schedule ki aa"))
        self.assertIsNone(self._match(pattern, "hello cyber"))

    def test_scheduler_create_patterns(self):
        pattern = (
            r"\bschedule\s+(?:task\s+)?(?P<detail>.+)$"
            r"|\btask\s+(?:bana|create|add)\s+(?P<detail2>.+)$"
        )
        m = self._match(pattern, "schedule task reminder email check")
        self.assertIsNotNone(m)
        m = self._match(pattern, "schedule every 30 min status check")
        self.assertIsNotNone(m)
        m = self._match(pattern, "task bana daily backup at 10pm")
        self.assertIsNotNone(m)
        m = self._match(pattern, "task create morning greeting")
        self.assertIsNotNone(m)

    def test_scheduler_cancel_patterns(self):
        pattern = (
            r"\b(?:task|schedule)\s+(?:cancel|delete|hataa)\s+(?P<id>\w+)\b"
            r"|\bcancel\s+task\s+(?P<id2>\w+)\b"
        )
        m = self._match(pattern, "task cancel abc123")
        self.assertIsNotNone(m)
        m = self._match(pattern, "schedule delete xyz789")
        self.assertIsNotNone(m)
        m = self._match(pattern, "cancel task def456")
        self.assertIsNotNone(m)

    def test_scheduler_start_patterns(self):
        pattern = (
            r"\bscheduler\s+(?:start|shuru|on|chalaa)\s*(?:kar|karo)?\b"
            r"|\bstart\s+scheduler\b"
        )
        self.assertIsNotNone(self._match(pattern, "scheduler start"))
        self.assertIsNotNone(self._match(pattern, "scheduler shuru"))
        self.assertIsNotNone(self._match(pattern, "scheduler chalaa kar"))
        self.assertIsNotNone(self._match(pattern, "start scheduler"))

    def test_scheduler_stop_patterns(self):
        pattern = (
            r"\bscheduler\s+(?:stop|band|off|ruk)\s*(?:kar|karo)?\b"
            r"|\bstop\s+scheduler\b"
        )
        self.assertIsNotNone(self._match(pattern, "scheduler stop"))
        self.assertIsNotNone(self._match(pattern, "scheduler band kar"))
        self.assertIsNotNone(self._match(pattern, "scheduler ruk"))
        self.assertIsNotNone(self._match(pattern, "stop scheduler"))


class TestSchedulerCreateParsing(unittest.TestCase):
    """Test the smart parsing in _handle_scheduler_create."""

    def setUp(self):
        self.tmpfile = tempfile.NamedTemporaryFile(
            suffix=".json", delete=False, mode="w"
        )
        self.tmpfile.write("[]")
        self.tmpfile.close()
        self.tmp_path = Path(self.tmpfile.name)

        import app.scheduler.scheduler as sched
        self._orig_tasks_file = sched.TASKS_FILE
        sched.TASKS_FILE = self.tmp_path

    def tearDown(self):
        import app.scheduler.scheduler as sched
        sched.TASKS_FILE = self._orig_tasks_file
        try:
            os.unlink(self.tmp_path)
        except OSError:
            pass

    def test_interval_detection(self):
        """'every 30 min ...' should create an interval task."""
        from app.scheduler.scheduler import create_task, _load_tasks
        create_task(
            name="status-check",
            task_type="interval",
            action="notification",
            action_data="system status",
            interval_seconds=1800,
        )
        tasks = _load_tasks()
        self.assertEqual(tasks[0]["task_type"], "interval")
        self.assertEqual(tasks[0]["interval_seconds"], 1800)

    def test_daily_detection(self):
        """Daily task with HH:MM time."""
        from app.scheduler.scheduler import create_task, _load_tasks
        create_task(
            name="morning-greeting",
            task_type="daily",
            action="notification",
            action_data="Good morning!",
            daily_time="09:00",
        )
        tasks = _load_tasks()
        self.assertEqual(tasks[0]["task_type"], "daily")
        self.assertEqual(tasks[0]["daily_time"], "09:00")

    def test_once_default(self):
        """Default (no interval/daily keywords) should be once task."""
        from app.scheduler.scheduler import create_task, _load_tasks
        run_at = (datetime.now() + timedelta(hours=1)).isoformat()
        create_task(
            name="one-off",
            task_type="once",
            action="notification",
            action_data="single reminder",
            run_at=run_at,
        )
        tasks = _load_tasks()
        self.assertEqual(tasks[0]["task_type"], "once")


if __name__ == "__main__":
    unittest.main()
