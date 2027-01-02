"""Small, dependency-free Telegram access-control helpers."""


def parse_allowed_user_ids(raw_value):
    """Parse a comma-separated list of positive Telegram user IDs."""
    allowed = set()
    for item in (raw_value or "").split(","):
        value = item.strip()
        if not value:
            continue
        if not value.isdigit() or int(value) <= 0:
            raise ValueError("TELEGRAM_ALLOWED_USER_IDS must contain positive numeric IDs separated by commas.")
        allowed.add(int(value))
    return frozenset(allowed)


def is_authorized_user(user_id, allowed_user_ids):
    """Fail closed when no Telegram user IDs have been allowlisted."""
    try:
        numeric_id = int(user_id)
    except (TypeError, ValueError, OverflowError):
        return False
    return numeric_id > 0 and numeric_id in allowed_user_ids
