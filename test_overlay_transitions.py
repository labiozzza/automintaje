"""Deterministic overlay transition math and Pillow transform tests."""
from __future__ import annotations

import unittest
import json
import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image

from montage.apply_timeline_animation import transform_overlay_frame
from montage.overlay_transitions import (
    DEFAULT_DURATION,
    ENTRY_PRESETS,
    EXIT_PRESETS,
    normalize_transition,
    transition_parameters,
)


class OverlayTransitionTests(unittest.TestCase):
    def test_registered_presets_and_defaults(self):
        self.assertEqual(len(ENTRY_PRESETS), 8)
        self.assertEqual(len(EXIT_PRESETS), 4)
        self.assertEqual(normalize_transition(None)['in']['type'], 'none')
        self.assertEqual(normalize_transition({'in': {'type': 'fade'}})['in']['duration'], DEFAULT_DURATION)

    def test_rejects_unregistered_names_and_out_of_range_duration(self):
        with self.assertRaisesRegex(ValueError, 'Неизвестная анимация'):
            normalize_transition({'in': {'type': 'eval(...)'}})
        with self.assertRaisesRegex(ValueError, 'от 0.15 до 0.80'):
            normalize_transition({'out': {'type': 'fade', 'duration': 2}})

    def test_entry_midpoint_and_completion(self):
        fade = {'in': {'type': 'fade', 'duration': .4}, 'out': {'type': 'none', 'duration': .35}}
        self.assertEqual(transition_parameters(1, 1, 3, fade)['opacity'], 0)
        self.assertAlmostEqual(transition_parameters(1.2, 1, 3, fade)['opacity'], .5)
        self.assertEqual(transition_parameters(1.4, 1, 3, fade)['opacity'], 1)
        pop = {'in': {'type': 'pop', 'duration': .4}}
        self.assertLess(transition_parameters(1, 1, 3, pop)['scale'], 1)

    def test_exit_midpoint_and_completion(self):
        fade = {'out': {'type': 'fade', 'duration': .4}}
        self.assertAlmostEqual(transition_parameters(2.8, 1, 3, fade)['opacity'], .5)
        self.assertEqual(transition_parameters(3, 1, 3, fade)['opacity'], 0)

    def test_short_clip_caps_both_windows_without_overlap(self):
        transition = {'in': {'type': 'fade', 'duration': .8}, 'out': {'type': 'fade', 'duration': .8}}
        self.assertEqual(transition_parameters(1, 1, 1.2, transition)['opacity'], 0)
        self.assertAlmostEqual(transition_parameters(1.1, 1, 1.2, transition)['opacity'], 1)
        self.assertEqual(transition_parameters(1.2, 1, 1.2, transition)['opacity'], 0)

    def test_seek_is_pure_and_independent_of_geometry_variant(self):
        transition = {'in': {'type': 'slide-left', 'duration': .4}}
        first = transition_parameters(1.2, 1, 2, transition)
        transition_parameters(1.8, 1, 2, transition)
        self.assertEqual(first, transition_parameters(1.2, 1, 2, transition))
        normal = {'x': .75, 'y': .3}
        mirrored = {'x': .25, 'y': .4}
        self.assertNotEqual(normal['x'] + first['offset_x'], mirrored['x'] + first['offset_x'])

    def test_pillow_transform_preserves_rgba_and_applies_alpha(self):
        source = Image.new('RGBA', (20, 10), (255, 0, 0, 255))
        transformed = transform_overlay_frame(source, scale=.5, opacity=.4)
        self.assertEqual(transformed.size, (10, 5))
        self.assertAlmostEqual(transformed.getpixel((2, 2))[3], 102, delta=1)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is unavailable for browser-preview parity')
    def test_browser_preview_math_matches_python_render_math(self):
        html = Path('templates/index.html').read_text(encoding='utf-8')
        match = re.search(
            r'(function overlayTransitionParameters\(time, start, end, transition\) \{.*?\n\})\n\nfunction renderOverlayEditor\(\)',
            html,
            re.S,
        )
        self.assertIsNotNone(match, 'preview transition evaluator is missing')
        js_function = match.group(1)
        cases = [
            (1.0, 1.0, 3.0, {'in': {'type': 'pop', 'duration': .35}, 'out': {'type': 'fade', 'duration': .2}}),
            (1.175, 1.0, 3.0, {'in': {'type': 'slide-left', 'duration': .35}, 'out': {'type': 'slide-down', 'duration': .2}}),
            (2.9, 1.0, 3.0, {'in': {'type': 'none', 'duration': .35}, 'out': {'type': 'zoom-out', 'duration': .2}}),
            (1.1, 1.0, 1.2, {'in': {'type': 'fade', 'duration': .8}, 'out': {'type': 'fade', 'duration': .8}}),
        ]
        script = js_function + '\nconst cases=' + json.dumps(cases) + '; console.log(JSON.stringify(cases.map(c=>overlayTransitionParameters(...c))));'
        output = subprocess.run(['node', '-e', script], check=True, capture_output=True, text=True)
        browser_results = json.loads(output.stdout)
        for case, browser in zip(cases, browser_results):
            rendered = transition_parameters(*case)
            for py_key, js_key in (('opacity', 'opacity'), ('scale', 'scale'), ('offset_x', 'offsetX'), ('offset_y', 'offsetY')):
                self.assertAlmostEqual(rendered[py_key], browser[js_key], places=10)


if __name__ == '__main__':
    unittest.main()
