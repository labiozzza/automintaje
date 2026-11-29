"""Shared camera-tracking feature names and point aggregation."""

from __future__ import annotations

import json
import math
from typing import Any, Optional


CAMERA_TRACKING_FEATURES = ("eyes", "nose", "mouth")
DEFAULT_CAMERA_TRACKING_FEATURES = ("eyes",)
CAMERA_TRACKING_FEATURE_LABELS = {
    "eyes": "Глаза",
    "nose": "Нос",
    "mouth": "Рот (губы)",
}


def normalize_camera_tracking_features(
    raw: Any,
    *,
    allow_empty: bool = False,
) -> list[str]:
    """Normalize a JSON array, sequence, or comma-separated feature list."""
    if raw is None or raw == "":
        return list(DEFAULT_CAMERA_TRACKING_FEATURES)

    if isinstance(raw, str):
        text = raw.strip()
        if not text:
            return list(DEFAULT_CAMERA_TRACKING_FEATURES)
        if text.startswith("["):
            try:
                values = json.loads(text)
            except json.JSONDecodeError as exc:
                raise ValueError("camera_tracking_features должен быть JSON-массивом") from exc
        else:
            values = text.split(",")
    elif isinstance(raw, (list, tuple)):
        values = list(raw)
    else:
        raise ValueError("camera_tracking_features должен быть списком")

    if not isinstance(values, list):
        raise ValueError("camera_tracking_features должен быть JSON-массивом")

    normalized = []
    for value in values:
        if not isinstance(value, str):
            raise ValueError("Каждый элемент camera_tracking_features должен быть строкой")
        feature = value.strip().lower()
        if feature not in CAMERA_TRACKING_FEATURES:
            raise ValueError(f"Неизвестная точка отслеживания камеры: {value!r}")
        if feature not in normalized:
            normalized.append(feature)

    if not normalized and not allow_empty:
        raise ValueError("Выберите хотя бы одну точку: глаза, нос или рот")
    return normalized


def combine_feature_centers(
    feature_points: dict[str, dict[str, float]],
    selected_features: list[str],
) -> Optional[dict[str, float]]:
    """Return the equally-weighted center of the selected facial features."""
    points = []
    for feature in selected_features:
        point = feature_points.get(feature)
        if not isinstance(point, dict):
            continue
        try:
            x = float(point["x"])
            y = float(point["y"])
        except (KeyError, TypeError, ValueError):
            continue
        if math.isfinite(x) and math.isfinite(y):
            points.append((x, y))
    if not points:
        return None
    return {
        "x": sum(point[0] for point in points) / len(points),
        "y": sum(point[1] for point in points) / len(points),
    }
