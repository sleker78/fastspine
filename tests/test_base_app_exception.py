import pytest

from fastspine.exception.base_app_exception import BaseAppError, BaseError


def test_subclass_without_status_code_is_rejected():
    """`__init_subclass__` enforces that every subclass defines STATUS_CODE."""
    with pytest.raises(TypeError, match="must define STATUS_CODE"):

        class _MissingStatusCodeError(BaseAppError):
            DEFAULT_MESSAGE = "oops"


def test_subclass_without_default_message_is_rejected():
    """`__init_subclass__` enforces that every subclass defines DEFAULT_MESSAGE."""
    with pytest.raises(TypeError, match="must define DEFAULT_MESSAGE"):

        class _MissingDefaultMessageError(BaseAppError):
            STATUS_CODE = 400


def test_subclass_with_both_constants_is_accepted():
    """A subclass defining both constants is valid and instantiable."""

    class _ValidError(BaseAppError):
        STATUS_CODE = 400
        DEFAULT_MESSAGE = "bad request"

    err = _ValidError()
    assert err.status_code == 400
    assert err.message == "bad request"


def test_default_message_and_status_code_are_used_when_not_overridden():
    """Instantiating without arguments falls back to the class-level constants."""

    class _ValidError(BaseAppError):
        STATUS_CODE = 403
        DEFAULT_MESSAGE = "forbidden"

    err = _ValidError()

    assert err.status_code == 403
    assert err.message == "forbidden"
    assert str(err) == "forbidden"


def test_explicit_message_and_status_code_override_the_defaults():
    """Passing `message`/`status_code` at construction time overrides the class defaults."""

    class _ValidError(BaseAppError):
        STATUS_CODE = 403
        DEFAULT_MESSAGE = "forbidden"

    err = _ValidError(message="custom message", status_code=499)

    assert err.status_code == 499
    assert err.message == "custom message"
    assert str(err) == "custom message"


def test_base_error_stores_detail_and_status_code():
    """`BaseError` (the non-constant-enforcing base) keeps whatever detail/status_code it's given."""
    err = BaseError("something broke", status_code=502)

    assert err.detail == "something broke"
    assert err.status_code == 502
    assert str(err) == "something broke"


def test_base_error_defaults_status_code_to_500():
    """`BaseError` defaults to a 500 status code when none is given."""
    err = BaseError("oops")

    assert err.status_code == 500
