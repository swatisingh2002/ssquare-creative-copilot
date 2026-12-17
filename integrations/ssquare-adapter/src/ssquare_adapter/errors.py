class AdapterError(Exception):
    """Base class. `retryable` tells the tool executor whether a retry is safe."""

    retryable = False
    code = "adapter_error"


class NotFound(AdapterError):
    code = "not_found"


class Forbidden(AdapterError):
    code = "forbidden"


class Conflict(AdapterError):
    code = "conflict"


class InvalidRequest(AdapterError):
    code = "invalid_request"


class Unavailable(AdapterError):
    retryable = True
    code = "unavailable"
