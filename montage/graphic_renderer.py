"""Build and invoke the pinned HyperFrames renderer for graphic overlays."""
from __future__ import annotations

import json
import os
import re
import shutil
from fractions import Fraction
from pathlib import Path
from typing import Any

from PIL import Image

from .graphic_templates import write_hyperframes_project


BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_HYPERFRAMES_VERSION = "0.9.106"
GRAPHIC_MOTION_SECONDS = 0.55
GRAPHIC_MOTION_FPS = 20
GRAPHIC_FRAME_WIDTH = 1000
GRAPHIC_FRAME_HEIGHT = 600
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


def _fps_arg(fps: float) -> str:
    value = Fraction(str(max(1.0, float(fps)))).limit_denominator(1001)
    return str(value.numerator) if value.denominator == 1 else f"{value.numerator}/{value.denominator}"


def _frame_sort_key(path: Path) -> tuple[tuple[int, Any], ...]:
    return tuple(
        (0, int(part)) if part.isdigit() else (1, part.casefold())
        for part in re.split(r"(\d+)", path.name)
    )


def prepare_graphic(
    overlay: dict[str, Any],
    workdir: Path,
    index: int,
    *,
    source_fps: float,
) -> dict[str, Any]:
    asset_id = f"graphic_{index:02d}"
    graphic_root = workdir / "hyperframes_graphics"
    project_dir = graphic_root / asset_id / "project"
    frames_dir = graphic_root / asset_id / "frames"
    duration = max(0.05, float(overlay["end"]) - float(overlay["start"]))
    motion_duration = min(duration, GRAPHIC_MOTION_SECONDS)
    fps = min(30.0, max(12.0, float(source_fps or GRAPHIC_MOTION_FPS)))
    fps = min(fps, float(GRAPHIC_MOTION_FPS))
    fps_value = _fps_arg(fps)
    write_hyperframes_project(
        overlay, project_dir, duration=motion_duration, fps=fps_value,
    )
    frames_dir.mkdir(parents=True, exist_ok=True)
    return {
        "asset_id": asset_id,
        "project_dir": project_dir,
        "frames_dir": frames_dir,
        "graphic_root": graphic_root,
        "fps": fps,
        "duration": motion_duration,
    }


def hyperframes_command(render: dict[str, Any]) -> list[str]:
    node = os.environ.get("NODE_BIN") or shutil.which("node")
    if not node:
        raise RuntimeError("Для графических вставок нужен Node.js")
    launcher = Path(os.environ.get("HYPERFRAMES_LAUNCHER") or (
        BASE_DIR / ".agents" / "skills" / "hyperframes" / "scripts" / "plugin-cli.mjs"
    )).resolve()
    if not launcher.is_file():
        raise RuntimeError(f"Не найден HyperFrames CLI launcher: {launcher}")
    version = os.environ.get("HYPERFRAMES_CLI_VERSION", DEFAULT_HYPERFRAMES_VERSION).strip()
    if not _VERSION_RE.fullmatch(version):
        raise RuntimeError("HYPERFRAMES_CLI_VERSION должен быть закреплённой версией вида 0.9.106")
    return [
        node, str(launcher),
        "--cli-version", version,
        "render", str(Path(render["project_dir"]).resolve()),
        "--format", "png-sequence",
        "--fps", _fps_arg(float(render["fps"])),
        "--skill=hyperframes",
        "--workers", "1",
        "--strict",
        "--no-best-effort",
        "--output", str(Path(render["frames_dir"]).resolve()),
    ]


def finalize_graphic_frames(render: dict[str, Any]) -> int:
    frames_dir = Path(render["frames_dir"]).resolve()
    paths = [
        path
        for _, path in sorted(
            (_frame_sort_key(path), path)
            for path in frames_dir.glob("*.png")
            if path.is_file()
        )
    ]
    if not paths:
        raise RuntimeError("HyperFrames не создал PNG-кадры для графической вставки")
    for path in paths:
        try:
            with Image.open(path) as frame:
                if frame.size != (GRAPHIC_FRAME_WIDTH, GRAPHIC_FRAME_HEIGHT):
                    raise RuntimeError("HyperFrames вернул кадр неожиданного размера")
                if "A" not in frame.getbands():
                    raise RuntimeError("PNG-кадр графики не содержит альфа-канал")
                frame.verify()
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError(f"Повреждён PNG-кадр HyperFrames: {path.name}") from exc
    manifest = {
        "fps": float(render["fps"]),
        "frames": [{"file": path.name} for path in paths],
    }
    (frames_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return len(paths)
