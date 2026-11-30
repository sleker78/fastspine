from typing import Callable

from fastspine.lib.profiler import DefaultProfiler, Profiler

from ..ctx.ctx_pool import ctxpool
from ..settings import get_core_settings

profiler_ctx = ctxpool.new("profiler_ctx", default=None)

_profiler_factory: Callable[[], Profiler] | None = None


def set_profiler_factory(factory: Callable[[], Profiler] | None) -> None:
    """Register a factory for building this process's `Profiler` instance.

    Call this once at process startup - same process-per-entrypoint discipline as
    `register_sessions`/`init_core_settings` (a FastAPI app, a CLI command, a Celery worker each
    need their own call, since each is a separate process) - before anything calls
    `load_profiler()`/`fetch_profiler()`. The factory takes no arguments; read
    `get_core_settings()` yourself inside it if your custom `Profiler` needs settings-driven
    behavior. Pass `None` to restore the default (a `DefaultProfiler` built from
    `PROFILER_NAME`/`PROFILER_TRACK_MEMORY`/`PROFILER_ENABLED`/`PROFILER_LOG_LEVEL`).

    `Profiler` is a `Protocol` (`debug`/`info`/`warning`/`error`) - the factory's return value
    just needs to structurally satisfy it, no particular base class required. It's checked with
    `isinstance()` the first time it's actually built (lazily, not when you call this function),
    raising `TypeError` if it doesn't - a factory that forgets e.g. `.error()` fails loudly at
    that point rather than later with a confusing `AttributeError` from deep inside some decorator.
    """
    global _profiler_factory
    _profiler_factory = factory


def _build_profiler() -> Profiler:
    """Build a new `Profiler` instance, via the registered factory if one was set."""
    if _profiler_factory is not None:
        profiler = _profiler_factory()
        if not isinstance(profiler, Profiler):
            raise TypeError(
                f"profiler_factory returned {profiler!r}, which doesn't satisfy the Profiler "
                "protocol (needs debug/info/warning/error methods)."
            )
        return profiler

    settings = get_core_settings()
    return DefaultProfiler(
        name=settings.PROFILER_NAME,
        track_memory=settings.PROFILER_TRACK_MEMORY,
        enabled=settings.PROFILER_ENABLED,
        level=settings.PROFILER_LOG_LEVEL,
    )


def load_profiler() -> Profiler:
    """Return a Profiler instance outside FastApi lifecycle ie celery task."""
    profiler = ctxpool.get("profiler_ctx", default=None)
    if profiler is None:
        profiler = _build_profiler()
        profiler_ctx.set(profiler)
    return profiler


def fetch_profiler():
    """Fetch the Profiler instance inside Depends."""
    return load_profiler()
