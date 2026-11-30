"""Safety and deterministic-output tests for graphic templates."""
from __future__ import annotations

import tempfile
import subprocess
import sys
import time
import unittest
from pathlib import Path

from montage.graphic_renderer import (
    finalize_graphic_frames,
    hyperframes_command,
    prepare_graphic,
)
from montage.graphic_templates import normalize_graphic_spec, render_graphic_svg
from montage.engine import run_cmd
from PIL import Image


class GraphicTemplateTests(unittest.TestCase):
    def test_chart_spec_is_normalized_and_svg_escapes_text(self):
        spec = normalize_graphic_spec({
            "template_id": "bar-chart",
            "data": {
                "title": "<script>alert(1)</script>",
                "labels": ["Было", "Стало"],
                "values": [12, 19],
                "unit": "%",
            },
        })
        svg = render_graphic_svg(spec)
        self.assertIn("&lt;script&gt;", svg)
        self.assertNotIn("<script>alert", svg)
        self.assertIn('rx="10" fill="#86E3C3"', svg)

    def test_incomplete_chart_remains_a_renderable_editable_draft(self):
        spec = normalize_graphic_spec({
            "template_id": "bar-chart",
            "data": {"title": "", "labels": [], "values": []},
        })
        svg = render_graphic_svg(spec)
        self.assertIn("Добавьте подписи и числовые значения", svg)

    def test_donut_rejects_negative_values_but_zero_only_draft_is_valid(self):
        zero_donut = normalize_graphic_spec({
            "template_id": "donut-chart",
            "data": {"title": "Итоги", "labels": ["Один", "Два"], "values": [0, 0]},
        })
        self.assertIn("Нет положительных значений", render_graphic_svg(zero_donut))
        with self.assertRaisesRegex(ValueError, "отрицательные"):
            normalize_graphic_spec({
                "template_id": "donut-chart",
                "data": {"title": "Итоги", "labels": ["Один", "Два"], "values": [-1, 2]},
            })

    def test_hyperframes_project_is_local_transparent_and_timed(self):
        with tempfile.TemporaryDirectory() as tmp:
            render = prepare_graphic({
                "template_id": "headline",
                "start": 10,
                "end": 15,
                "data": {"title": "Новый этап"},
            }, Path(tmp), 2, source_fps=30)
            index = (render["project_dir"] / "index.html").read_text(encoding="utf-8")
            self.assertIn('data-duration="0.5500"', index)
            self.assertIn('data-track-kind="graphics"', index)
            self.assertIn("background:transparent", index)
            self.assertIn('window.__timelines["main"]', index)
            self.assertIn('data-width="1000"', index)

    def test_hyperframes_accepts_an_empty_chart_as_a_visible_placeholder(self):
        with tempfile.TemporaryDirectory() as tmp:
            render = prepare_graphic({
                "template_id": "bar-chart",
                "start": 2,
                "end": 4,
                "data": {"title": "", "labels": [], "values": []},
            }, Path(tmp), 0, source_fps=30)
            index = (render["project_dir"] / "index.html").read_text(encoding="utf-8")
            self.assertIn("Добавьте подписи и числовые значения", index)

    def test_cli_is_pinned_and_png_sequence_is_validated_without_rendering(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            launcher = root / "plugin-cli.mjs"
            launcher.write_text("// test launcher", encoding="utf-8")
            render = prepare_graphic({
                "template_id": "quote",
                "start": 0,
                "end": 3,
                "data": {"title": "Фраза", "quote": "Точный текст"},
            }, root, 0, source_fps=30)
            import os
            old_launcher = os.environ.get("HYPERFRAMES_LAUNCHER")
            old_node = os.environ.get("NODE_BIN")
            old_version = os.environ.get("HYPERFRAMES_CLI_VERSION")
            try:
                os.environ["HYPERFRAMES_LAUNCHER"] = str(launcher)
                os.environ["NODE_BIN"] = "node"
                os.environ["HYPERFRAMES_CLI_VERSION"] = "0.9.106"
                command = hyperframes_command(render)
                self.assertIn("--format", command)
                self.assertIn("png-sequence", command)
                self.assertIn("--skill=hyperframes", command)
                self.assertEqual(command[command.index("--cli-version") + 1], "0.9.106")
            finally:
                for key, value in (
                    ("HYPERFRAMES_LAUNCHER", old_launcher),
                    ("NODE_BIN", old_node),
                    ("HYPERFRAMES_CLI_VERSION", old_version),
                ):
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value

            Image.new("RGBA", (1000, 600), (0, 0, 0, 0)).save(render["frames_dir"] / "0001.png")
            Image.new("RGBA", (1000, 600), (255, 255, 255, 128)).save(render["frames_dir"] / "0002.png")
            self.assertEqual(finalize_graphic_frames(render), 2)
            manifest = (render["frames_dir"] / "manifest.json").read_text(encoding="utf-8")
            self.assertIn('"fps": 20.0', manifest)
            self.assertIn("0002.png", manifest)

    def test_renderer_timeout_is_enforced_for_stalled_processes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            started = time.monotonic()
            with self.assertRaises(subprocess.TimeoutExpired):
                run_cmd(
                    [sys.executable, "-c", "import time; time.sleep(5)"],
                    cwd=root,
                    log_path=root / "stalled.log",
                    timeout=0.1,
                )
            self.assertLess(time.monotonic() - started, 2)


if __name__ == "__main__":
    unittest.main()
