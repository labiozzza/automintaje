"""Whitelisted photo-overlay transition presets and deterministic timing math."""
from __future__ import annotations

import math
from typing import Any

DEFAULT_DURATION = 0.35
MIN_DURATION = 0.15
MAX_DURATION = 0.8

ENTRY_PRESETS = (
    "none", "fade", "pop", "slide-left", "slide-right", "slide-up",
    "zoom-in", "bounce",
)
EXIT_PRESETS = ("none", "fade", "zoom-out", "slide-down")


def _phase(value: Any, allowed: tuple[str, ...], label: str) -> dict[str, Any]:
    if value is None:
        value = {"type": "none"}
    if not isinstance(value, dict):
        raise ValueError(f"Анимация {label} должна быть объектом")
    effect = str(value.get("type") or "none")
    if effect not in allowed:
        raise ValueError(f"Неизвестная анимация {label}: {effect}")
    try:
        duration = float(value.get("duration", DEFAULT_DURATION))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Длительность анимации {label} должна быть числом") from exc
    if not math.isfinite(duration) or not MIN_DURATION <= duration <= MAX_DURATION:
        raise ValueError(
            f"Длительность анимации {label} должна быть от {MIN_DURATION:.2f} до {MAX_DURATION:.2f} сек"
        )
    return {"type": effect, "duration": round(duration, 3)}


def normalize_transition(value: Any) -> dict[str, dict[str, Any]]:
    """Validate an API/model transition. Missing legacy transitions are neutral."""
    if value is None:
        return {
            "in": {"type": "none", "duration": DEFAULT_DURATION},
            "out": {"type": "none", "duration": DEFAULT_DURATION},
        }
    if not isinstance(value, dict):
        raise ValueError("transition должен быть объектом")
    return {
        "in": _phase(value.get("in"), ENTRY_PRESETS, "появления"),
        "out": _phase(value.get("out"), EXIT_PRESETS, "исчезновения"),
    }


def _clamp01(value: float) -> float:
    if value <= 1e-12:
        return 0.0
    if value >= 1.0 - 1e-12:
        return 1.0
    return min(1.0, max(0.0, value))


def _ease_out_cubic(value: float) -> float:
    return 1.0 - (1.0 - value) ** 3


def _ease_out_back(value: float) -> float:
    c1 = 1.70158
    c3 = c1 + 1.0
    return 1.0 + c3 * (value - 1.0) ** 3 + c1 * (value - 1.0) ** 2


def _bounce_scale(value: float) -> float:
    # Deterministic spring-like keyframes. The small overshoot is intentional.
    points = ((0.0, 0.42), (0.58, 1.08), (0.78, 0.94), (0.91, 1.025), (1.0, 1.0))
    for (a_t, a_v), (b_t, b_v) in zip(points, points[1:]):
        if value <= b_t:
            ratio = (value - a_t) / (b_t - a_t)
            return a_v + (b_v - a_v) * ratio
    return 1.0


def _entry(effect: str, progress: float) -> tuple[float, float, float, float]:
    p = _clamp01(progress)
    if effect == "none":
        return 1.0, 1.0, 0.0, 0.0
    if effect == "fade":
        return p, 1.0, 0.0, 0.0
    if effect == "pop":
        return 1.0, 0.55 + 0.45 * _ease_out_back(p), 0.0, 0.0
    if effect == "slide-left":
        return 1.0, 1.0, -1.1 * (1.0 - _ease_out_cubic(p)), 0.0
    if effect == "slide-right":
        return 1.0, 1.0, 1.1 * (1.0 - _ease_out_cubic(p)), 0.0
    if effect == "slide-up":
        return 1.0, 1.0, 0.0, 1.1 * (1.0 - _ease_out_cubic(p))
    if effect == "zoom-in":
        return 1.0, 0.65 + 0.35 * _ease_out_cubic(p), 0.0, 0.0
    if effect == "bounce":
        return 1.0, _bounce_scale(p), 0.0, 0.0
    return 1.0, 1.0, 0.0, 0.0


def _exit(effect: str, progress: float) -> tuple[float, float, float, float]:
    p = _clamp01(progress)
    if effect == "none":
        return 1.0, 1.0, 0.0, 0.0
    if effect == "fade":
        return 1.0 - p, 1.0, 0.0, 0.0
    if effect == "zoom-out":
        return 1.0, 1.0 - 0.35 * _ease_out_cubic(p), 0.0, 0.0
    if effect == "slide-down":
        return 1.0, 1.0, 0.0, 1.1 * _ease_out_cubic(p)
    return 1.0, 1.0, 0.0, 0.0


def transition_parameters(
    time_seconds: float,
    start: float,
    end: float,
    transition: Any = None,
) -> dict[str, float]:
    """Return opacity, scale and frame-relative offsets for one output frame.

    Entry and exit windows are each capped at half of the insertion length, so
    they cannot overlap even for very short clips. ``offset_x/y`` are fractions
    of the output frame dimensions and apply to the selected normal/mirror center.
    """
    normalized = normalize_transition(transition)
    t, start, end = float(time_seconds), float(start), float(end)
    if not all(map(math.isfinite, (t, start, end))) or end <= start:
        return {"opacity": 0.0, "scale": 1.0, "offset_x": 0.0, "offset_y": 0.0}
    length = end - start
    incoming = normalized["in"]
    outgoing = normalized["out"]
    in_duration = min(incoming["duration"], length / 2.0)
    out_duration = min(outgoing["duration"], length / 2.0)

    in_progress = 1.0 if in_duration <= 0 or t >= start + in_duration else _clamp01((t - start) / in_duration)
    out_start = end - out_duration
    out_progress = 0.0 if out_duration <= 0 or t <= out_start else _clamp01((t - out_start) / out_duration)
    in_alpha, in_scale, in_x, in_y = _entry(incoming["type"], in_progress)
    out_alpha, out_scale, out_x, out_y = _exit(outgoing["type"], out_progress)
    return {
        "opacity": _clamp01(in_alpha * out_alpha),
        "scale": max(0.05, min(2.0, in_scale * out_scale)),
        "offset_x": in_x + out_x,
        "offset_y": in_y + out_y,
    }
