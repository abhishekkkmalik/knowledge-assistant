"""Messages the UI shows when something goes wrong.

Rule: the API never sends exception text, stack traces or library messages to the browser.
Every error is described in plain words; the technical details go to the server log only.
"""
from __future__ import annotations

import httpx
from fastapi import Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from langgraph.errors import GraphRecursionError

OLLAMA_DOWN = "The local AI model isn't running. Start Ollama, then try again."
DB_DOWN = "Can't connect to the database. Check that PostgreSQL is running."
SERVER_ERROR = "Something went wrong on the server. Please try again."
ANSWER_FAILED = "Something went wrong while answering. Please try again."
TOO_MANY_STEPS = ("This question needed more steps than I'm allowed for one answer. "
                  "Try asking something more specific.")
MODEL_TIMEOUT = "The AI model took too long to answer. Please try again."


def answer_error(exc: Exception) -> str:
    """The message for a turn that failed while answering."""
    if isinstance(exc, (httpx.ConnectError, ConnectionRefusedError)):
        return OLLAMA_DOWN
    if isinstance(exc, httpx.TimeoutException):
        return MODEL_TIMEOUT
    if isinstance(exc, GraphRecursionError):
        return TOO_MANY_STEPS
    return ANSWER_FAILED


# Request validation (422): say which input is wrong, in words.
_FIELDS = {"content": "Your message", "name": "The name", "description": "The description", "model": "The model",
           "attachment_ids": "The attached files", "snapshot_date": "The snapshot date", "files": "The files"}


def _validation_message(errors: list[dict]) -> str:
    out = []
    for e in errors:
        field = next((str(p) for p in reversed(e.get("loc", [])) if isinstance(p, str) and p != "body"), "")
        label = _FIELDS.get(field, "Some of the information")
        kind, ctx = e.get("type", ""), e.get("ctx") or {}
        if kind == "missing":
            out.append(f"{label} is missing.")
        elif kind == "string_too_short":
            out.append(f"{label} is empty." if ctx.get("min_length") == 1 else f"{label} is too short.")
        elif kind == "string_too_long":
            out.append(f"{label} is too long ({ctx.get('max_length', 0):,} characters at most).")
        elif "date" in kind:
            out.append(f"{label} isn't a valid date (use YYYY-MM-DD).")
        else:
            out.append(f"{label} isn't valid.")
    return " ".join(dict.fromkeys(out)) or "Some of the information sent isn't valid."


def install(app) -> None:
    """Exception handlers that keep technical text out of API responses."""

    @app.exception_handler(RequestValidationError)
    async def _invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(status_code=422, content={"detail": _validation_message(exc.errors())})

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception) -> JSONResponse:
        import logging
        logging.getLogger("app").exception("unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(status_code=500, content={"detail": SERVER_ERROR})
