"""API handoff for graphic suggestions; all model calls are mocked."""
from __future__ import annotations

import asyncio
import unittest
from unittest import mock

from fastapi import HTTPException

import app as app_module
from montage import graphic_director


class GraphicSuggestionApiTests(unittest.TestCase):
    def test_srt_text_is_passed_to_director_without_rendering_or_mutating_jobs(self):
        transcript = "1\n00:00:02,000 --> 00:00:04,000\nПродажи выросли с 12 до 19 процентов."
        expected = {"status": "ready", "template_id": "bar-chart"}
        with mock.patch.object(graphic_director, "suggest_graphic", return_value=expected) as suggest:
            result = asyncio.run(app_module.montage_graphic_suggestion(
                template_id="bar-chart",
                time=3,
                srt_text=transcript,
                model="openai/gpt-6-luna",
            ))
        self.assertEqual(result, expected)
        suggest.assert_called_once()
        self.assertEqual(suggest.call_args.kwargs["srt_text"], transcript)
        self.assertEqual(suggest.call_args.kwargs["model"], "openai/gpt-6-luna")

    def test_missing_project_is_rejected_before_model_call(self):
        with mock.patch.object(graphic_director, "suggest_graphic") as suggest:
            with self.assertRaises(HTTPException) as caught:
                asyncio.run(app_module.montage_graphic_suggestion(
                    template_id="headline",
                    time=3,
                    project_id="missing-project-for-test",
                    transcript_job_id="",
                    srt_text="",
                    model="",
                ))
        self.assertEqual(caught.exception.status_code, 404)
        suggest.assert_not_called()

    def test_oversized_srt_is_rejected(self):
        with self.assertRaises(HTTPException) as caught:
            asyncio.run(app_module.montage_graphic_suggestion(
                template_id="headline",
                time=3,
                srt_text="x" * (graphic_director.MAX_TRANSCRIPT_CHARS + 1),
            ))
        self.assertEqual(caught.exception.status_code, 413)


if __name__ == "__main__":
    unittest.main()
