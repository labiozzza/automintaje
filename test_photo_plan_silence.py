"""API wiring tests for photo placement against the silence-trimmed timeline."""

import asyncio
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import AsyncMock

from fastapi import HTTPException, UploadFile
from PIL import Image

import app as app_module
from montage import photo_director


class PhotoPlanSilenceApiTests(unittest.TestCase):
    def test_endpoint_passes_retained_timeline_to_photo_director(self):
        session = {
            "status": "ready",
            "source_duration_ms": 10_000,
            "fps": "30/1",
        }
        with mock.patch.object(
            app_module, "_analysis_session", new=AsyncMock(return_value=session)
        ), mock.patch.object(
            photo_director, "plan_photo_inserts",
            return_value={"model": photo_director.DEFAULT_MODEL, "inserts": []},
        ) as planner:
            result = asyncio.run(app_module.montage_ai_photo_plan(
                photos=[UploadFile(filename="photo.jpg", file=io.BytesIO(b"photo"))],
                frames=[UploadFile(filename="frame.jpg", file=io.BytesIO(b"frame"))],
                segments_json="[]",
                srt_text="",
                duration=10.0,
                video_width=1080,
                video_height=1920,
                model="",
                silence_analysis_id="analysis-id",
                silence_cuts_json=(
                    '[{"cut_id":"pause","start_ms":2000,"end_ms":5000,"origin":"auto"}]'
                ),
            ))

        self.assertEqual(result["inserts"], [])
        timeline = planner.call_args.args[8]
        self.assertEqual(timeline, [
            {
                "source_start": 0.0, "source_end": 2.0,
                "timeline_start": 0.0, "timeline_end": 2.0,
            },
            {
                "source_start": 5.0, "source_end": 10.0,
                "timeline_start": 2.0, "timeline_end": 7.0,
            },
        ])

    def test_missing_opencode_cli_returns_actionable_gateway_error(self):
        def jpeg_bytes():
            output = io.BytesIO()
            Image.new("RGB", (240, 160), "blue").save(output, format="JPEG")
            return output.getvalue()

        with tempfile.TemporaryDirectory() as temp_dir:
            missing_cli = Path(temp_dir) / "missing-opencode.exe"
            with mock.patch.dict(os.environ, {"OPENCODE_BIN": str(missing_cli)}):
                with self.assertRaises(HTTPException) as raised:
                    asyncio.run(app_module.montage_ai_photo_plan(
                        photos=[UploadFile(
                            filename="photo.jpg", file=io.BytesIO(jpeg_bytes())
                        )],
                        frames=[UploadFile(
                            filename="frame.jpg", file=io.BytesIO(jpeg_bytes())
                        )],
                        segments_json="[]",
                        srt_text=(
                            "1\n00:00:00,000 --> 00:00:05,000\n"
                            "Тестовая речь\n"
                        ),
                        duration=10.0,
                        video_width=1080,
                        video_height=1920,
                        model="",
                        silence_analysis_id="",
                        silence_cuts_json="[]",
                    ))

        self.assertEqual(raised.exception.status_code, 502)
        self.assertIn("OPENCODE_BIN", raised.exception.detail)


if __name__ == "__main__":
    unittest.main()
