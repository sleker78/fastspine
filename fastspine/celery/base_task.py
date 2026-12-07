import hashlib
import importlib
import json
import os

from celery import Task
from celery.signals import task_failure, task_postrun, task_prerun

from ..ctx.ctx_pool import ctxpool
from ..dependencies.repository_manager import _close_sessions_sync
from ..redis.client import get_sync_redis_client as get_redis_client
from ..settings import get_core_settings
from ..util.debug_util import DebugUtil
from .broker import is_redis_broker


class BaseTask(Task):
    """A base task class that can be extended for custom behavior."""

    @staticmethod
    def _dedup_enabled() -> bool:
        """Whether Redis-based task deduplication should run.

        Only meaningful when the broker is Redis - Redis itself has no built-in message
        deduplication, which is why this exists. Other brokers (RabbitMQ, ...) handle
        deduplication at the transport level via their own module/plugin, so this app-level
        check is skipped there rather than requiring a working cache-Redis connection for
        something that broker already does.
        """
        return is_redis_broker(get_core_settings().CELERY_BROKER_URI)

    @staticmethod
    def generate_unique_task_id(task_name: str, args=None, kwargs=None):
        """Generate a unique task ID based on method name and arguments."""
        args = args or {}
        kwargs = kwargs or {}
        settings = get_core_settings()
        # Use method name, arguments, and keyword arguments to generate a hash
        task_data = {"method": task_name, "args": args, "kwargs": kwargs}
        task_data_str = json.dumps(task_data, sort_keys=True)  # Ensure consistent order of keys
        return f"{settings.CACHE_KEY_PREFIX}{hashlib.sha256(task_data_str.encode()).hexdigest()}"

    @staticmethod
    def generate_execution_key(task_name: str, args=None, kwargs=None):
        """Generate a Redis key used to lock a single execution of a task message.

        Distinct from `generate_unique_task_id`, which guards against duplicate
        *submissions*. This key guards against the same broker message being
        *executed* concurrently by two workers (e.g. Redis redelivering a message
        after `VISIBILITY_TIMEOUT` while a long-running task is still in flight).
        """
        args = args or {}
        kwargs = kwargs or {}
        settings = get_core_settings()
        task_data = {"method": task_name, "args": args, "kwargs": kwargs}
        task_data_str = json.dumps(task_data, sort_keys=True)
        return f"{settings.CACHE_KEY_PREFIX}exec_lock:{hashlib.sha256(task_data_str.encode()).hexdigest()}"

    def _cache_task_id(self, task_key):
        """Store the task ID in Redis to mark the task as already executed."""
        redis_client = get_redis_client()
        if redis_client is not None:
            return redis_client.set(task_key, "exists", nx=True)  # No expiration time set

        return None

    def _try_acquire_execution_lock(self, execution_key, worker_info) -> str | None:
        """Try to acquire the execution lock.

        Returns `None` if the lock was acquired (caller may proceed). Otherwise returns a
        description of whoever already holds it, falling back to `"unknown"` if the other
        worker released the lock in the gap between the failed `SET` and this read - the
        caller only needs one of these two outcomes, not a separate follow-up Redis call.
        """
        redis_client = get_redis_client()
        if redis_client is None:
            return None  # No Redis, allow execution

        # Expire the lock after VISIBILITY_TIMEOUT so a crashed worker that never
        # reaches the `finally` release doesn't block execution forever - that is
        # also when the broker would redeliver the message anyway.
        result = redis_client.set(
            execution_key,
            worker_info,
            nx=True,  # Only set if key doesn't exist
            ex=get_core_settings().VISIBILITY_TIMEOUT,
        )

        if result:
            DebugUtil.debug(f"Acquired execution lock: {execution_key}")
            return None

        existing_worker_raw = redis_client.get(execution_key)
        existing_worker = existing_worker_raw.decode() if existing_worker_raw is not None else "unknown"
        DebugUtil.debug(f"Execution lock already held by: {existing_worker}")
        return existing_worker

    def _release_execution_lock(self, execution_key):
        """Release the execution lock."""
        redis_client = get_redis_client()
        if redis_client is not None:
            result = redis_client.delete(execution_key)
            DebugUtil.debug(f"Released execution lock: {execution_key} (result: {result})")

    def __call__(self, *args, **kwargs):
        """Override task execution to add execution-time deduplication."""
        if not self._dedup_enabled():
            return super().__call__(*args, **kwargs)

        execution_key = self.generate_execution_key(self.name, args, kwargs)
        worker_info = f"PID:{os.getpid()}-TaskID:{self.request.id}"

        DebugUtil.debug(f"Task {self.name} starting execution check - Worker: {worker_info}")

        existing_worker = self._try_acquire_execution_lock(execution_key, worker_info)
        if existing_worker is not None:
            # Another worker is already executing this task - silently skip
            DebugUtil.debug(f"Task {self.name} already being executed by {existing_worker} - skipping")
            return {"status": "skipped", "reason": "already_running", "executed_by": existing_worker}

        try:
            DebugUtil.debug(f"Executing task {self.name} - Worker: {worker_info}")
            result = super().__call__(*args, **kwargs)
            DebugUtil.debug(f"Task {self.name} completed successfully - Worker: {worker_info}")
            return result
        except Exception as exc:
            DebugUtil.debug(f"Task {self.name} failed - Worker: {worker_info} - Error: {exc}")
            raise
        finally:
            self._release_execution_lock(execution_key)

    def apply_async(self, args=None, kwargs=None, *other_args, **other_kwargs):
        """Override apply_async to generate a unique task ID before execution."""
        if not self._dedup_enabled():
            return super().apply_async(args, kwargs, *other_args, **other_kwargs)

        DebugUtil.debug(f"Applying task {self.name} with args: {args}, kwargs: {kwargs}")
        task_key = BaseTask.generate_unique_task_id(self.name, args, kwargs)

        if not self._cache_task_id(task_key):
            DebugUtil.debug(f"Task with key {task_key} already exists. Skipping execution.")
            return {"status": f"Task with key {task_key} already exists. Skipping execution."}

        DebugUtil.debug(f"Task with key {task_key} does not exist. Proceeding with execution.")

        # Call the original apply_async method to proceed with task execution
        try:
            return super().apply_async(args, kwargs, *other_args, **other_kwargs)
        except Exception:
            redis_client = get_redis_client()
            if redis_client is not None:
                redis_client.delete(task_key)
            raise

    @staticmethod
    def _clear_cache():
        """Clear the task cache."""
        # clear_repo_cache()
        # clear_service_cache()
        ctxpool.clear()

    @task_prerun.connect
    def task_prerun_handler(task_id, task, args, kwargs, **extra_kwargs):
        """Handle task execution before running."""
        DebugUtil.debug(f"Task {task.name} started with task ID: {task_id}")
        BaseTask._clear_cache()

    @task_postrun.connect
    def task_postrun_handler(sender: "BaseTask | None" = None, task_id=None, args=None, kwargs=None, **other_kwargs):
        """Handle task completion after running."""
        if sender is not None:
            DebugUtil.debug(f"Task {sender.name} completed with task ID: {task_id}")
            if task_id is not None and BaseTask._dedup_enabled():
                task_key = BaseTask.generate_unique_task_id(sender.name, args, kwargs)
                redis_client = get_redis_client()
                if redis_client is not None:
                    DebugUtil.debug(f"Deleting task key {task_key} from Redis.")
                    redis_client.delete(task_key)
        DebugUtil.debug("Closing repository manager sessions opened during the task.")
        _close_sessions_sync()
        BaseTask._clear_cache()

    @task_failure.connect
    def task_failure_handler(sender: "BaseTask | None" = None, exception=None, args=None, kwargs=None, **other_kwargs):
        """Handle task failure."""
        if sender is None:
            return

        # === Fallback call ===
        try:
            failed_method_sufix = "__fallback"
            task_name = sender.run.__name__
            failed_func_name = f"{task_name}{failed_method_sufix}"
            mod = importlib.import_module(sender.__module__)
            failed_func = getattr(mod, failed_func_name, None)
            if callable(failed_func):
                failed_func(*args, **kwargs)
            else:
                DebugUtil.debug(f"Fallback method {failed_func_name} not defined")
        except Exception as e:
            DebugUtil.debug(f"Fallback handler error: {e}")
        DebugUtil.debug("Closing repository manager sessions opened during the task.")
        _close_sessions_sync()
        BaseTask._clear_cache()
