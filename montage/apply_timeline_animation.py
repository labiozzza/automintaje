from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

try:
    from .color_pipeline import (
        RawBGRReader, encoder_color_args, probe_color_profile, raw_bgr_output_profile,
        raw_bgr_to_yuv_filter,
    )
except ImportError:
    from color_pipeline import (
        RawBGRReader, encoder_color_args, probe_color_profile, raw_bgr_output_profile,
        raw_bgr_to_yuv_filter,
    )

try:
    from .overlay_transitions import normalize_transition, transition_parameters
except ImportError:
    from overlay_transitions import normalize_transition, transition_parameters


def ffprobe_meta(video: Path) -> dict:
    cmd = [shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries",
           "format=duration:stream=width,height,r_frame_rate,codec_type,color_primaries,color_transfer,color_space,color_range",
           "-of", "json", str(video)]
    result = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"ffprobe failed: {result.stderr.strip()[-400:]}")
    data = json.loads(result.stdout)
    duration = float(data.get("format", {}).get("duration") or 0.0)
    fps = 30.0
    width = 0
    height = 0
    for stream in data.get("streams") or []:
        if stream.get("codec_type") != "video":
            continue
        width = int(stream.get("width") or 0)
        height = int(stream.get("height") or 0)
        try:
            num, den = map(float, str(stream.get("r_frame_rate") or "30/1").split("/"))
            fps = num / den if den else 30.0
        except Exception:
            fps = 30.0
        meta = {
            "color_primaries": (stream.get("color_primaries") or "").lower(),
            "color_transfer": (stream.get("color_transfer") or "").lower(),
            "color_space": (stream.get("color_space") or "").lower(),
            "color_range": (stream.get("color_range") or "").lower(),
        }
        break
    frames = int(duration * fps)
    return {"duration": duration, "fps": fps, "width": width, "height": height, "frames": frames,
            **meta, "color_profile": probe_color_profile(video)}


def load_animation_frames(anim_dir: Path) -> tuple[list[Image.Image], float]:
    try:
        manifest = json.loads((anim_dir / "manifest.json").read_text(encoding="utf-8"))
    except Exception:
        manifest = {}
    frames_raw = manifest.get("frames") if isinstance(manifest, dict) else []
    frames: list[Image.Image] = []
    for frame in frames_raw or []:
        file_name = Path(str(frame.get("file") if isinstance(frame, dict) else frame)).name
        path = anim_dir / file_name
        if path.exists():
            try:
                frames.append(Image.open(path).convert("RGBA"))
            except Exception:
                pass
    fps = float(manifest.get("fps") or 12) if isinstance(manifest, dict) else 12.0
    return frames, fps


def resize_keep(img: Image.Image, size: int) -> Image.Image:
    w, h = img.size
    if w <= 0 or h <= 0:
        return img
    scale = size / max(w, h)
    return img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)


def overlay_rgba(base: Image.Image, overlay: Image.Image, x: int, y: int) -> None:
    base.alpha_composite(overlay, (x, y))


def transform_overlay_frame(image: Image.Image, *, scale: float, opacity: float) -> Image.Image:
    """Apply the evaluated transform to one cached RGBA photo frame."""
    scale = max(0.05, min(2.0, float(scale)))
    opacity = max(0.0, min(1.0, float(opacity)))
    if abs(scale - 1.0) <= 1e-6 and opacity >= 1.0:
        return image
    if abs(scale - 1.0) > 1e-6:
        image = image.resize(
            (max(1, round(image.width * scale)), max(1, round(image.height * scale))),
            Image.Resampling.LANCZOS,
        )
    else:
        image = image.copy()
    if opacity < 1.0:
        alpha = image.getchannel("A").point(lambda value: round(value * opacity))
        image.putalpha(alpha)
    return image


def main() -> None:
    parser = argparse.ArgumentParser(description="Timeline animation overlays")
    parser.add_argument("--config", help="JSON config with video, output and overlays")
    parser.add_argument("--video")
    parser.add_argument("--output")
    parser.add_argument("--animations-dir", default=None, help="Root dir with animation presets")
    parser.add_argument("--animation", default="", help="Animation preset id (folder name)")
    parser.add_argument("--start", type=float, default=0.0, help="Overlay appears after N seconds")
    parser.add_argument("--offset-x", type=int, default=0)
    parser.add_argument("--item-size", type=int, default=72)
    parser.add_argument("--bar", type=int, default=0, help="Deprecated; the timeline bar is not rendered")
    args = parser.parse_args()

    config: dict = {}
    if args.config:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
    video_value = config.get("video") or args.video
    output_value = config.get("output") or args.output
    if not video_value or not output_value:
        raise RuntimeError("video and output are required")
    input_video = Path(str(video_value))
    output_video = Path(str(output_value))
    output_video.parent.mkdir(parents=True, exist_ok=True)

    meta = ffprobe_meta(input_video)
    fps = float(meta["fps"] or 30.0)
    width = int(meta["width"])
    height = int(meta["height"])
    total_frames = int(meta["frames"])
    duration = float(meta["duration"] or 0.0)
    if total_frames <= 0 or width <= 0 or height <= 0:
        raise RuntimeError("Bad video metadata for timeline animation")

    profile = meta["color_profile"]
    if profile.get("hdr"):
        raise RuntimeError("HDR input must be tone-mapped before the animation OpenCV stage")
    color_args = encoder_color_args(raw_bgr_output_profile(profile), "h264")
    _env_pf = os.environ.get("AUTOMONTAGE_INTERMEDIATE_PIX_FMT") or ""
    pix_fmt = str(_env_pf or config.get("encoding", {}).get("pix_fmt") or "yuv420p")

    reader = RawBGRReader(input_video, width, height, profile)

    animations_dir_value = config.get("animations_dir") or args.animations_dir
    animations_dir = Path(str(animations_dir_value)) if animations_dir_value else None
    graphics_dir_value = config.get("graphics_dir")
    graphics_dir = Path(str(graphics_dir_value)).resolve() if graphics_dir_value else None
    overlays = config.get("overlays") if isinstance(config.get("overlays"), list) else []
    if not overlays and args.animation:
        overlays = [{
            "id": "legacy-overlay",
            "animation_id": args.animation,
            "start": max(0.0, float(args.start)),
            "end": duration,
            "size": max(20, int(args.item_size)),
            "offset_x": int(args.offset_x),
            "motion": "progress",
            "z_index": 0,
        }]

    frame_cache: dict[str, tuple[list[Image.Image], float]] = {}
    resized_cache: dict[tuple[str, int], list[Image.Image]] = {}
    prepared: list[dict] = []
    for index, raw in enumerate(overlays[:20]):
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "animation")
        if kind == "image":
            image_path = Path(str(raw.get("image_path") or ""))
            if not image_path.is_file():
                continue
            source_key = f"image:{image_path.resolve()}"
            if source_key not in frame_cache:
                try:
                    frame_cache[source_key] = ([Image.open(image_path).convert("RGBA")], 1.0)
                except Exception:
                    frame_cache[source_key] = ([], 1.0)
        elif kind == "graphic":
            graphic_id = str(raw.get("graphic_id") or "")
            if not graphic_id or Path(graphic_id).name != graphic_id or graphics_dir is None:
                continue
            graphic_path = (graphics_dir / graphic_id).resolve()
            try:
                graphic_path.relative_to(graphics_dir)
            except ValueError:
                continue
            source_key = f"graphic:{graphic_path}"
            if source_key not in frame_cache:
                frame_cache[source_key] = load_animation_frames(graphic_path / "frames")
        else:
            animation_id = str(raw.get("animation_id") or raw.get("id") or "")
            if not animation_id or Path(animation_id).name != animation_id or animations_dir is None:
                continue
            source_key = f"animation:{animation_id}"
            if source_key not in frame_cache:
                frame_cache[source_key] = load_animation_frames(animations_dir / animation_id)
        frames, overlay_fps = frame_cache[source_key]
        if not frames:
            continue
        start = max(0.0, float(raw.get("start") or 0.0))
        end = min(duration, float(raw.get("end") if raw.get("end") is not None else duration))
        if end <= start:
            continue
        size = max(20, int(raw.get("size") or 180))
        resized_key = (source_key, size)
        if resized_key not in resized_cache:
            resized_cache[resized_key] = [resize_keep(frame, size) for frame in frames]
        prepared.append({
            "uid": str(raw.get("uid") or f"overlay-{index + 1}"),
            "kind": kind,
            "frames": resized_cache[resized_key],
            "fps": max(0.1, float(raw.get("fps") or overlay_fps)),
            "start": start,
            "end": end,
            "x": min(1.0, max(0.0, float(raw.get("x") if raw.get("x") is not None else 0.5))),
            "y": min(1.0, max(0.0, float(raw.get("y") if raw.get("y") is not None else 0.5))),
            "z_index": int(raw.get("z_index") if raw.get("z_index") is not None else index),
            "motion": str(raw.get("motion") or "static"),
            "offset_x": int(raw.get("offset_x") or 0),
            "transition": normalize_transition(raw.get("transition")) if kind in {"image", "graphic"} else None,
        })
    prepared.sort(key=lambda item: item["z_index"])

    ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
    process = subprocess.Popen(
        [
            ffmpeg, "-y",
            "-f", "rawvideo", "-pix_fmt", "bgr24",
            "-s", f"{width}x{height}", "-r", f"{fps:.6f}", "-i", "-",
            "-i", str(input_video),
            "-map", "0:v:0", "-map", "1:a:0?",
            "-vf", raw_bgr_to_yuv_filter(profile),
            "-c:v", "libx264", "-preset", "medium", "-crf", "0",
            "-pix_fmt", pix_fmt,
        ] + color_args + [
            "-c:a", "copy",
            "-movflags", "+faststart",
            str(output_video),
        ],
        stdin=subprocess.PIPE,
    )
    assert process.stdin is not None

    bottom_padding = 6

    try:
        frame_index = 0
        while frame_index < total_frames:
            ok, frame = reader.read()
            if not ok:
                break
            t = frame_index / fps
            base = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGBA))

            for overlay in prepared:
                if not (overlay["start"] <= t < overlay["end"]):
                    continue
                frame_time = t if overlay["motion"] == "progress" else t - overlay["start"]
                idx = int(frame_time * overlay["fps"])
                if overlay["kind"] == "graphic":
                    idx = min(len(overlay["frames"]) - 1, max(0, idx))
                else:
                    idx %= len(overlay["frames"])
                img = overlay["frames"][idx]
                params = transition_parameters(t, overlay["start"], overlay["end"], overlay["transition"])
                if overlay["kind"] in {"image", "graphic"}:
                    img = transform_overlay_frame(img, scale=params["scale"], opacity=params["opacity"])
                if overlay["motion"] == "progress":
                    rel = min(1.0, (t - overlay["start"]) / max(0.001, overlay["end"] - overlay["start"]))
                    center_x = width * (0.10 + 0.80 * rel) + overlay["offset_x"]
                    center_y = height - img.height / 2 - bottom_padding
                else:
                    center_x = width * (overlay["x"] + params["offset_x"])
                    center_y = height * (overlay["y"] + params["offset_y"])
                x = int(center_x - img.width / 2)
                y = int(center_y - img.height / 2)
                overlay_rgba(base, img, x, y)

            out = cv2.cvtColor(np.array(base.convert("RGB")), cv2.COLOR_RGB2BGR)
            process.stdin.write(out.tobytes())
            frame_index += 1
            if frame_index % max(1, int(fps * 5)) == 0:
                print(f"processed {frame_index}/{total_frames} frames ({frame_index / total_frames * 100:.1f}%)", flush=True)
    finally:
        reader.close()
        try:
            process.stdin.close()
        except Exception:
            pass
        code = process.wait()
    if code != 0:
        raise RuntimeError(f"timeline animation ffmpeg failed with code {code}")
    print("OK", flush=True)


if __name__ == "__main__":
    main()
