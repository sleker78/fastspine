import logging

import pytest
from pydantic_settings import BaseSettings

from fastspine.settings import CoreSettings


class _MinimalAppSettings(BaseSettings):
    """Only the fields that remain genuinely required - nothing from an opt-in extra."""

    DEBUG_MODE: bool = False
    PROJECT_NAME: str = "my-app"


def test_core_settings_does_not_require_celery_fields():
    """Regression test: apps that don't use the `celery` extra shouldn't have to declare its settings."""
    core = CoreSettings(settings=_MinimalAppSettings())

    assert core.CELERY_BROKER_URI == ""
    assert core.VISIBILITY_TIMEOUT == 3600


def test_core_settings_does_not_require_profiler_fields():
    """Regression test: apps that don't use the profiler shouldn't have to declare `PROFILER_LOG_LEVEL`."""
    core = CoreSettings(settings=_MinimalAppSettings())

    assert core.PROFILER_LOG_LEVEL == logging.INFO


def test_core_settings_does_not_require_mailer_fields():
    """Mailer fields are already Optional - confirms they still work the same way."""
    core = CoreSettings(settings=_MinimalAppSettings())

    assert core.MAIL_USERNAME is None


def test_core_settings_does_not_require_cache_fields():
    """Regression test: apps that don't use the `redis` extra shouldn't have to declare cache settings."""
    core = CoreSettings(settings=_MinimalAppSettings())

    assert core.REDIS_HOST == "localhost"
    assert core.REDIS_PORT == 6379
    assert core.CACHE_ENABLED is True
    assert core.is_cache_enabled is True
    assert core.get_redis_url() == "redis://:@localhost:6379"


def test_core_settings_set_cache_enabled_works_without_user_declared_fields():
    """`set_cache_enabled`/`is_cache_enabled` work off the class defaults, no user config needed."""
    core = CoreSettings(settings=_MinimalAppSettings())

    core.set_cache_enabled("someone@example.com")

    assert core.is_cache_enabled is True


def test_core_settings_still_requires_non_optional_app_fields():
    """The validation isn't gutted entirely: a genuinely missing non-Optional field still raises."""

    class _IncompleteSettings(BaseSettings):
        DEBUG_MODE: bool = False
        # PROJECT_NAME intentionally omitted

    with pytest.raises(RuntimeError, match="Missing required setting: PROJECT_NAME"):
        CoreSettings(settings=_IncompleteSettings())


def test_core_settings_user_provided_celery_value_overrides_the_default():
    """When the user's settings object does define a Celery field, that value wins over the default."""

    class _WithCustomBroker(_MinimalAppSettings):
        CELERY_BROKER_URI: str = "redis://custom:6379/0"

    core = CoreSettings(settings=_WithCustomBroker())

    assert core.CELERY_BROKER_URI == "redis://custom:6379/0"


def test_core_settings_user_provided_cache_value_overrides_the_default():
    """When the user's settings object does define a cache field, that value wins over the default."""

    class _WithCustomRedisHost(_MinimalAppSettings):
        REDIS_HOST: str = "redis.internal"

    core = CoreSettings(settings=_WithCustomRedisHost())

    assert core.REDIS_HOST == "redis.internal"
