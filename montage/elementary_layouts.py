"""High-diversity, exact-text layouts for Elementary when no reference is supplied.

Ten distinct geometric families per job; palettes, typography, surfaces, and
illustration treatment vary independently. All words are painted by Pillow,
never requested from the image generator. The existing reference path is untouched.
"""
from __future__ import annotations

import hashlib
import math
import random
import re
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

W, H = 1080, 1920
FAMILIES = (
    "editorial_columns", "side_manifesto", "staggered_bands", "swiss_asymmetry",
    "reverse_magazine", "modular_quadrants", "brutalist_typography",
    "vertical_masthead", "newspaper_columns", "zine_mosaic",
    "diptych", "side_notes", "cinema_frame", "typography_monolith",
    "architectural_blocks", "open_letter",
)

# bg wash, paper, ink, inverted paper, inverted ink, accents; all chosen for contrast.
PALETTES = (
    ("paprika", (45, 28, 30), (248, 236, 218), (40, 29, 31), (38, 27, 31), (255, 247, 225), ((205, 65, 46), (47, 100, 118), (192, 121, 34))),
    ("indigo", (15, 23, 60), (233, 238, 251), (18, 31, 56), (16, 32, 72), (245, 251, 255), ((65, 125, 232), (210, 80, 110), (55, 158, 149))),
    ("acid", (40, 41, 26), (239, 245, 197), (27, 35, 22), (37, 43, 30), (242, 255, 217), ((127, 156, 43), (168, 58, 56), (53, 98, 133))),
    ("museum", (54, 48, 45), (246, 240, 227), (53, 43, 42), (47, 45, 44), (249, 247, 231), ((150, 68, 53), (57, 99, 100), (163, 120, 48))),
    ("lavender", (48, 30, 79), (246, 230, 255), (45, 31, 71), (49, 29, 80), (245, 231, 255), ((131, 67, 175), (194, 72, 119), (48, 132, 154))),
    ("cobalt", (9, 41, 104), (230, 245, 250), (17, 50, 91), (8, 36, 94), (242, 252, 255), ((41, 125, 206), (226, 114, 38), (42, 150, 141))),
    ("rose", (85, 39, 56), (255, 238, 238), (77, 33, 49), (85, 31, 55), (255, 244, 246), ((189, 62, 104), (102, 117, 42), (172, 113, 54))),
    ("forest", (19, 59, 46), (232, 246, 225), (26, 65, 45), (15, 55, 42), (244, 254, 231), ((39, 126, 82), (184, 81, 47), (109, 99, 154))),
    ("bordeaux", (79, 22, 27), (251, 237, 227), (70, 30, 29), (79, 25, 31), (255, 246, 235), ((156, 44, 64), (189, 115, 45), (59, 103, 116))),
    ("ocean", (10, 59, 65), (228, 247, 244), (17, 58, 65), (10, 57, 62), (244, 255, 253), ((31, 128, 138), (206, 94, 62), (125, 112, 56))),
    ("sand", (110, 67, 33), (249, 241, 214), (86, 60, 32), (83, 55, 32), (255, 247, 220), ((160, 98, 40), (52, 102, 98), (160, 69, 78))),
    ("carbon", (22, 25, 29), (242, 240, 228), (28, 29, 31), (20, 22, 27), (249, 248, 244), ((154, 65, 40), (62, 120, 123), (157, 132, 47))),
    ("aubergine", (49, 32, 60), (249, 233, 241), (62, 37, 65), (48, 28, 58), (250, 239, 247), ((166, 62, 110), (53, 119, 123), (174, 118, 54))),
    ("vermillion", (85, 37, 22), (255, 240, 223), (78, 35, 26), (91, 33, 21), (255, 247, 230), ((198, 62, 31), (36, 94, 113), (176, 137, 47))),
    ("teal", (21, 70, 71), (230, 250, 242), (30, 78, 68), (19, 65, 71), (239, 255, 249), ((39, 134, 126), (183, 88, 73), (142, 106, 33))),
)

FONTS = {
    "condensed": (
        r"C:\Windows\Fonts\arialn.ttf",
        r"C:\Windows\Fonts\arialbd.ttf",
        "/System/Library/Fonts/Supplemental/Arial Narrow Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    ),
    "serif": (
        r"C:\Windows\Fonts\georgiab.ttf",
        r"C:\Windows\Fonts\georgia.ttf",
        "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
        "/System/Library/Fonts/Supplemental/Georgia.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSerif-Bold.ttf",
    ),
    "mono": (
        r"C:\Windows\Fonts\courbd.ttf",
        r"C:\Windows\Fonts\cour.ttf",
        "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
        "/System/Library/Fonts/Supplemental/Courier New.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    ),
    "sans": (
        r"C:\Windows\Fonts\arialbd.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
}


def _rng(seed: str, label: str) -> random.Random:
    material = hashlib.sha256((label + ":" + seed).encode("utf-8")).digest()
    return random.Random(int.from_bytes(material, "big"))


def _order(size: int, seed: str, label: str) -> list[int]:
    entries = list(range(size))
    _rng(seed, label).shuffle(entries)
    return entries


def design_plan(index: int, style_seed: str | None = None) -> dict[str, Any]:
    seed = str(style_seed or "local-preview")
    family = FAMILIES[_order(len(FAMILIES), seed, "families")[index % len(FAMILIES)]]
    palette = PALETTES[_order(len(PALETTES), seed, "palettes")[index % len(PALETTES)]]
    rng = _rng(seed, f"details-{index}")
    fonts = ["condensed", "serif", "mono", "sans"]
    title_font = rng.choice(fonts)
    body_font = rng.choice(["sans", "serif", "mono", "condensed"])
    return {
        "family": family, "palette_name": palette[0], "palette": palette,
        "typography": {"title": title_font, "body": body_font},
        "surface": rng.choice(["paper", "dark", "outline", "accent", "paper"]),
        "geometry_jitter": rng.randint(-45, 45),
        "layout_flip": rng.random() < 0.5,
        "accent_index": rng.randrange(3),
        "title_reverse": rng.random() < 0.28,
        "image_treatment": rng.choice(["full_bleed", "tinted", "soft", "contrast"]),
    }


def brief_fields(index: int, seed: str, exact_text: str = "") -> dict[str, Any]:
    p = design_plan(index, seed)
    _, _, cta = _rgb_text(exact_text) if exact_text.strip() else ("", [], "")
    title_box, body_boxes = _rects(p["family"], 1460 if cta else 1555, p["geometry_jitter"], p["layout_flip"])
    zones = [title_box] + body_boxes + ([(82, 1475, 910, 90)] if cta else [])
    def pct(box):
        x, y, w, h = box
        return {"x": round(100*x/W, 1), "y": round(100*y/H, 1), "w": round(100*w/W, 1), "h": round(100*h/H, 1)}
    return {"composition_plan": {
        "text_zones_percent": [pct(box) for box in zones],
        "family": p["family"], "palette": p["palette_name"],
        "typography": p["typography"], "surface": p["surface"],
        "image_treatment": p["image_treatment"],
        "text_safety": "The exact text will be added locally, and may be arranged in columns, ribbons or offset regions. Keep detailed illustrations mainly at the outer edges and leave broad midtone negative space, rather than drawing a central card.",
        "focal_position": _rng(seed, f"focal-{index}").choice(["upper-right", "lower-left", "lower-right", "upper-left", "perimeter", "diagonal"]),
        "framing": _rng(seed, f"framing-{index}").choice(["macro foreground", "wide environmental", "isometric", "editorial top-down", "depth-layered", "fine-art closeup"]),
    }}


def _font(family: str, size: int) -> ImageFont.ImageFont:
    bundled_unicode_font = str(Path(__file__).resolve().parent / "fonts" / "ArialUnicode.ttf")
    for candidate in FONTS.get(family, FONTS["sans"]) + FONTS["sans"] + (bundled_unicode_font,):
        try:
            if Path(candidate).is_file():
                return ImageFont.truetype(candidate, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _rgb_text(text: str) -> tuple[str, list[str], str]:
    source = [row.strip() for row in text.replace("\r", "").split("\n") if row.strip()]
    if not source:
        raise ValueError("Текст пуст")
    title = source.pop(0) if len(source) > 1 and len(source[0]) < 125 else ""
    cta = ""
    if len(source) > 1 and re.search(r"подпи[шс]|описани|продолжени|сохрани|смотри", source[-1], re.I):
        cta = source.pop()
    if not title and len(source) == 0:
        title = text.strip()
    return title, source, cta


def _rects(family: str, bottom: int, jitter: int, flip: bool = False) -> tuple[tuple[int, int, int, int], list[tuple[int, int, int, int]]]:
    # All coordinates are absolute and honor the Reels/Shorts title, caption,
    # action-button and edge safe areas. Different silhouettes per family.
    data = {
        "editorial_columns": ((80, 255, 900, 300), [(75, 615, 440, 820), (565, 615, 440, 820)]),
        "side_manifesto": ((75, 260, 350, 1120), [(460, 265, 535, 1115)]),
        "staggered_bands": ((95, 255, 890, 295), [(75, 610, 870, 240), (160, 890, 830, 250), (75, 1170, 860, 265)]),
        "swiss_asymmetry": ((85, 260, 470, 435), [(585, 260, 415, 430), (85, 740, 435, 685), (555, 740, 445, 685)]),
        "reverse_magazine": ((520, 250, 480, 420), [(75, 250, 420, 425), (75, 725, 900, 310), (75, 1080, 900, 330)]),
        "modular_quadrants": ((85, 255, 915, 265), [(80, 575, 440, 395), (565, 575, 435, 395), (80, 1010, 440, 415), (565, 1010, 435, 415)]),
        "brutalist_typography": ((80, 255, 900, 380), [(75, 730, 915, 315), (75, 1095, 915, 335)]),
        "vertical_masthead": ((80, 265, 285, 1135), [(400, 270, 600, 535), (400, 850, 600, 570)]),
        "newspaper_columns": ((80, 255, 910, 340), [(80, 670, 282, 760), (392, 670, 282, 760), (704, 670, 282, 760)]),
        "zine_mosaic": ((80, 260, 910, 285), [(75, 610, 515, 370), (625, 645, 365, 355), (75, 1050, 555, 375), (655, 1050, 335, 375)]),
        "diptych": ((85, 250, 440, 375), [(560, 260, 440, 365), (80, 715, 910, 315), (80, 1090, 910, 335)]),
        "side_notes": ((80, 255, 450, 450), [(565, 255, 435, 450), (80, 765, 435, 675), (555, 765, 445, 675)]),
        "cinema_frame": ((135, 260, 810, 360), [(90, 680, 900, 760)]),
        "typography_monolith": ((80, 250, 900, 470), [(80, 770, 900, 295), (80, 1120, 900, 295)]),
        "architectural_blocks": ((80, 265, 750, 330), [(80, 650, 585, 360), (690, 650, 305, 360), (80, 1070, 910, 335)]),
        "open_letter": ((80, 255, 900, 320), [(80, 670, 900, 760)]),
    }
    title, boxes = data[family]
    j = jitter
    title = (title[0] + j // 2, title[1], title[2] - abs(j) // 2, title[3])
    max_base = max(y + h for _, y, _, h in boxes)
    available = bottom - 25
    scale = min(1.0, (available - min(y for _, y, _, _ in boxes)) / (max_base - min(y for _, y, _, _ in boxes)))
    first = min(y for _, y, _, _ in boxes)
    transformed = []
    for x, y, w, h in boxes:
        y_new = round(first + (y - first) * scale)
        h_new = max(100, round(h * scale))
        transformed.append((x, y_new, w, h_new))
    if flip:
        title = (W - title[0] - title[2], title[1], title[2], title[3])
        transformed = [(W - x - w, y, w, h) for x, y, w, h in transformed]
    return title, transformed


def _partition(items: list[str], boxes: list[tuple[int, int, int, int]]) -> list[str]:
    if not items:
        return []
    n = min(len(items), len(boxes))
    boxes = boxes[:n]
    # Weighted partition preserves order while compensating for asymmetrical boxes.
    costs = [max(1, len(s)) + 20 for s in items]
    capacities = [max(1, int(w * h)) for _, _, w, h in boxes]
    total = sum(costs)
    weight_total = sum(capacities)
    remaining = list(items)
    groups = []
    used = 0
    for idx in range(n):
        if idx == n - 1:
            groups.append("\n".join(remaining))
            break
        target = total * capacities[idx] / weight_total
        cap = len(remaining) - (n - idx - 1)
        count = 1
        local = costs[used]
        while count < cap and local + costs[used + count] <= target:
            local += costs[used + count]
            count += 1
        groups.append("\n".join(remaining[:count]))
        remaining = remaining[count:]
        used += count
    return groups


def _wrap(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont, max_width: int,
          *, split_long_words: bool = True) -> list[str]:
    result = []
    for raw in text.split("\n"):
        words = raw.split(" ")
        line = ""
        for token in words:
            probe = token if not line else line + " " + token
            if draw.textbbox((0, 0), probe, font=font)[2] <= max_width:
                line = probe
                continue
            if line:
                result.append(line)
                line = ""
            if draw.textbbox((0, 0), token, font=font)[2] <= max_width:
                line = token
            else:
                if not split_long_words:
                    raise ValueError("Слово не помещается в текстовую область")
                # Long unbroken URLs/words: split without dropping characters.
                fragment = ""
                for char in token:
                    probe = fragment + char
                    if fragment and draw.textbbox((0, 0), probe, font=font)[2] > max_width:
                        result.append(fragment)
                        fragment = char
                    else:
                        fragment = probe
                line = fragment
        result.append(line)
    return result


def _fit(draw: ImageDraw.ImageDraw, text: str, family: str,
         w: int, h: int, start: int, minimum: int,
         *, split_long_words: bool = True) -> tuple[ImageFont.ImageFont, list[str], int]:
    # Check every integer size: stepping by two can skip the only readable
    # size that fits a narrow Cyrillic headline (e.g. 28px between 30 and 26).
    for size in range(start, minimum - 1, -1):
        font = _font(family, size)
        try:
            lines = _wrap(draw, text, font, w, split_long_words=split_long_words)
        except ValueError:
            continue
        leading = int(size * 1.28)
        if len(lines) * leading <= h:
            return font, lines, leading
    raise ValueError("Текст не помещается без потери читаемости. Сократите текст или разбейте публикацию.")



def _fit_partition(items: list[str], boxes: list[tuple[int, int, int, int]],
                   draw: ImageDraw.ImageDraw, font_style: str) -> list[str] | None:
    """Find an ordered distribution that fits, instead of blindly slicing by length.

    Crucial for narrow editorial panels: one long sentence may need a larger area.
    """
    from functools import lru_cache

    if not items:
        return []
    count = min(len(items), len(boxes))
    relevant = boxes[:count]
    n = len(items)

    @lru_cache(None)
    def best(box_i: int, item_i: int):
        if box_i == count:
            return (0, ()) if item_i == n else None
        best_result = None
        stop = n - (count - box_i - 1)
        for end in range(item_i + 1, stop + 1):
            body = "\n".join(items[item_i:end])
            x, y, w, h = relevant[box_i]
            pad = 20 if w <= 435 else 25
            start_size = 31 if w > 550 and len(body) < 180 else 29
            try:
                font, lines, leading = _fit(
                    draw, body, font_style,
                    w - 10 - 2 * pad, h - 8 - 2 * pad,
                    start_size, 20,
                )
            except ValueError:
                continue
            remainder = best(box_i + 1, end)
            if remainder is None:
                continue
            # Prefer readable typography and balanced panel occupation.
            chosen_size = getattr(font, "size", start_size)
            capacity = max(1, h - 8 - 2 * pad)
            fullness = len(lines) * leading / capacity
            penalty = (start_size - chosen_size) * 3 + abs(fullness - .65) * 5
            candidate = (penalty + remainder[0], (body,) + remainder[1])
            if best_result is None or candidate[0] < best_result[0]:
                best_result = candidate
        return best_result

    result = best(0, 0)
    return list(result[1]) if result else None


def _paint_text(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int], text: str,
                font_style: str, start: int, floor: int, color: tuple[int, int, int],
                *, centered: bool = False, padding: int = 20,
                split_long_words: bool = True) -> int:
    x, y, w, h = box
    avail_w, avail_h = w - 2 * padding, h - 2 * padding
    font, lines, leading = _fit(draw, text, font_style, avail_w, avail_h, start, floor,
                                split_long_words=split_long_words)
    ty = y + padding + max(0, (avail_h - len(lines) * leading) // 2)
    for line in lines:
        if not line:
            ty += leading // 2
            continue
        measured = draw.textbbox((0, 0), line, font=font)[2]
        tx = x + padding + (avail_w - measured) // 2 if centered else x + padding
        draw.text((tx, ty), line, font=font, fill=color)
        ty += leading
    return getattr(font, "size", start)


def _rect(draw: ImageDraw.ImageDraw, box, fill, *, radius: int = 0, outline=None, width: int = 1):
    x, y, w, h = box
    if radius:
        draw.rounded_rectangle((x, y, x + w, y + h), radius=radius, fill=fill, outline=outline, width=width)
    else:
        draw.rectangle((x, y, x + w, y + h), fill=fill, outline=outline, width=width)


def render_diverse_card(source: Path, text: str, output: Path, *, variant_index: int = 0,
                        style_seed: str | None = None) -> Path:
    """Generate a combinatorial, legible composition without modifying any text."""
    if not text or not text.strip():
        raise ValueError("Текст пуст")
    plan = design_plan(variant_index, style_seed)
    palette = plan["palette"]
    _name, wash, paper, ink, reverse_paper, reverse_ink, accents = palette
    accent = accents[plan["accent_index"]]
    rng = _rng(str(style_seed or "local-preview"), f"render-{variant_index}")
    title, items, cta = _rgb_text(text)
    out = Path(output)
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as image:
        image = ImageOps.exif_transpose(image.convert("RGB"))
        image = ImageOps.fit(image, (W, H), method=Image.Resampling.LANCZOS, centering=(.5, .45))
    if plan["image_treatment"] == "soft":
        image = image.filter(ImageFilter.GaussianBlur(8))
    elif plan["image_treatment"] == "contrast":
        image = ImageEnhance.Contrast(image).enhance(1.25)
    image = image.convert("RGBA")
    overlay_alpha = {"full_bleed": 38, "tinted": 105, "soft": 74, "contrast": 65}[plan["image_treatment"]]
    image = Image.alpha_composite(image, Image.new("RGBA", (W, H), (*wash, overlay_alpha)))
    draw = ImageDraw.Draw(image, "RGBA")
    # Each family has a distinct silhouette, not just a recolored master card.
    family = plan["family"]
    if family in {"side_manifesto", "vertical_masthead"}:
        draw.rectangle((52, 230, 68, 1515), fill=(*accent, 255))
    elif family in {"brutalist_typography", "reverse_magazine"}:
        draw.rectangle((0, 225, W, 255), fill=(*accent, 255))
        draw.rectangle((0, 1545, W, 1557), fill=(*accent, 255))
    elif family == "zine_mosaic":
        for dx, dy in ((48, 290), (970, 680), (62, 1320)):
            draw.ellipse((dx, dy, dx + 24, dy + 24), fill=(*accent, 255))
    elif family == "newspaper_columns":
        for xx in (377, 689):
            draw.rectangle((xx, 650, xx + 2, 1480), fill=(*ink, 210))

    bottom = 1460 if cta else 1555
    title_box, body_boxes = _rects(family, bottom, plan["geometry_jitter"], plan["layout_flip"])
    if title:
        title_reverse = plan["title_reverse"] or family in {"side_manifesto", "brutalist_typography"}
        title_fill = reverse_paper if title_reverse else paper
        title_ink = reverse_ink if title_reverse else ink
        title_radius = 0 if family in {"brutalist_typography", "newspaper_columns"} else rng.choice([0, 12, 32, 48])
        _rect(draw, title_box, (*title_fill, 242 if title_reverse else 231), radius=title_radius)
        tx, ty, tw, th = title_box
        draw.rectangle((tx + 14, ty + 16, tx + 21, ty + th - 16), fill=(*accent, 255))
        is_narrow = tw < 400
        _paint_text(draw, (tx + 22, ty + 10, tw - 28, th - 20), title,
                    plan["typography"]["title"], 76 if not is_narrow else 60,
                    24 if is_narrow else 29, title_ink,
                    centered=family in {"editorial_columns", "modular_quadrants"}, padding=18,
                    split_long_words=False)
    if items:
        groups = _fit_partition(items, body_boxes, draw, plan["typography"]["body"])
        if groups is None:
            # Dense input gets an adaptive editorial spread, never clipped text.
            # The background, headline grammar and type/palette still vary.
            heading_end = title_box[1] + title_box[3] if title else 550
            if family in {"side_manifesto", "vertical_masthead"}:
                # These already have a tall dedicated text column.
                raise ValueError("Текст слишком длинный для выбранной композиции")
            start_y = max(650, min(800, heading_end + 30))
            h = max(180, (bottom - 45 - start_y - 25) // 2)
            body_boxes = [(75, start_y, 930, h), (75, start_y + h + 25, 930, h)]
            groups = _fit_partition(items, body_boxes, draw, plan["typography"]["body"])
            if groups is None:
                raise ValueError("Текст слишком длинный для одной карточки; разбейте публикацию")
        for idx, (box, body) in enumerate(zip(body_boxes, groups)):
            if not body:
                continue
            x, y, w, h = box
            # Dynamic surface grammar combines outline, paper, ink and accent; panel
            # geometry varies with the family independently of the palette.
            treatment = ["paper", "dark", "outline", "accent"][(idx + plan["accent_index"] + {"paper": 0, "dark": 1, "outline": 2, "accent": 3}[plan["surface"]]) % 4]
            if family in {"newspaper_columns", "brutalist_typography"}:
                treatment = "paper" if idx % 2 else "dark"
            ink_color = ink
            if treatment == "dark":
                fill = (*reverse_paper, 239)
                ink_color = reverse_ink
            elif treatment == "accent":
                fill = (*paper, 239)
            else:
                fill = (*paper, 238 if treatment == "paper" else 210)
            radius = {"zine_mosaic": 6, "newspaper_columns": 0, "brutalist_typography": 0, "side_manifesto": 10}.get(family, rng.choice([8, 20, 38]))
            _rect(draw, box, fill, radius=radius,
                  outline=(*accent, 255) if treatment == "outline" else None,
                  width=4 if treatment == "outline" else 1)
            # Graphic elements accent structure rather than filling every row with the same 4 colored boxes.
            if family in {"staggered_bands", "modular_quadrants", "zine_mosaic"}:
                draw.rectangle((x + 13, y + 13, x + min(w - 13, 130), y + 22), fill=(*accents[idx % 3], 255))
            if family == "editorial_columns":
                draw.rectangle((x + 20, y + 17, x + w - 20, y + 22), fill=(*accent, 180))
            if family == "reverse_magazine":
                draw.rectangle((x + 12, y + 12, x + 24, y + h - 12), fill=(*accent, 210))
            if family == "newspaper_columns":
                draw.rectangle((x + 12, y + h - 16, x + w - 12, y + h - 13), fill=(*accent, 200))
            # Avoid a minimum of sub-20px type except with explicit overflow error.
            text_start = (31 if w > 550 else 29) if len(body) < 180 else 29
            _paint_text(draw, (x + 5, y + 4, w - 10, h - 8), body,
                        plan["typography"]["body"], text_start, 20, ink_color,
                        centered=family in {"staggered_bands"} and len(body) < 95,
                        padding=20 if w <= 435 else 25)
    if cta:
        cta_box = (82, 1475, 910, 90)
        _rect(draw, cta_box, (*reverse_paper, 243), radius=8 if family in {"newspaper_columns", "brutalist_typography"} else 22)
        _paint_text(draw, cta_box, cta, "sans", 29, 20, reverse_ink, padding=18)

    image.convert("RGB").save(out, "JPEG", quality=95, optimize=True)
    return out
