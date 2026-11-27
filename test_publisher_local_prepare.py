"""Safe publisher setup regression tests; no remote account calls are made."""

import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import app as app_module
from montage import youtube_publisher
from montage.instagram_publisher import InstagramPublisher


INSTAGRAM_CONFIG_FIELDS = (
    "IG_USER_ID",
    "GITHUB_REPO_DIR",
    "GITHUB_OWNER",
    "GITHUB_REPO",
    "GITHUB_BRANCH",
    "GITHUB_REELS_DIR",
    "GRAPH_HOST",
    "RAW_HOST",
    "API_VERSION",
)


def fake_instagram_modules(main_token="", trial_token=""):
    shared = {name: "configured" for name in INSTAGRAM_CONFIG_FIELDS}
    main = SimpleNamespace(ACCESS_TOKEN=main_token, **shared)
    trial = SimpleNamespace(ACCESS_TOKEN=trial_token, **shared)
    return main, trial


class InstagramLocalPreparationTests(unittest.TestCase):
    def test_instagram_video_preparation_does_not_require_account_tokens(self):
        main, trial = fake_instagram_modules()
        with mock.patch.object(
            InstagramPublisher, "_load_module", side_effect=[main, trial]
        ):
            publisher = InstagramPublisher(
                Path("."), "ffmpeg", Path("publish.log"), lambda _: None,
                require_auth=False,
            )
        self.assertIs(publisher.main, main)

    def test_instagram_publish_setup_still_requires_account_tokens_by_default(self):
        main, trial = fake_instagram_modules()
        with mock.patch.object(
            InstagramPublisher, "_load_module", side_effect=[main, trial]
        ):
            with self.assertRaisesRegex(RuntimeError, "access token is not configured"):
                InstagramPublisher(Path("."), "ffmpeg", Path("publish.log"), lambda _: None)

    def test_app_uses_auth_free_publisher_for_local_preparation(self):
        captured = {}

        class FakePublisher:
            def __init__(self, *args, **kwargs):
                captured.update(kwargs)

            def prepare_variant(self, *args):
                return Path("prepared.mp4")

        with tempfile.TemporaryDirectory() as temp, mock.patch(
            "montage.instagram_publisher.InstagramPublisher", FakePublisher
        ):
            result = app_module._render_prepared_video(
                "instagram", Path(temp) / "source.mp4", Path(temp) / "prepared",
                "job", False, lambda *_: None,
            )
        self.assertEqual(result, Path("prepared.mp4"))
        self.assertIs(captured["require_auth"], False)


class YouTubeReauthErrorTests(unittest.TestCase):
    def test_reauth_reports_missing_python_dependency(self):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "publish_youtube_short.py"
            script.touch()
            stdout = io.StringIO()
            with mock.patch.object(youtube_publisher.sys, "stdin", io.StringIO('{"action":"reauth"}\n')), \
                 mock.patch.object(youtube_publisher.sys, "stdout", stdout), \
                 mock.patch.object(youtube_publisher, "_load_source_module",
                                   side_effect=ModuleNotFoundError("google.auth", name="google.auth")):
                code = youtube_publisher._bridge_main(script)

        event = json.loads(stdout.getvalue())
        self.assertEqual(code, 12)
        self.assertEqual(event["kind"], "dependency_missing")
        self.assertIn("google.auth", event["message"])

    def test_reauth_reports_missing_oauth_client_file_without_starting_browser(self):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "publish_youtube_short.py"
            script.touch()
            stdout = io.StringIO()
            with mock.patch.object(youtube_publisher.sys, "stdin", io.StringIO('{"action":"reauth"}\n')), \
                 mock.patch.object(youtube_publisher.sys, "stdout", stdout), \
                 mock.patch.object(youtube_publisher, "_load_source_module", return_value=object()), \
                 mock.patch.object(youtube_publisher, "_bridge_reauth",
                                   side_effect=FileNotFoundError("private filesystem detail")):
                code = youtube_publisher._bridge_main(script)

        event = json.loads(stdout.getvalue())
        self.assertEqual(code, 11)
        self.assertEqual(event["kind"], "oauth_client_missing")
        self.assertIn("client_secret.json", event["message"])
        self.assertNotIn("private filesystem detail", event["message"])


if __name__ == "__main__":
    unittest.main()
