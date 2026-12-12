import contextvars

_cache_enabled_var: contextvars.ContextVar[bool | None] = contextvars.ContextVar("_cache_enabled_var", default=None)


class CacheSettings:
    """Settings class for cache configuration.

    Redis caching is an opt-in extra (`fastspine[redis]`) - every field here is `Optional` (like
    `CelerySettings`/`MailerSettings`/`ProfilerSettings`) so that `CoreSettings._set_properties`
    doesn't force apps that don't use `fastspine.cache` to declare these on their own settings
    class. The actual default values are unchanged.
    """

    REDIS_USER: str | None = ""
    REDIS_PASSWORD: str | None = ""
    REDIS_PORT: int | None = 6379
    REDIS_HOST: str | None = "localhost"
    CACHE_ENABLED: bool | None = True
    CACHE_KEY_PREFIX: str | None = None
    CACHED_DISABLED_USERS: list[str] | None = []

    def get_redis_url(self):
        """Construct the Redis URL from the settings."""
        return f"redis://{self.REDIS_USER}:{self.REDIS_PASSWORD}@{self.REDIS_HOST}:{self.REDIS_PORT}"

    @property
    def is_cache_enabled(self) -> bool:
        """Check if caching is enabled for the current request context.

        Falls back to the global CACHE_ENABLED setting when no request has set a context-specific value.
        """
        value = _cache_enabled_var.get()
        return bool(value) if value is not None else bool(self.CACHE_ENABLED)

    def set_cache_enabled(self, user_email: str):
        """Set cache state for the current request context based on global setting and user-specific rules."""
        _cache_enabled_var.set(bool(self.CACHE_ENABLED) and user_email not in (self.CACHED_DISABLED_USERS or []))
