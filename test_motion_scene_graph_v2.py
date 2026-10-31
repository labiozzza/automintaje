import unittest
from pathlib import Path

from pydantic import ValidationError

from motion.models import MotionPlan
from motion.service import MotionService, bind_motion_plan_v2_source
from motion.scene_graph_v2 import (
    GraphLayer,
    GraphRect,
    MotionPlanV2,
    MotionTrack,
    SceneGraph,
    StyleBible,
    VisualConcept,
)
from motion.generative.semantic_director import CRITERIA, CRITERION_EVIDENCE_FIELDS, SemanticDirectorReport, semantic_preflight
from motion.skills.registry import load_registry, route_scene_skills, route_skills


def concept(**changes):
    value = {
        "spoken_meaning": "Сначала проверяем исходный видеофайл перед обработкой.",
        "viewer_takeaway": "Проверка должна завершиться до начала обработки.",
        "visual_subjects": ["исходный видеофайл", "проверочный экран", "зелёная отметка"],
        "visual_actions": ["файл проходит проверку", "отметка загорается после результата"],
        "visual_metaphor": "Проверочная станция показывает, что файл допущен к следующему этапу.",
        "opening_state": "Исходный видеофайл ожидает у выключенной проверочной станции.",
        "transformation": "Станция анализирует файл и выдаёт подтверждённую зелёную отметку.",
        "payoff": "Файл с отметкой готов к следующему этапу обработки.",
        "source_video_role": "Говорящий остаётся видимым, потому что он поясняет действие.",
        "reason_to_animate": "Порядок проверки и результат понятны только через изменение состояния.",
        "asset_requirements": [
            {"asset_id": "source-file", "kind": "svg", "subject_id": "source-file", "description": "Простой узнаваемый символ видеофайла.", "required": True},
        ],
    }
    value.update(changes)
    return value


def graph_fixture():
    return MotionPlanV2(
        source_job_id="fixture_job",
        source_fingerprint="sha256:" + "a" * 64,
        revision=3,
        duration_ms=5000,
        output={"width": 720, "height": 1280, "fps_num": 30, "fps_den": 1},
        style_bible={"style_id": "editorial-kinetic", "accent": "#F4C95D", "ink": "#FFFFFF"},
        scenes=[SceneGraph(
            scene_id="process-a",
            start_ms=1000,
            end_ms=3500,
            semantic_goal="Show a process as sequential states.",
            spoken_evidence="сначала проверяем исходник",
            visual_concept=concept(),
            skills_used=["video-kinetic-typography", "video-graphics"],
            placement={"x": 0.5, "y": 0.22, "w": 0.72, "h": 0.12, "anchor": "center"},
            layers=[
                GraphLayer(
                    id="title", kind="text", text="ИСХОДНИК", color="ink",
                    geometry=GraphRect(x=0.08, y=0.08, w=0.72, h=0.48),
                ),
                GraphLayer(
                    id="line", kind="line", shape="underline", color="accent",
                    geometry=GraphRect(x=0.08, y=0.78, w=0.84, h=0.1),
                ),
            ],
            tracks=[
                MotionTrack(layer_id="title", property="opacity", keyframes=[
                    {"at_ms": 0, "value": 0}, {"at_ms": 260, "value": 1},
                ]),
                MotionTrack(layer_id="line", property="draw_progress", keyframes=[
                    {"at_ms": 160, "value": 0}, {"at_ms": 620, "value": 1},
                ]),
                MotionTrack(layer_id="title", property="x", keyframes=[
                    {"at_ms": 0, "value": -0.08}, {"at_ms": 360, "value": 0.02},
                ]),
            ],
        )],
    )


class MotionSceneGraphV2Tests(unittest.TestCase):
    def test_server_binding_repairs_model_source_identity_before_strict_validation(self):
        raw = graph_fixture().model_dump(mode="json")
        raw.update({
            "source_job_id": "wrong-job", "source_fingerprint": "wrong-fingerprint",
            "revision": 99, "duration_ms": 4000,
        })
        project = {
            "source_job_id": "montage-42", "source_fingerprint": "sha256:" + "b" * 64,
            "source_metadata": {"duration_ms": 5000},
        }
        bound, corrected = bind_motion_plan_v2_source(raw, project, 3)
        graph = MotionPlanV2.model_validate(bound)
        self.assertEqual(graph.source_job_id, "montage-42")
        self.assertEqual(graph.source_fingerprint, project["source_fingerprint"])
        self.assertEqual(graph.revision, 3)
        self.assertEqual(graph.duration_ms, 5000)
        self.assertEqual(corrected, ["source_job_id", "source_fingerprint", "revision", "duration_ms"])

    def test_typed_graph_compiles_to_the_legacy_remotion_contract(self):
        graph = graph_fixture()
        compiled = graph.compile_legacy_plan()
        loaded = MotionPlan.model_validate(compiled.model_dump(mode="json"))
        scene = loaded.scenes[0]
        self.assertEqual(loaded.revision, 3)
        self.assertEqual(scene.effect_type, "kinetic_sequence")
        self.assertEqual(scene.content["motion_graph"]["version"], 2)
        self.assertEqual([track["property"] for track in scene.content["motion_graph"]["tracks"]], ["opacity", "draw_progress", "x"])

    def test_tracks_must_reference_known_layers_and_fit_scene_duration(self):
        with self.assertRaises(ValidationError):
            SceneGraph(
                scene_id="invalid", start_ms=100, end_ms=1000,
                semantic_goal="Invalid reference", placement={"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.2},
                visual_concept=concept(),
                layers=[GraphLayer(id="shape", kind="shape", shape="circle", geometry={"x": 0, "y": 0, "w": 1, "h": 1})],
                tracks=[MotionTrack(layer_id="missing", property="scale", keyframes=[{"at_ms": 0, "value": 1}, {"at_ms": 100, "value": 1.2}])],
            )

        with self.assertRaises(ValidationError):
            MotionTrack(layer_id="shape", property="opacity", keyframes=[{"at_ms": 200, "value": 0}, {"at_ms": 100, "value": 1}])

    def test_generated_bounds_and_missing_line_primitive_are_normalized_safely(self):
        raw = graph_fixture().model_dump(mode="json")
        scene = raw["scenes"][0]
        scene["placement"].update({"x": 0.1, "w": 0.8, "y": 0.02, "h": 0.18})
        scene["layers"][1]["geometry"].update({"x": 0.9, "w": 0.5})
        scene["layers"][1].pop("shape")
        scene["tracks"].append({
            "layer_id": "title", "property": "x", "easing": "ease_out",
            "keyframes": [{"at_ms": 0, "value": -0.08}, {"at_ms": 360, "value": 0.02}],
        })
        plan = MotionPlanV2.model_validate(raw)
        self.assertAlmostEqual(plan.scenes[0].placement.x, 0.4)
        self.assertAlmostEqual(plan.scenes[0].placement.y, 0.09)
        self.assertAlmostEqual(plan.scenes[0].layers[1].geometry.x, 0.5)
        self.assertEqual(plan.scenes[0].layers[1].shape, "underline")
        slide = next(track for track in plan.scenes[0].tracks if track.property == "x")
        self.assertEqual(slide.keyframes[0].value, -0.08)

    def test_archive_registry_integrity_and_router_only_offer_executors(self):
        root = Path(__file__).resolve().parent
        registry = load_registry(root)
        self.assertEqual(registry["skill_count"], 36)
        self.assertEqual(registry["storyboard_count"], 30)
        self.assertTrue(all(item["integrity"] == "verified" for item in registry["skills"]))
        self.assertTrue(any(item["status"] == "reference_only" for item in registry["skills"]))
        selected = route_skills(root, task="kinetic", limit=4)
        self.assertTrue(1 <= len(selected) <= 4)
        self.assertTrue(all(item["executors"] and item["status"] in {"implemented", "partial"} for item in selected))

    def test_skill_references_are_selected_per_scene_from_concept_not_full_transcript(self):
        root = Path(__file__).resolve().parent
        process = route_scene_skills(root, {
            "mode": "overlay",
            "visual_concept": {"spoken_meaning":"show process stages", "visual_subjects":["filter"], "visual_actions":["water passes through filter"]},
        }, style_id="editorial-kinetic", intensity="balanced")
        chart = route_scene_skills(root, {
            "mode": "overlay",
            "visual_concept": {"spoken_meaning":"show measured chart values", "visual_subjects":["bar chart"], "visual_actions":["bar grows to measured value"]},
        }, style_id="editorial-kinetic", intensity="minimal")
        self.assertIn("video-vox-explainer", [item["id"] for item in process])
        self.assertIn("video-data-motion", [item["id"] for item in chart])
        self.assertLessEqual(len(chart), 1)
        self.assertTrue(all(item["executors"] for item in process + chart))

    def test_scene_interval_must_cover_its_exact_spoken_evidence(self):
        graph = graph_fixture()
        analysis = {"transcript":{"segments":[
            {"text":"сначала", "start_ms":11200, "end_ms":11400},
            {"text":"проверяем", "start_ms":11400, "end_ms":11900},
            {"text":"исходник", "start_ms":11900, "end_ms":12300},
        ]}}
        with self.assertRaisesRegex(ValueError, "misses its spoken evidence"):
            MotionService._validate_scene_evidence_timing(graph, analysis)

    def test_typed_concept_and_visible_numeric_labels_require_transcript_evidence(self):
        graph = graph_fixture()
        scene = graph.scenes[0]
        scene.visual_concept.viewer_takeaway = "Показатель изменился с 25 до 40 процентов."
        scene.layers[0].text = "25% → 40%"
        analysis = {"transcript":{"segments":[{"text":"показатель изменился с 25 до 40 процентов", "start_ms":1000, "end_ms":3000}]}}
        MotionService._validate_v2_numeric_evidence(graph, analysis, "")
        scene.visual_concept.payoff = "Диаграмма дополнительно утверждает значение 45 процентов."
        with self.assertRaisesRegex(ValueError, "45"):
            MotionService._validate_v2_numeric_evidence(graph, analysis, "")

    def test_repeated_and_abstract_concepts_are_rejected_before_engineer(self):
        raw = concept()
        raw.update({
            "spoken_meaning": "Нужно собрать схему из объектов и связей.",
            "viewer_takeaway": "Нужно собрать схему из объектов и связей.",
        })
        with self.assertRaises(ValidationError):
            VisualConcept.model_validate(raw)
        raw = concept(visual_subjects=["кружки", "точки"])
        with self.assertRaises(ValidationError):
            VisualConcept.model_validate(raw)

    def test_scene_takeover_is_registered_but_hybrid_is_rejected(self):
        graph = graph_fixture().model_dump(mode="json")
        graph["scenes"][0]["mode"] = "scene_takeover"
        graph["scenes"][0]["visual_concept"]["source_video_role"] = "Исходное изображение временно заменяется, чтобы показать подтверждённый итог."
        plan = MotionPlanV2.model_validate(graph).compile_legacy_plan()
        self.assertEqual(plan.scenes[0].content["motion_graph"]["scene_mode"], "scene_takeover")
        graph["scenes"][0]["mode"] = "hybrid"
        with self.assertRaises(ValidationError):
            MotionPlanV2.model_validate(graph)

    def test_semantic_director_contract_covers_four_nontrivial_scenarios(self):
        scenarios = [
            concept(),
            concept(
                spoken_meaning="Сравним массу двух предметов.", viewer_takeaway="Второй предмет тяжелее первого.",
                visual_subjects=["стальная кружка", "керамическая кружка", "весы"],
                visual_actions=["весы показывают обе кружки", "стрелка смещается к более тяжёлой"],
                visual_metaphor="Одна и та же пара весов сравнивает два реальных предмета.",
                opening_state="Две кружки стоят по сторонам пустых весов.",
                transformation="Кружки по очереди ставятся на весы и сравниваются.",
                payoff="Весы показывают, какая кружка тяжелее.",
            ),
            concept(
                spoken_meaning="Нажмите кнопку экспорта, чтобы сохранить готовый файл.",
                viewer_takeaway="Экспорт выполняется через видимую кнопку и сохраняет файл.",
                visual_subjects=["кнопка экспорта на предоставленном экране", "индикатор сохранения"],
                visual_actions=["курсор нажимает кнопку", "индикатор подтверждает сохранение"],
                visual_metaphor="Повторяется только показанное в исходном интерфейсе действие.",
                opening_state="Исходный экран показывает кнопку экспорта без выбранного действия.",
                transformation="Кнопка нажимается и появляется индикатор сохранения из записи экрана.",
                payoff="Готовый файл отмечен как сохранённый.",
                source_video_role="Исходная запись интерфейса остаётся видна как источник достоверных деталей.",
                asset_requirements=[{"asset_id":"screen","kind":"source_frame","subject_id":"screen","description":"Подтверждённый кадр исходной записи интерфейса.","required":True}],
            ),
            concept(
                spoken_meaning="Доля выросла с 25 процентов до 40 процентов.",
                viewer_takeaway="Показатель вырос с 25 процентов до 40 процентов.",
                visual_subjects=["столбчатая диаграмма показателя", "столбец 25 процентов", "столбец 40 процентов"],
                visual_actions=["первый столбец фиксируется на 25 процентах", "второй растёт до 40 процентов"],
                visual_metaphor="Два столбца кодируют только прямо сказанные измеренные значения.",
                opening_state="На шкале появляется пустое место для исходного и нового значения.",
                transformation="Столбцы поднимаются ровно до подписанных значений 25 и 40 процентов.",
                payoff="Оба произнесённых измерения видны рядом; новый столбец выше исходного.",
                asset_requirements=[{"asset_id":"chart","kind":"svg","subject_id":"chart","description":"Локальная SVG-диаграмма только с подтверждёнными значениями.","required":True}],
            ),
        ]
        self.assertEqual(len(scenarios), 4)
        for item in scenarios:
            report = semantic_preflight(VisualConcept.model_validate(item), "overlay")
            self.assertEqual(report["decision"], "review_required")
        self.assertEqual(len(CRITERIA), 7)

    def test_approved_semantic_report_requires_all_seven_clear_checks(self):
        report = {
            "decision": "approve", "rationale": "All scene subjects and actions match the spoken fragment.",
            "criteria": {key: {"result": "pass", "rationale": "The transcript and concept directly support this check.", "evidence_fields": sorted(CRITERION_EVIDENCE_FIELDS[key])[:2]} for key in CRITERIA},
        }
        self.assertEqual(SemanticDirectorReport.model_validate(report).decision, "approve")
        report["criteria"][CRITERIA[2]]["result"] = "unclear"
        with self.assertRaises(ValidationError):
            SemanticDirectorReport.model_validate(report)


if __name__ == "__main__":
    unittest.main()
