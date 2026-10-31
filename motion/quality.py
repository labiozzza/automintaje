"""Structural and color validation for Motion-composited output files."""

from __future__ import annotations

from fractions import Fraction
from pathlib import Path
from typing import Any, Dict, Iterable, Optional, Tuple

import cv2
import numpy as np

from .source_snapshot import probe_video


class MotionQualityError(RuntimeError):
    pass


def validate_composite(source_path: Path, output_path: Path, duration_ms: int,
                       covered_intervals: Optional[Iterable[Tuple[int, int]]] = None) -> Dict[str, Any]:
    source = probe_video(source_path)
    output = probe_video(output_path)
    if output["width"] != source["width"] or output["height"] != source["height"]:
        raise MotionQualityError("Разрешение Motion-ролика изменилось относительно мастера")
    if bool(output["audio_present"]) != bool(source["audio_present"]):
        raise MotionQualityError("Наличие аудиодорожки Motion-ролика не совпадает с мастером")
    source_fps = Fraction(int(source["fps_num"]), int(source["fps_den"]))
    output_fps = Fraction(int(output["fps_num"]), int(output["fps_den"]))
    if source_fps <= 0 or output_fps <= 0 or abs(float(source_fps - output_fps)) > 0.02:
        raise MotionQualityError("Частота кадров Motion-ролика отличается от мастера")
    source_duration = int(source.get("duration_ms") or duration_ms)
    output_duration = int(output.get("duration_ms") or 0)
    one_frame_ms = int(round(1000.0 * float(source_fps.denominator) / float(source_fps.numerator)))
    expected_output_duration = int(duration_ms or source_duration)
    if abs(output_duration - expected_output_duration) > max(120, one_frame_ms + 80):
        raise MotionQualityError("Длительность Motion-ролика отличается от запрошенной более чем на один кадр")
    source_color = source.get("color") or {}
    output_color = output.get("color") or {}
    if source_color.get("hdr") and not output_color.get("hdr"):
        raise MotionQualityError("HDR-мастер неожиданно преобразован в SDR")
    for key in ("primaries", "transfer", "matrix", "range"):
        left, right = source_color.get(key), output_color.get(key)
        if left and right and left != right:
            raise MotionQualityError("Изменилась цветовая характеристика %s (%s → %s)" % (key, left, right))
    preservation = _verify_source_outside_graphics(source_path, output_path, expected_output_duration, covered_intervals or [])
    return {
        "source": {"duration_ms": source_duration, "fps": "%d/%d" % (source_fps.numerator, source_fps.denominator), "color": source_color},
        "output": {"duration_ms": output_duration, "fps": "%d/%d" % (output_fps.numerator, output_fps.denominator), "color": output_color},
        "source_preservation": preservation,
        "verified": True,
    }


def _verify_source_outside_graphics(source_path: Path, output_path: Path, duration_ms: int,
                                    covered_intervals: Iterable[Tuple[int, int]]) -> Dict[str, Any]:
    duration = max(1, int(duration_ms))
    intervals = [(max(0, int(start) - 250), min(duration, int(end) + 250)) for start, end in covered_intervals]
    candidates = [int(duration * fraction / 12) for fraction in range(1, 12)]
    free_times = [value for value in candidates if not any(start <= value <= end for start, end in intervals)]
    if len(free_times) < 3:
        raise MotionQualityError("Невозможно подтвердить сохранность исходного видеоряда вне motion-сцен")
    source = cv2.VideoCapture(str(source_path))
    output = cv2.VideoCapture(str(output_path))
    differences = []
    try:
        for timestamp in free_times:
            frames = []
            for capture in (source, output):
                capture.set(cv2.CAP_PROP_POS_MSEC, timestamp)
                ok, frame = capture.read()
                if not ok or frame is None:
                    raise MotionQualityError("Невозможно декодировать кадр для source-preservation проверки")
                frames.append(cv2.resize(frame, (64, 64), interpolation=cv2.INTER_AREA))
            difference = float(cv2.absdiff(frames[0], frames[1]).mean())
            differences.append({"time_ms": timestamp, "mean_absolute_difference": difference})
    finally:
        source.release()
        output.release()
    failures = [item for item in differences if item["mean_absolute_difference"] > 24.0]
    if failures:
        raise MotionQualityError("Исходное изображение изменилось вне approved Motion-сцен: %s" % failures[:3])
    return {"checked_frames": differences, "max_mean_absolute_difference": max(item["mean_absolute_difference"] for item in differences)}
