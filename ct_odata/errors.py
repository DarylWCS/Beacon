"""OData errors: every non-2xx under /odata/v1/ is {"error": {"code", "message"}}."""

REALM = 'Basic realm="Control Tower", charset="UTF-8"'


class ODataError(Exception):
    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}

    def body(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


def unauthenticated(message: str) -> ODataError:
    # The header is what makes Power BI and Excel show their sign-in dialog.
    return ODataError(401, "unauthenticated", message, {"WWW-Authenticate": REALM})


# HTTP status -> code, for errors FastAPI raises itself (404 route, 405 method, 422 ...)
STATUS_CODES = {400: "bad_request", 401: "unauthenticated", 403: "forbidden", 404: "unknown_set",
                405: "method_not_allowed", 422: "bad_request", 429: "rate_limited",
                501: "not_implemented", 503: "unavailable", 504: "query_failed"}
