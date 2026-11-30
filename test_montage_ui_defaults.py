"""Static regression checks for the montage controls affected by defaults."""

import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parent


class MontageUiDefaultTests(unittest.TestCase):
    def test_ai_photo_controls_have_only_one_dom_instance(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        for element_id in (
            "aiPhotoModule", "aiPhotoUpload", "aiPhotoModel",
            "aiPhotoGenerateBtn", "aiPhotoList", "aiPhotoStatus",
        ):
            with self.subTest(element_id=element_id):
                self.assertEqual(html.count(f'id="{element_id}"'), 1)

    def test_gpt6_luna_is_the_additional_settings_default(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertRegex(
            html,
            r'<select id="montageAiModel"[^>]*>\s*'
            r'<option value="openai/gpt-6-luna">',
        )

    def test_silence_defaults_are_conservative_and_photo_plan_accepts_trim(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn('id="silenceThreshold" min="-120" max="0" step="1" value="-55"', html)
        self.assertIn('id="silenceMinMs" min="10" max="7200000" step="10" value="900"', html)
        self.assertIn('id="silencePreMs" min="0" max="30000" step="10" value="450"', html)
        self.assertIn('id="silencePostMs" min="0" max="30000" step="10" value="450"', html)
        script = (ROOT / "static" / "ai-photo-timeline.js").read_text(encoding="utf-8")
        self.assertNotIn("Авторасстановка недоступна вместе с удалением пауз", script)
        self.assertIn("data.append('silence_analysis_id', silenceAnalysisId)", script)
        self.assertIn("data.append('silence_cuts_json'", script)

    def test_overlay_edits_are_saved_and_restored_per_source(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn("indexedDB.open(OVERLAY_DRAFT_DB_NAME, 1)", html)
        self.assertIn("const OVERLAY_DRAFT_DB_NAME = 'automontage-overlay-drafts'", html)
        self.assertIn("function overlayDraftSourceKey()", html)
        self.assertIn("function restoreOverlayDraftForSource()", html)
        self.assertIn("void restoreOverlayDraftForSource()", html)
        self.assertIn("id=\"overlayDraftStatus\"", html)
        self.assertIn("localStorage.setItem('montageSelectedProjectId', id)", html)
        self.assertIn("localStorage.getItem('montageSelectedProjectId')", html)
        self.assertIn("scheduleOverlayDraftSave();", html)
        self.assertIn("blob:overlay.kind === 'image' ? overlay.file : null", html)
        photo_script = (ROOT / "static" / "ai-photo-timeline.js").read_text(encoding="utf-8")
        self.assertIn("scheduleOverlayDraftSave();", photo_script)

    def test_graphic_insert_folders_and_transcript_fill_are_present(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        for template_id in (
            "headline", "lower-third", "quote",
            "bar-chart", "line-chart", "donut-chart",
        ):
            with self.subTest(template_id=template_id):
                self.assertIn(f"addGraphicInsert('{template_id}')", html)
        self.assertIn("<summary>Заголовки</summary>", html)
        self.assertIn("<summary>Графики</summary>", html)
        self.assertIn("fetch('/api/montage/graphic-suggestion'", html)
        self.assertIn("graphicStatus:overlay.graphicStatus || ''", html)
        self.assertIn("template_id:overlay.template_id || ''", html)

    def test_camera_tracking_dropdown_supports_multiple_face_features(self):
        html = (ROOT / "templates" / "index.html").read_text(encoding="utf-8")
        for feature in ("eyes", "nose", "mouth"):
            with self.subTest(feature=feature):
                self.assertIn(f'data-camera-track="{feature}"', html)
        self.assertIn('<details class="camera-feature-select" id="cameraTrackingSelect">', html)
        self.assertIn('id="cameraTrackingSettings"', html)
        self.assertIn(
            "form.append('camera_tracking_features', JSON.stringify(cameraTrackingFeatures))",
            html,
        )


if __name__ == "__main__":
    unittest.main()
