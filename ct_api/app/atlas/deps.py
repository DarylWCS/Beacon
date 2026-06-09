"""First slice has no auth — every request is the seeded manager. Tables already
carry an `owner` column so adding real auth later is purely additive."""

DEFAULT_USER = "maya"


def current_user() -> str:
    return DEFAULT_USER
