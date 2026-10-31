import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from motion.generative.phase1 import generate_reviewable_scene
from motion.generative.engineer import MotionEngineer
from motion.generative.semantic_director import CRITERIA, CRITERION_EVIDENCE_FIELDS, SemanticDirectorReport, missing_input_conflicts, parse_semantic_report
from motion.models import SceneArtifactReviewInput
from motion.scene_graph_v2 import VisualConcept
from motion.service import MotionError, MotionService


def concept(spoken, takeaway, subjects, actions, metaphor, opening, transformation, payoff, role, reason, assets=None):
    return {
        "spoken_meaning": spoken, "viewer_takeaway": takeaway,
        "visual_subjects": subjects, "visual_actions": actions,
        "visual_metaphor": metaphor, "opening_state": opening,
        "transformation": transformation, "payoff": payoff,
        "source_video_role": role, "reason_to_animate": reason,
        "asset_requirements": assets or [{
            "asset_id": "none", "kind": "none", "subject_id": "none",
            "description": "No external assets are needed for this scene.", "required": False,
        }],
    }


class SemanticScenarioTests(unittest.TestCase):
    def test_process_comparison_interface_and_numeric_concepts_have_distinct_evidence(self):
        scenarios = [
            concept("Вода проходит через фильтр и попадает в чашку.",
                    "Фильтр отделяет зёрна от готового напитка.",
                    ["кофейные зёрна", "бумажный фильтр", "чашка"],
                    ["зёрна остаются в фильтре", "вода проходит в чашку"],
                    "Фильтр физически отделяет частицы от жидкости.",
                    "Зёрна и пустая чашка стоят рядом.",
                    "Вода проходит через зёрна и бумагу.",
                    "В чашке остаётся напиток, а зёрна остаются в фильтре.",
                    "Говорящий остаётся видимым и объясняет процесс.",
                    "Смена положения показывает последовательность фильтрации."),
            concept("Сравним массу стальной и керамической кружки.",
                    "Стальная кружка тяжелее керамической.",
                    ["стальная кружка", "керамическая кружка", "весы"],
                    ["весы принимают каждую кружку", "стрелка отклоняется к тяжёлой кружке"],
                    "Одна пара весов сравнивает два названных предмета.",
                    "Две кружки стоят по краям пустых весов.",
                    "Кружки по очереди оказываются на весах.",
                    "Стрелка показывает более тяжёлую стальную кружку.",
                    "Исходное видео остаётся фоном для предметов.",
                    "Последовательное взвешивание яснее статичной пары."),
            concept("Нажмите кнопку экспорта на экране, чтобы сохранить файл.",
                    "Видимая кнопка запускает сохранение файла.",
                    ["кнопка экспорта из исходной записи", "индикатор сохранения из записи"],
                    ["курсор нажимает показанную кнопку", "индикатор подтверждает сохранение"],
                    "Повторяется только действие из реальной записи интерфейса.",
                    "На исходном экране видна неактивная кнопка экспорта.",
                    "Курсор нажимает кнопку и экран показывает подтверждение.",
                    "В интерфейсе отображается сохранённый файл.",
                    "Исходный экран остаётся видимым как точный референт UI.",
                    "Движение курсора и состояния интерфейса объясняют действие."),
            concept("Показатель вырос с 25 до 40 процентов.",
                    "Новое значение 40 процентов выше исходных 25 процентов.",
                    ["столбец 25 процентов", "столбец 40 процентов", "шкала диаграммы"],
                    ["исходный столбец останавливается на 25", "новый столбец растёт до 40"],
                    "Столбцы кодируют только два значения из сказанного измерения.",
                    "Шкала пуста и ждёт двух значений.",
                    "Столбцы поднимаются ровно до 25 и 40 процентов.",
                    "Оба произнесённых значения видны рядом; новый столбец выше исходного.",
                    "Говорящий остаётся видимым рядом с диаграммой.",
                    "Рост значения понятнее через изменение высоты столбца.",
                    [{"asset_id":"chart","kind":"svg","subject_id":"chart","description":"SVG-диаграмма из двух подтверждённых измерений.","required":True}]),
        ]
        for candidate in scenarios:
            self.assertIsInstance(VisualConcept.model_validate(candidate), VisualConcept)

    def test_abstract_cat_dog_nodes_are_blocked_before_engineer_and_render(self):
        bad_concept = concept(
            "Кошечки и собачки бегут вместо таймлайна внизу.",
            "Нужно собрать процесс в одну схему.",
            ["кошечки", "собачки", "abstract gold dots"],
            ["dots appear in groups", "a central node pulses"],
            "Несвязанные точки якобы показывают названных животных.",
            "На тёмном фоне появляются отдельные точки.",
            "Точки размножаются вокруг центрального узла.",
            "Абстрактные узлы пульсируют под подписями.",
            "Исходное видео заменяется на полноэкранную схему.",
            "Небольшое изменение точек создаёт достаточное движение.",
        )
        brief = {
            "start_ms": 1000, "end_ms": 4500, "mode": "scene_takeover",
            "spoken_evidence": "кошечки и собачки бегут вместо таймлайна",
            "visual_concept": bad_concept,
            "source": {"width": 360, "height": 640, "fps_num": 24, "fps_den": 1},
        }
        report = {
            "decision": "revise", "rationale": "Ни точки, ни центральный узел не изображают кошек или собак.",
            "blocking_issues": ["unrepresented_visual_subjects"],
        }
        with tempfile.TemporaryDirectory() as temp:
            with patch("motion.generative.phase1.SemanticDirectorQA.review", new=AsyncMock(return_value=report)), \
                 patch.object(MotionEngineer, "generate", new_callable=AsyncMock) as engineer:
                result = asyncio.run(generate_reviewable_scene(
                    Path(__file__).resolve().parent, Path(temp), "motion_" + "a" * 32,
                    "abstract-cats-dogs", 1, "openai/test-model", brief,
                    Path(temp) / "unused-source.mp4", [], max_attempts=1,
                ))
        self.assertEqual(result["status"], "concept_revise")
        self.assertFalse(result["manifest"]["engineer_called"])
        self.assertFalse(result["manifest"]["render_created"])
        engineer.assert_not_awaited()

    def test_semantic_report_cannot_approve_an_unclear_criterion(self):
        report = {
            "decision": "approve", "rationale": "Every object has a supported meaning and action.",
            "criteria": {key: {"result": "pass", "rationale": "The concept matches transcript and rendered evidence.", "evidence_fields": sorted(CRITERION_EVIDENCE_FIELDS[key])[:2]} for key in CRITERIA},
        }
        self.assertEqual(parse_semantic_report(__import__("json").dumps(report)).decision, "approve")
        report["criteria"]["objects_understandable_without_labels"]["result"] = "unclear"
        with self.assertRaises(Exception):
            SemanticDirectorReport.model_validate(report)

    def test_director_cannot_claim_nonempty_dossier_fields_are_missing(self):
        candidate = concept("Вода проходит через фильтр.", "Фильтр отделяет частицы от напитка.",
                            ["кофейные зёрна", "бумажный фильтр", "чашка"],
                            ["вода проходит через фильтр", "частицы остаются в бумаге"],
                            "Фильтр отделяет частицы от жидкости.", "Пустая чашка стоит под фильтром.",
                            "Вода проходит через зёрна и бумагу.", "В чашке остаётся напиток.",
                            "Говорящий остаётся видимым.", "Поток объясняет последовательность.")
        data = {"decision":"revise","rationale":"Some dossier fields are not provided.","criteria":{}}
        for key in CRITERIA:
            data["criteria"][key] = {
                "result":"unclear", "rationale":"The cited fields are not provided in the dossier.",
                "evidence_fields":sorted(CRITERION_EVIDENCE_FIELDS[key])[:2],
            }
        report = SemanticDirectorReport.model_validate(data)
        conflicts = missing_input_conflicts(report, VisualConcept.model_validate(candidate),
            "Вода проходит через фильтр.", "Вода проходит через фильтр.",
            {"start_ms":1000,"end_ms":4500,"mode":"overlay"}, 2)
        self.assertGreaterEqual(len(conflicts), 5)

    def test_final_render_cannot_fall_back_to_unreviewed_typed_graph_scene(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            service = MotionService(root / "montage_work", Path(__file__).resolve().parent,
                                    lambda *_: {}, lambda: [], lambda _: "job")
            project = {"id": "motion_" + "b" * 32, "generated_scene_artifacts": []}
            graph_path = service._project_dir(project["id"]) / "revisions" / "0001" / "scene_graph_v2.json"
            graph_path.parent.mkdir(parents=True)
            graph_path.write_text('{"schema_version":"motion-plan.v2","scenes":[{"scene_id":"semantic-a","mode":"overlay","review_status":"accepted"}]}', encoding="utf-8")
            plan = {"scenes":[{"scene_id":"semantic-a","effect_type":"kinetic_sequence","review_status":"accepted"}]}
            with self.assertRaisesRegex(MotionError, "Semantic Director"):
                service._require_generated_scene_coverage(project, 1, plan)

    def test_video_unsupported_review_requires_manual_acceptance_not_auto_accept(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            service = MotionService(root / "montage_work", Path(__file__).resolve().parent,
                                    lambda *_: {}, lambda: [], lambda _: "job")
            project_id = "motion_" + "c" * 32
            service.repository.create_project({
                "id": project_id, "source_job_id": "parent", "source_fingerprint": "sha256:" + "d" * 64,
                "status": "approved",
            })
            service.repository.update_project(project_id, approved_revision=2, generated_scene_artifacts=[{
                "scene_id":"scene-a", "scene_revision":1, "design_revision":2,
                "mode":"overlay", "status":"ready_for_manual_review", "review_status":"proposed",
                "semantic_decision":"approve", "machine_qa_status":"pass", "qa_status":"manual_review",
            }])
            with self.assertRaisesRegex(MotionError, "неуспешным QA"):
                service.review_generated_scene(project_id,"scene-a",SceneArtifactReviewInput(
                    expected_revision=2,scene_revision=1,decision="accept",request_id="auto-refuse"))
            result=service.review_generated_scene(project_id,"scene-a",SceneArtifactReviewInput(
                expected_revision=2,scene_revision=1,decision="accept_manual",request_id="human-confirmed"))
            self.assertEqual(result["review_status"],"accepted")


if __name__ == "__main__":
    unittest.main()
