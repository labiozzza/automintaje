"""Transcript-context and LLM response tests for graphic insert drafts."""
from __future__ import annotations

import unittest
from unittest import mock

from montage import graphic_director
from montage import opencode_client


class GraphicDirectorTests(unittest.TestCase):
    def test_srt_parser_and_context_window_use_timecoded_nearby_speech(self):
        segments = graphic_director.parse_srt(
            "1\n00:00:01,000 --> 00:00:02,000\nРаньше обсуждали это.\n\n"
            "2\n00:00:18,000 --> 00:00:20,000\nПродажи выросли с 12 до 19 процентов.\n\n"
            "3\n00:00:50,000 --> 00:00:51,000\nДругая тема."
        )
        context = graphic_director.select_context(segments, 20)
        self.assertEqual(len(context), 1)
        self.assertIn("Продажи выросли", context[0]["text"])
        self.assertEqual(context[0]["start"], 18)

    def test_chart_suggestion_uses_default_model_and_returns_evidence(self):
        response = {
            "status": "ready",
            "title": "Рост продаж",
            "labels": ["Было", "Стало"],
            "values": [12, 19],
            "unit": "%",
            "quote": "Продажи выросли с 12 до 19 процентов.",
        }
        with mock.patch.object(opencode_client, "ask_json", return_value=response) as ask:
            result = graphic_director.suggest_graphic(
                "bar-chart", 20,
                segments=[{"start": 18, "end": 20, "text": "Продажи выросли с 12 до 19 процентов."}],
            )
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["data"]["values"], [12.0, 19.0])
        self.assertEqual(result["model"], "openai/gpt-6-luna")
        self.assertEqual(result["source_quote"], response["quote"])
        self.assertEqual(ask.call_args.kwargs["model"], "openai/gpt-6-luna")
        self.assertIn("Не вычисляй", ask.call_args.args[0])

    def test_no_nearby_transcript_does_not_call_model(self):
        with mock.patch.object(opencode_client, "ask_json") as ask:
            result = graphic_director.suggest_graphic(
                "line-chart", 100,
                segments=[{"start": 1, "end": 2, "text": "Далёкая реплика."}],
            )
        ask.assert_not_called()
        self.assertEqual(result["status"], "insufficient_data")
        self.assertIn("нет фрагмента", result["message"])

    def test_chart_rejects_non_numeric_ai_values_without_leaking_them_into_draft(self):
        invalid = {
            "status": "ready",
            "title": "Показатели",
            "labels": ["Первый", "Второй"],
            "values": [4, "не число"],
            "quote": "Показатели: 4 и 7.",
        }
        with mock.patch.object(opencode_client, "ask_json", return_value=invalid):
            result = graphic_director.suggest_graphic(
                "bar-chart", 10,
                segments=[{"start": 9, "end": 11, "text": "Показатели: 4 и 7."}],
            )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["data"]["values"], [])

    def test_insufficient_data_is_preserved_without_fabricated_values(self):
        response = {
            "status": "insufficient_data",
            "title": "",
            "labels": [],
            "values": [],
            "quote": "",
            "message": "В речи нет числовых данных.",
        }
        with mock.patch.object(opencode_client, "ask_json", return_value=response):
            result = graphic_director.suggest_graphic(
                "donut-chart", 10,
                segments=[{"start": 9, "end": 11, "text": "Сегодня поговорим о нашей команде."}],
            )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["data"]["values"], [])
        self.assertIn("нет числовых данных", result["message"])

    def test_ai_numbers_must_be_present_in_the_cited_transcript_quote(self):
        response = {
            "status": "ready",
            "title": "Рост",
            "labels": ["Было", "Стало"],
            "values": [12, 99],
            "quote": "Продажи выросли с 12 до 19 процентов.",
        }
        with mock.patch.object(opencode_client, "ask_json", return_value=response):
            result = graphic_director.suggest_graphic(
                "bar-chart", 10,
                segments=[{"start": 9, "end": 11, "text": response["quote"]}],
            )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["data"]["values"], [])
        self.assertIn("не подтверждаются", result["message"])

    def test_explicit_decimal_comma_values_are_supported(self):
        quote = "Доля выросла с 12,5% до 20%."
        response = {
            "status": "ready",
            "title": "Доля",
            "labels": ["Было", "Стало"],
            "values": [12.5, 20],
            "unit": "%",
            "quote": quote,
        }
        with mock.patch.object(opencode_client, "ask_json", return_value=response):
            result = graphic_director.suggest_graphic(
                "bar-chart", 10,
                segments=[{"start": 9, "end": 11, "text": quote}],
            )
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["data"]["values"], [12.5, 20.0])

    def test_quote_template_requires_a_verbatim_source_quote(self):
        response = {
            "status": "ready",
            "title": "Рост продаж",
            "quote": "Продажи стали намного лучше.",
        }
        with mock.patch.object(opencode_client, "ask_json", return_value=response):
            result = graphic_director.suggest_graphic(
                "quote", 10,
                segments=[{"start": 9, "end": 11, "text": "Продажи выросли."}],
            )
        self.assertEqual(result["status"], "insufficient_data")
        self.assertEqual(result["data"]["quote"], "")

    def test_unknown_template_and_oversized_transcript_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Неизвестный шаблон"):
            graphic_director.suggest_graphic("unknown", 1)
        with self.assertRaisesRegex(ValueError, "слишком большой"):
            graphic_director.parse_srt("x" * (graphic_director.MAX_TRANSCRIPT_CHARS + 1))


if __name__ == "__main__":
    unittest.main()
