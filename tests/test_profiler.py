import pytest

from fastspine.dependencies import profiler as profiler_module
from fastspine.dependencies.profiler import load_profiler, set_profiler_factory
from fastspine.lib.profiler import DefaultProfiler, Profiler


class _DuckTypedProfiler:
    """Satisfies the `Profiler` protocol without inheriting from anything FastSpine-specific."""

    def __init__(self):
        self.messages = []

    def debug(self, message, *args, checkpoint_name=None, **kwds):
        """Record a debug-level message."""
        self.messages.append(("debug", message))

    def info(self, message, *args, checkpoint_name=None, **kwds):
        """Record an info-level message."""
        self.messages.append(("info", message))

    def warning(self, message, *args, checkpoint_name=None, **kwds):
        """Record a warning-level message."""
        self.messages.append(("warning", message))

    def error(self, message, *args, checkpoint_name=None, **kwds):
        """Record an error-level message."""
        self.messages.append(("error", message))


class _NotAProfiler:
    """Missing `.error()` - does not satisfy the `Profiler` protocol."""

    def debug(self, message, *args, checkpoint_name=None, **kwds):
        """Do nothing."""

    def info(self, message, *args, checkpoint_name=None, **kwds):
        """Do nothing."""

    def warning(self, message, *args, checkpoint_name=None, **kwds):
        """Do nothing."""


@pytest.fixture(autouse=True)
def _reset_profiler_state():
    """Every test starts with no custom factory and a freshly-built profiler."""
    set_profiler_factory(None)
    profiler_module.profiler_ctx.set(None)
    yield
    set_profiler_factory(None)
    profiler_module.profiler_ctx.set(None)


def test_default_profiler_satisfies_the_protocol():
    """`DefaultProfiler` is the concrete class `load_profiler()` falls back to."""
    assert isinstance(DefaultProfiler(), Profiler)


def test_a_duck_typed_class_satisfies_the_protocol_without_inheriting():
    """Structural typing: any class with the four methods counts, no base class required."""
    assert isinstance(_DuckTypedProfiler(), Profiler)


def test_a_class_missing_a_method_does_not_satisfy_the_protocol():
    """Missing `.error()` means it's not a `Profiler`, even though it looks close."""
    assert not isinstance(_NotAProfiler(), Profiler)


def test_load_profiler_defaults_to_default_profiler():
    """With no factory registered, load_profiler() builds a DefaultProfiler from settings."""
    profiler = load_profiler()
    assert isinstance(profiler, DefaultProfiler)


def test_load_profiler_reuses_the_same_instance_within_a_context():
    """Repeated calls in the same context return the same cached instance, not a new one."""
    first = load_profiler()
    second = load_profiler()
    assert first is second


def test_load_profiler_uses_a_registered_custom_factory():
    """A registered factory's instance is what load_profiler() returns, not DefaultProfiler."""
    custom = _DuckTypedProfiler()
    set_profiler_factory(lambda: custom)

    profiler = load_profiler()

    assert profiler is custom


def test_set_profiler_factory_none_restores_the_default():
    """Passing None to set_profiler_factory reverts to building a DefaultProfiler."""
    set_profiler_factory(lambda: _DuckTypedProfiler())
    assert isinstance(load_profiler(), _DuckTypedProfiler)

    set_profiler_factory(None)
    profiler_module.profiler_ctx.set(None)

    assert isinstance(load_profiler(), DefaultProfiler)


def test_a_factory_returning_a_non_conforming_object_raises_type_error():
    """A factory that forgets a method fails loudly at build time, not with an AttributeError later."""
    set_profiler_factory(lambda: _NotAProfiler())

    with pytest.raises(TypeError, match="doesn't satisfy the Profiler protocol"):
        load_profiler()
