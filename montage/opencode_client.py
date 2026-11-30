from __future__ import annotations

import atexit
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Optional


_LOGGER = logging.getLogger(__name__)


class OpenCodeError(RuntimeError):
    """Base error for BigPickle / opencode failures."""

    reason = "cli"
    retryable = True


class NoActivityError(OpenCodeError):
    reason = "no_activity"
    retryable = True


class HardTimeoutError(OpenCodeError):
    reason = "hard_timeout"
    retryable = False


class AgentCancelledError(OpenCodeError):
    reason = "cancelled"
    retryable = False


class BudgetExhaustedError(OpenCodeError):
    reason = "budget"
    retryable = False


class InvalidJSONError(OpenCodeError):
    reason = "bad_json"
    retryable = True


class CliError(OpenCodeError):
    reason = "cli"
    retryable = True


class CliNotFoundError(CliError):
    retryable = False


# Defaults are intentionally independent: the inactivity timeout guards against
# a stalled model, while the hard limit caps the whole attempt even if the model
# keeps emitting noise.  The total budget caps every attempt together.
DEFAULT_IDLE_TIMEOUT = 300.0
DEFAULT_HARD_TIMEOUT = 600.0
DEFAULT_TOTAL_BUDGET = 900.0

_MAX_TEXT_CHARS = 2_000_000
_MAX_RAW_CHARS = 3_000_000
_MAX_STDERR_CHARS = 8_000
_MAX_EVENTS = 500_000
_MAX_LINE_BYTES = 2_000_000
_POLL_INTERVAL = 0.2
_ACTIVITY_REPORT_INTERVAL = 1.0


def _env_float(name: str, default: float) -> float:
    try:
        value = os.environ.get(name)
        return float(value) if value not in (None, "") else float(default)
    except (TypeError, ValueError):
        return float(default)


def _assistant_text(raw: str) -> str:
    parts: list[str] = []
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except Exception:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") in {"text", "part"}:
            part = event.get("part")
            text = part.get("text") if isinstance(part, dict) else part
            if text:
                parts.append(str(text))
        elif event.get("type") == "assistant_text" and event.get("text"):
            parts.append(str(event["text"]))
    return "\n".join(parts)


def _json_object(text: str) -> dict[str, Any] | None:
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I)
    candidates = [text]
    first, last = text.find("{"), text.rfind("}")
    if first >= 0 and last > first:
        candidates.append(text[first:last + 1])
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except Exception:
            continue
        if isinstance(value, dict):
            return value
    return None


def _event_text(event: dict[str, Any]) -> str:
    event_type = event.get("type")
    if event_type in {"text", "part"}:
        part = event.get("part")
        if isinstance(part, dict):
            text = part.get("text")
        elif isinstance(part, str):
            text = part
        else:
            text = None
        return str(text) if text else ""
    if event_type == "assistant_text" and event.get("text"):
        return str(event["text"])
    return ""


def _event_error(event: dict[str, Any]) -> tuple[str, bool]:
    """Extracts (message, retryable) from an opencode error event."""
    error = event.get("error")
    message = ""
    retryable = True
    if isinstance(error, dict):
        data = error.get("data")
        if isinstance(data, dict):
            message = str(data.get("message") or data.get("responseBody") or "")
            if "isRetryable" in data:
                retryable = bool(data.get("isRetryable"))
        if not message:
            message = str(error.get("name") or error.get("message") or "")
    elif error:
        message = str(error)
    return message or "OpenCode вернул ошибку", retryable


def _safe_close(stream: Any) -> None:
    try:
        if stream is not None:
            stream.close()
    except Exception:
        pass


def _cleanup_temp_directory(directory: tempfile.TemporaryDirectory) -> None:
    """Retry transient Windows file locks without masking the CLI result."""
    last_error: Optional[OSError] = None
    for attempt in range(3):
        try:
            directory.cleanup()
            return
        except OSError as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(0.1 * (attempt + 1))

    _LOGGER.warning(
        "Could not remove temporary OpenCode directory %s: %s",
        directory.name,
        last_error,
    )


@contextmanager
def _temporary_directory(prefix: str):
    directory = tempfile.TemporaryDirectory(prefix=prefix)
    try:
        yield directory.name
    finally:
        _cleanup_temp_directory(directory)


def _terminate_tree(proc: subprocess.Popen) -> None:
    """Kills the process and every child in its process group."""
    try:
        if proc.poll() is None:
            killed = False
            if os.name == "nt":
                taskkill = shutil.which("taskkill")
                if taskkill:
                    try:
                        subprocess.run(
                            [taskkill, "/F", "/T", "/PID", str(proc.pid)],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                            timeout=10,
                            check=False,
                        )
                        killed = proc.poll() is not None
                    except (OSError, subprocess.SubprocessError):
                        killed = False
            if hasattr(os, "killpg") and proc.pid:
                try:
                    os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                    killed = True
                except (ProcessLookupError, PermissionError, OSError):
                    killed = False
            if not killed:
                try:
                    proc.kill()
                except Exception:
                    pass
    finally:
        try:
            proc.wait(timeout=5)
        except Exception:
            pass


_ACTIVE_LOCK = threading.Lock()
_ACTIVE_PROCS: "set[subprocess.Popen]" = set()


def _register_proc(proc: subprocess.Popen) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS.add(proc)


def _unregister_proc(proc: subprocess.Popen) -> None:
    with _ACTIVE_LOCK:
        _ACTIVE_PROCS.discard(proc)


def terminate_active() -> None:
    """Kills every running BigPickle process (used on server shutdown/restart)."""
    with _ACTIVE_LOCK:
        procs = list(_ACTIVE_PROCS)
    for proc in procs:
        _terminate_tree(proc)


def run_agent_command(
    command: list[str], *, cwd: Path, timeout: float,
    cancel_event: Optional[threading.Event] = None,
) -> subprocess.CompletedProcess:
    """Run a restricted OpenCode agent CLI and clean up its entire process tree."""
    with tempfile.TemporaryFile() as stdout_file, tempfile.TemporaryFile() as stderr_file:
        proc = subprocess.Popen(
            command,
            cwd=cwd,
            stdout=stdout_file,
            stderr=stderr_file,
            **({"start_new_session": True} if os.name != "nt" else {}),
        )
        _register_proc(proc)
        try:
            deadline = time.monotonic() + max(1.0, float(timeout))
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    _terminate_tree(proc)
                    raise AgentCancelledError("Генерация остановлена пользователем")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    _terminate_tree(proc)
                    raise HardTimeoutError("OpenCode завершился по лимиту времени")
                try:
                    proc.wait(timeout=min(_POLL_INTERVAL, remaining))
                except subprocess.TimeoutExpired:
                    continue
            stdout_file.seek(0, os.SEEK_END)
            stdout_size = stdout_file.tell()
            stdout_file.seek(max(0, stdout_size - 64_000))
            stderr_file.seek(0, os.SEEK_END)
            stderr_size = stderr_file.tell()
            stderr_file.seek(max(0, stderr_size - _MAX_STDERR_CHARS))
            return subprocess.CompletedProcess(
                command,
                int(proc.returncode or 0),
                stdout_file.read().decode("utf-8", errors="replace"),
                stderr_file.read().decode("utf-8", errors="replace"),
            )
        finally:
            _unregister_proc(proc)


atexit.register(terminate_active)


class _AttemptTimeout(Exception):
    def __init__(self, reason: str, event: str, detail: str) -> None:
        super().__init__(detail)
        self.reason = reason
        self.event = event
        self.detail = detail


def _read_stdout(stream: Any, state: dict[str, Any], lock: threading.Lock) -> None:
    try:
        for raw in iter(stream.readline, b""):
            if not raw:
                break
            now = time.monotonic()
            line = raw[:_MAX_LINE_BYTES].decode("utf-8", errors="replace").strip()
            event: Optional[dict[str, Any]] = None
            if line:
                try:
                    loaded = json.loads(line)
                    if isinstance(loaded, dict):
                        event = loaded
                except Exception:
                    event = None
            with lock:
                state["last_activity"] = now
                if event is not None:
                    if state["events"] < _MAX_EVENTS:
                        state["events"] += 1
                    text = _event_text(event)
                    if text and state["text_len"] < _MAX_TEXT_CHARS:
                        state["text"].append(text)
                        state["text_len"] += len(text)
                    if event.get("type") == "error":
                        state["cli_error"], state["cli_retryable"] = _event_error(event)
                if state["raw_len"] < _MAX_RAW_CHARS:
                    state["raw"].append(line)
                    state["raw_len"] += len(line)
    except Exception:
        pass


def _read_stderr(stream: Any, state: dict[str, Any], lock: threading.Lock) -> None:
    try:
        for raw in iter(stream.readline, b""):
            if not raw:
                break
            chunk = raw[:_MAX_LINE_BYTES].decode("utf-8", errors="replace")
            with lock:
                state["stderr"] += chunk
                if len(state["stderr"]) > _MAX_STDERR_CHARS:
                    state["stderr"] = state["stderr"][-_MAX_STDERR_CHARS:]
    except Exception:
        pass


def _write_stdin(stream: Any, prompt: str) -> None:
    """Send the prompt over stdin so Windows command-line limits do not apply."""
    if stream is None:
        return
    try:
        stream.write(prompt.encode("utf-8"))
    except (BrokenPipeError, OSError, UnicodeError, ValueError):
        # The CLI may exit before consuming stdin; its process result carries
        # the useful error in that case.
        pass
    finally:
        _safe_close(stream)


def _run_attempt(
    prompt: str,
    executable: str,
    model: str,
    allowed_env: dict[str, str],
    *,
    idle_timeout: float,
    hard_timeout: float,
    attempt: int,
    on_activity: Callable[[int], None],
    attachments: tuple[Path, ...] = (),
) -> dict[str, Any]:
    with _temporary_directory(prefix="montage-opencode-") as temporary:
        Path(temporary, "opencode.json").write_text(json.dumps({
            "$schema": "https://opencode.ai/config.json",
            "permission": "deny",
            "share": "disabled",
        }), encoding="utf-8")
        try:
            proc = subprocess.Popen(
                [executable, "run", "-m", model, "--format", "json"]
                + [arg for file in attachments for arg in ("--file", str(file))],
                cwd=Path(temporary),
                env=allowed_env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                **({"start_new_session": True} if os.name != "nt" else {}),
            )
        except FileNotFoundError as exc:
            raise CliNotFoundError(
                "Не найден OpenCode CLI. Проверьте установку или путь в OPENCODE_BIN."
            ) from exc
        _register_proc(proc)
        lock = threading.Lock()
        state: dict[str, Any] = {
            "last_activity": time.monotonic(),
            "events": 0,
            "text": [],
            "text_len": 0,
            "raw": [],
            "raw_len": 0,
            "stderr": "",
            "cli_error": "",
            "cli_retryable": True,
        }
        readers = [
            threading.Thread(target=_read_stdout, args=(proc.stdout, state, lock), daemon=True),
            threading.Thread(target=_read_stderr, args=(proc.stderr, state, lock), daemon=True),
        ]
        prompt_writer = threading.Thread(
            target=_write_stdin, args=(proc.stdin, prompt), daemon=True,
        )
        for reader in readers:
            reader.start()
        prompt_writer.start()
        start = time.monotonic()
        last_report = start
        last_count = 0
        timeout: Optional[tuple[str, str, str]] = None
        try:
            while True:
                if proc.poll() is not None:
                    break
                now = time.monotonic()
                with lock:
                    since_activity = now - state["last_activity"]
                    count = state["events"]
                if since_activity > idle_timeout:
                    timeout = (
                        "no_activity",
                        "attempt_idle_timeout",
                        f"Нет активности от BigPickle более {int(idle_timeout)} с",
                    )
                    break
                if now - start > hard_timeout:
                    timeout = (
                        "hard_timeout",
                        "attempt_hard_timeout",
                        f"Попытка {attempt} превысила жёсткий лимит {int(hard_timeout)} с",
                    )
                    break
                if count > last_count and now - last_report >= _ACTIVITY_REPORT_INTERVAL:
                    on_activity(count)
                    last_report = now
                    last_count = count
                time.sleep(_POLL_INTERVAL)
        finally:
            if timeout is not None:
                _terminate_tree(proc)
            prompt_writer.join(timeout=5)
            _safe_close(proc.stdin)
            _unregister_proc(proc)
            for reader in readers:
                reader.join(timeout=5)
            _safe_close(proc.stdout)
            _safe_close(proc.stderr)
        if timeout is not None:
            raise _AttemptTimeout(*timeout)
        with lock:
            return {
                "returncode": proc.returncode,
                "text": "\n".join(state["text"]),
                "raw": "".join(state["raw"]),
                "stderr": state["stderr"].strip(),
                "cli_error": state["cli_error"],
                "cli_retryable": state["cli_retryable"],
                "events": state["events"],
            }


def _error_for(reason: str, message: str, retryable: bool = True) -> OpenCodeError:
    mapping = {
        "no_activity": NoActivityError,
        "hard_timeout": HardTimeoutError,
        "budget": BudgetExhaustedError,
        "bad_json": InvalidJSONError,
        "cli": CliError,
    }
    error = mapping.get(reason, OpenCodeError)(message)
    error.retryable = bool(retryable) and bool(getattr(error, "retryable", True))
    return error


def ask_json(
    prompt: str,
    *,
    model: Optional[str] = None,
    timeout: Optional[float] = None,
    idle_timeout: Optional[float] = None,
    hard_timeout: Optional[float] = None,
    total_budget: Optional[float] = None,
    retries: int = 1,
    attachments: Optional[list[Path]] = None,
    progress_callback: Optional[Callable[[dict[str, Any]], None]] = None,
) -> dict[str, Any]:
    if len(prompt) > 60_000:
        raise OpenCodeError("Запрос к GPT слишком большой")
    executable = os.environ.get("OPENCODE_BIN") or shutil.which("opencode") or "opencode"
    selected_model = (
        model or os.environ.get("MONTAGE_MODEL")
        or os.environ.get("BIGPICKLE_MODEL") or "openai/gpt-6-luna"
    )
    allowed_env_names = {
        "HOME", "PATH", "SHELL", "TMPDIR", "LANG", "LC_ALL", "TERM", "USER", "LOGNAME",
        "XDG_CONFIG_HOME", "XDG_DATA_HOME", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
        "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS", "OPENCODE_CLIENT", "PWD", "OLDPWD",
        "COMMAND_MODE", "__CFBUNDLEIDENTIFIER", "SYSTEMROOT",
    }
    allowed_env = {
        key: value for key, value in os.environ.items()
        if key.upper() in allowed_env_names
    }
    if idle_timeout is None:
        idle_timeout = _env_float("OPENCODE_IDLE_TIMEOUT", DEFAULT_IDLE_TIMEOUT)
    if hard_timeout is None:
        hard_timeout = _env_float(
            "OPENCODE_HARD_TIMEOUT", timeout if timeout is not None else DEFAULT_HARD_TIMEOUT
        )
    if total_budget is None:
        total_budget = _env_float("OPENCODE_TOTAL_BUDGET", DEFAULT_TOTAL_BUDGET)
    idle_timeout = float(idle_timeout)
    hard_timeout = float(hard_timeout)
    total_budget = float(total_budget)
    attempts_total = max(0, retries) + 1

    def report(event: str, attempt: int, detail: str) -> None:
        if not progress_callback:
            return
        try:
            progress_callback({
                "event": event,
                "attempt": attempt,
                "attempts_total": attempts_total,
                "attempt_timeout_seconds": hard_timeout,
                "idle_timeout_seconds": idle_timeout,
                "event_at": time.time(),
                "detail": detail,
            })
        except Exception:
            pass

    budget_start = time.monotonic()
    last_error: OpenCodeError = OpenCodeError("GPT не вернул результат")
    for attempt in range(1, attempts_total + 1):
        remaining = total_budget - (time.monotonic() - budget_start)
        if remaining <= 1.0:
            last_error = BudgetExhaustedError("Превышен общий лимит времени на генерацию")
            break
        report(
            "attempt_started", attempt,
            f"Запрос отправлен BigPickle, ожидаем ответ (попытка {attempt} из {attempts_total})",
        )
        try:
            result = _run_attempt(
                prompt, executable, selected_model, allowed_env,
                idle_timeout=min(idle_timeout, remaining),
                hard_timeout=min(hard_timeout, remaining),
                attempt=attempt,
                attachments=tuple(Path(file).resolve() for file in (attachments or [])),
                on_activity=lambda count, number=attempt: report(
                    "activity", number, f"Модель отвечает, получено событий: {count}"
                ),
            )
            if result["cli_error"]:
                raise _error_for("cli", result["cli_error"], result["cli_retryable"])
            if result["returncode"] != 0:
                stderr = result["stderr"][-500:]
                message = f"OpenCode завершился с кодом {result['returncode']}"
                if stderr:
                    message += f": {stderr}"
                raise CliError(message)
            report("response_received", attempt, "Ответ BigPickle получен, проверяем JSON")
            parsed = _json_object(result["text"])
            if parsed is None:
                raise InvalidJSONError("BigPickle вернул некорректный JSON")
            report("response_parsed", attempt, "Ответ разобран, проверяем и сохраняем результат")
            return parsed
        except _AttemptTimeout as exc:
            last_error = _error_for(exc.reason, exc.detail)
            report(exc.event, attempt, exc.detail)
        except OpenCodeError as exc:
            last_error = exc
            report("attempt_invalid_json" if exc.reason == "bad_json" else "attempt_failed", attempt, str(exc))
        if attempt >= attempts_total or not last_error.retryable:
            break
        remaining = total_budget - (time.monotonic() - budget_start)
        if remaining <= 1.0:
            last_error = BudgetExhaustedError("Превышен общий лимит времени на генерацию")
            break
        report("retry_scheduled", attempt, f"Запускаем повторную попытку {attempt + 1} из {attempts_total}")
        time.sleep(0.5 * attempt)
    raise last_error
