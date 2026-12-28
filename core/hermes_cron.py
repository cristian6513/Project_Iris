"""Thin bridge from IRIS to Hermes' native cronjob tool.

IRIS should not own scheduling logic. Hermes already stores and runs
cron jobs, so this module only calls Hermes' local cronjob tool and
normalizes the JSON response for the face UI.
"""

from __future__ import annotations

import json
import contextlib
import re
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from core.hermes_runtime import (
    NO_WINDOW, get_hermes_home, get_hermes_repo, hermes_python_prefix,
    hermes_subprocess_env, hermes_timeout, run_hermes_cli,
)
from core.runtime_descriptor import get_runtime
from core.response_text import visible_response_text


# «every 0m», or a bare «0h»: the AI engine takes it, and then runs the routine again every minute.
_INTERVAL_RE = re.compile(
    r"(?:every\s+)?(\d+)\s*(?:m|mins?|minutes?|h|hrs?|hours?|d|days?)", re.IGNORECASE)
ZERO_INTERVAL_ERROR = (
    "Esa rutina se repetiría sin parar y gastaría tu IA. Escribe cada cuánto debe repetirse, por "
    "ejemplo «every 1h» (cada hora), o «in 30m» para que ocurra una sola vez, en 30 minutos."
)


class HermesCronError(RuntimeError):
    """Raised when the Hermes cron bridge cannot complete a request."""


def repeats_without_pause(schedule: Any) -> bool:
    """An interval of zero in the words the AI engine understands («in 0m» is once: that is fine)."""
    interval = _INTERVAL_RE.fullmatch(schedule.strip()) if isinstance(schedule, str) else None
    return interval is not None and int(interval.group(1)) == 0


def _hermes_repo() -> Path:
    return get_hermes_repo()


def _hermes_python(repo: Path) -> Path | str:
    for candidate in (
        repo / "venv" / "Scripts" / "python.exe",
        repo / ".venv" / "Scripts" / "python.exe",
    ):
        if candidate.exists():
            return candidate
    return sys.executable


def _hermes_home() -> Path:
    return get_hermes_home()


_CRON_MODULE_LOCK = threading.RLock()


def _list_cron_jobs_in_process(include_disabled: bool = True) -> dict[str, Any] | None:
    """Fast path mirroring Hermes Dashboard: call cron.jobs in-process.

    Spawning Hermes for a read-only list makes the Routines tab feel slow.
    Hermes' own dashboard retargets cron.jobs globals and calls list_jobs
    directly, so we do the same for IRIS's default profile.
    """
    # Private Iris and Hermes environments must not import each other's modules.
    if get_runtime().packaged:
        return None
    repo = _hermes_repo()
    if not repo.exists():
        return None

    inserted = False
    repo_str = str(repo)
    if repo_str not in sys.path:
        sys.path.insert(0, repo_str)
        inserted = True

    try:
        from cron import jobs as cron_jobs  # type: ignore

        home = _hermes_home()
        with _CRON_MODULE_LOCK:
            old_cron_dir = cron_jobs.CRON_DIR
            old_jobs_file = cron_jobs.JOBS_FILE
            old_output_dir = cron_jobs.OUTPUT_DIR
            cron_jobs.CRON_DIR = home / "cron"
            cron_jobs.JOBS_FILE = cron_jobs.CRON_DIR / "jobs.json"
            cron_jobs.OUTPUT_DIR = cron_jobs.CRON_DIR / "output"
            try:
                jobs = cron_jobs.list_jobs(include_disabled)
            finally:
                cron_jobs.CRON_DIR = old_cron_dir
                cron_jobs.JOBS_FILE = old_jobs_file
                cron_jobs.OUTPUT_DIR = old_output_dir
    except Exception:
        return None
    finally:
        if inserted:
            with contextlib.suppress(ValueError):
                sys.path.remove(repo_str)

    if not isinstance(jobs, list):
        return None
    return {
        "success": True,
        "jobs": jobs,
        "count": len(jobs),
        "source_mode": "hermes-cron-module",
    }


def run_cronjob(**payload: Any) -> dict[str, Any]:
    """Run Hermes' ``cronjob`` tool and return its JSON payload."""

    if repeats_without_pause(payload.get("schedule")):  # creating or editing
        return {"success": False, "error": ZERO_INTERVAL_ERROR}
    repo = _hermes_repo()
    if not repo.exists():
        raise HermesCronError(f"Hermes repo not found at {repo}")

    script = (
        "import json, sys\n"
        f"sys.path.insert(0, {str(repo)!r})\n"
        "from tools.cronjob_tools import cronjob\n"
        "payload = json.loads(sys.stdin.read() or '{}')\n"
        "result = cronjob(**payload)\n"
        "print(result if isinstance(result, str) else json.dumps(result, ensure_ascii=False))\n"
    )
    runtime = get_runtime()
    prefix = hermes_python_prefix(None if runtime.hermes else _hermes_python(repo))
    if not prefix:
        raise HermesCronError("Hermes Python was not found")

    try:
        proc = subprocess.run(
            [*prefix, "-c", script],
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            encoding="utf-8",
            errors="replace",
            cwd=str(repo),
            env=hermes_subprocess_env(),
            capture_output=True,
            timeout=hermes_timeout(25),
            check=False,
            creationflags=NO_WINDOW,
        )
    except subprocess.TimeoutExpired as exc:
        raise HermesCronError("Hermes cron request timed out") from exc

    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or "").strip()
        raise HermesCronError(detail or f"Hermes cron exited with {proc.returncode}")

    stdout = (proc.stdout or "").strip()
    if not stdout:
        return {"success": False, "error": "Hermes cron returned an empty response"}

    try:
        return json.loads(stdout)
    except json.JSONDecodeError as exc:
        raise HermesCronError(f"Could not parse Hermes cron response: {stdout[:500]}") from exc


def _list_cron_jobs_cli(include_disabled: bool = True) -> dict[str, Any] | None:
    args = ["cron", "list"]
    if include_disabled:
        args.append("--all")
    result = run_hermes_cli(args, timeout=20)
    if not result.get("success"):
        return None

    output = str(result.get("output") or "")
    if re.search(r"no scheduled jobs", output, flags=re.IGNORECASE):
        return {
            "success": True,
            "jobs": [],
            "count": 0,
            "source_mode": "hermes-cli",
            "message": "No scheduled jobs.",
        }

    # Hermes cron list output is terminal-oriented. Until it exposes JSON,
    # keep rich job parsing on the internal tool and use CLI only for the
    # empty-state fast path.
    return None


def list_cron_jobs(include_disabled: bool = True) -> dict[str, Any]:
    module_result = _list_cron_jobs_in_process(include_disabled=include_disabled)
    if module_result:
        return module_result
    cli_result = _list_cron_jobs_cli(include_disabled=include_disabled)
    if cli_result:
        return cli_result
    result = run_cronjob(action="list", include_disabled=include_disabled)
    if isinstance(result, dict):
        result.setdefault("source_mode", "hermes-cronjob-tool")
    return result


def create_cron_job(payload: dict[str, Any]) -> dict[str, Any]:
    allowed = {
        "prompt",
        "schedule",
        "name",
        "repeat",
        "deliver",
        "skill",
        "skills",
        "model",
        "provider",
        "base_url",
        "script",
        "context_from",
        "enabled_toolsets",
        "workdir",
        "profile",
        "no_agent",
    }
    clean = {k: v for k, v in payload.items() if k in allowed and v not in ("", None)}
    clean["action"] = "create"
    return run_cronjob(**clean)


def update_cron_job(job_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """Update a Hermes cron job through the native cronjob tool.

    Hermes owns the actual scheduler schema, so IRIS only forwards fields
    that are documented/common in Hermes cron jobs and ignores empty values.
    """
    allowed = {
        "prompt",
        "schedule",
        "name",
        "repeat",
        "deliver",
        "skill",
        "skills",
        "model",
        "provider",
        "base_url",
        "script",
        "context_from",
        "enabled_toolsets",
        "workdir",
        "profile",
        "no_agent",
        "enabled",
        "disabled",
        "timezone",
        "description",
    }
    clean = {k: v for k, v in payload.items() if k in allowed and v not in ("", None)}
    return manage_cron_job("update", job_id, **clean)


def manage_cron_job(action: str, job_id: str, **payload: Any) -> dict[str, Any]:
    clean = {k: v for k, v in payload.items() if v not in ("", None)}
    return run_cronjob(action=action, job_id=job_id, **clean)


# Hermes 1.0.0 stamps the prompt's and the response's lengths outside the text it quotes, so a
# «## Response» inside the prompt or the answer is never taken for the boundary.
_PROMPT_FRAME_RE = re.compile(r"(?m)^\*\*Prompt Characters:\*\* (\d+)\n## Prompt\n\n")
_RESPONSE_FRAME_RE = re.compile(r"\*\*Response Characters:\*\* (\d+)\n## Response\n\n")
# What a run answers when it has nothing to say (Hermes skips delivering it).
_SILENCE_MARKERS = frozenset({"[silent]", "silent", "no_reply", "no reply"})


def _normalize_newlines(raw: str) -> str:
    return str(raw or "").replace("\r\n", "\n").replace("\r", "\n")


def _framed_response(raw: str) -> str | None:
    """A Hermes 1.0.0 document's response, by its length frames; None for older or cut documents."""
    prompt = _PROMPT_FRAME_RE.search(raw)
    if prompt is None:
        return None
    frame = _RESPONSE_FRAME_RE.match(raw, prompt.end() + int(prompt.group(1)) + 2)  # writer's blank line
    if frame is None:
        return None
    tail = raw[frame.end():]
    if len(tail) != int(frame.group(1)) + 1 or not tail.endswith("\n"):
        return None
    return tail[:-1]


def _response_section(raw: str) -> str:
    raw = _normalize_newlines(raw)
    framed = _framed_response(raw)
    if framed is not None:
        return framed.strip()
    if re.search(r"## Response", raw, flags=re.IGNORECASE):
        # An older document: the last heading is the writer's (the prompt may quote one).
        return re.split(r"## Response", raw, flags=re.IGNORECASE)[-1].strip()
    return raw.strip()


def _extract_response_text(raw: str) -> str:
    return visible_response_text(_response_section(raw))


def _is_silence(text: str) -> bool:
    """[SILENT], SILENT, NO_REPLY or NO REPLY as the whole answer or its own first or last line."""
    def canon(value: str) -> str:
        return value.strip().strip("`").strip().rstrip(".!").lower()

    stripped = str(text or "").strip()
    if not stripped:
        return False
    lines = [line for line in stripped.splitlines() if line.strip()]
    return canon(stripped).startswith("[silent]") or any(
        canon(candidate) in _SILENCE_MARKERS for candidate in (stripped, lines[0], lines[-1]))


def _error_detail(raw: str) -> str:
    """The last line or two of why a run failed: the exception, the script's last words."""
    if "## Error" in raw:
        body = raw.rpartition("## Error")[2]
    else:
        status = re.search(r"^\*\*Status:\*\*.*$", raw, flags=re.MULTILINE)
        body = raw[status.end():] if status else ""
    lines = [line.strip() for line in body.replace("```", "").splitlines() if line.strip()]
    detail = " ".join(lines[-2:])
    return detail if len(detail) <= 300 else detail[:299].rstrip() + "…"


def parse_run_document(raw: str) -> dict[str, Any]:
    """What one run document says: the job's name, its run time, how it ended and its visible answer.

    ``outcome`` is ``completed``, ``failed`` or ``silent`` (nothing to show: the run answered
    [SILENT], a monitor saw no change, a gate skipped the agent, or it answered nothing).
    Hermes 1.0.0 frames the prompt and the response by length; older documents end with
    ``## Response``; a script-only job writes its output after ``---``; a failed run adds
    «(FAILED)» to its title and an ``## Error`` section.
    """
    raw = _normalize_newlines(raw)
    title = re.search(r"^#\s+Cron Job:\s*(.+)$", raw, flags=re.MULTILINE)
    name = title.group(1).strip() if title else ""
    failed = name.endswith("(FAILED)")
    if failed:
        name = name[: -len("(FAILED)")].rstrip()
    run = re.search(r"^\*\*Run Time:\*\*\s*(.+)$", raw, flags=re.MULTILINE)
    info: dict[str, Any] = {"name": name, "run_time": run.group(1).strip() if run else "",
                            "outcome": "completed", "text": "", "error": ""}
    header = raw.split("\n## Prompt", 1)[0].split("\n---\n", 1)[0]
    status = re.search(r"^\*\*Status:\*\*\s*(.+)$", header, flags=re.MULTILINE)
    status_text = status.group(1).strip().lower() if status else ""
    if status_text.startswith(("silent", "no_change")) or "wakeAgent=false" in header:
        info["outcome"] = "silent"
        return info
    if failed or "failed" in status_text or "blocked" in status_text:
        info.update(outcome="failed", error=_error_detail(raw))
        return info
    answer = _framed_response(raw)
    if answer is None:
        if "## Response" in raw:
            answer = raw.rpartition("## Response")[2]
        elif title and "\n---\n" in raw:
            answer = raw.split("\n---\n", 1)[1]  # a script-only job's output
        else:
            answer = raw  # not a document Hermes wrote: its text as it is
    text = visible_response_text(answer.strip())
    if not text or text == "(No response generated)" or _is_silence(text):
        info["outcome"] = "silent"
        return info
    info["text"] = text
    return info


def _clean_job_id(job_id: str | None) -> str:
    if not job_id:
        return ""
    return re.sub(r"[^A-Za-z0-9_.-]", "", str(job_id))


def _infer_output_status(raw: str) -> dict[str, Any]:
    lowered = raw.lower()
    has_error = any(token in lowered for token in ("traceback", " error:", "exception", "failed", "fallo", "could not"))
    delivery = "error" if has_error else "local-output"
    return {
        "status": "error" if has_error else "completed",
        "delivery_status": delivery,
        "has_error": has_error,
        "error": raw[:280].strip() if has_error else "",
    }


def list_cron_outputs(limit: int = 20, job_id: str | None = None) -> dict[str, Any]:
    """Return recent local cron outputs saved by Hermes."""

    output_dir = _hermes_home() / "cron" / "output"
    if not output_dir.exists():
        return {"success": True, "count": 0, "outputs": []}

    clean_job_id = _clean_job_id(job_id)
    pattern = f"{clean_job_id}/*.md" if clean_job_id else "*/*.md"
    files = sorted(
        output_dir.glob(pattern),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[: max(1, min(int(limit or 20), 100))]

    outputs: list[dict[str, Any]] = []
    for path in files:
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
            title_match = re.search(r"^#\s+Cron Job:\s*(.+)$", raw, flags=re.MULTILINE)
            run_match = re.search(r"^\*\*Run Time:\*\*\s*(.+)$", raw, flags=re.MULTILINE)
            stat = path.stat()
            status_info = _infer_output_status(raw)
            text = _extract_response_text(raw)
            outputs.append({
                "id": f"{path.parent.name}/{path.name}",
                "job_id": path.parent.name,
                "name": title_match.group(1).strip() if title_match else path.parent.name,
                "run_time": run_match.group(1).strip() if run_match else "",
                "mtime_ms": int(stat.st_mtime * 1000),
                "path": str(path),
                "text": text,
                "summary": text[:180],
                **status_info,
            })
        except OSError:
            continue

    return {"success": True, "count": len(outputs), "outputs": outputs, "job_id": clean_job_id}

