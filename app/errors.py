"""The one error shape (§10.7).

Every non-2xx response the API sends is

    {"error": {"code", "message", "rule"?, "layer"?, "retry_after"?, "live_value"?}}

`code` is a stable snake_case string the interface can branch on; `message`
is a sentence a person can read. `rule` and `layer` name the safety rule that
refused a correction (422). `retry_after` is the seconds until a rate-limited
or locked-out request may be tried again (429). `live_value` is the cell as
it is now, on a 409 for a merge or an undo whose row moved (§10.5) -- and it
may itself be null, which is why it is only present when it was set.

`layer` and `live_value` are additions to §10.7's envelope, agreed for step 3
and recorded for the spec update at step 9.

Nothing in an error ever carries the generated SQL (§10.6).
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException

# The default code for each status, when a raise site does not name one.
_STATUS_CODES = {
    400: "bad_request",
    401: "unauthenticated",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "too_large",
    422: "rejected",
    429: "rate_limited",
    500: "internal",
    503: "unavailable",
}

_UNSET = object()


def default_code(status_code: int) -> str:
    return _STATUS_CODES.get(status_code, "error")


class ApiError(HTTPException):
    """An HTTPException that knows its envelope."""

    def __init__(self, status_code: int, message: str, *, code: str | None = None,
                 rule: str | None = None, layer: int | None = None,
                 retry_after: int | None = None, live_value: Any = _UNSET,
                 headers: dict[str, str] | None = None) -> None:
        if retry_after is not None:
            headers = {**(headers or {}), "Retry-After": str(retry_after)}
        super().__init__(status_code, detail=message, headers=headers)
        self.code = code or default_code(status_code)
        self.rule = rule
        self.layer = layer
        self.retry_after = retry_after
        self.live_value = live_value

    def body(self) -> dict:
        return envelope(self.status_code, str(self.detail), code=self.code,
                        rule=self.rule, layer=self.layer,
                        retry_after=self.retry_after, live_value=self.live_value)


def envelope(status_code: int, message: str, *, code: str | None = None,
             rule: str | None = None, layer: int | None = None,
             retry_after: int | None = None, live_value: Any = _UNSET) -> dict:
    error: dict[str, Any] = {"code": code or default_code(status_code),
                             "message": message}
    if rule is not None:
        error["rule"] = rule
    if layer is not None:
        error["layer"] = layer
    if retry_after is not None:
        error["retry_after"] = retry_after
    if live_value is not _UNSET:
        error["live_value"] = live_value
    return {"error": error}
