import enum
from typing import final


@final
@enum.unique
class ErrorType(enum.StrEnum):
    """
    Collection of all possible error types that we use in DMR.

    Attributes:
        value_error: Raised when we can't parse something.
        internal_error: Raised when internal error happens.
        not_allowed: Raised when using unsupported http method. 405 alias.
        security: Raised when security related error happens.
        ratelimit: Raised when ratelimit related error happens.
        user_msg: Raised for custom errors from users.
        not_found: Raised when we can't find controller.
        streaming: Happens when we stream events.

    """

    value_error = 'value_error'
    internal_error = 'internal_error'
    not_allowed = 'not_allowed'
    security = 'security'
    ratelimit = 'ratelimit'
    user_msg = 'user_msg'
    not_found = 'not_found'
    streaming = 'streaming'


def stringify(string_or_subclass: str) -> str:
    """Convert string subclass to string."""
    return str(string_or_subclass)  # pyrefly: ignore[unnecessary-type-conversion]
