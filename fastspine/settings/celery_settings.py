class CelerySettings:
    """Settings class for Celery configuration.

    Celery is an opt-in extra (`fastspine[celery]`) - every field here is `Optional` (like
    `MailerSettings`/`ProfilerSettings`) so that `CoreSettings._set_properties` doesn't force apps
    that don't use Celery to declare these on their own settings class. The actual default values
    are unchanged; only the type hints gained `| None` so the "missing required setting" check
    leaves them alone and falls back to the class-level defaults below.
    """

    CELERY_RESULT_EXPIRES: int | None = 7 * 24 * 60 * 60  # 7 days
    CELERY_BROKER_URI: str | None = ""
    CELERY_BACKEND_URI: str | None = "redis://localhost:6385/0"
    CELERY_MAIN_NAME: str | None = "_redis_main"
    CELERY_TASK_FOLDERS: list[str] | None = []
    WORKERS_ON: bool | None = True  # Whether workers are enabled
    VISIBILITY_TIMEOUT: int | None = 3600  # Default visibility timeout for tasks in seconds
    CELERY_DEDUPLICATION_ENABLED: bool | None = True  # Whether task deduplication is enabled

    @property
    def celery_deduplication_enabled(self) -> bool:
        """Check if task deduplication is enabled."""
        return bool(self.CELERY_DEDUPLICATION_ENABLED)
