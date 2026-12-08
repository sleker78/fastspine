from datetime import datetime, timedelta, timezone

from fastspine.util.dates import format_date, is_date_in_future, month_diff, now


def test_now_returns_a_timezone_aware_utc_datetime():
    """`now()` defaults to UTC and returns a tz-aware datetime close to the real current time."""
    result = now()

    assert result.tzinfo is not None
    assert abs((result - datetime.now(timezone.utc)).total_seconds()) < 5


def test_is_date_in_future_with_a_future_tz_aware_date():
    """A tz-aware date in the future is reported as such."""
    future = datetime.now(timezone.utc) + timedelta(days=1)

    assert is_date_in_future(future) is True


def test_is_date_in_future_with_a_past_tz_aware_date():
    """A tz-aware date in the past is not in the future."""
    past = datetime.now(timezone.utc) - timedelta(days=1)

    assert is_date_in_future(past) is False


def test_is_date_in_future_assumes_utc_for_a_naive_date():
    """A naive (no tzinfo) datetime is treated as UTC rather than raising a comparison error."""
    naive_future = datetime.now() + timedelta(days=1)  # noqa: DTZ005

    assert is_date_in_future(naive_future) is True


def test_format_date_with_the_default_format():
    """The default format is `%Y-%m-%d %H:%M:%S`."""
    date = datetime(2024, 3, 7, 13, 45, 30)  # noqa: DTZ001

    assert format_date(date) == "2024-03-07 13:45:30"


def test_format_date_with_a_custom_format():
    """A custom `date_format` string is honored."""
    date = datetime(2024, 3, 7, 13, 45, 30)  # noqa: DTZ001

    assert format_date(date, "%d/%m/%Y") == "07/03/2024"


def test_format_date_with_none_returns_empty_string():
    """`None` is explicitly handled instead of raising on `.strftime()`."""
    assert format_date(None) == ""


def test_month_diff_within_the_same_month_is_zero():
    """Two dates in the same month, regardless of day, are zero months apart."""
    start = datetime(2024, 1, 5, tzinfo=timezone.utc)
    end = datetime(2024, 1, 25, tzinfo=timezone.utc)

    assert month_diff(start, end) == 0


def test_month_diff_across_several_months():
    """Full-month differences are counted correctly."""
    start = datetime(2024, 1, 15, tzinfo=timezone.utc)
    end = datetime(2024, 4, 15, tzinfo=timezone.utc)

    assert month_diff(start, end) == 3


def test_month_diff_across_years():
    """Year boundaries are converted into months (12 per year)."""
    start = datetime(2022, 6, 1, tzinfo=timezone.utc)
    end = datetime(2024, 6, 1, tzinfo=timezone.utc)

    assert month_diff(start, end) == 24


def test_month_diff_defaults_end_date_to_now():
    """With no `end_date`, the diff is measured against the current UTC time."""
    start = datetime.now(timezone.utc) - timedelta(days=60)

    result = month_diff(start)

    assert result in (1, 2)  # ~2 months, tolerant of exact day-of-month boundaries


def test_month_diff_assumes_utc_for_naive_dates():
    """Naive `start_date`/`end_date` are treated as UTC rather than raising on subtraction."""
    start = datetime(2024, 1, 1)  # noqa: DTZ001
    end = datetime(2024, 3, 1)  # noqa: DTZ001

    assert month_diff(start, end) == 2
