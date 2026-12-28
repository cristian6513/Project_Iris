"""Failures for the log, never for the screen.

The person reads a short Spanish sentence with a next step; the exception goes to the log with
credential-looking values removed. A traceback is kept as places in the code (file, line and
function), because its text can quote configuration or a request.
"""

from __future__ import annotations

import logging
import traceback
from pathlib import Path

MAX_DETAIL = 400


def config_error(exc: BaseException) -> str:
    """Where a YAML file is broken, for the person: the parser's text quotes the line, which can hold a key."""
    mark = getattr(exc, "problem_mark", None)
    return f"Hay un error en la línea {mark.line + 1} de config.yaml." if mark is not None else "config.yaml no se pudo leer."


def failure_detail(exc: BaseException) -> str:
    """``Type: message``, redacted and on one line."""
    name = type(exc).__name__
    if type(exc).__module__.split(".")[0] == "yaml":
        # PyYAML quotes the line it could not read, and config.yaml may hold keys there.
        mark = getattr(exc, "problem_mark", None)
        return f"{name} at line {mark.line + 1}" if mark is not None else name
    try:
        from core.background_tasks import redact

        text = " ".join(redact(exc).split())
    except Exception:  # Without the redactor (a half-replaced version during an update), only the type.
        text = ""
    return f"{name}: {text[:MAX_DETAIL]}" if text else name


def told(logger: logging.Logger, exc: BaseException, message: str, *,
         own: tuple[type[BaseException], ...] = ()) -> str:
    """What the person reads for ``exc``: ``message``, and the cause goes to the log.

    An error of the ``own`` types that IRIS raised keeps its sentence, written for the person;
    a library's subclass of them (``httpx`` or ``json`` errors are ``RuntimeError``/``ValueError``) does not.
    """
    kind = type(exc)
    if (kind in own or (isinstance(exc, own) and kind.__module__.split(".")[0] in {"core", "wizard"})):
        text = str(exc).strip()
        if text:
            return text
    log_failure(logger, message.rstrip(".") if message else "Failure", exc)
    return message


async def invalid_request(request, exc):
    """The usual 422 of FastAPI. It echoes the rejected value, and one that JSON cannot carry
    (``NaN``, half an emoji) ended in a 500: then only the refusal is said."""
    from fastapi.exception_handlers import request_validation_exception_handler
    from fastapi.responses import JSONResponse

    try:
        return await request_validation_exception_handler(request, exc)
    except ValueError:
        return JSONResponse({"detail": "Los datos enviados no son válidos."}, status_code=422)


def log_failure(logger: logging.Logger, context: str, exc: BaseException, *,
                level: int = logging.ERROR) -> None:
    places = " < ".join(f"{Path(frame.filename).name}:{frame.lineno} {frame.name}"
                        for frame in reversed(traceback.extract_tb(exc.__traceback__)[-6:]))
    logger.log(level, "%s: %s%s", context, failure_detail(exc), f" [{places}]" if places else "")
