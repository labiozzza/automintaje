"""Safe, deterministic templates shared by graphic validation and rendering."""
from __future__ import annotations

import html
import math
import re
from typing import Any


TEMPLATE_LABELS = {
    "headline": "Крупный заголовок",
    "lower-third": "Нижняя плашка",
    "quote": "Цитата / ключевая мысль",
    "bar-chart": "Столбчатый график",
    "line-chart": "Линейный график",
    "donut-chart": "Кольцевой график",
}
CHART_TEMPLATES = {"bar-chart", "line-chart", "donut-chart"}
DEFAULT_ACCENT = "#86E3C3"
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
SVG_WIDTH = 1000
SVG_HEIGHT = 600


def valid_template(template_id: str) -> bool:
    return template_id in TEMPLATE_LABELS


def safe_accent(value: Any) -> str:
    raw = str(value or DEFAULT_ACCENT)
    return raw if _HEX_COLOR.fullmatch(raw) else DEFAULT_ACCENT


def normalize_graphic_spec(raw: dict[str, Any]) -> dict[str, Any]:
    template_id = str(raw.get("template_id") or "")
    if not valid_template(template_id):
        raise ValueError("Неизвестный шаблон графики")
    raw_data = raw.get("data") if isinstance(raw.get("data"), dict) else {}
    title = " ".join(str(raw_data.get("title") or "").split())[:180]
    subtitle = " ".join(str(raw_data.get("subtitle") or "").split())[:180]
    unit = " ".join(str(raw_data.get("unit") or "").split())[:24]
    quote = " ".join(str(raw_data.get("quote") or "").split())[:400]
    if template_id == "quote" and not title:
        title = quote
    data: dict[str, Any] = {
        "title": title,
        "subtitle": subtitle,
        "unit": unit,
        "quote": quote,
        "labels": [],
        "values": [],
    }
    if template_id in CHART_TEMPLATES:
        labels = raw_data.get("labels", [])
        values = raw_data.get("values", [])
        if not isinstance(labels, list) or not isinstance(values, list):
            raise ValueError("Заполните подписи и числа графика")
        if len(labels) > 8 or len(values) > 8:
            raise ValueError("Для графика можно добавить не более 8 пар подписей и значений")
        clean_labels = [" ".join(str(label or "").split())[:48] for label in labels]
        parsed_values = []
        for value in values:
            if isinstance(value, bool):
                raise ValueError("Числа графика должны быть конечными числами")
            try:
                number = float(str(value).strip().replace(",", "."))
            except (TypeError, ValueError):
                raise ValueError("Числа графика должны быть конечными числами")
            if not math.isfinite(number) or abs(number) > 1_000_000_000_000:
                raise ValueError("Числа графика выходят за допустимый диапазон")
            parsed_values.append(number)
        if template_id == "donut-chart" and any(value < 0 for value in parsed_values):
            raise ValueError("Для кольцевого графика нельзя использовать отрицательные значения")
        data["labels"] = clean_labels
        data["values"] = parsed_values
    elif template_id == "quote" and not quote:
        data["quote"] = title

    style_value = raw.get("style") if isinstance(raw.get("style"), dict) else {}
    source_value = raw.get("source") if isinstance(raw.get("source"), dict) else {}
    source_start = source_value.get("start")
    source_end = source_value.get("end")
    source: dict[str, Any] = {}
    try:
        start = float(source_start)
        end = float(source_end)
        if math.isfinite(start) and math.isfinite(end) and 0 <= start <= end <= 86400:
            source = {"start": round(start, 3), "end": round(end, 3)}
    except (TypeError, ValueError):
        pass
    source_quote = " ".join(str(source_value.get("quote") or raw.get("source_quote") or "").split())[:400]
    if source_quote:
        source["quote"] = source_quote
    return {
        "template_id": template_id,
        "data": data,
        "style": {"accent": safe_accent(style_value.get("accent"))},
        "source": source,
    }


def _text(value: Any, limit: int = 180) -> str:
    return " ".join(str(value or "").split())[:limit]


def _xml(value: Any) -> str:
    return html.escape(str(value or ""), quote=True)


def _wrap(text: str, max_chars: int, max_lines: int = 3) -> list[str]:
    words = text.split()
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if current and len(candidate) > max_chars:
            lines.append(current)
            current = word
            if len(lines) >= max_lines:
                break
        else:
            current = candidate
    if current and len(lines) < max_lines:
        lines.append(current)
    if words and lines and len(" ".join(lines)) < len(text):
        lines[-1] = lines[-1].rstrip(" .") + "…"
    return lines or [""]


def _text_lines(text: str, x: int, y: int, size: int, color: str,
                weight: int = 700, max_chars: int = 24, max_lines: int = 3,
                italic: bool = False) -> str:
    lines = _wrap(text, max_chars, max_lines)
    spans = "".join(
        f'<tspan x="{x}" dy="{0 if index == 0 else size * 1.18}">{_xml(line)}</tspan>'
        for index, line in enumerate(lines)
    )
    font_style = "italic" if italic else "normal"
    return (
        f'<text x="{x}" y="{y}" fill="{color}" font-family="Inter,Arial,sans-serif" '
        f'font-size="{size}" font-weight="{weight}" font-style="{font_style}">{spans}</text>'
    )


def _number(value: Any) -> float:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return 0.0
    return result if math.isfinite(result) else 0.0


def _format_number(value: float) -> str:
    return f"{value:,.2f}".rstrip("0").rstrip(".").replace(",", " ")


def _chart_svg(template_id: str, data: dict[str, Any], accent: str) -> str:
    title = _text(data.get("title"), 120) or "График"
    subtitle = _text(data.get("subtitle"), 120)
    labels = [_text(item, 36) for item in data.get("labels", [])][:8]
    values = [_number(item) for item in data.get("values", [])][:8]
    if len(labels) != len(values) or len(values) < 2:
        return (
            f'<rect x="30" y="30" width="940" height="540" rx="28" fill="#111827" fill-opacity=".94"/>'
            f'<rect x="30" y="30" width="8" height="540" rx="4" fill="{accent}"/>'
            f'{_text_lines(title, 80, 125, 40, "#FFFFFF", max_chars=32)}'
            '<text x="80" y="210" fill="#C9D2DF" font-family="Inter,Arial,sans-serif" '
            'font-size="25">Добавьте подписи и числовые значения в настройках</text>'
        )

    unit = _text(data.get("unit"), 16)
    unit_suffix = f" {_xml(unit)}" if unit else ""
    header = (
        '<rect x="30" y="30" width="940" height="540" rx="28" fill="#111827" fill-opacity=".96"/>'
        f'<rect x="30" y="30" width="8" height="540" rx="4" fill="{accent}"/>'
        f'{_text_lines(title, 76, 93, 36, "#FFFFFF", max_chars=36, max_lines=2)}'
    )
    if subtitle:
        header += (
            f'<text x="78" y="145" fill="#AEB9C8" font-family="Inter,Arial,sans-serif" '
            f'font-size="18">{_xml(subtitle)}</text>'
        )

    if template_id == "donut-chart":
        total = sum(max(0.0, value) for value in values)
        if total <= 0:
            return header + '<text x="78" y="220" fill="#FFFFFF" font-size="24">Нет положительных значений</text>'
        circumference = 2 * math.pi * 112
        dash_offset = 0.0
        palette = [accent, "#76A9FA", "#F6BD60", "#E889B5", "#8BD17C", "#B39DDB", "#F28B82", "#69C9D0"]
        parts = []
        for index, value in enumerate(values):
            segment = max(0.0, value) / total * circumference
            parts.append(
                f'<circle cx="340" cy="350" r="112" fill="none" stroke="{palette[index % len(palette)]}" '
                f'stroke-width="54" stroke-dasharray="{segment:.2f} {circumference-segment:.2f}" '
                f'stroke-dashoffset="{-dash_offset:.2f}" transform="rotate(-90 340 350)"/>'
            )
            dash_offset += segment
        parts.append(
            '<text x="340" y="343" text-anchor="middle" fill="#FFFFFF" font-family="Inter,Arial,sans-serif" '
            f'font-size="32" font-weight="700">{_xml(_format_number(total))}</text>'
            '<text x="340" y="373" text-anchor="middle" fill="#AEB9C8" font-family="Inter,Arial,sans-serif" '
            'font-size="16">всего</text>'
        )
        legend = []
        for index, (label, value) in enumerate(zip(labels, values)):
            y = 245 + index * 42
            legend.append(
                f'<circle cx="570" cy="{y-7}" r="7" fill="{palette[index % len(palette)]}"/>'
                f'<text x="590" y="{y}" fill="#E8EDF5" font-family="Inter,Arial,sans-serif" '
                f'font-size="19">{_xml(label[:22])}</text>'
                f'<text x="905" y="{y}" text-anchor="end" fill="#FFFFFF" '
                f'font-family="Inter,Arial,sans-serif" font-size="19" font-weight="700">'
                f'{_xml(_format_number(value))}{unit_suffix}</text>'
            )
        return header + "".join(parts + legend)

    left, right, top, bottom = 130.0, 930.0, 205.0, 465.0
    low, high = min(0.0, min(values)), max(0.0, max(values))
    if high <= low:
        high = low + 1.0
    chart_height = bottom - top
    baseline = bottom - ((0.0 - low) / (high - low)) * chart_height
    chart = [
        f'<line x1="{left}" y1="{baseline:.1f}" x2="{right}" y2="{baseline:.1f}" '
        'stroke="#516071" stroke-width="2"/>'
    ]
    count = len(values)
    slot = (right - left) / count
    points = []
    for index, (label, value) in enumerate(zip(labels, values)):
        x_center = left + slot * (index + 0.5)
        y_value = bottom - ((value - low) / (high - low)) * chart_height
        if template_id == "bar-chart":
            bar_top = min(y_value, baseline)
            bar_height = max(2.0, abs(baseline - y_value))
            bar_width = min(90.0, slot * .58)
            chart.append(
                f'<rect x="{x_center-bar_width/2:.1f}" y="{bar_top:.1f}" width="{bar_width:.1f}" '
                f'height="{bar_height:.1f}" rx="10" fill="{accent}"/>'
            )
        else:
            points.append((x_center, y_value))
        chart.append(
            f'<text x="{x_center:.1f}" y="{bottom+35:.1f}" text-anchor="middle" fill="#D5DDE8" '
            f'font-family="Inter,Arial,sans-serif" font-size="16">{_xml(label[:16])}</text>'
        )
        chart.append(
            f'<text x="{x_center:.1f}" y="{max(top+20, y_value-13):.1f}" text-anchor="middle" '
            f'fill="#FFFFFF" font-family="Inter,Arial,sans-serif" font-size="15" font-weight="700">'
            f'{_xml(_format_number(value))}{unit_suffix}</text>'
        )
    if template_id == "line-chart":
        path = " ".join(
            f'{"M" if index == 0 else "L"} {x:.1f} {y:.1f}'
            for index, (x, y) in enumerate(points)
        )
        chart.append(f'<path d="{path}" fill="none" stroke="{accent}" stroke-width="7" stroke-linecap="round" stroke-linejoin="round"/>')
        for x, y in points:
            chart.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="9" fill="#111827" stroke="{accent}" stroke-width="5"/>')
    return header + "".join(chart)


def render_graphic_svg(spec: dict[str, Any], width: int = SVG_WIDTH,
                       height: int = SVG_HEIGHT) -> str:
    normalized = normalize_graphic_spec(spec)
    template_id = normalized["template_id"]
    data = normalized["data"]
    accent = normalized["style"]["accent"]
    if template_id in CHART_TEMPLATES:
        content = _chart_svg(template_id, data, accent)
    else:
        title = _text(data.get("title"), 180) or "Добавьте заголовок"
        subtitle = _text(data.get("subtitle"), 180)
        if template_id == "lower-third":
            content = (
                '<rect x="28" y="330" width="944" height="230" rx="22" fill="#101827" fill-opacity=".96"/>'
                f'<rect x="28" y="330" width="10" height="230" rx="5" fill="{accent}"/>'
                f'{_text_lines(title, 76, 420, 46, "#FFFFFF", max_chars=32, max_lines=2)}'
                + (
                    f'<text x="78" y="490" fill="#C9D2DF" font-family="Inter,Arial,sans-serif" '
                    f'font-size="25">{_xml(subtitle)}</text>' if subtitle else ""
                )
            )
        elif template_id == "quote":
            quote = _text(data.get("quote") or title, 220)
            content = (
                '<rect x="35" y="95" width="930" height="410" rx="28" fill="#101827" fill-opacity=".94"/>'
                f'<rect x="35" y="95" width="9" height="410" rx="4" fill="{accent}"/>'
                f'<text x="82" y="190" fill="{accent}" font-family="Georgia,serif" font-size="76">“</text>'
                f'{_text_lines(quote, 105, 270, 39, "#FFFFFF", max_chars=36, max_lines=4, italic=True)}'
                + (
                    f'<text x="105" y="455" fill="#AEB9C8" font-family="Inter,Arial,sans-serif" '
                    f'font-size="20">{_xml(subtitle)}</text>' if subtitle else ""
                )
            )
        else:
            content = (
                '<rect x="35" y="115" width="930" height="370" rx="28" fill="#101827" fill-opacity=".94"/>'
                f'<rect x="35" y="115" width="9" height="370" rx="4" fill="{accent}"/>'
                f'{_text_lines(title, 90, 260, 60, "#FFFFFF", max_chars=26, max_lines=3)}'
                + (
                    f'<text x="92" y="415" fill="#AEB9C8" font-family="Inter,Arial,sans-serif" '
                    f'font-size="24">{_xml(subtitle)}</text>' if subtitle else ""
                )
            )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{int(width)}" height="{int(height)}" '
        f'viewBox="0 0 {int(width)} {int(height)}" role="img">'
        f'<g id="graphic-content">{content}</g></svg>'
    )


def write_hyperframes_project(spec: dict[str, Any], project_dir: Any,
                              duration: float, fps: str) -> None:
    from pathlib import Path

    project_path = Path(project_dir)
    project_path.mkdir(parents=True, exist_ok=True)
    svg = render_graphic_svg(spec)
    safe_duration = max(0.05, float(duration))
    tween_duration = min(0.42, max(0.04, safe_duration * 0.75))
    document = f"""<!doctype html>
<html lang="ru">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <style>
    html,body {{ margin:0; width:100%; height:100%; overflow:hidden; background:transparent; }}
    #root {{ position:absolute; inset:0; background:transparent; }}
    .clip {{ position:absolute; inset:0; width:100%; height:100%; }}
    #graphic-content {{ position:absolute; inset:0; transform-origin:center; }}
    svg {{ display:block; width:100%; height:100%; overflow:visible; }}
  </style>
</head>
<body>
  <div id="root" data-composition-id="main" data-start="0" data-duration="{safe_duration:.4f}"
       data-width="{SVG_WIDTH}" data-height="{SVG_HEIGHT}" data-fps="{html.escape(str(fps), quote=True)}">
    <div id="graphic-clip" class="clip" data-start="0" data-duration="{safe_duration:.4f}"
         data-track-index="0" data-track-kind="graphics">{svg}</div>
  </div>
  <script>
    const tl = gsap.timeline({{paused:true}});
    tl.fromTo("#graphic-content", {{opacity:0, y:16, scale:0.985}},
      {{opacity:1, y:0, scale:1, duration:{tween_duration:.4f}, ease:"power2.out"}}, 0);
    window.__timelines = window.__timelines || {{}};
    window.__timelines["main"] = tl;
  </script>
</body>
</html>
"""
    (project_path / "index.html").write_text(document, encoding="utf-8")
