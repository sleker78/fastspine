import pytest
from redis.exceptions import RedisError

from fastspine.cache import cache_service, redis_cache
from fastspine.cache.cache_exception import CacheError
from fastspine.cache.cache_model import CachableModel
from fastspine.cache.cache_service import CacheService


class _Widget(CachableModel):
    """A minimal `CachableModel` for exercising `CacheService`."""

    widget_id: str

    def get_cache_identifier(self) -> str:
        return self.widget_id

    def get_cache_expire_seconds(self) -> int:
        return 60


class _FakeAsyncLock:
    """A real-`async def` stand-in for an async redis-py `Lock`."""

    async def acquire(self, blocking=True, timeout=None):
        return True

    async def release(self):
        pass


class _FakeAsyncRedis:
    """In-memory async Redis double."""

    def __init__(self):
        self.store: dict[str, bytes] = {}

    async def get(self, key):
        return self.store.get(key)

    async def set(self, key, value):
        self.store[key] = value
        return True

    async def setex(self, key, _ttl, value):
        self.store[key] = value
        return True

    async def delete(self, key):
        return 1 if self.store.pop(key, None) is not None else 0

    def lock(self, _name, timeout=100):
        return _FakeAsyncLock()


class _FakeSyncRedis:
    """In-memory sync Redis double."""

    def __init__(self):
        self.store: dict[str, bytes] = {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value):
        self.store[key] = value
        return True

    def setex(self, key, _ttl, value):
        self.store[key] = value
        return True

    def delete(self, key):
        return 1 if self.store.pop(key, None) is not None else 0


class _RaisingSyncRedis:
    """A sync Redis double whose write/delete operations always fail."""

    def get(self, key):
        return None

    def setex(self, key, _ttl, value):
        raise RedisError("boom")

    def set(self, key, value):
        raise RedisError("boom")

    def delete(self, key):
        raise RedisError("boom")


@pytest.fixture
def fake_async_redis(monkeypatch):
    """Patch `redis_cache`'s async client getter, used by `CacheService`/`cache_service`."""
    client = _FakeAsyncRedis()
    monkeypatch.setattr(redis_cache, "get_redis_client", lambda: client)
    return client


@pytest.fixture
def fake_sync_redis(monkeypatch):
    """Patch `redis_cache`'s sync client getter, used by `CacheService`'s sync methods."""
    client = _FakeSyncRedis()
    monkeypatch.setattr(redis_cache, "get_sync_redis_client", lambda: client)
    return client


@pytest.mark.asyncio
async def test_fetch_cache_calls_the_provider_on_a_miss_and_caches_the_result(fake_async_redis):
    """Regression test: `lock()` is sync, not awaitable - this used to crash with a `TypeError`."""
    widget = _Widget(widget_id="w1")
    calls = 0

    async def provider():
        nonlocal calls
        calls += 1
        return {"value": calls}

    first = await cache_service.CacheService.fetch_cache(widget, provider)
    second = await cache_service.CacheService.fetch_cache(widget, provider)

    assert first == {"value": 1}
    assert second == {"value": 1}  # second call is a cache hit, provider not called again
    assert calls == 1


@pytest.mark.asyncio
async def test_fetch_cache_calls_the_provider_directly_when_cache_is_disabled(monkeypatch):
    """With no redis client, `lock()` returns `None` - must not crash on `.acquire()`."""
    monkeypatch.setattr(redis_cache, "get_redis_client", lambda: None)
    widget = _Widget(widget_id="w1")

    result = await CacheService.fetch_cache(widget, lambda: _async_const({"value": 1}))

    assert result == {"value": 1}


async def _async_const(value):
    return value


# --- fetch_cache: validation and error wrapping -----------------------------------------------


@pytest.mark.asyncio
async def test_fetch_cache_rejects_a_non_cachable_model():
    """`fetch_cache` only accepts `CachableModel` instances."""
    with pytest.raises(TypeError, match="must be an instance of CachableModel"):
        await CacheService.fetch_cache("not a model", lambda: _async_const({"value": 1}))


@pytest.mark.asyncio
async def test_fetch_cache_wraps_a_cache_set_failure_in_a_single_cache_error(fake_async_redis, monkeypatch):
    """Regression test for the fix.

    `cache_set` already wraps `RedisError` into `CacheError` - `fetch_cache` must catch that
    `CacheError` (not just a raw `RedisError`) to add its own "Error getting key ..." context,
    or the lock would never be released on failure either.
    """
    widget = _Widget(widget_id="w1")

    async def failing_setex(key, _ttl, value):
        raise RedisError("boom")

    monkeypatch.setattr(fake_async_redis, "setex", failing_setex)

    with pytest.raises(CacheError, match="Error getting key"):
        await CacheService.fetch_cache(widget, lambda: _async_const({"value": 1}))


# --- sync_get / get --------------------------------------------------------------------------


def test_sync_get_rejects_a_none_class():
    """`cls=None` means there's no class to key/decode against - reject it outright."""
    with pytest.raises(ValueError, match="Class type cannot be None"):
        CacheService.sync_get("plain-key", None)


def test_sync_get_returns_none_on_a_cache_miss(fake_sync_redis):
    """An unset key resolves to `None`, not an exception."""
    assert CacheService.sync_get("missing", _Widget) is None


def test_sync_get_returns_the_value_set_by_sync_set(fake_sync_redis):
    """A round-trip through `sync_set` then `sync_get` returns the equivalent object.

    `model_key_builder` (used by `sync_set`) and `model_plain_key_builder` (used by `sync_get`)
    both hash `f"{class_name}:{identifier}"` - they land on the same key when `plain_key` equals
    the model's own `get_cache_identifier()`.
    """
    widget = _Widget(widget_id="w1")
    CacheService.sync_set(widget)

    cached = CacheService.sync_get(widget.widget_id, _Widget)

    assert cached == widget


@pytest.mark.asyncio
async def test_get_rejects_a_none_class():
    """The async counterpart of `sync_get` has the same validation."""
    with pytest.raises(ValueError, match="Class type cannot be None"):
        await CacheService.get("plain-key", None)


@pytest.mark.asyncio
async def test_get_returns_none_on_a_cache_miss(fake_async_redis):
    """An unset key resolves to `None`, not an exception."""
    assert await CacheService.get("missing", _Widget) is None


# --- sync_set / set ----------------------------------------------------------------------------


def test_sync_set_rejects_a_non_cachable_model():
    """Only `CachableModel` instances can be cached."""
    with pytest.raises(TypeError, match="must be an instance of CachableModel"):
        CacheService.sync_set("not a model")


def test_sync_set_stores_and_returns_the_instance(fake_sync_redis):
    """A successful `sync_set` writes to the cache and returns the same instance."""
    widget = _Widget(widget_id="w1")

    result = CacheService.sync_set(widget)

    assert result is widget
    assert len(fake_sync_redis.store) == 1


def test_sync_set_wraps_a_redis_error_in_cache_error(monkeypatch):
    """A `RedisError` from the client is wrapped in `CacheError`, not propagated raw."""
    monkeypatch.setattr(redis_cache, "get_sync_redis_client", lambda: _RaisingSyncRedis())
    widget = _Widget(widget_id="w1")

    with pytest.raises(CacheError, match="Error setting key"):
        CacheService.sync_set(widget)


@pytest.mark.asyncio
async def test_set_rejects_a_non_cachable_model():
    """The async counterpart of `sync_set` has the same validation."""
    with pytest.raises(TypeError, match="must be an instance of CachableModel"):
        await CacheService.set("not a model")


@pytest.mark.asyncio
async def test_set_stores_and_returns_the_instance(fake_async_redis):
    """A successful `set` writes to the cache and returns the same instance."""
    widget = _Widget(widget_id="w1")

    result = await CacheService.set(widget)

    assert result is widget
    assert len(fake_async_redis.store) == 1


@pytest.mark.asyncio
async def test_set_wraps_a_redis_error_in_cache_error(monkeypatch):
    """A `RedisError` from the async client is wrapped in `CacheError`."""

    class _RaisingAsyncRedis:
        async def setex(self, key, _ttl, value):
            raise RedisError("boom")

    monkeypatch.setattr(redis_cache, "get_redis_client", lambda: _RaisingAsyncRedis())
    widget = _Widget(widget_id="w1")

    with pytest.raises(CacheError, match="Error setting key"):
        await CacheService.set(widget)


# --- sync_delete_cache / delete_cache ------------------------------------------------------------


def test_sync_delete_cache_rejects_a_non_cachable_model():
    """Only `CachableModel` instances can be deleted from the cache."""
    with pytest.raises(TypeError, match="must be an instance of CachableModel"):
        CacheService.sync_delete_cache("not a model")


def test_sync_delete_cache_removes_the_stored_entry(fake_sync_redis):
    """Deleting a previously-set entry removes it from the backing store."""
    widget = _Widget(widget_id="w1")
    CacheService.sync_set(widget)
    assert len(fake_sync_redis.store) == 1

    CacheService.sync_delete_cache(widget)

    assert len(fake_sync_redis.store) == 0


def test_sync_delete_cache_wraps_a_redis_error_in_cache_error(monkeypatch):
    """A `RedisError` from the client's delete is wrapped in `CacheError`."""
    monkeypatch.setattr(redis_cache, "get_sync_redis_client", lambda: _RaisingSyncRedis())
    widget = _Widget(widget_id="w1")

    with pytest.raises(CacheError, match="Error deleting key"):
        CacheService.sync_delete_cache(widget)


@pytest.mark.asyncio
async def test_delete_cache_rejects_a_non_cachable_model():
    """The async counterpart of `sync_delete_cache` has the same validation."""
    with pytest.raises(TypeError, match="must be an instance of CachableModel"):
        await CacheService.delete_cache("not a model")


@pytest.mark.asyncio
async def test_delete_cache_removes_the_stored_entry(fake_async_redis):
    """Deleting a previously-set entry removes it from the backing store."""
    widget = _Widget(widget_id="w1")
    await CacheService.set(widget)
    assert len(fake_async_redis.store) == 1

    await CacheService.delete_cache(widget)

    assert len(fake_async_redis.store) == 0


@pytest.mark.asyncio
async def test_delete_cache_wraps_a_redis_error_in_cache_error(monkeypatch):
    """A `RedisError` from the async client's delete is wrapped in `CacheError`."""

    class _RaisingAsyncRedis:
        async def delete(self, key):
            raise RedisError("boom")

    monkeypatch.setattr(redis_cache, "get_redis_client", lambda: _RaisingAsyncRedis())
    widget = _Widget(widget_id="w1")

    with pytest.raises(CacheError, match="Error deleting key"):
        await CacheService.delete_cache(widget)
