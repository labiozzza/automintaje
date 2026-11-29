"""Regression for Windows SRT newline conversion in montage rendering."""

# Regression: ISSUE-001 — CRLF subtitle uploads become CRCRLF on Windows.
# Found by /qa on 2026-11-22
# Report: .gstack/tmp/qa-reports/run-20261121T185220Z/qa-report-montage-2026-11-22.md

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from montage import engine  # noqa: E402
from montage.generate_configs_from_transcript_srt import parse_srt  # noqa: E402


class WindowsSrtNewlineRegressionTest(unittest.TestCase):
    def _render_until_config_generation(self, srt_text):
        observed = {}
        probe = {
            "format": {"duration": "1.0"},
            "streams": [
                {
                    "codec_type": "video",
                    "width": 640,
                    "height": 360,
                    "tags": {},
                    "side_data_list": [],
                }
            ],
        }

        def inspect_transcript(command, **_kwargs):
            try:
                cues = parse_srt(Path(command[-1]))
            except SystemExit:
                observed["valid"] = False
                observed["cue_count"] = 0
            else:
                observed["valid"] = True
                observed["cue_count"] = len(cues)
            return 1

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "source.mp4"
            source.write_bytes(b"synthetic")
            workdir = root / "work"

            with mock.patch.object(
                engine, "probe_color_profile", return_value={}
            ), mock.patch.object(
                engine.subprocess,
                "check_output",
                return_value=json.dumps(probe),
            ), mock.patch.object(
                engine, "internet_available", return_value=False
            ), mock.patch.object(
                engine, "run_cmd", side_effect=inspect_transcript
            ):
                with self.assertRaisesRegex(RuntimeError, "конфиги зума"):
                    engine.render_montage(
                        job_id="crlf-regression",
                        workdir=workdir,
                        source_video=source,
                        srt_text=srt_text,
                        options={
                            "camera_mode": "off",
                            "autozoom": False,
                            "subtitles": True,
                            "bigpickle": False,
                        },
                        progress_cb=lambda *_args: None,
                        log_cb=lambda *_args: None,
                    )

        return observed

    def test_crlf_srt_remains_parseable_when_render_materializes_it(self):
        srt = engine.build_words_srt([
            {"start": 0.0, "end": 0.5, "text": "hello"},
            {"start": 0.5, "end": 1.0, "text": "world"},
        ])
        observed = self._render_until_config_generation(
            srt.replace("\n", "\r\n")
        )
        self.assertTrue(
            observed["valid"],
            "CRLF SRT must remain parseable after render_montage writes it",
        )
        self.assertEqual(observed["cue_count"], 2)


if __name__ == "__main__":
    unittest.main()
