"""Unit tests for the AI photo-director plan, independent of FFmpeg and OpenCode."""
from __future__ import annotations

import io
import unittest
from unittest import mock

from PIL import Image

from montage import photo_director
from montage.engine import _overlay_layout_for_render


def jpg(color: str = 'red') -> bytes:
    output = io.BytesIO()
    Image.new('RGB', (240, 160), color).save(output, format='JPEG')
    return output.getvalue()


class PhotoDirectorTests(unittest.TestCase):
    def test_returns_editable_normal_and_mirrored_layout(self):
        response = {'inserts': [
            {'photo_index': 0, 'start': 1.3, 'end': 3.1,
             'normal': {'x': 0.75, 'y': .30, 'size': 300},
             'mirrored': {'x': .25, 'y': .32, 'size': 320},
             'transition': {'in': {'type': 'pop', 'duration': .25},
                            'out': {'type': 'fade', 'duration': .2}},
             'reason': 'Речь об интерьере'}]}
        with mock.patch.object(photo_director.opencode_client, 'ask_json', return_value=response) as model:
            result = photo_director.plan_photo_inserts(
                [('salon.jpg', jpg())], [jpg('blue')],
                '[{"start": 1.2, "end": 3.2, "text": "Мы открыли новый салон"}]',
                '', 12, 1080, 1920)
        self.assertEqual(result['model'], 'openrouter/openai/gpt-6-luna')
        self.assertEqual(len(result['inserts']), 1)
        self.assertLess(result['inserts'][0]['mirrored']['x'], result['inserts'][0]['normal']['x'])
        self.assertEqual(result['inserts'][0]['transition']['in']['type'], 'pop')
        args, kwargs = model.call_args
        self.assertEqual(len(kwargs['attachments']), 3)  # photo, normal frame, mirrored frame
        self.assertIn('открыли новый салон', args[0])

    def test_bad_ai_indices_and_overlaps_are_rejected(self):
        raw = {'inserts': [
            {'photo_index': 0, 'start': 1.0, 'end': 2.3, 'normal': {'x': .5, 'y': .5, 'size': 300},
             'mirrored': {'x': .5, 'y': .5, 'size': 300}},
            {'photo_index': 0, 'start': 1.2, 'end': 2.2, 'normal': {'x': .5, 'y': .5, 'size': 300},
             'mirrored': {'x': .5, 'y': .5, 'size': 300}},
            {'photo_index': 8, 'start': 4.0, 'end': 5.0, 'normal': {'x': .5, 'y': .5, 'size': 300},
             'mirrored': {'x': .5, 'y': .5, 'size': 300}},
        ]}
        with self.assertRaisesRegex(ValueError, 'неизвестную фотографию'):
            photo_director._validate(raw, [(240,160)], 12, 1080, 1920)

    def test_geometry_stays_inside_frame_and_subtitles(self):
        item = photo_director._layout({'x': .99, 'y': .77, 'size': 800}, (240,160), 720,1280)
        self.assertLess(item['x'], 1)
        self.assertLess(item['y'], .78)
        self.assertLessEqual(item['size'], 720*.72)

    def test_invalid_coordinates_are_rejected(self):
        with self.assertRaisesRegex(ValueError, 'Координаты'):
            photo_director._layout({'x': 1.2, 'y': .5, 'size': 300}, (240,160), 720,1280)

    def test_renderer_selects_independent_mirror_geometry_without_flipping_image(self):
        overlay = {
            'kind': 'image', 'x': .72, 'y': .30, 'size': 300,
            'mirror_layout': {'x': .27, 'y': .34, 'size': 340},
        }
        self.assertIs(_overlay_layout_for_render(overlay, False), overlay)
        self.assertIs(_overlay_layout_for_render(overlay, True), overlay['mirror_layout'])
        self.assertEqual(overlay['x'], .72)  # selection does not mutate either geometry
        self.assertEqual(overlay['mirror_layout']['x'], .27)

    def test_srt_timecodes(self):
        segs = photo_director._srt_segments(
            '1\n00:00:01,100 --> 00:00:03,500\nТретий салон\n\n'
            '2\n00:00:04.000 --> 00:00:05.100\nНовая модель\n')
        self.assertEqual(len(segs), 2)
        self.assertAlmostEqual(segs[0]['start'], 1.1)
        self.assertEqual(segs[1]['text'], 'Новая модель')

    def test_photo_plan_rejects_unused_photos(self):
        partial_response = {'inserts': [
            {'photo_index': index, 'start': 1 + index * 1.5, 'end': 2 + index * 1.5,
             'normal': {'x': .5, 'y': .35, 'size': 300},
             'mirrored': {'x': .5, 'y': .35, 'size': 300}}
            for index in range(3)
        ]}
        photos = [(f'photo-{index}.jpg', jpg()) for index in range(6)]
        with mock.patch.object(
            photo_director.opencode_client, 'ask_json', return_value=partial_response
        ):
            with self.assertRaisesRegex(ValueError, 'пропустила фотографии № 4, № 5, № 6'):
                photo_director.plan_photo_inserts(
                    photos, [jpg()],
                    '[]', '1\n00:00:01,000 --> 00:00:02,000\nПривет', 15, 1080, 1920)

    def test_photo_plan_accepts_all_six_photos(self):
        complete_response = {'inserts': [
            {'photo_index': index, 'start': 1 + index * 1.5, 'end': 2 + index * 1.5,
             'normal': {'x': .5, 'y': .35, 'size': 300},
             'mirrored': {'x': .5, 'y': .35, 'size': 300}}
            for index in range(6)
        ]}
        photos = [(f'photo-{index}.jpg', jpg()) for index in range(6)]
        with mock.patch.object(
            photo_director.opencode_client, 'ask_json', return_value=complete_response
        ) as model:
            result = photo_director.plan_photo_inserts(
                photos, [jpg()],
                '[]', '1\n00:00:01,000 --> 00:00:02,000\nПривет', 15, 1080,1920)
        self.assertEqual(
            {item['photo_index'] for item in result['inserts']},
            set(range(6)),
        )
        self.assertIn('ОБЯЗАТЕЛЬНО используй каждую приложенную фотографию', model.call_args.args[0])

    def test_trimmed_timeline_maps_transcript_and_splits_insert_at_removed_pause(self):
        response = {'inserts': [
            {'photo_index': 0, 'start': 1.5, 'end': 2.5,
             'normal': {'x': .7, 'y': .3, 'size': 300},
             'mirrored': {'x': .3, 'y': .3, 'size': 300},
             'transition': {'in': {'type': 'fade', 'duration': .2},
                            'out': {'type': 'fade', 'duration': .2}},
             'reason': 'Речь о фото'}]}
        timeline = [
            {'source_start': 0, 'source_end': 2, 'timeline_start': 0, 'timeline_end': 2},
            {'source_start': 5, 'source_end': 10, 'timeline_start': 2, 'timeline_end': 7},
        ]
        with mock.patch.object(photo_director.opencode_client, 'ask_json', return_value=response) as model:
            result = photo_director.plan_photo_inserts(
                [('photo.jpg', jpg())], [jpg()],
                '[{"start":1.5,"end":5.5,"text":"Речь о фото"}]',
                '', 10, 1080, 1920, timeline_segments=timeline)

        self.assertEqual([(item['start'], item['end']) for item in result['inserts']],
                         [(1.5, 2.0), (5.0, 5.5)])
        self.assertEqual(result['inserts'][0]['transition']['in']['type'], 'fade')
        self.assertEqual(result['inserts'][0]['transition']['out']['type'], 'none')
        self.assertEqual(result['inserts'][1]['transition']['in']['type'], 'none')
        self.assertEqual(result['inserts'][1]['transition']['out']['type'], 'fade')
        prompt = model.call_args.args[0]
        self.assertIn('таймлайну после удаления пауз', prompt)
        self.assertIn('"start": 2.0', prompt)
        self.assertIn('продолжительность 7.00 c', prompt)


if __name__ == '__main__':
    unittest.main()
