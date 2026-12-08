import asyncio
import logging

import pytest

from fastspine.lib.contextualize import (
    FastSpineFormatter,
    _on_setup_logging,
    acontextualize,
    clear_context,
    contextualize,
    get_current_context,
    log_context,
    make_record,
    parse_log_level,
    setup_logging,
    update_context,
    with_context,
)


@pytest.fixture(autouse=True)
def _reset_log_context():
    """Every test starts with an empty logging context."""
    token = log_context.set(None)
    yield
    log_context.reset(token)


# --- parse_log_level -------------------------------------------------------------------------


def test_parse_log_level_root_only():
    """A single level string sets only the root logger."""
    assert parse_log_level("INFO") == {"root": logging.INFO}


def test_parse_log_level_with_module_overrides():
    """Module-specific overrides are parsed alongside the mandatory root level."""
    result = parse_log_level("INFO app=DEBUG lib.foo=ERROR")

    assert result == {"root": logging.INFO, "app": logging.DEBUG, "lib.foo": logging.ERROR}


def test_parse_log_level_strips_surrounding_whitespace():
    """Whitespace around the whole string and between instructions is ignored."""
    result = parse_log_level("  WARNING   app=DEBUG  ")

    assert result == {"root": logging.WARNING, "app": logging.DEBUG}


def test_parse_log_level_rejects_invalid_root_level():
    """An unrecognized root level raises ValueError."""
    with pytest.raises(ValueError, match="Invalid root log level"):
        parse_log_level("NOTALEVEL")


def test_parse_log_level_rejects_malformed_instruction():
    """An instruction that isn't `module=LEVEL` raises ValueError."""
    with pytest.raises(ValueError, match="Invalid log instruction"):
        parse_log_level("INFO not-an-instruction")


def test_parse_log_level_rejects_invalid_module_level():
    """A well-formed instruction with an unknown level name raises ValueError."""
    with pytest.raises(ValueError, match="Invalid log level"):
        parse_log_level("INFO app=NOTALEVEL")


# --- contextualize / acontextualize -----------------------------------------------------------


def test_contextualize_sets_and_restores_context():
    """Inside the block the context holds the new kwargs; outside it's gone."""
    assert get_current_context() == {}

    with contextualize(user_id=123) as ctx:
        assert ctx["user_id"] == 123
        assert get_current_context()["user_id"] == 123

    assert get_current_context() == {}


def test_contextualize_generates_a_correlation_id_when_missing():
    """A correlation_id is auto-generated if the caller doesn't provide one."""
    with contextualize() as ctx:
        assert "correlation_id" in ctx
        assert "context_created_at" in ctx


def test_contextualize_preserves_an_explicit_correlation_id():
    """An explicitly passed correlation_id is not overwritten."""
    with contextualize(correlation_id="my-id") as ctx:
        assert ctx["correlation_id"] == "my-id"


def test_contextualize_merges_with_existing_context():
    """Nested contextualize() calls merge with, rather than replace, the outer context."""
    with contextualize(a=1):
        with contextualize(b=2) as inner:
            assert inner["a"] == 1
            assert inner["b"] == 2
        # Back to only the outer context after the inner block exits.
        assert get_current_context()["a"] == 1
        assert "b" not in get_current_context()


def test_contextualize_restores_context_even_on_exception():
    """The context is restored even if the block raises."""

    def _raise_inside_context():
        with contextualize(user_id=2):
            raise ValueError("boom")

    with contextualize(user_id=1):
        with pytest.raises(ValueError):
            _raise_inside_context()
        assert get_current_context()["user_id"] == 1


@pytest.mark.asyncio
async def test_acontextualize_sets_and_restores_context():
    """Async counterpart of contextualize behaves the same way."""
    async with acontextualize(request_id="abc") as ctx:
        assert ctx["request_id"] == "abc"
        assert get_current_context()["request_id"] == "abc"

    assert get_current_context() == {}


# --- get_current_context / update_context / clear_context ------------------------------------


def test_get_current_context_returns_a_copy():
    """Mutating the returned dict must not leak back into the context var."""
    with contextualize(user_id=1):
        snapshot = get_current_context()
        snapshot["user_id"] = 999

        assert get_current_context()["user_id"] == 1


def test_update_context_merges_into_the_current_context():
    """update_context adds/overwrites keys without needing a `with` block."""
    clear_context()
    update_context(a=1)
    update_context(b=2)

    assert get_current_context() == {"a": 1, "b": 2}


def test_clear_context_empties_the_context():
    """clear_context resets to an empty dict."""
    update_context(a=1)
    clear_context()

    assert get_current_context() == {}


# --- with_context decorator -------------------------------------------------------------------


def test_with_context_wraps_a_sync_function():
    """The sync function sees the injected context while running, and it's gone after."""
    captured = {}

    @with_context({"module": "widgets"})
    def process():
        captured.update(get_current_context())
        return "done"

    assert process() == "done"
    assert captured["module"] == "widgets"
    assert get_current_context() == {}


def test_with_context_wraps_an_async_function():
    """The async function sees the injected context while running, and it's gone after."""
    captured = {}

    @with_context({"module": "widgets_async"})
    async def process():
        captured.update(get_current_context())
        return "done"

    result = asyncio.run(process())

    assert result == "done"
    assert captured["module"] == "widgets_async"
    assert get_current_context() == {}


# --- FastSpineFormatter ------------------------------------------------------------------------


def test_fastspine_formatter_formats_each_log_level():
    """The formatter has a format configured for every standard log level and renders a message."""
    formatter = FastSpineFormatter()

    for level in (logging.DEBUG, logging.INFO, logging.WARNING, logging.ERROR, logging.CRITICAL):
        record = logging.LogRecord(
            name="test",
            level=level,
            pathname=__file__,
            lineno=1,
            msg="hello",
            args=(),
            exc_info=None,
        )
        formatted = formatter.format(record)
        assert "hello" in formatted


# --- make_record -------------------------------------------------------------------------------


def test_make_record_merges_context_into_extra():
    """`make_record` must inject the current logging context into the record's `extra`."""
    factory = logging.getLogRecordFactory()
    try:
        with contextualize(user_id=42):
            record = make_record(
                None,
                "test",
                logging.INFO,
                __file__,
                1,
                "hello",
                (),
                None,
            )
    finally:
        logging.setLogRecordFactory(factory)

    assert record.__dict__["extra"]["user_id"] == 42


def test_make_record_extra_overrides_context_on_conflict():
    """An explicit `extra` key takes priority over the same key from the context."""
    with contextualize(user_id=1):
        record = make_record(
            None,
            "test",
            logging.INFO,
            __file__,
            1,
            "hello",
            (),
            None,
            extra={"user_id": 2},
        )

    assert record.__dict__["extra"]["user_id"] == 2


def test_make_record_adds_context_duration_when_timestamped():
    """A context created via `contextualize()` carries `context_created_at`, which becomes `context_duration`."""
    with contextualize():
        record = make_record(None, "test", logging.INFO, __file__, 1, "hello", (), None)

    assert "context_duration" in record.__dict__["extra"]


# --- setup_logging / _on_setup_logging ---------------------------------------------------------


def test_on_setup_logging_is_a_noop():
    """`_on_setup_logging` exists only to override Celery's own logging setup; it does nothing."""
    assert _on_setup_logging() is None
    assert _on_setup_logging(loglevel="DEBUG") is None


def test_setup_logging_rejects_an_invalid_level_before_touching_global_state(tmp_path, monkeypatch):
    """An invalid log level fails fast, before any file/handler/logging-class mutation happens."""
    monkeypatch.delenv("LOG_LEVEL", raising=False)

    with pytest.raises(ValueError, match="Invalid root log level"):
        setup_logging(log_level="NOTALEVEL", file_pattern=str(tmp_path / "test-{hostname}.log"))

    assert list(tmp_path.iterdir()) == []


def test_setup_logging_creates_the_log_file_and_wires_handlers(tmp_path, monkeypatch):
    """`setup_logging` creates the log file's directory and attaches both handlers to the 'root' logger."""
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    monkeypatch.setattr(logging._loggerClass, "makeRecord", logging._loggerClass.makeRecord)
    root_logger = logging.getLogger("root")
    original_handlers = list(root_logger.handlers)

    try:
        setup_logging(log_level="DEBUG", file_pattern=str(tmp_path / "test-{hostname}.log"))

        log_files = list(tmp_path.glob("test-*.log"))
        assert len(log_files) == 1
        assert len(root_logger.handlers) == len(original_handlers) + 2
    finally:
        for handler in list(root_logger.handlers):
            if handler not in original_handlers:
                root_logger.removeHandler(handler)


def test_setup_logging_env_var_takes_precedence_over_argument(tmp_path, monkeypatch):
    """`LOG_LEVEL` env var overrides the `log_level` argument when both are set."""
    monkeypatch.setenv("LOG_LEVEL", "NOTALEVEL")

    with pytest.raises(ValueError, match="Invalid root log level"):
        setup_logging(log_level="INFO", file_pattern=str(tmp_path / "test-{hostname}.log"))
