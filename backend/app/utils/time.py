from datetime import UTC, datetime, timedelta


def utcnow() -> datetime:
    """Return the current UTC time as a timezone-aware datetime."""
    return datetime.now(UTC)


def session_expires_at(
    start_time: datetime,
    ttl_minutes: int,
) -> datetime:
    """Calculate the session expiry time."""
    return start_time + timedelta(minutes=ttl_minutes)


def normalize_utc(value: datetime) -> datetime:
    """Normalize a database datetime to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)

    return value.astimezone(UTC)


def is_expired(expires_at: datetime) -> bool:
    """Check whether a stored expiry time has passed."""
    return utcnow() > normalize_utc(expires_at)