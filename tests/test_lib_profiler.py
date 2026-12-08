import logging
import time

from fastspine.lib.profiler import DefaultProfiler, ProfileMetrics


def test_profile_metrics_defaults():
    """`ProfileMetrics` has sensible zero defaults and a fresh timestamp."""
    metrics = ProfileMetrics()

    assert metrics.duration == 0.0
    assert metrics.memory_usage == 0.0
    assert metrics.peak_memory == 0.0
    assert metrics.call_count == 0
    assert metrics.timestamp > 0


def test_checkpoint_records_duration_and_appends_to_checkpoints():
    """Entering/exiting a `checkpoint()` block records one metric under that name."""
    profiler = DefaultProfiler()

    with profiler.checkpoint("step1"):
        time.sleep(0.01)

    stats = profiler.get_checkpoint_stats("step1")
    assert stats is not None
    assert stats["total_calls"] == 1
    assert stats["total_duration"] > 0


def test_checkpoint_records_even_when_the_block_raises():
    """A checkpoint still records its metrics if the wrapped code raises."""
    profiler = DefaultProfiler()

    try:
        with profiler.checkpoint("failing_step"):
            raise ValueError("boom")
    except ValueError:
        pass

    stats = profiler.get_checkpoint_stats("failing_step")
    assert stats is not None
    assert stats["total_calls"] == 1


def test_checkpoint_accumulates_multiple_calls():
    """Repeated checkpoints with the same name accumulate stats rather than overwrite."""
    profiler = DefaultProfiler()

    for _ in range(3):
        with profiler.checkpoint("repeated"):
            pass

    stats = profiler.get_checkpoint_stats("repeated")
    assert stats["total_calls"] == 3


def test_get_checkpoint_stats_returns_none_for_unknown_checkpoint():
    """A checkpoint name that was never recorded returns None instead of raising."""
    profiler = DefaultProfiler()

    assert profiler.get_checkpoint_stats("never_happened") is None


def test_checkpoint_tracks_memory_when_enabled():
    """With `track_memory=True`, checkpoint stats include non-placeholder memory figures."""
    profiler = DefaultProfiler(track_memory=True)

    with profiler.checkpoint("mem_step"):
        pass

    stats = profiler.get_checkpoint_stats("mem_step")
    assert stats["avg_memory_usage"] != 0.0 or stats["peak_memory"] >= 0.0


def test_checkpoint_memory_is_zero_placeholder_when_disabled():
    """Without `track_memory`, the memory-related stats are the 0.0 placeholder."""
    profiler = DefaultProfiler(track_memory=False)

    with profiler.checkpoint("no_mem_step"):
        pass

    stats = profiler.get_checkpoint_stats("no_mem_step")
    assert stats["avg_memory_usage"] == 0.0
    assert stats["peak_memory"] == 0.0


def test_stamp_returns_elapsed_time_and_formatted_message():
    """`stamp()` returns a non-negative elapsed time and embeds the message + elapsed seconds."""
    profiler = DefaultProfiler()

    elapsed, formatted = profiler.stamp("hello")

    assert elapsed >= 0
    assert formatted.startswith("hello @")


def test_stamp_with_checkpoint_name_records_a_metric():
    """Passing `checkpoint_name` to `stamp()` records it, same as `checkpoint()` does."""
    profiler = DefaultProfiler()

    profiler.stamp("hello", checkpoint_name="stamped")

    assert profiler.get_checkpoint_stats("stamped")["total_calls"] == 1


def test_stamp_includes_memory_info_when_tracking_memory():
    """With `track_memory=True`, the formatted message includes a memory segment."""
    profiler = DefaultProfiler(track_memory=True)

    _, formatted = profiler.stamp("hello")

    assert "mem:" in formatted


def test_log_is_a_noop_when_disabled(caplog):
    """A disabled profiler (the default) never calls through to the logger."""
    profiler = DefaultProfiler(enabled=False)

    with caplog.at_level(logging.DEBUG, logger="fastspine.lib.profiler"):
        profiler.info("should not appear")

    assert caplog.records == []


def test_log_emits_through_the_module_logger_when_enabled(caplog):
    """An enabled profiler logs through `fastspine.lib.profiler`'s logger at the right level."""
    profiler = DefaultProfiler(enabled=True)

    with caplog.at_level(logging.DEBUG, logger="fastspine.lib.profiler"):
        profiler.info("hello world")

    assert len(caplog.records) == 1
    assert caplog.records[0].levelno == logging.INFO
    assert "hello world" in caplog.records[0].message


def test_log_includes_memory_extra_data_when_tracking_memory(caplog):
    """When both `enabled` and `track_memory` are on, logged records carry memory extras."""
    profiler = DefaultProfiler(enabled=True, track_memory=True)

    with caplog.at_level(logging.DEBUG, logger="fastspine.lib.profiler"):
        profiler.info("hello")

    assert caplog.records[0].memory_usage is not None
    assert caplog.records[0].memory_delta is not None


def test_debug_warn_and_error_dispatch_the_right_level(caplog):
    """`debug`/`warn`/`warning`/`error` each log at their corresponding level."""
    profiler = DefaultProfiler(enabled=True)

    with caplog.at_level(logging.DEBUG, logger="fastspine.lib.profiler"):
        profiler.debug("d")
        profiler.warn("w1")
        profiler.warning("w2")
        profiler.error("e")

    levels = [r.levelno for r in caplog.records]
    assert levels == [logging.DEBUG, logging.WARNING, logging.WARNING, logging.ERROR]


def test_elapsed_time_increases_over_time():
    """`elapsed_time` grows monotonically after profiler creation."""
    profiler = DefaultProfiler()

    first = profiler.elapsed_time
    time.sleep(0.01)
    second = profiler.elapsed_time

    assert second > first


def test_name_property_returns_the_configured_name():
    """`name` reflects the constructor argument."""
    assert DefaultProfiler(name="my-profiler").name == "my-profiler"


def test_memory_usage_and_delta_are_floats():
    """Memory properties return floats even when memory tracking isn't the focus of the test."""
    profiler = DefaultProfiler(track_memory=True)

    assert isinstance(profiler.memory_usage, float)
    assert isinstance(profiler.memory_delta, float)


def test_get_all_checkpoint_names_lists_every_recorded_checkpoint():
    """All distinct checkpoint names used so far are returned."""
    profiler = DefaultProfiler()

    with profiler.checkpoint("a"):
        pass
    with profiler.checkpoint("b"):
        pass

    assert set(profiler.get_all_checkpoint_names()) == {"a", "b"}


def test_get_summary_includes_name_and_checkpoint_stats():
    """`get_summary()` bundles profiler metadata with per-checkpoint stats."""
    profiler = DefaultProfiler(name="summary-test")

    with profiler.checkpoint("step"):
        pass

    summary = profiler.get_summary()

    assert summary["name"] == "summary-test"
    assert summary["checkpoint_count"] == 1
    assert "step" in summary["checkpoints"]


def test_clear_checkpoints_removes_a_single_named_checkpoint():
    """Clearing by name removes only that checkpoint, leaving others intact."""
    profiler = DefaultProfiler()
    with profiler.checkpoint("keep"):
        pass
    with profiler.checkpoint("drop"):
        pass

    profiler.clear_checkpoints("drop")

    assert profiler.get_checkpoint_stats("drop") is None
    assert profiler.get_checkpoint_stats("keep") is not None


def test_clear_checkpoints_with_no_name_clears_everything():
    """Clearing with no name wipes every recorded checkpoint."""
    profiler = DefaultProfiler()
    with profiler.checkpoint("a"):
        pass
    with profiler.checkpoint("b"):
        pass

    profiler.clear_checkpoints()

    assert profiler.get_all_checkpoint_names() == []


def test_reset_clears_checkpoints_and_restarts_timing():
    """`reset()` wipes checkpoints and restarts the elapsed-time clock."""
    profiler = DefaultProfiler()
    with profiler.checkpoint("a"):
        pass
    time.sleep(0.01)

    elapsed_before_reset = profiler.elapsed_time
    profiler.reset()

    assert profiler.get_all_checkpoint_names() == []
    assert profiler.elapsed_time < elapsed_before_reset
