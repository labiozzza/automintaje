"""AI photo-placement proposal. Returns ordinary, editable timeline overlay geometry.

The model receives only reduced photo/frame previews and a bounded transcript.
It never receives a filesystem tool or permission to edit project files.
"""
from __future__ import annotations

import io
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageOps, UnidentifiedImageError

from . import opencode_client
from .overlay_transitions import normalize_transition

MAX_PHOTOS = 12
MAX_FRAMES = 4
MAX_INSERTS = 20
MAX_BYTES_PER_PHOTO = 20 * 1024 * 1024
MAX_PIXELS = 50_000_000
DEFAULT_MODEL = "openrouter/openai/gpt-6-luna"


def _preview(data: bytes, target: Path, *, mirror: bool = False) -> tuple[int, int]:
    try:
        with Image.open(io.BytesIO(data)) as source:
            if source.format not in {"JPEG", "PNG", "WEBP"}:
                raise ValueError("Поддерживаются только JPEG, PNG и WebP")
            if source.width * source.height > MAX_PIXELS:
                raise ValueError("Слишком большое изображение")
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (OSError, UnidentifiedImageError, ValueError) as exc:
        raise ValueError(f"Некорректное изображение: {exc}") from exc
    dimensions = image.size
    if mirror:
        image = ImageOps.mirror(image)
    image.thumbnail((700, 700), Image.Resampling.LANCZOS)
    image.save(target, "JPEG", quality=84, optimize=True)
    return dimensions


def _srt_segments(raw: str) -> list[dict[str, Any]]:
    # Both comma- and dot-separated timestamps accepted; no invented timings.
    rx = re.compile(r"(\d\d):(\d\d):(\d\d)[,.](\d{1,3})")
    def ts(value: str) -> Optional[float]:
        m = rx.search(value)
        if not m:
            return None
        return int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4].ljust(3, "0")) / 1000
    out: list[dict[str, Any]] = []
    for block in re.split(r"\n\s*\n", raw.replace("\r", "\n")):
        lines = [x.strip() for x in block.splitlines() if x.strip()]
        for idx, line in enumerate(lines):
            if "-->" not in line:
                continue
            a, b = line.split("-->", 1)
            start, end = ts(a), ts(b)
            if start is not None and end is not None and end > start:
                out.append({"start": start, "end": end, "text": " ".join(lines[idx + 1:])[:240]})
            break
    return out


def _segments(value: Any, srt_text: str, duration: float) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        raise ValueError("Не удалось разобрать таймкоды транскрипции")
    candidates = parsed if isinstance(parsed, list) else []
    if not candidates:
        candidates = _srt_segments(srt_text)
    out = []
    for seg in candidates:
        if not isinstance(seg, dict):
            continue
        try:
            start, end = float(seg["start"]), float(seg["end"])
        except (KeyError, ValueError, TypeError):
            continue
        label = str(seg.get("text") or seg.get("word") or "").strip()
        if not all(map(math.isfinite, (start, end))) or not label or start < 0 or end <= start:
            continue
        if start >= duration:
            continue
        out.append({"start": round(start, 2), "end": round(min(duration, end), 2), "text": label[:180]})
    # Keep the entire spoken timeline represented instead of silently dropping
    # later passages from longer clips. Merge nearby word-level segments.
    if len(out) > 180:
        stride = math.ceil(len(out) / 180)
        merged = []
        for pos in range(0, len(out), stride):
            chunk = out[pos:pos + stride]
            merged.append({
                "start": chunk[0]["start"], "end": chunk[-1]["end"],
                "text": " ".join(item["text"] for item in chunk)[:180],
            })
        out = merged
    return out


def _timeline_spans(value: list[dict[str, Any]], source_duration: float) -> list[dict[str, float]]:
    if not isinstance(value, list) or not value or len(value) > 10_001:
        raise ValueError("Некорректная карта таймлайна после удаления пауз")
    spans = []
    source_cursor = 0.0
    timeline_cursor = 0.0
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("Некорректная карта таймлайна после удаления пауз")
        try:
            source_start = float(item["source_start"])
            source_end = float(item["source_end"])
            timeline_start = float(item["timeline_start"])
            timeline_end = float(item["timeline_end"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("Некорректная карта таймлайна после удаления пауз") from exc
        if not all(map(math.isfinite, (source_start, source_end, timeline_start, timeline_end))):
            raise ValueError("Некорректная карта таймлайна после удаления пауз")
        if (
            source_start < source_cursor - 0.001
            or source_start < 0
            or source_end <= source_start
            or source_end > source_duration + 0.1
            or timeline_start < timeline_cursor - 0.001
            or abs(timeline_start - timeline_cursor) > 0.05
            or timeline_end <= timeline_start
            or abs((timeline_end - timeline_start) - (source_end - source_start)) > 0.05
        ):
            raise ValueError("Некорректная карта таймлайна после удаления пауз")
        spans.append({
            "source_start": source_start,
            "source_end": source_end,
            "timeline_start": timeline_start,
            "timeline_end": timeline_end,
        })
        source_cursor = source_end
        timeline_cursor = timeline_end
    return spans


def _segments_on_timeline(
    segments: list[dict[str, Any]], spans: list[dict[str, float]]
) -> list[dict[str, Any]]:
    mapped = []
    for segment in segments:
        for span in spans:
            start = max(segment["start"], span["source_start"])
            end = min(segment["end"], span["source_end"])
            if end <= start:
                continue
            mapped.append({
                "start": round(span["timeline_start"] + start - span["source_start"], 3),
                "end": round(span["timeline_start"] + end - span["source_start"], 3),
                "text": segment["text"],
            })
    mapped.sort(key=lambda item: (item["start"], item["end"]))
    if len(mapped) > 180:
        stride = math.ceil(len(mapped) / 180)
        compacted = []
        for position in range(0, len(mapped), stride):
            chunk = mapped[position:position + stride]
            compacted.append({
                "start": chunk[0]["start"],
                "end": chunk[-1]["end"],
                "text": " ".join(item["text"] for item in chunk)[:180],
            })
        mapped = compacted
    return mapped


def _placements_to_source_timeline(
    placements: list[dict[str, Any]], spans: list[dict[str, float]]
) -> list[dict[str, Any]]:
    mapped = []
    for placement in placements:
        for span in spans:
            start = max(placement["start"], span["timeline_start"])
            end = min(placement["end"], span["timeline_end"])
            if end - start < 0.05:
                continue
            item = dict(placement)
            item["start"] = round(span["source_start"] + start - span["timeline_start"], 3)
            item["end"] = round(span["source_start"] + end - span["timeline_start"], 3)
            transition = {
                phase: dict(value)
                for phase, value in placement["transition"].items()
            }
            if start > placement["start"] + 0.001:
                transition["in"]["type"] = "none"
            if end < placement["end"] - 0.001:
                transition["out"]["type"] = "none"
            item["transition"] = transition
            mapped.append(item)
    if len(mapped) > MAX_INSERTS:
        raise ValueError(f"После удаления пауз получится больше {MAX_INSERTS} фото-вставок")
    mapped.sort(key=lambda item: (item["start"], item["end"]))
    return mapped


def _layout(value: Any, dimensions: tuple[int, int], width: int, height: int) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Нет геометрии фото-вставки")
    try:
        x = float(value["x"])
        y = float(value["y"])
        size = float(value["size"])
    except (KeyError, ValueError, TypeError) as exc:
        raise ValueError("Некорректные координаты фото") from exc
    if not all(map(math.isfinite, (x, y, size))):
        raise ValueError("Координаты должны быть конечными")
    if not 0 <= x <= 1 or not 0 <= y <= 1 or size <= 0:
        raise ValueError("Координаты должны быть в диапазоне 0–1, размер — положительным")
    # Existing overlay renderer interprets size in source pixels, longest edge.
    size = min(max(70.0, size), float(min(1200, int(width * .72))))
    photo_w, photo_h = dimensions
    scale = size / max(photo_w, photo_h)
    half_w = min(.49, photo_w * scale / width / 2)
    half_h = min(.38, photo_h * scale / height / 2)
    x = max(half_w, min(1 - half_w, x))
    # Reserve the lower 22% for subtitles and UI action buttons.
    y = max(half_h, min(.78 - half_h, y))
    return {"x": round(x, 4), "y": round(y, 4), "size": int(round(size))}


def _validate(raw: dict[str, Any], photo_dims: list[tuple[int, int]],
              duration: float, width: int, height: int) -> list[dict[str, Any]]:
    if not isinstance(raw, dict):
        raise ValueError("Ответ модели должен быть JSON-объектом")
    items = raw.get("inserts")
    if not isinstance(items, list):
        raise ValueError("Модель не вернула список inserts")
    placements = []
    if len(items) > MAX_INSERTS:
        raise ValueError(f"Слишком много вставок: максимум {MAX_INSERTS}")
    used_photo_indexes = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("Некорректная запись фото-вставки")
        try:
            index = int(item["photo_index"])
            start = float(item["start"])
            end = float(item["end"])
            if not 0 <= index < len(photo_dims):
                raise ValueError("Модель указала неизвестную фотографию")
            used_photo_indexes.add(index)
            if not all(map(math.isfinite, (start, end))) or start < 0 or end > duration + .05:
                raise ValueError("Модель вернула некорректные таймкоды")
            if not .4 <= end - start <= 6.0:
                raise ValueError("Длительность вставки должна быть от 0,4 до 6 секунд")
            normal = _layout(item["normal"], photo_dims[index], width, height)
            mirrored = _layout(item["mirrored"], photo_dims[index], width, height)
            transition = normalize_transition(item.get("transition"))
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f"Некорректная AI фото-вставка: {exc}") from exc
        placements.append({
            "photo_index": index, "start": round(start, 3), "end": round(min(duration, end), 3),
            "normal": normal, "mirrored": mirrored,
            "transition": transition,
            "reason": str(item.get("reason") or "")[:220],
        })
    missing_photo_indexes = sorted(set(range(len(photo_dims))) - used_photo_indexes)
    if missing_photo_indexes:
        photo_numbers = ", ".join(f"№ {index + 1}" for index in missing_photo_indexes)
        raise ValueError(
            f"Модель пропустила фотографии {photo_numbers}. "
            "Каждую фотографию нужно использовать минимум один раз."
        )
    placements.sort(key=lambda p: (p["start"], p["end"]))
    # Overlapping images obscure one another, and are almost never useful in reels.
    clean: list[dict[str, Any]] = []
    for item in placements:
        if clean and item["start"] < clean[-1]["end"] + .10:
            raise ValueError("Модель вернула пересекающиеся вставки")
        clean.append(item)
    return clean


def plan_photo_inserts(photos: list[tuple[str, bytes]], frames: list[bytes],
                       segments_json: str, srt_text: str, duration: float,
                       width: int, height: int, model: str = "",
                       timeline_segments: Optional[list[dict[str, Any]]] = None) -> dict[str, Any]:
    if not photos or len(photos) > MAX_PHOTOS:
        raise ValueError(f"Нужно от 1 до {MAX_PHOTOS} фотографий")
    if not frames or len(frames) > MAX_FRAMES:
        raise ValueError("Нужен хотя бы один кадр исходного видео")
    if not math.isfinite(duration) or duration <= 0 or duration > 7200:
        raise ValueError("Некорректная продолжительность видео")
    if width < 200 or height < 200 or width > 8192 or height > 8192:
        raise ValueError("Некорректное разрешение видео")
    transcript = _segments(segments_json, srt_text, duration)
    if not transcript:
        raise ValueError("Для расстановки фото нужна транскрибация с таймкодами")
    spans = _timeline_spans(timeline_segments, duration) if timeline_segments is not None else None
    if spans is not None:
        transcript = _segments_on_timeline(transcript, spans)
        if not transcript:
            raise ValueError("После удаления пауз не осталось речи для расстановки фотографий")
        duration = spans[-1]["timeline_end"]
    chosen = model.strip() or os.getenv("PHOTO_DIRECTOR_MODEL", DEFAULT_MODEL)
    with tempfile.TemporaryDirectory(prefix="ai-photo-timeline-") as temporary:
        temp = Path(temporary)
        attachments: list[Path] = []
        dims: list[tuple[int, int]] = []
        photo_info = []
        for i, (name, data) in enumerate(photos):
            if not data or len(data) > MAX_BYTES_PER_PHOTO:
                raise ValueError("Фотография пуста или превышает 20 МБ")
            image_path = temp / f"PHOTO_{i:02d}.jpg"
            dims.append(_preview(data, image_path))
            attachments.append(image_path)
            photo_info.append({"photo_index": i, "filename": Path(name).name[:100], "aspect": round(dims[-1][0]/dims[-1][1], 2)})
        for i, data in enumerate(frames):
            path = temp / f"FRAME_{i:02d}_NORMAL.jpg"
            _preview(data, path)
            attachments.append(path)
            flipped = temp / f"FRAME_{i:02d}_MIRRORED.jpg"
            _preview(data, flipped, mirror=True)
            attachments.append(flipped)
        prompt = (
            "Ты режиссёр фото-вставок в вертикальных разговорных видео. "
            "Проанализируй САМУ визуальную композицию прикреплённых файлов и смысл речи. "
            "Сначала приложены фотографии PHOTO_00.., после них кадры FRAME_00_NORMAL, FRAME_00_MIRRORED и т.д. "
            "ОБЯЗАТЕЛЬНО используй каждую приложенную фотографию минимум в одной вставке. "
            "Если точного совпадения с речью нет, выбери наиболее близкий по смыслу момент; "
            "не пропускай и не отбрасывай фотографии. "
            "Обычная и зеркальная композиции должны рассчитываться независимо: не зеркаль само фото, "
            "а располагай оригинальную фотографию относительно говорящего. "
            "Не закрывай лицо, руки при существенных жестах и нижние 22% кадра (субтитры). "
            "Размещай вставки в момент соответствующих слов, обычно на 1–3 секунды, без наложения во времени. "
            + ("Время транскрипта и длительность уже относятся к таймлайну после удаления пауз. "
               "Не ставь фото на удалённые интервалы. " if spans is not None else "")
            + "Подбирай вход и выход по смыслу/ритму: спокойное объяснение — fade или zoom-in, "
            "эмоциональный акцент — pop, новый тезис — slide-left/slide-right/slide-up, "
            "bounce используй редко и только для сильного акцента. Не повторяй один эффект во всех вставках "
            "и не назначай разные эффекты автоматически каждой фотографии. "
            "Выбирай только зарегистрированные пресеты, никогда не выдавай код/формулы. Длительность каждого "
            "эффекта 0.15–0.8 секунды, обычно 0.35; сервер ограничит эффекты для короткой вставки. "
            "Модель НЕ генерирует код или изображения. "
            "Выдай ТОЛЬКО JSON объект вида "
            "{\"inserts\":[{\"photo_index\":0,\"start\":1.2,\"end\":3.5,"
            "\"normal\":{\"x\":0.70,\"y\":0.30,\"size\":350},"
            "\"mirrored\":{\"x\":0.27,\"y\":0.32,\"size\":360},"
            "\"transition\":{\"in\":{\"type\":\"fade\",\"duration\":0.35},"
            "\"out\":{\"type\":\"fade\",\"duration\":0.2}},"
            "\"reason\":\"почему по смыслу\"}]}. "
            "Для in разрешены none, fade, pop, slide-left, slide-right, slide-up, zoom-in, bounce; "
            "для out — none, fade, zoom-out, slide-down. "
            "x,y — центр фото в долях ширины/высоты, size — длина большей стороны фото в пикселях исходного видео. "
            f"Размер видео {width}x{height}, продолжительность {duration:.2f} c. "
            f"Фотографии: {json.dumps(photo_info, ensure_ascii=False)}. "
            f"Транскрипт: {json.dumps(transcript, ensure_ascii=False)}"
        )
        response = opencode_client.ask_json(prompt, model=chosen, attachments=attachments, retries=0)
        inserts = _validate(response, dims, duration, width, height)
        if spans is not None:
            inserts = _placements_to_source_timeline(inserts, spans)
        return {"model": chosen, "inserts": inserts}
