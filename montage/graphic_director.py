"""Transcript-grounded drafts for editable title and chart overlays."""
from __future__ import annotations

import json
import math
import os
import re
from typing import Any, Optional

from . import opencode_client


DEFAULT_MODEL = "openai/gpt-6-luna"
MAX_TRANSCRIPT_CHARS = 60_000
MAX_CONTEXT_CHARS = 12_000
CONTEXT_BEFORE_SECONDS = 15.0
CONTEXT_AFTER_SECONDS = 15.0
ALLOWED_TEMPLATES = {
    "headline",
    "lower-third",
    "quote",
    "bar-chart",
    "line-chart",
    "donut-chart",
}
CHART_TEMPLATES = {"bar-chart", "line-chart", "donut-chart"}
_TIMECODE = re.compile(
    r"(?P<start>\d{2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*"
    r"(?P<end>\d{2}:\d{2}:\d{2}[,.]\d{3})"
)
_NUMBER_LITERAL = re.compile(
    r"(?<![\w])[-+]?(?:\d{1,3}(?:[ \u00a0]\d{3})+|\d+)(?:[,.]\d+)?%?(?![\w])",
    re.UNICODE,
)


def _seconds(value: str) -> float:
    hours, minutes, remainder = value.replace(",", ".").split(":")
    return int(hours) * 3600 + int(minutes) * 60 + float(remainder)


def parse_srt(srt_text: str) -> list[dict[str, Any]]:
    """Parse a bounded SRT excerpt into transcript segments."""
    if not isinstance(srt_text, str) or len(srt_text) > MAX_TRANSCRIPT_CHARS:
        raise ValueError("Текст транскрибации слишком большой")
    blocks = re.split(r"\r?\n\s*\r?\n", srt_text.strip())
    segments = []
    for block in blocks:
        lines = block.splitlines()
        time_index = next((i for i, line in enumerate(lines) if _TIMECODE.search(line)), -1)
        if time_index < 0:
            continue
        match = _TIMECODE.search(lines[time_index])
        if not match:
            continue
        start, end = _seconds(match.group("start")), _seconds(match.group("end"))
        text = " ".join(line.strip() for line in lines[time_index + 1:] if line.strip())
        if math.isfinite(start) and math.isfinite(end) and end > start and text:
            segments.append({"start": start, "end": end, "text": text[:1000]})
    return segments


def normalize_segments(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    result = []
    for item in raw[:20_000]:
        if not isinstance(item, dict):
            continue
        try:
            start = float(item.get("start"))
            end = float(item.get("end"))
        except (TypeError, ValueError):
            continue
        text = str(item.get("text") or "").strip()
        if math.isfinite(start) and math.isfinite(end) and start >= 0 and end > start and text:
            result.append({"start": start, "end": end, "text": text[:1000]})
    return result


def select_context(
    segments: list[dict[str, Any]], at: float,
    before: float = CONTEXT_BEFORE_SECONDS,
    after: float = CONTEXT_AFTER_SECONDS,
) -> list[dict[str, Any]]:
    start, end = max(0.0, at - before), at + after
    selected = [s for s in segments if s["end"] >= start and s["start"] <= end]
    selected.sort(key=lambda s: (s["start"], s["end"]))
    return selected


def _prompt(template_id: str, at: float, context: list[dict[str, Any]]) -> str:
    transcript = "\n".join(
        f"[{segment['start']:.2f}-{segment['end']:.2f}] {segment['text']}"
        for segment in context
    )[:MAX_CONTEXT_CHARS]
    chart_instructions = (
        "Извлеки только явно произнесённые числовые значения и соответствующие подписи. "
        "Не вычисляй, не округляй и не придумывай значения. Если чисел или сопоставимых "
        "категорий недостаточно, верни status='insufficient_data'. Поле quote должно быть "
        "дословным фрагментом транскрипта и содержать все числовые значения графика."
        if template_id in CHART_TEMPLATES else
        "Сформулируй короткий заголовок только по этой речи. Для шаблона quote используй "
        "дословную фразу из транскрипта. Не придумывай имена, должности или факты."
    )
    return (
        "Заполни черновик графического элемента для видеомонтажа. "
        f"Выбранный шаблон: {template_id}. Позиция вставки: {at:.2f} сек. "
        f"{chart_instructions}\n"
        "Транскрипт ниже — единственный источник фактов. Верни только JSON объект с полями "
        '{"status":"ready","title":"","subtitle":"","labels":[],"values":[],"unit":"","quote":"","message":""}. '
        "status должен быть ready или insufficient_data. "
        "Для готового графика нужно 2–8 подписей и столько же конечных чисел. "
        "Для заголовка достаточно короткого title. Не возвращай HTML, CSS или код.\n"
        f"Фрагмент транскрипта:\n{transcript}"
    )


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    try:
        number = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or abs(number) > 1_000_000_000_000:
        return None
    return number


def _clean_text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _numeric_literals(text: str) -> set[float]:
    result: set[float] = set()
    for match in _NUMBER_LITERAL.finditer(text):
        number_text = match.group(0).rstrip("%").replace(" ", "").replace("\u00a0", "")
        try:
            value = float(number_text.replace(",", "."))
        except ValueError:
            continue
        if math.isfinite(value):
            result.add(value)
        # A three-digit separator is ambiguous across locales. Keep both
        # literal interpretations; the source quote remains visible to users.
        if re.fullmatch(r"[-+]?\d{1,3}[,.]\d{3}", number_text):
            try:
                grouped = float(number_text.replace(",", "").replace(".", ""))
                if math.isfinite(grouped):
                    result.add(grouped)
            except ValueError:
                pass
    return result


def _is_source_quote(quote: str, transcript: str) -> bool:
    def canonical(value: str) -> str:
        normalized = "".join(
            char if char.isalnum() or char.isspace() else " "
            for char in value.casefold()
        )
        return " ".join(normalized.split())

    normalized_quote = canonical(quote)
    normalized_transcript = canonical(transcript)
    return bool(normalized_quote and normalized_quote in normalized_transcript)


def _context_excerpt(context: list[dict[str, Any]], limit: int = 400) -> str:
    text = " ".join(_clean_text(segment.get("text"), 1000) for segment in context)
    return text[:limit].rstrip()


def _insufficient_response(
    template_id: str,
    message: str,
    source_quote: str = "",
) -> dict[str, Any]:
    return {
        "status": "insufficient_data",
        "template_id": template_id,
        "data": {
            "title": "",
            "subtitle": "",
            "quote": "",
            "labels": [],
            "values": [],
            "unit": "",
        },
        "source_quote": source_quote,
        "message": message,
    }


def _normalize_response(
    template_id: str,
    raw: dict[str, Any],
    context: list[dict[str, Any]],
) -> dict[str, Any]:
    status = str(raw.get("status") or "ready").strip().lower()
    if status not in {"ready", "insufficient_data"}:
        raise ValueError("Модель вернула неизвестный статус графики")
    transcript = " ".join(_clean_text(segment.get("text"), 1000) for segment in context)
    data = {
        "title": _clean_text(raw.get("title"), 120),
        "subtitle": _clean_text(raw.get("subtitle"), 180),
        "quote": _clean_text(raw.get("quote"), 400),
        "labels": [],
        "values": [],
        "unit": _clean_text(raw.get("unit"), 24),
    }
    message = _clean_text(raw.get("message"), 240)
    quote = data["quote"]
    if status == "insufficient_data":
        return _insufficient_response(
            template_id,
            message or "В этом фрагменте недостаточно данных для заполнения.",
            _context_excerpt(context),
        )

    if template_id in CHART_TEMPLATES:
        labels = raw.get("labels")
        values = raw.get("values")
        if not isinstance(labels, list) or not isinstance(values, list):
            raise ValueError("Модель вернула некорректные данные графика")
        if not 2 <= len(labels) <= 8 or len(values) != len(labels):
            return _insufficient_response(
                template_id,
                "Не удалось подтвердить числовые данные. График оставлен пустым.",
                _context_excerpt(context),
            )
        parsed_values = [_number(value) for value in values]
        clean_labels = [_clean_text(label, 48) for label in labels]
        if any(value is None for value in parsed_values) or any(not label for label in clean_labels):
            return _insufficient_response(
                template_id,
                "Подписи или числовые данные не удалось проверить. График оставлен пустым.",
                _context_excerpt(context),
            )
        if template_id == "donut-chart" and (
            any(value < 0 for value in parsed_values) or sum(parsed_values) <= 0
        ):
            return _insufficient_response(
                template_id,
                "Для кольцевого графика нужны подтверждённые положительные значения.",
                _context_excerpt(context),
            )
        data["labels"] = clean_labels
        data["values"] = parsed_values
        if not _is_source_quote(quote, transcript):
            return _insufficient_response(
                template_id,
                "Не удалось подтвердить источник чисел. График оставлен пустым.",
                _context_excerpt(context),
            )
        evidence_numbers = _numeric_literals(quote)
        proposed_text = " ".join(
            [data["title"], data["subtitle"], data["unit"], *data["labels"]]
        )
        proposed_numbers = _numeric_literals(proposed_text)
        if any(value not in evidence_numbers for value in parsed_values) or any(
            value not in evidence_numbers for value in proposed_numbers
        ):
            return _insufficient_response(
                template_id,
                "Числа графика не подтверждаются цитатой из транскрибации. График оставлен пустым.",
                _context_excerpt(context),
            )
    else:
        if template_id == "quote":
            if not _is_source_quote(quote, transcript):
                return _insufficient_response(
                    template_id,
                    "Не удалось подтвердить дословную цитату. Заполните её вручную.",
                    _context_excerpt(context),
                )
            if not data["title"]:
                data["title"] = quote
        if any(
            value not in _numeric_literals(transcript)
            for value in _numeric_literals(" ".join((data["title"], data["subtitle"], data["quote"])))
        ):
            return _insufficient_response(
                template_id,
                "Числа в заголовке не подтверждаются транскрибацией. Черновик оставлен пустым.",
                _context_excerpt(context),
            )

    return {
        "status": "ready",
        "template_id": template_id,
        "data": data,
        "source_quote": quote if _is_source_quote(quote, transcript) else _context_excerpt(context),
        "message": "",
    }


def suggest_graphic(
    template_id: str,
    at: float,
    *,
    segments: Any = None,
    srt_text: str = "",
    model: str = "",
) -> dict[str, Any]:
    template_id = str(template_id or "").strip()
    if template_id not in ALLOWED_TEMPLATES:
        raise ValueError("Неизвестный шаблон графики")
    try:
        at = float(at)
    except (TypeError, ValueError):
        raise ValueError("Некорректная позиция вставки")
    if not math.isfinite(at) or at < 0 or at > 86400:
        raise ValueError("Позиция вставки должна быть от 0 до 24 часов")

    transcript_segments = normalize_segments(segments)
    if not transcript_segments and srt_text:
        transcript_segments = parse_srt(srt_text)
    context = select_context(transcript_segments, at)
    if not context:
        return {
            "status": "insufficient_data",
            "template_id": template_id,
            "data": {"title": "", "subtitle": "", "labels": [], "values": [], "unit": ""},
            "source": {"start": max(0.0, at - CONTEXT_BEFORE_SECONDS), "end": at + CONTEXT_AFTER_SECONDS},
            "source_quote": "",
            "message": "Рядом с точкой вставки нет фрагмента транскрибации.",
        }

    chosen_model = (
        str(model or "").strip()
        or os.getenv("BIGPICKLE_MODEL", DEFAULT_MODEL).strip()
        or DEFAULT_MODEL
    )
    raw = opencode_client.ask_json(
        _prompt(template_id, at, context),
        model=chosen_model,
        timeout=90,
        retries=1,
    )
    if not isinstance(raw, dict):
        raise ValueError("Модель вернула ответ неверного формата")
    normalized = _normalize_response(template_id, raw, context)
    normalized.update({
        "model": chosen_model,
        "source": {
            "start": round(min(s["start"] for s in context), 3),
            "end": round(max(s["end"] for s in context), 3),
        },
    })
    return normalized


def prompt_for_test(template_id: str, at: float, context: list[dict[str, Any]]) -> str:
    """Expose prompt construction for focused unit tests."""
    return _prompt(template_id, at, context)
