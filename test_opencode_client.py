import hashlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from montage import opencode_client as oc


FAKE_CLI = r'''
import hashlib, json, sys, subprocess, time

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

def emit(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()

def text(value):
    emit({"type": "text", "part": {"type": "text", "text": value}})

RESULT = {"suggestions": [{"text": "тезис", "start": 0.0, "end": 1.0}]}

args = sys.argv[1:]
prompt = sys.stdin.buffer.read().decode("utf-8")
model = "fake:success"
for i, a in enumerate(args):
    if a == "-m" and i + 1 < len(args):
        model = args[i + 1]
spec = model.split(":", 1)[1] if ":" in model else model
mode, _, extra = spec.partition(":")

if mode == "success":
    emit({"type": "step_start"})
    text(json.dumps(RESULT, ensure_ascii=False))
    emit({"type": "step_finish", "part": {"reason": "stop"}})
elif mode == "fenced":
    text("```json\n" + json.dumps(RESULT, ensure_ascii=False) + "\n```")
elif mode == "active":
    emit({"type": "step_start"})
    deadline = time.time() + 2.0
    while time.time() < deadline:
        emit({"type": "step"})
        time.sleep(0.15)
    text(json.dumps(RESULT, ensure_ascii=False))
elif mode == "silent":
    time.sleep(30)
elif mode == "forever":
    emit({"type": "step_start"})
    deadline = time.time() + 30
    while time.time() < deadline:
        emit({"type": "step"})
        time.sleep(0.1)
elif mode == "badjson":
    text("это совсем не JSON")
elif mode == "nonzero":
    sys.stderr.write("boom\n")
    sys.exit(3)
elif mode == "error_event":
    emit({"type": "error", "error": {"name": "FreeTierError", "data": {
        "message": "free tier disabled", "isRetryable": False}}})
    time.sleep(0.4)
elif mode == "huge":
    emit({"type": "step_start"})
    chunk = "".join(json.dumps({"type": "tick", "i": i}) + "\n" for i in range(2000))
    for _ in range(80):
        sys.stdout.write(chunk)
        sys.stdout.flush()
    text(json.dumps(RESULT, ensure_ascii=False))
elif mode == "child":
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
    try:
        with open(extra, "w") as fh:
            fh.write(str(child.pid))
    except Exception:
        pass
    time.sleep(30)
elif mode == "stdin":
    text(json.dumps({
        "prompt_length": len(prompt),
        "prompt_tail": prompt[-24:],
        "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
    }, ensure_ascii=False))
else:
    text(json.dumps(RESULT, ensure_ascii=False))

sys.exit(0)
'''


class FakeOpenCodeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._tmp = tempfile.TemporaryDirectory()
        if os.name == "nt":
            cls.bin = Path(cls._tmp.name) / "fake_opencode.py"
            cls.bin.write_text(FAKE_CLI, encoding="utf-8")
        else:
            cls.bin = Path(cls._tmp.name) / "fake_opencode"
            cls.bin.write_text("#!" + sys.executable + "\n" + FAKE_CLI, encoding="utf-8")
            cls.bin.chmod(cls.bin.stat().st_mode | stat.S_IEXEC)

    @classmethod
    def tearDownClass(cls):
        cls._tmp.cleanup()

    def _ask(self, mode, *, prompt="prompt", command_observer=None, **kwargs):
        with mock.patch.dict(os.environ, {"OPENCODE_BIN": str(self.bin)}):
            original_popen = oc.subprocess.Popen

            def launch_fake(command, *args, **popen_kwargs):
                command = list(command)
                if os.name == "nt" and command and command[0] == str(self.bin):
                    command = [sys.executable, str(self.bin)] + command[1:]
                if command_observer is not None:
                    command_observer.append(command)
                popen_kwargs.setdefault("stdin", subprocess.DEVNULL)
                return original_popen(command, *args, **popen_kwargs)

            with mock.patch.object(oc.subprocess, "Popen", side_effect=launch_fake):
                return oc.ask_json(prompt, model="fake:" + mode, **kwargs)

    def test_resolves_opencode_from_path_when_no_override(self):
        completed = {
            "returncode": 0,
            "text": '{"inserts":[]}',
            "raw": "",
            "stderr": "",
            "cli_error": "",
            "cli_retryable": True,
            "events": 1,
        }
        with mock.patch.dict(os.environ, {"OPENCODE_BIN": ""}):
            with mock.patch.object(oc.shutil, "which", return_value="resolved-opencode.cmd"):
                with mock.patch.object(oc, "_run_attempt", return_value=completed) as run_attempt:
                    result = oc.ask_json("prompt", model="fake:success", retries=0)

        self.assertEqual(result, {"inserts": []})
        self.assertEqual(run_attempt.call_args.args[1], "resolved-opencode.cmd")

    def test_missing_executable_is_reported_as_non_retryable_cli_error(self):
        missing = Path(self._tmp.name) / "missing-opencode.exe"
        with mock.patch.dict(os.environ, {"OPENCODE_BIN": str(missing)}):
            with self.assertRaises(oc.CliError) as raised:
                oc.ask_json("prompt", model="fake:success", retries=1)

        self.assertFalse(raised.exception.retryable)

    def test_system_root_is_passed_to_bun_cli_environment(self):
        completed = {
            "returncode": 0,
            "text": '{"inserts":[]}',
            "raw": "",
            "stderr": "",
            "cli_error": "",
            "cli_retryable": True,
            "events": 1,
        }
        with mock.patch.dict(
            os.environ,
            {"OPENCODE_BIN": "opencode.cmd", "SystemRoot": r"C:\Windows"},
        ):
            with mock.patch.object(oc, "_run_attempt", return_value=completed) as run_attempt:
                oc.ask_json("prompt", model="fake:success", retries=0)

        child_env = run_attempt.call_args.args[3]
        child_system_root = next(
            (value for key, value in child_env.items() if key.upper() == "SYSTEMROOT"),
            None,
        )
        self.assertEqual(child_system_root, r"C:\Windows")

    def test_temporary_directory_retries_transient_cleanup_lock(self):
        real_temporary_directory = tempfile.TemporaryDirectory
        created = []

        class LockedOnceTemporaryDirectory:
            def __init__(self, prefix):
                self.inner = real_temporary_directory(prefix=prefix)
                self.name = self.inner.name
                self.cleanup_calls = 0
                created.append(self)

            def cleanup(self):
                self.cleanup_calls += 1
                if self.cleanup_calls == 1:
                    raise PermissionError("directory is temporarily locked")
                self.inner.cleanup()

        with mock.patch.object(
            oc.tempfile, "TemporaryDirectory", LockedOnceTemporaryDirectory
        ):
            with oc._temporary_directory("test-opencode-") as temporary:
                self.assertTrue(Path(temporary).is_dir())

        self.assertEqual(created[0].cleanup_calls, 2)
        self.assertFalse(Path(temporary).exists())

    def test_run_command_uses_supported_flags_without_private_server(self):
        proc = mock.Mock()
        proc.poll.return_value = 0
        proc.returncode = 0
        proc.stdout = io.BytesIO(
            b'{"type":"text","part":{"text":"{\\"inserts\\": []}"}}\n'
        )
        proc.stderr = io.BytesIO(b"")
        with mock.patch.dict(os.environ, {"OPENCODE_BIN": "opencode.cmd"}):
            with mock.patch.object(oc.subprocess, "Popen", return_value=proc) as popen:
                result = oc.ask_json("prompt", model="fake:success", retries=0)

        self.assertEqual(result, {"inserts": []})
        command = popen.call_args.args[0]
        self.assertNotIn("--pure", command)
        self.assertNotIn("--standalone", command)
        self.assertEqual(command[1], "run")

    def test_structured_cli_error_is_preserved_on_nonzero_exit(self):
        events = []
        result = {
            "returncode": 1,
            "text": "",
            "raw": "",
            "stderr": "",
            "cli_error": "Provider rejected request: detailed cause",
            "cli_retryable": False,
            "events": 1,
        }
        with mock.patch.dict(os.environ, {"OPENCODE_BIN": "opencode.cmd"}):
            with mock.patch.object(oc, "_run_attempt", return_value=result):
                with self.assertRaises(oc.CliError) as raised:
                    oc.ask_json(
                        "prompt", model="fake:failure", retries=1,
                        progress_callback=events.append,
                    )

        self.assertIn("detailed cause", str(raised.exception))
        self.assertFalse(raised.exception.retryable)
        self.assertEqual(
            [event["event"] for event in events].count("attempt_started"), 1
        )

    def test_fast_success_emits_ordered_progress(self):
        events = []
        result = self._ask("success", progress_callback=events.append)
        self.assertEqual(result, {"suggestions": [{"text": "тезис", "start": 0.0, "end": 1.0}]})
        self.assertEqual(
            [event["event"] for event in events],
            ["attempt_started", "response_received", "response_parsed"],
        )

    def test_long_prompt_is_sent_via_stdin_not_process_arguments(self):
        prompt = "я" * 40_000
        commands = []

        result = self._ask(
            "stdin", prompt=prompt, command_observer=commands, retries=0,
        )

        self.assertEqual(result, {
            "prompt_length": len(prompt),
            "prompt_tail": prompt[-24:],
            "prompt_sha256": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
        })
        self.assertEqual(len(commands), 1)
        self.assertNotIn(prompt, commands[0])
        self.assertLess(sum(len(arg) + 1 for arg in commands[0]), 32_767)

    def test_markdown_fenced_json_is_parsed(self):
        result = self._ask("fenced")
        self.assertEqual(result["suggestions"][0]["text"], "тезис")

    def test_long_active_run_survives_past_idle_limit(self):
        events = []
        result = self._ask(
            "active", idle_timeout=0.6, hard_timeout=8, total_budget=20, progress_callback=events.append,
        )
        self.assertIn("suggestions", result)
        names = [event["event"] for event in events]
        self.assertIn("activity", names)
        self.assertNotIn("attempt_idle_timeout", names)

    def test_silent_process_hits_idle_timeout_without_retry(self):
        events = []
        with self.assertRaises(oc.NoActivityError):
            self._ask("silent", idle_timeout=0.4, hard_timeout=5, retries=0, progress_callback=events.append)
        self.assertEqual([event["event"] for event in events], ["attempt_started", "attempt_idle_timeout"])

    def test_constant_activity_hits_hard_timeout(self):
        with self.assertRaises(oc.HardTimeoutError):
            self._ask("forever", idle_timeout=10, hard_timeout=0.8, retries=0)

    def test_invalid_json_retried_once_then_fails(self):
        events = []
        with self.assertRaises(oc.InvalidJSONError):
            self._ask("badjson", idle_timeout=2, hard_timeout=5, retries=1, progress_callback=events.append)
        names = [event["event"] for event in events]
        self.assertEqual(names.count("attempt_started"), 2)
        self.assertIn("attempt_invalid_json", names)
        self.assertIn("retry_scheduled", names)

    def test_nonzero_exit_raises_cli_error(self):
        with self.assertRaises(oc.CliError):
            self._ask("nonzero", retries=0)

    def test_non_retryable_error_event_is_not_retried(self):
        events = []
        with self.assertRaises(oc.CliError) as ctx:
            self._ask("error_event", retries=1, progress_callback=events.append)
        self.assertFalse(ctx.exception.retryable)
        self.assertEqual([event["event"] for event in events].count("attempt_started"), 1)

    def test_huge_event_stream_is_capped_and_parsed(self):
        result = self._ask("huge", idle_timeout=5, hard_timeout=30)
        self.assertIn("suggestions", result)

    def test_timeout_kills_child_process_group(self):
        pidfile = Path(self._tmp.name) / "child.pid"
        with self.assertRaises(oc.NoActivityError):
            self._ask("child:" + str(pidfile), idle_timeout=0.5, hard_timeout=5, retries=0)
        self.assertTrue(pidfile.exists(), "child pid file was not written")
        pid = int(pidfile.read_text().strip())
        alive = True
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except OSError:
                alive = False
                break
            time.sleep(0.1)
        self.assertFalse(alive, "child process survived the timeout kill")

    def test_agent_command_times_out_and_caps_captured_output(self):
        result = oc.run_agent_command(
            [sys.executable, "-c", "print('x' * 1000000)"],
            cwd=Path.cwd(),
            timeout=5,
        )
        self.assertEqual(result.returncode, 0)
        self.assertLessEqual(len(result.stdout), 64_000)
        with self.assertRaises(oc.HardTimeoutError):
            oc.run_agent_command(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                cwd=Path.cwd(),
                timeout=0.1,
            )

    def test_agent_command_stops_process_when_cancel_event_is_set(self):
        cancel_event = threading.Event()
        cancel_event.set()
        with self.assertRaises(oc.AgentCancelledError):
            oc.run_agent_command(
                [sys.executable, "-c", "import time; time.sleep(30)"],
                cwd=Path.cwd(),
                timeout=60,
                cancel_event=cancel_event,
            )


if __name__ == "__main__":
    unittest.main()
