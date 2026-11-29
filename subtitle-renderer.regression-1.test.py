"""Regression ensuring a normal project install can run montage subtitles."""

# Regression: ISSUE-002 — the subtitle pipeline imports OpenCV but does not declare it.
# Found by /qa on 2026-11-22
# Report: .gstack/tmp/qa-reports/run-20261121T185220Z/qa-report-montage-2026-11-22.md

import importlib.util
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class SubtitleRendererDependencyRegressionTest(unittest.TestCase):
    def test_requirements_install_opencv_for_the_subtitle_renderer(self):
        requirements = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        dependency_names = {
            match.group(1).lower()
            for match in re.finditer(r"(?m)^([A-Za-z0-9_.-]+)", requirements)
        }
        self.assertTrue(
            dependency_names.intersection({"opencv-python", "opencv-python-headless"}),
            "requirements.txt must install the cv2 module used by montage subtitle rendering",
        )
        self.assertIsNotNone(
            importlib.util.find_spec("cv2"),
            "the active Python environment must be able to import cv2",
        )


if __name__ == "__main__":
    unittest.main()
