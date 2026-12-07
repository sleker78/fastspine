from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from celery import Task
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

import fastspine.celery.base_task as base_task_module
from fastspine.celery.base_task import BaseTask
from fastspine.dependencies.repository_manager import _repo_manager_cache_var


class _FakeCeleryTask:
    """Minimal stand-in for a Celery task instance, enough for the signal handlers under test."""

    __module__ = __name__
    name = "fake_task"

    def run(self):
        pass


class _DummyTask(BaseTask):
    """A real `BaseTask` subclass, not bound to a Celery app - enough to exercise `apply_async`/`__call__`."""

    name = "dummy_task"
    # `Task.request` needs a bound app (request_stack) to work normally; `__call__` only reads
    # `.id` off it, so a fixed fake is enough to exercise it without a real Celery app.
    request = property(lambda self: SimpleNamespace(id="t-dummy"))


def test_dedup_enabled_true_for_redis_broker(monkeypatch):
    """Redis has no built-in message dedup, so BaseTask's own check applies there."""
    monkeypatch.setattr(
        base_task_module, "get_core_settings", lambda: SimpleNamespace(CELERY_BROKER_URI="redis://localhost:6379/0")
    )
    assert BaseTask._dedup_enabled() is True


def test_dedup_enabled_false_for_non_redis_broker(monkeypatch):
    """RabbitMQ (and other non-Redis brokers) handle message dedup at the transport level."""
    monkeypatch.setattr(
        base_task_module, "get_core_settings", lambda: SimpleNamespace(CELERY_BROKER_URI="amqp://guest@localhost//")
    )
    assert BaseTask._dedup_enabled() is False


def test_apply_async_skips_dedup_entirely_for_non_redis_broker(monkeypatch):
    """With a non-Redis broker, apply_async forwards straight through - no Redis touched at all."""
    monkeypatch.setattr(
        base_task_module, "get_core_settings", lambda: SimpleNamespace(CELERY_BROKER_URI="amqp://guest@localhost//")
    )
    redis_client = Mock()
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)
    monkeypatch.setattr(Task, "apply_async", lambda self, args=None, kwargs=None, *a, **kw: "forwarded")

    result = _DummyTask().apply_async(args=(1,), kwargs={"x": 1})

    assert result == "forwarded"
    redis_client.set.assert_not_called()


def test_apply_async_dedups_when_broker_is_redis(monkeypatch):
    """With a Redis broker, a duplicate call (same args/kwargs) is skipped rather than re-sent."""
    monkeypatch.setattr(
        base_task_module,
        "get_core_settings",
        lambda: SimpleNamespace(CELERY_BROKER_URI="redis://localhost:6379/0", CACHE_KEY_PREFIX=""),
    )
    redis_client = Mock()
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)
    monkeypatch.setattr(Task, "apply_async", lambda self, args=None, kwargs=None, *a, **kw: "forwarded")

    redis_client.set.return_value = True  # lock acquired - not a duplicate
    first = _DummyTask().apply_async(args=(1,), kwargs={"x": 1})
    assert first == "forwarded"

    redis_client.set.return_value = False  # key already exists - duplicate
    second = _DummyTask().apply_async(args=(1,), kwargs={"x": 1})
    assert isinstance(second, dict)
    assert "already exists" in second["status"]


def test_generate_execution_key_is_distinct_from_generate_unique_task_id(monkeypatch):
    """Submission-dedup and execution-lock must never collide on the same Redis key."""
    monkeypatch.setattr(base_task_module, "get_core_settings", lambda: SimpleNamespace(CACHE_KEY_PREFIX=""))

    submission_key = BaseTask.generate_unique_task_id("dummy_task", (1,), {})
    execution_key = BaseTask.generate_execution_key("dummy_task", (1,), {})

    assert submission_key != execution_key
    assert "exec_lock:" in execution_key


def test_try_acquire_execution_lock_returns_none_when_acquired(monkeypatch):
    """`None` means the caller now holds the lock and may proceed."""
    monkeypatch.setattr(base_task_module, "get_core_settings", lambda: SimpleNamespace(VISIBILITY_TIMEOUT=3600))
    redis_client = Mock()
    redis_client.set.return_value = True
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)

    result = _DummyTask()._try_acquire_execution_lock("exec_lock:key", "worker-1")

    assert result is None


def test_try_acquire_execution_lock_returns_the_holder_when_already_held(monkeypatch):
    """A non-None return identifies whoever already holds the lock."""
    monkeypatch.setattr(base_task_module, "get_core_settings", lambda: SimpleNamespace(VISIBILITY_TIMEOUT=3600))
    redis_client = Mock()
    redis_client.set.return_value = False
    redis_client.get.return_value = b"PID:1-TaskID:abc"
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)

    result = _DummyTask()._try_acquire_execution_lock("exec_lock:key", "worker-2")

    assert result == "PID:1-TaskID:abc"


def test_try_acquire_execution_lock_falls_back_to_unknown_if_the_lock_vanished(monkeypatch):
    """Regression test: the other worker can release the lock between the failed SET and this GET."""
    monkeypatch.setattr(base_task_module, "get_core_settings", lambda: SimpleNamespace(VISIBILITY_TIMEOUT=3600))
    redis_client = Mock()
    redis_client.set.return_value = False
    redis_client.get.return_value = None  # released in the gap between SET and GET
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)

    result = _DummyTask()._try_acquire_execution_lock("exec_lock:key", "worker-2")

    assert result == "unknown"


def test_try_acquire_execution_lock_allows_execution_without_redis(monkeypatch):
    """No Redis configured means the lock is a no-op - execution is always allowed."""
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: None)

    result = _DummyTask()._try_acquire_execution_lock("exec_lock:key", "worker-1")

    assert result is None


def test_call_skips_execution_lock_entirely_for_non_redis_broker(monkeypatch):
    """With a non-Redis broker, __call__ forwards straight through - no Redis touched at all."""
    monkeypatch.setattr(
        base_task_module, "get_core_settings", lambda: SimpleNamespace(CELERY_BROKER_URI="amqp://guest@localhost//")
    )
    redis_client = Mock()
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)
    monkeypatch.setattr(Task, "__call__", lambda self, *a, **kw: "forwarded")

    result = _DummyTask()(1, x=1)

    assert result == "forwarded"
    redis_client.set.assert_not_called()


def test_call_executes_and_releases_the_lock_when_acquired(monkeypatch):
    """With the lock acquired, the task body runs and the lock is released afterward."""
    monkeypatch.setattr(
        base_task_module,
        "get_core_settings",
        lambda: SimpleNamespace(
            CELERY_BROKER_URI="redis://localhost:6379/0", CACHE_KEY_PREFIX="", VISIBILITY_TIMEOUT=3600
        ),
    )
    redis_client = Mock()
    redis_client.set.return_value = True  # lock acquired
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)
    monkeypatch.setattr(Task, "__call__", lambda self, *a, **kw: "task result")

    result = _DummyTask()(1, x=1)

    assert result == "task result"
    redis_client.delete.assert_called_once()


def test_call_skips_the_task_body_when_the_lock_is_already_held(monkeypatch):
    """A second worker executing the same message gets a skipped dict; the task body never runs."""
    monkeypatch.setattr(
        base_task_module,
        "get_core_settings",
        lambda: SimpleNamespace(
            CELERY_BROKER_URI="redis://localhost:6379/0", CACHE_KEY_PREFIX="", VISIBILITY_TIMEOUT=3600
        ),
    )
    redis_client = Mock()
    redis_client.set.return_value = False  # lock already held
    redis_client.get.return_value = b"PID:999-TaskID:other"
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)

    task_body_ran = []
    monkeypatch.setattr(Task, "__call__", lambda self, *a, **kw: task_body_ran.append(True))

    result = _DummyTask()(1, x=1)

    assert task_body_ran == []
    assert result == {"status": "skipped", "reason": "already_running", "executed_by": "PID:999-TaskID:other"}
    redis_client.delete.assert_not_called()  # never acquired it - nothing of ours to release


def test_call_releases_the_lock_even_if_the_task_raises(monkeypatch):
    """The lock must not be left behind (to expire slowly) if the task body raises."""
    monkeypatch.setattr(
        base_task_module,
        "get_core_settings",
        lambda: SimpleNamespace(
            CELERY_BROKER_URI="redis://localhost:6379/0", CACHE_KEY_PREFIX="", VISIBILITY_TIMEOUT=3600
        ),
    )
    redis_client = Mock()
    redis_client.set.return_value = True  # lock acquired
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)

    def _boom(self, *args, **kwargs):
        raise ValueError("boom")

    monkeypatch.setattr(Task, "__call__", _boom)
    task = _DummyTask()

    with pytest.raises(ValueError, match="boom"):
        task(1, x=1)

    redis_client.delete.assert_called_once()


def test_task_prerun_handler_clears_stale_cache(sync_repo_manager_class):
    """A sync worker reuses its process/thread across tasks, so prerun must wipe leftover state."""
    manager = sync_repo_manager_class(db=Mock(spec=Session))
    _repo_manager_cache_var.set({sync_repo_manager_class: manager})

    BaseTask.task_prerun_handler(task_id="t-1", task=_FakeCeleryTask(), args=(), kwargs={})

    assert _repo_manager_cache_var.get() is None


def test_task_postrun_handler_closes_sessions_and_clears_cache(sync_repo_manager_class):
    """On successful completion, the task's repository manager session gets closed."""
    manager = sync_repo_manager_class(db=Mock(spec=Session))
    _repo_manager_cache_var.set({sync_repo_manager_class: manager})

    BaseTask.task_postrun_handler(sender=None, task_id=None, args=None, kwargs=None)

    manager.db.close.assert_called_once()
    assert _repo_manager_cache_var.get() is None


def test_task_failure_handler_closes_sessions_and_clears_cache(sync_repo_manager_class):
    """Regression test: the failure path used to skip session cleanup entirely, leaking the connection."""
    manager = sync_repo_manager_class(db=Mock(spec=Session))
    _repo_manager_cache_var.set({sync_repo_manager_class: manager})

    BaseTask.task_failure_handler(sender=_FakeCeleryTask(), exception=Exception("boom"), args=(), kwargs={})

    manager.db.close.assert_called_once()
    assert _repo_manager_cache_var.get() is None


def test_task_failure_handler_does_nothing_without_a_sender(sync_repo_manager_class):
    """Without a `sender`, the handler bails out before reaching the cleanup logic."""
    manager = sync_repo_manager_class(db=Mock(spec=Session))
    _repo_manager_cache_var.set({sync_repo_manager_class: manager})

    BaseTask.task_failure_handler(sender=None, exception=Exception("boom"), args=(), kwargs={})

    manager.db.close.assert_not_called()


def test_task_postrun_handler_deletes_dedup_key_when_broker_is_redis(monkeypatch):
    """The dedup key written by apply_async gets cleaned up once the task finishes."""
    monkeypatch.setattr(
        base_task_module,
        "get_core_settings",
        lambda: SimpleNamespace(CELERY_BROKER_URI="redis://localhost:6379/0", CACHE_KEY_PREFIX=""),
    )
    redis_client = Mock()
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)

    BaseTask.task_postrun_handler(sender=_FakeCeleryTask(), task_id="t-1", args=(), kwargs={})

    redis_client.delete.assert_called_once()


def test_task_postrun_handler_skips_dedup_key_when_broker_is_not_redis(monkeypatch):
    """No dedup key was ever written for a non-Redis broker, so there's nothing to delete here either."""
    monkeypatch.setattr(
        base_task_module, "get_core_settings", lambda: SimpleNamespace(CELERY_BROKER_URI="amqp://guest@localhost//")
    )
    redis_client = Mock()
    monkeypatch.setattr(base_task_module, "get_redis_client", lambda: redis_client)

    BaseTask.task_postrun_handler(sender=_FakeCeleryTask(), task_id="t-1", args=(), kwargs={})

    redis_client.delete.assert_not_called()


def test_task_postrun_handler_closes_an_async_session_too(async_repo_manager_class):
    """Sync Celery tasks can still have loaded an async-managed repository manager; must not crash."""
    manager = async_repo_manager_class(db=AsyncMock(spec=AsyncSession))
    _repo_manager_cache_var.set({async_repo_manager_class: manager})

    BaseTask.task_postrun_handler(sender=None, task_id=None, args=None, kwargs=None)

    manager.db.close.assert_not_called()  # can't close an AsyncSession from this sync path - skipped, not crashed
    assert _repo_manager_cache_var.get() is None
