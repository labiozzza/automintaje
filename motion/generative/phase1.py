"""Bounded end-to-end Motion Engineer proof: original TSX, sandbox, preview and QA."""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

from .engineer import MotionEngineer
from .sandbox import DockerSceneSandbox
from .scene_renderer import GeneratedSceneRenderer
from .semantic_director import SemanticDirectorQA
from .visual_qa import MotionVisualQA
from .workspace import SceneWorkspace


async def generate_reviewable_scene(project_root: Path, work_root: Path,
                                    project_id: str, scene_id: str, scene_revision: int,
                                    model_id: str, brief: Dict[str, Any],
                                    source_video: Path, reference_frames: Iterable[Path],
                                    cancel_event: Optional[threading.Event] = None,
                                    progress_cb=None, max_attempts: int = 3,
                                    autopilot: bool = False) -> dict:
    """Generate one scene. The returned status is never auto-approved."""
    cancel_event = cancel_event or threading.Event()
    root = Path(project_root).resolve()
    work = Path(work_root).resolve()
    selected_skills = list(brief.get("selected_skills") or [])[:3]
    workspace = SceneWorkspace.create(
        root, work, project_id, scene_id, scene_revision, brief, selected_skills, reference_frames,
    )
    sandbox = DockerSceneSandbox(root)
    if not (await asyncio.to_thread(sandbox.capabilities)).get("available"):
        if progress_cb:
            progress_cb("runner_build", 3, "Сборка закреплённого sandbox runner по Remotion lockfile")
        await asyncio.to_thread(sandbox.build_image)
    engineer = MotionEngineer(root, workspace.root / ".opencode-state")
    renderer = GeneratedSceneRenderer(root, sandbox)
    semantic_director = SemanticDirectorQA()
    visual_qa = MotionVisualQA()
    source_meta = brief.get("source") or {}
    attempts = []
    feedback = str(brief.get("user_comment") or "")[:1500]
    last = None
    concept = brief.get("visual_concept") or {}
    from ..scene_graph_v2 import VisualConcept
    concept_model = VisualConcept.model_validate(concept)
    try:
        semantic = await semantic_director.review(
            workspace, model_id, concept_model,
            str(brief.get("spoken_evidence") or ""),
            str(brief.get("transcript_excerpt") or ""),
            str(brief.get("mode") or "overlay"),
        )
    except Exception as exc:
        semantic = {
            "decision": "revise", "rationale": "Независимая Semantic Director проверка не завершилась; TSX заблокирован.",
            "blocking_issues": ["semantic_director_unavailable"], "error": str(exc)[:500],
            "reviewer_role": "motion-semantic-director",
        }
    semantic_path = workspace.qa_dir / "semantic-director.json"
    semantic_path.write_text(json.dumps(semantic, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if semantic.get("decision") != "approve" and not autopilot:
        manifest = {
            "schema_version": "motion-scene.v1", "scene_id": scene_id,
            "revision": scene_revision, "mode": brief.get("mode"),
            "source_sha256": str((brief.get("source") or {}).get("source_sha256") or ""),
            "status": "concept_omit" if semantic.get("decision") == "omit" else "concept_revise",
            "review_status": "proposed", "semantic_review": semantic,
            "semantic_review_path": str(semantic_path.resolve()),
            "engineer_called": False, "render_created": False,
        }
        manifest_path = workspace.root / "scene-manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return {"status": manifest["status"], "semantic_review": semantic,
                "workspace": str(workspace.root), "manifest_path": str(manifest_path), "manifest": manifest}
    if semantic.get("decision") != "approve":
        feedback = (
            "AUTOPILOT: the independent Semantic Director raised this issue before TSX generation. "
            "Produce a concrete visual treatment of the already user-approved scene that addresses "
            "the feedback; do not silently omit, change timing, or replace the source. Reviewer feedback: "
            + json.dumps({"decision": semantic.get("decision"), "rationale": semantic.get("rationale"),
                          "blocking_issues": semantic.get("blocking_issues") or []}, ensure_ascii=False)[:2000]
        )

    for attempt in range(max(1, min(3, int(max_attempts)))):
        if cancel_event.is_set():
            raise RuntimeError("scene generation cancelled")
        codegen = await engineer.generate(
            workspace, model_id, cancel_event,
            progress_cb=lambda stage, progress, detail: progress_cb(stage, progress, detail) if progress_cb else None,
            comment=feedback,
        )
        if progress_cb:
            progress_cb("scene_build", 35, "TypeScript build и isolated Remotion render")
        render = await asyncio.to_thread(
            renderer.render,
            workspace, Path(str(source_video)),
            int(brief["start_ms"]), int(brief["end_ms"]),
            int(source_meta["width"]), int(source_meta["height"]),
            int(source_meta["fps_num"]), int(source_meta["fps_den"]),
            str(brief.get("mode") or "overlay"),
        )
        machine_qa = render["qa"]
        if machine_qa.get("status") != "pass":
            feedback = "Machine QA blocking issues: " + json.dumps(machine_qa.get("blocking_issues"), ensure_ascii=False)[:2000]
            attempts.append({"attempt": attempt + 1, "code_sha256": codegen["source_sha256"], "machine_qa": machine_qa, "status": "revise"})
            if attempt + 1 < max(1, min(3, int(max_attempts))):
                continue
            last = {**render, "engineer": codegen, "status": "needs_manual_review"}
            break

        visual = await visual_qa.review(
            workspace, model_id, machine_qa, semantic, comment=feedback,
        )
        attempts.append({
            "attempt": attempt + 1,
            "code_sha256": codegen["source_sha256"],
            "machine_qa": machine_qa,
            "visual_qa": visual,
            "status": visual.get("status"),
        })
        feedback = json.dumps({
            "blocking_issues": visual.get("blocking_issues") or [],
            "creative_notes": visual.get("creative_notes") or [],
        }, ensure_ascii=False)
        visual_status = visual.get("status")
        ready_status = (
            "ready_for_review" if visual_status == "pass" else
            "ready_for_manual_review" if visual_status == "manual_review" else
            "needs_manual_review"
        )
        last = {**render, "engineer": codegen, "visual_qa": visual, "status": ready_status}
        if visual_status in {"pass", "manual_review", "blocked"}:
            break

    if last is None:
        raise RuntimeError("scene generation ended without QA result")
    manifest_path = workspace.root / "scene-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest.update({
        "status": last["status"],
        "review_status": "proposed",
        "engineer_model": model_id,
        "source_video": str(Path(source_video).resolve()),
        "attempts": attempts,
        "semantic_review": semantic,
        "semantic_review_path": str(semantic_path.resolve()),
        "visual_qa": last.get("visual_qa"),
        "approved_at": None,
    })
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if progress_cb:
        progress_cb("ready_for_review", 99, "Реальный scene preview готов к согласованию")
    return {**last, "workspace": str(workspace.root), "manifest_path": str(manifest_path), "manifest": manifest}
