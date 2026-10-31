"""Bounded, read-only OpenCode visual review of rendered scene samples."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any, Dict

from motion.opencode_bridge import OpenCodeBridge, assistant_text

from .workspace import SceneWorkspace


class VisualQAError(RuntimeError):
    pass


class MotionVisualQA:
    async def review(self, workspace: SceneWorkspace, model_id: str,
                     machine_report: Dict[str, Any], semantic_report: Dict[str, Any],
                     comment: str = "") -> dict:
        bridge = OpenCodeBridge(workspace.root, workspace.root / ".opencode-state-qa")
        await asyncio.to_thread(bridge.start)
        try:
            session_id = await asyncio.to_thread(
                bridge.create_session,
                "Motion Visual QA · %s · r%d" % (workspace.scene_id, workspace.revision),
                model_id, "motion-visual-qa", workspace.root,
            )
            before = await asyncio.to_thread(bridge.messages, session_id, 2, workspace.root)
            before_ids = {str((item.get("info") or {}).get("id") or "") for item in before}
            contact = workspace.qa_dir / "contact-sheet.jpg"
            if not contact.is_file():
                raise VisualQAError("visual QA contact sheet is missing")
            prompt = (
                "Review the actual scene render, not the TSX. Return only JSON with keys "
                "status (pass|revise|blocked|manual_review), technical (object of check->pass|fail|unclear), "
                "composition (object of check->pass|fail|unclear), semantic (object of check->pass|fail|unclear), "
                "blocking_issues (list of {code,frame,summary}), creative_notes (list of strings), "
                "next_action (accept|revise_scene|manual_review).\n\n"
                "Independently verify technical fields against machine evidence; do not trust a pixel-difference score as animation quality. "
                "Check compositing boundaries, readable real objects, empty/held intervals, transition in and out, and subtitle/face occlusion. "
                "For semantics, require the actual subjects, actions and payoff in the approved concept to be visible and understood without labels. "
                "Five stills cannot establish complex timing. Inspect the attached short video when supported; if motion is uncertain, return manual_review.\n\n"
                "Scene brief and exact speech:\n%s\n\nIndependent Semantic Director report:\n%s\n\nMachine technical/composition report:\n%s\n\nUser note:\n%s"
                % (
                    workspace.brief_path.read_text(encoding="utf-8")[:12000],
                    json.dumps(semantic_report, ensure_ascii=False)[:10000],
                    json.dumps(machine_report, ensure_ascii=False)[:12000],
                    str(comment or "")[:1500],
                )
            )
            parts = [
                {"type": "text", "text": prompt + "\nQA media: source-composite contact sheet with all five time-ordered samples, generated-layer contact sheet, source reference frames, and the short rendered video preview."},
                {"type": "file", "mime": "image/jpeg", "filename": "source-composite-contact-sheet.jpg", "url": contact.resolve().as_uri()},
            ]
            overlay_contact = workspace.qa_dir / "overlay-contact-sheet.jpg"
            if overlay_contact.is_file() and not overlay_contact.is_symlink() and overlay_contact.stat().st_size <= 2 * 1024 * 1024:
                parts.extend((
                    {"type": "text", "text": "Generated layer contact sheet in timeline order."},
                    {"type": "file", "mime": "image/jpeg", "filename": "generated-layer-contact-sheet.jpg", "url": overlay_contact.resolve().as_uri()},
                ))
            for frame in sorted((workspace.root / "references").glob("*"))[:4]:
                if frame.is_file() and not frame.is_symlink() and frame.stat().st_size <= 1024 * 1024:
                    mime = "image/png" if frame.suffix.lower() == ".png" else "image/jpeg"
                    parts.extend((
                        {"type": "text", "text": "Source reference frame for scene context: " + frame.name},
                        {"type": "file", "mime": mime, "filename": frame.name, "url": frame.resolve().as_uri()},
                    ))
            preview = workspace.output_dir / "preview-on-source.mp4"
            review_preview = workspace.qa_dir / "visual-review-preview.mp4"
            ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
            if preview.is_file() and not preview.is_symlink() and not review_preview.is_file():
                result = subprocess.run(
                    [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(preview),
                     "-vf", "scale='min(480,iw)':-2:flags=lanczos,fps=15", "-map", "0:v:0", "-map", "0:a:0?",
                     "-c:v", "libx264", "-preset", "veryfast", "-crf", "30", "-maxrate", "900k",
                     "-bufsize", "1800k", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "48k",
                     "-movflags", "+faststart", str(review_preview)],
                    capture_output=True, text=True, timeout=120,
                )
                if result.returncode or not review_preview.is_file():
                    review_preview = preview
            if review_preview.is_file() and not review_preview.is_symlink() and review_preview.stat().st_size <= 4 * 1024 * 1024:
                parts.extend((
                    {"type": "text", "text": "Short real-time video preview. Inspect motion and transitions if this model supports video."},
                    {"type": "file", "mime": "video/mp4", "filename": "scene-preview.mp4", "url": review_preview.resolve().as_uri()},
                ))
            message_id = "msg_" + uuid.uuid4().hex
            await asyncio.to_thread(
                bridge.prompt_async, session_id, model_id, parts,
                message_id=message_id, agent="motion-visual-qa", directory=workspace.root,
            )
            deadline = time.monotonic() + 240
            empty_idle_polls = 0
            while time.monotonic() < deadline:
                status = await asyncio.to_thread(bridge.session_status, session_id)
                if str((status or {}).get("type") or "idle") != "idle":
                    await asyncio.sleep(0.8)
                    continue
                # Read only the newest response: fetching the whole multimodal
                # prompt back from OpenCode can exceed the bridge's 8 MiB cap.
                messages = await asyncio.to_thread(bridge.messages, session_id, 1, workspace.root)
                for message in reversed(messages):
                    info = message.get("info") or {}
                    if info.get("role") != "assistant" or str(info.get("id") or "") in before_ids:
                        continue
                    text = assistant_text(message).strip()
                    if not text:
                        empty_idle_polls += 1
                        break
                    try:
                        value = json.loads(text)
                    except json.JSONDecodeError:
                        match = re.search(r"\{[\s\S]*\}", text)
                        try:
                            value = json.loads(match.group(0)) if match else None
                        except Exception:
                            value = None
                    if not isinstance(value, dict):
                        raise VisualQAError("Visual QA returned invalid JSON")
                        if value.get("status") not in {"pass", "revise", "blocked", "manual_review"}:
                            raise VisualQAError("Visual QA returned an unknown status")
                    for category in ("technical", "composition", "semantic"):
                        checks = value.get(category)
                        if not isinstance(checks, dict) or not checks:
                            raise VisualQAError("Visual QA omitted the %s review category" % category)
                        if any(result not in {"pass", "fail", "unclear"} for result in checks.values()):
                            raise VisualQAError("Visual QA returned an invalid %s check" % category)
                    checks = [result for category in ("technical", "composition", "semantic")
                              for result in value[category].values()]
                    if any(result != "pass" for result in checks) and value.get("status") == "pass":
                        raise VisualQAError("Visual QA cannot pass while a category is failed or unclear")
                    if value.get("status") == "manual_review" and any(result == "fail" for result in checks):
                        raise VisualQAError("Visual QA cannot defer a scene with a known blocking failure")
                    return value
                else:
                    empty_idle_polls = 0
                if empty_idle_polls >= 4:
                    raise VisualQAError("Visual QA completed without a JSON report")
                await asyncio.sleep(0.8)
            await asyncio.to_thread(bridge.abort, session_id)
            raise VisualQAError("Visual QA exceeded its 4-minute limit")
        finally:
            await asyncio.to_thread(bridge.stop)
