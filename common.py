"""Helpers shared by app.py and auth.py: the database handle, request bodies and API errors."""
from flask import g, request

import db

_db_ready = False


def get_db():
    """One SQLite connection per request (closed by app.py's teardown)."""
    global _db_ready
    if "db" not in g:
        g.db = db.connect()
        if not _db_ready:  # creates any table or column an older saksi.db is missing
            db.init_db(g.db)
            _db_ready = True
    return g.db


def body() -> dict:
    """JSON body or form fields, whichever the client sent."""
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data
    return request.form.to_dict()


def word(value, default=""):
    """A text field as lower-case text; a number, list or object sent by mistake counts as not sent."""
    return value.strip().lower() if isinstance(value, str) and value.strip() else default


def truthy(value):
    return value is True or str(value).strip().lower() in ("1", "true", "yes", "on")


# Errors are {"error": "<code>", "message": "...", "status": 4xx}, as the worker app expects.
ERROR_CODES = {400: "bad_request", 401: "unauthorized", 403: "forbidden", 404: "not_found",
               405: "method_not_allowed", 409: "conflict", 413: "too_large", 422: "unprocessable",
               429: "too_many_requests", 500: "server_error"}


class ApiError(Exception):
    def __init__(self, status, message, error=None, **extra):
        super().__init__(message)
        self.status, self.message, self.extra = status, message, extra
        self.error = error or ERROR_CODES.get(status, "error")


def fail(code, message, error=None, **extra):
    raise ApiError(code, message, error, **extra)
