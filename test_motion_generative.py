import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from motion.generative.sandbox import DockerSceneSandbox
from motion.generative.scene_renderer import GeneratedSceneRenderer, _opaque_coverage_by_frame, composition_coverage_checks
from motion.generative.workspace import SceneWorkspace, SceneWorkspaceError
from motion.source_snapshot import probe_video


def visual_concept():
    return {
        "spoken_meaning":"Файл сначала проверяется до обработки.",
        "viewer_takeaway":"Без успешной проверки обработка не начинается.",
        "visual_subjects":["исходный видеофайл", "проверочная отметка"],
        "visual_actions":["файл проходит проверку", "отметка появляется после результата"],
        "visual_metaphor":"Проверочная отметка подтверждает готовность файла.",
        "opening_state":"Видео лежит перед незапущенной проверкой.",
        "transformation":"Проверка запускается и завершается подтверждением.",
        "payoff":"Отмеченный файл готов к обработке.",
        "source_video_role":"Исходник остаётся виден, пока объясняется проверка.",
        "reason_to_animate":"Смена состояния показывает порядок этапов.",
        "asset_requirements":[{"asset_id":"file","kind":"svg","subject_id":"file","description":"Локальный символ видеофайла.","required":True}],
    }


class SceneWorkspaceTests(unittest.TestCase):
    def test_workspace_contains_only_brief_selected_skills_sdk_and_generated_area(self):
        project_root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temp:
            workspace = SceneWorkspace.create(
                project_root, Path(temp), "motion_" + "a" * 32, "fixture-scene", 1,
                {"start_ms": 1000, "end_ms": 4500, "source": {"width": 720, "height": 1280}, "visual_concept": visual_concept()},
                ["video-graphics", "video-kinetic-typography", "video-data-motion"], [],
            )
            self.assertTrue((workspace.root / "scene-brief.json").is_file())
            self.assertTrue((workspace.generated_src / "SceneSDK.tsx").is_file())
            self.assertTrue((workspace.root / ".opencode" / "agents" / "motion-engineer.md").is_file())
            self.assertTrue((workspace.root / ".opencode" / "agents" / "motion-semantic-director.md").is_file())
            self.assertEqual((workspace.root / "asset-plan.json").is_file(), True)
            copied = sorted(p.name for p in (workspace.root / ".opencode" / "skills").iterdir())
            self.assertEqual(copied, ["video-data-motion", "video-graphics", "video-kinetic-typography"])
            self.assertFalse((workspace.root / "source" / "input.mp4").exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is required for frame-accurate alpha coverage QA")
    def test_overlay_occlusion_guard_scans_every_frame_not_only_contact_sheet_samples(self):
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory() as temp:
            overlay = Path(temp) / "sparse-opaque.mov"
            vf = "format=yuva444p10le,geq=lum=0:cb=512:cr=512:a=if(eq(N\\,5)\\,1023\\,0)"
            subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "nullsrc=s=64x64:r=10:d=1",
                 "-vf", vf, "-c:v", "prores_ks", "-profile:v", "4", "-pix_fmt", "yuva444p10le", "-an", str(overlay)],
                capture_output=True, text=True, timeout=60, check=True,
            )
            coverage = _opaque_coverage_by_frame(overlay)
        self.assertEqual(len(coverage), 10)
        self.assertGreater(coverage[5], 0.9)
        self.assertFalse(composition_coverage_checks(max(coverage), "overlay")["overlay_never_hides_entire_source"])
        self.assertTrue(composition_coverage_checks(max(coverage), "scene_takeover")["takeover_has_full_frame_visual"])
        self.assertFalse(composition_coverage_checks(0.0, "overlay", 1.0)["overlay_never_hides_entire_source"])

    def test_static_guard_rejects_network_and_dynamic_execution(self):
        project_root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temp:
            workspace = SceneWorkspace.create(
                project_root, Path(temp), "motion_" + "b" * 32, "fixture-scene", 1,
                {"start_ms": 1000, "end_ms": 4500}, ["video-graphics"], [],
            )
            source = workspace.generated_src / "Scene.tsx"
            source.write_text('export const GeneratedScene = () => fetch("https://example.com");', encoding="utf-8")
            with self.assertRaisesRegex(SceneWorkspaceError, "forbidden"):
                workspace.validate_generated_files()

    def test_local_svg_assets_are_allowed_but_embedded_code_and_remote_refs_are_not(self):
        project_root = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as temp:
            workspace = SceneWorkspace.create(
                project_root, Path(temp), "motion_" + "e" * 32, "svg-scene", 1,
                {"start_ms": 0, "end_ms": 1200}, [], [],
            )
            source = workspace.generated_src / "Scene.tsx"
            source.write_text("export const GeneratedScene = () => null;", encoding="utf-8")
            svg = workspace.generated_assets / "object.svg"
            svg.write_text('<svg xmlns="http://www.w3.org/2000/svg"><circle cx="10" cy="10" r="5"/></svg>', encoding="utf-8")
            workspace.validate_generated_files()
            svg.write_text('<svg><script>alert(1)</script></svg>', encoding="utf-8")
            with self.assertRaisesRegex(SceneWorkspaceError, "SVG contains"):
                workspace.validate_generated_files()


@unittest.skipUnless(
    os.environ.get("AUTOMONTAGE_RUN_SCENE_SANDBOX") == "1"
    and shutil.which("docker"),
    "set AUTOMONTAGE_RUN_SCENE_SANDBOX=1 to run the isolated Docker scene proof",
)
class DockerScenePhase1SmokeTests(unittest.TestCase):
    def test_original_tsx_builds_in_networkless_runner_and_previews_on_source(self):
        project_root = Path(__file__).resolve().parent
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory(dir=project_root / "montage_work") as temp:
            root = Path(temp)
            source = root / "master.mp4"
            subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "color=c=0x202830:s=360x640:r=24:d=2",
                 "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
                 "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "20",
                 "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k", str(source)],
                check=True, capture_output=True, timeout=90,
            )
            workspace = SceneWorkspace.create(
                project_root, root / "montage_work", "motion_" + "c" * 32, "fixture-scene", 1,
                {"start_ms": 0, "end_ms": 1500, "source": {"width": 360, "height": 640}},
                ["video-kinetic-typography"], [],
            )
            (workspace.generated_src / "Scene.tsx").write_text(
                """import React from 'react';
import {AbsoluteFill, interpolate, useCurrentFrame} from 'remotion';
import {SceneCanvas} from './SceneSDK';
export const GeneratedScene: React.FC = () => {
  const frame = useCurrentFrame();
  const x = interpolate(frame, [0, 24, 60], [-80, 80, 220], {extrapolateRight: 'clamp'});
  const opacity = interpolate(frame, [0, 10, 30], [0, 1, 1], {extrapolateRight: 'clamp'});
  return <SceneCanvas><AbsoluteFill style={{alignItems:'center',justifyContent:'center'}}>
    <div style={{transform:`translateX(${x}px)`,opacity,color:'#f4c95d',fontSize:56,fontWeight:900,fontFamily:'Arial'}}>
      PROCESS → RESULT
    </div>
  </AbsoluteFill></SceneCanvas>;
};
""", encoding="utf-8",
            )
            source_info = probe_video(source)
            sandbox = DockerSceneSandbox(project_root)
            renderer = GeneratedSceneRenderer(project_root, sandbox)
            result = renderer.render(
                workspace, source, 200, 1700, 360, 640, 24, 1,
            )
            self.assertEqual(result["status"], "ready_for_review", repr(result["qa"]))
            self.assertTrue(Path(result["preview_path"]).is_file())
            self.assertEqual(result["qa"]["status"], "pass")

    def test_opaque_full_frame_is_rejected_as_overlay_and_registered_as_takeover(self):
        project_root = Path(__file__).resolve().parent
        ffmpeg = shutil.which("ffmpeg") or "ffmpeg"
        with tempfile.TemporaryDirectory(dir=project_root / "montage_work") as temp:
            root = Path(temp)
            source = root / "master.mp4"
            subprocess.run(
                [ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
                 "-f", "lavfi", "-i", "color=c=0x303840:s=360x640:r=24:d=1.5",
                 "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1.5",
                 "-shortest", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                 "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
                 "-c:a", "aac", "-b:a", "96k", str(source)],
                check=True, capture_output=True, timeout=90,
            )
            sandbox = DockerSceneSandbox(project_root)
            renderer = GeneratedSceneRenderer(project_root, sandbox)
            for mode in ("overlay", "scene_takeover"):
                workspace = SceneWorkspace.create(
                    project_root, root / "montage_work", "motion_" + ("f" if mode == "overlay" else "e") * 32,
                    "opaque-" + mode, 1,
                    {"start_ms": 0, "end_ms": 1500, "mode": mode, "source": {"width": 360, "height": 640}}, [], [],
                )
                (workspace.generated_src / "Scene.tsx").write_text(
                    "import React from 'react';\nimport {AbsoluteFill} from 'remotion';\n"
                    "export const GeneratedScene: React.FC = () => <AbsoluteFill style={{backgroundColor:'#10151F'}}/>;\n",
                    encoding="utf-8",
                )
                result = renderer.render(workspace, source, 0, 1500, 360, 640, 24, 1, mode)
                if mode == "overlay":
                    self.assertEqual(result["qa"]["status"], "revise")
                    self.assertFalse(result["qa"]["composition_checks"]["overlay_never_hides_entire_source"])
                else:
                    self.assertEqual(result["qa"]["status"], "pass", repr(result["qa"]))
                    self.assertTrue(result["qa"]["composition_checks"]["takeover_has_full_frame_visual"])


if __name__ == "__main__":
    unittest.main()
