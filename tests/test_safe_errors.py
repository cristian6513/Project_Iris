"""What the person reads when something fails, and what the log keeps."""

from __future__ import annotations

import logging
import os
import re
import secrets
import time
from datetime import datetime, timedelta

import pytest
import yaml

from core import process_launcher, safe_errors
from core.fallback import FallbackEngine

logger = logging.getLogger("IRIS.test")


class Known(RuntimeError):
    pass


def test_a_foreign_error_becomes_the_sentence_and_stays_in_the_log(caplog):
    error = ConnectionError("HTTPConnectionPool(host='127.0.0.1', port=8642): refused")
    assert safe_errors.told(logger, error, "Vuelve a intentarlo.") == "Vuelve a intentarlo."
    assert "ConnectionError" in caplog.text


def test_only_iris_own_sentences_pass(caplog):
    from core.iris_install import InstallError

    assert safe_errors.told(logger, InstallError("Cierra IRIS primero."), "x", own=(Exception,)) == "Cierra IRIS primero."
    assert safe_errors.told(logger, KeyError("api_key"), "x") == "x"
    assert safe_errors.told(logger, RuntimeError("No hay micrófono."), "x", own=(RuntimeError,)) == "No hay micrófono."
    # A subclass from elsewhere is not the type the caller vouched for.
    assert safe_errors.told(logger, Known("cannot schedule new futures"), "x", own=(RuntimeError,)) == "x"
    assert safe_errors.told(logger, RuntimeError(""), "Vuelve a intentarlo.", own=(RuntimeError,)) == "Vuelve a intentarlo."


def test_the_log_never_keeps_a_key(caplog):
    key = "sk-" + secrets.token_hex(24)
    safe_errors.log_failure(logger, "Prueba", RuntimeError(f"401 Unauthorized: Authorization: Bearer {key}"))
    assert "RuntimeError" in caplog.text and key not in caplog.text


def test_what_the_voice_engine_prints_stays_in_the_log(caplog):
    from core import hermes_wake

    key = "sk-" + secrets.token_hex(24)
    caplog.set_level(logging.WARNING)
    text = hermes_wake._engine_failure(f"Traceback (most recent call last): ValueError: api_key={key}")
    assert "Vuelve a intentarlo" in text and "Traceback" not in text
    assert "ValueError" in caplog.text and key not in caplog.text
    # A known problem keeps its own hint.
    assert "falta el módulo" in hermes_wake._engine_failure("No module named 'pypinyin'")


def test_a_damaged_yaml_tells_the_line_and_never_quotes_it():
    key = secrets.token_hex(16)
    with pytest.raises(yaml.YAMLError) as caught:
        yaml.safe_load(f"model: a\napi_key: {key}: [\n")
    text = safe_errors.config_error(caught.value)
    assert "línea 2" in text and key not in text


def test_asking_the_time_offline_never_says_pm():
    text = FallbackEngine().process("¿Qué hora es?")["texto_hablado"]
    assert re.search(r"^(Es la|Son las) \w+", text) and not re.search(r"\d|[AP]M", text)


def _log(folder, day, *, written=None, name="agent-{}.log"):
    path = folder / name.format(day.strftime("%Y-%m-%d"))
    path.write_text("x", "utf-8")
    stamp = (written or day).timestamp()
    os.utime(path, (stamp, stamp))
    return path


def test_old_daily_logs_go_and_everything_else_stays(tmp_path, monkeypatch):
    monkeypatch.setattr(process_launcher, "_logs_dir", lambda: tmp_path)
    today = datetime.now()
    old = [_log(tmp_path, today - timedelta(days=days)) for days in (process_launcher.LOG_DAYS + 1, 90, 400)]
    kept = [_log(tmp_path, today - timedelta(days=days)) for days in (0, 1, process_launcher.LOG_DAYS - 1)]
    kept.append(_log(tmp_path, today - timedelta(days=40), written=today))  # a Core still running since then
    kept.append(_log(tmp_path, today - timedelta(days=60), name="agent-{}.log.bak"))
    kept.append(_log(tmp_path, today - timedelta(days=60), name="hermes-gateway.log"))
    kept.append(_log(tmp_path, today - timedelta(days=60), name="mi-agent-{}.log"))
    invalid = tmp_path / "agent-2025-13-45.log"
    invalid.write_text("x", "utf-8")
    os.utime(invalid, (time.time() - 9e6,) * 2)
    folder = tmp_path / "agent-2020-01-01.log"
    folder.mkdir()
    process_launcher._remove_old_logs()
    assert not any(path.exists() for path in old)
    assert all(path.exists() for path in [*kept, invalid, folder])


def test_a_log_in_use_does_not_stop_iris(tmp_path, monkeypatch):
    monkeypatch.setattr(process_launcher, "_logs_dir", lambda: tmp_path)
    path = _log(tmp_path, datetime.now() - timedelta(days=50))

    def busy(self, **_kwargs):
        raise PermissionError(13, "in use")

    monkeypatch.setattr(type(path), "unlink", busy)
    process_launcher._remove_old_logs()
    assert path.exists()
