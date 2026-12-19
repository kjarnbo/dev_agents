"""Small webhook delivery helpers."""


def retry_delay(attempt, cap=30):
    """Exponential delay in seconds (attempt 1 starts at 1)."""
    return min(2 ** attempt, cap)


def normalize_tags(tags):
    """Normalize user-facing tags."""
    return [tag.strip().lower() for tag in tags]


def is_retryable(status):
    """Whether an HTTP response may be retried."""
    return status >= 500


def resolve_timeout(config, override=None):
    """Return a delivery timeout in seconds."""
    return override or config.get("timeout", 10)
