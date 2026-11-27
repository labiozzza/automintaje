import json
import os
import subprocess
import shutil
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

import asyncio
from PIL import Image, ImageChops, ImageDraw, ImageStat
from starlette.requests import Request

from montage import elementary

try:
    import app as app_module
except ModuleNotFoundError as exc:
    app_module = None
    APP_IMPORT_ERROR = str(exc)
else:
    APP_IMPORT_ERROR = ""


class ElementaryToolsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_brief_keeps_user_copy_and_server_output_path(self):
        output = self.root / "image.png"
        brief_path = self.root / "brief.json"
        elementary.write_brief(
            brief_path,
            exact_text="Точная фраза!",
            visual_direction="Точная фраза!",
            reference_path=None,
            output_path=output,
            index=3,
            style_seed="variant-job-a",
        )
        brief = json.loads(brief_path.read_text(encoding="utf-8"))
        self.assertEqual(brief["exact_overlay_text"], "Точная фраза!")
        self.assertEqual(brief["output_path"], str(output.resolve()))
        self.assertEqual(brief["platform_safe_zone"]["x_percent"], [12, 88])
        self.assertTrue(any("diagram" in item for item in brief["requirements"]))
        self.assertTrue(any("Do not draw any text" in item for item in brief["requirements"]))
        self.assertEqual(brief["style_source"], "random_no_reference")
        self.assertEqual(brief["style_seed"], "variant-job-a")

    def test_no_reference_uses_a_random_seeded_nonfinancial_style_permutation(self):
        briefs = [elementary.write_brief(
            self.root / f"brief_{index}.json", exact_text="Затраты выше доходов", visual_direction="Затраты выше доходов",
            reference_path=None, output_path=self.root / f"out_{index}.png", index=index, style_seed="random-job-a",
        ) for index in range(elementary.VARIANT_COUNT)]
        payloads = [json.loads(path.read_text(encoding="utf-8")) for path in briefs]
        directions = [item["art_direction"] for item in payloads]
        self.assertEqual(len(set(directions)), elementary.VARIANT_COUNT)
        self.assertTrue(all(item["style_source"] == "random_no_reference" for item in payloads))
        self.assertTrue(all(not any(word in direction.casefold() for word in ("money", "coin", "wallet", "calculator", "savings")) for direction in directions))
        self.assertEqual([item["variant_number"] for item in payloads], list(range(1, elementary.VARIANT_COUNT + 1)))
        other_job = elementary.write_brief(
            self.root / "other_job.json", exact_text="Затраты выше доходов", visual_direction="Затраты выше доходов",
            reference_path=None, output_path=self.root / "other_job.png", index=0, style_seed="random-job-b",
        )
        self.assertNotEqual(json.loads(other_job.read_text(encoding="utf-8"))["art_direction"], directions[0])

    def test_uploaded_reference_is_the_only_style_anchor(self):
        reference = self.root / "reference.jpg"
        Image.new("RGB", (120, 180), (10, 30, 170)).save(reference)
        payloads = []
        for index in range(3):
            path = elementary.write_brief(
                self.root / f"ref_brief_{index}.json", exact_text="Стильный текст", visual_direction="Стильный текст",
                reference_path=reference, output_path=self.root / f"ref_out_{index}.png", index=index,
                style_seed=f"reference-job-{index}",
            )
            payloads.append(json.loads(path.read_text(encoding="utf-8")))
        self.assertTrue(all(item["style_source"] == "user_reference" for item in payloads))
        self.assertEqual(len({item["art_direction"] for item in payloads}), 1)
        self.assertTrue(all(item["reference_image_path"] == str(reference.resolve()) for item in payloads))

    def test_imagegen_uses_restricted_agent_and_validates_artifact(self):
        brief = self.root / "brief.json"
        brief.write_text("{}", encoding="utf-8")
        output = self.root / "raw.png"
        fake_image = Image.new("RGB", (128, 192), "blue")

        def fake_run(command, **_kwargs):
            output.parent.mkdir(parents=True, exist_ok=True)
            fake_image.save(output)
            return subprocess.CompletedProcess(command, 0, stdout="generated", stderr="")

        with mock.patch.object(elementary.opencode_client, "run_agent_command", side_effect=fake_run) as run:
            result = elementary.run_imagegen(brief_path=brief, output_path=output, executable="opencode")
        self.assertEqual(result, Path(os.path.abspath(output)))
        command = run.call_args.args[0]
        self.assertEqual(command[:4], ["opencode", "run", "--agent", "elementary-imagegen"])
        self.assertEqual(command[4:6], ["--file", str(brief.resolve())])
        self.assertIn(str(output.resolve()), command[-1])
        self.assertIn("аргумент `out` инструмента", command[-1])
        self.assertIn("Создай изображение по приложенному брифу", command[-1])
        self.assertNotIn("--auto", command)
        self.assertNotIn("--pure", command)

    def test_imagegen_error_removes_terminal_color_codes(self):
        brief = self.root / "brief.json"
        brief.write_text("{}", encoding="utf-8")
        output = self.root / "raw.png"
        failure = subprocess.CompletedProcess(
            ["opencode"], 1, stdout="", stderr="\x1b[91mError:\x1b[0m File not found"
        )
        with mock.patch.object(elementary.opencode_client, "run_agent_command", return_value=failure):
            with self.assertRaisesRegex(RuntimeError, "File not found") as raised:
                elementary.run_imagegen(brief_path=brief, output_path=output, executable="opencode")
        self.assertNotIn("\x1b", str(raised.exception))

    def test_missing_image_error_includes_agent_response(self):
        brief = self.root / "brief.json"
        brief.write_text("{}", encoding="utf-8")
        output = self.root / "raw.png"
        result = subprocess.CompletedProcess(
            ["opencode"], 0, stdout="No output path was provided", stderr=""
        )
        with mock.patch.object(elementary.opencode_client, "run_agent_command", return_value=result):
            with self.assertRaisesRegex(RuntimeError, "No output path was provided"):
                elementary.run_imagegen(brief_path=brief, output_path=output, executable="opencode")

    def test_missing_gpt_imagegen_plugin_error_explains_global_plugin_setup(self):
        brief = self.root / "brief.json"
        brief.write_text("{}", encoding="utf-8")
        output = self.root / "raw.png"
        result = subprocess.CompletedProcess(
            ["opencode"], 1, stdout="", stderr='No tool named "gpt_imagegen"'
        )
        with mock.patch.object(elementary.opencode_client, "run_agent_command", return_value=result):
            with self.assertRaises(RuntimeError) as raised:
                elementary.run_imagegen(brief_path=brief, output_path=output, executable="opencode")

        self.assertIn("gpt_imagegen", str(raised.exception))
        self.assertIn("opencode-gpt-imagegen", str(raised.exception))

    def test_invalid_image_credentials_explain_reauthentication(self):
        brief = self.root / "brief.json"
        brief.write_text("{}", encoding="utf-8")
        output = self.root / "raw.png"
        result = subprocess.CompletedProcess(
            ["opencode"], 1, stdout="",
            stderr="The OpenAI connection's sign-in method (chatgpt-token-sharing) cannot generate images.",
        )
        with mock.patch.object(elementary.opencode_client, "run_agent_command", return_value=result):
            with self.assertRaises(RuntimeError) as raised:
                elementary.run_imagegen(brief_path=brief, output_path=output, executable="opencode")

        self.assertIn("opencode auth login openai --method chatgpt-headless", str(raised.exception))
        self.assertIn("chatgpt-token-sharing", str(raised.exception))

    def test_hosted_image_balance_error_reports_wrong_route_without_retry(self):
        brief = self.root / "brief.json"
        brief.write_text("{}", encoding="utf-8")
        result = subprocess.CompletedProcess(
            ["opencode"], 1, stdout="Image request failed.", stderr=(
                "Image request failed: Insufficient balance. "
                "This request is pay-as-you-go, billed to OpenCode Models credits."
            )
        )
        with mock.patch.object(elementary.opencode_client, "run_agent_command", return_value=result) as run:
            with self.assertRaises(RuntimeError) as raised:
                elementary.run_imagegen(
                    brief_path=brief,
                    output_path=self.root / "raw.png",
                    executable="opencode",
                )

        self.assertIn("hosted image-модель", str(raised.exception))
        self.assertIn("gpt_imagegen", str(raised.exception))
        self.assertIn("pay-as-you-go", str(raised.exception))
        self.assertIn("Пополнять баланс", str(raised.exception))
        run.assert_called_once()

    def test_imagegen_normalizes_alternate_native_output_extension(self):
        brief = self.root / "brief.json"
        brief.write_text("{}", encoding="utf-8")
        output = self.root / "raw.png"

        def fake_run(command, **_kwargs):
            Image.new("RGB", (128, 192), "violet").save(output.with_suffix(".jpg"))
            return subprocess.CompletedProcess(command, 0, stdout="generated", stderr="")

        with mock.patch.object(elementary.opencode_client, "run_agent_command", side_effect=fake_run):
            result = elementary.run_imagegen(brief_path=brief, output_path=output, executable="opencode")

        self.assertEqual(result, output.resolve())
        self.assertTrue(output.is_file())
        self.assertFalse(output.with_suffix(".jpg").exists())
        with Image.open(output) as generated:
            self.assertEqual(generated.format, "PNG")

    def test_project_uses_subscription_image_plugin_not_hosted_model(self):
        project = Path(__file__).resolve().parent
        config = json.loads((project / "opencode.json").read_text(encoding="utf-8"))
        agent = (project / ".opencode" / "agents" / "elementary-imagegen.md").read_text(encoding="utf-8")

        self.assertNotIn("image_generate", config.get("experimental", {}))
        self.assertEqual(config["providers"]["openai"]["models"]["gpt-image-2"]["type"], "image")
        self.assertEqual(
            config["providers"]["openai"]["models"]["gpt-image-2"]["package"],
            "@opencode/ai/providers/openai/images",
        )
        self.assertEqual(
            config["providers"]["openai"]["models"]["gpt-image-2"]["capabilities"]["output"],
            ["image/png", "image/jpeg", "image/webp"],
        )
        self.assertIn("action: gpt_imagegen", agent)
        self.assertIn('resource: "*"', agent)
        self.assertIn("Call `gpt_imagegen` exactly once", agent)
        self.assertIn("`out`", agent)
        self.assertIn("941x1672", agent)
        self.assertNotIn("opencode/grok-imagine-image-2.0", agent)
        self.assertIn("action: read", agent)
        self.assertIn("action: edit", agent)

    def test_imagegen_prefers_latest_desktop_cli_to_path_fallback(self):
        appdata = self.root / "AppData"
        older = appdata / "ai.opencode.desktop" / "cli" / "2.3.2-x64" / "opencode-cli.exe"
        newer = appdata / "ai.opencode.desktop" / "cli" / "2.4.2-x64" / "opencode-cli.exe"
        older.parent.mkdir(parents=True)
        newer.parent.mkdir(parents=True)
        older.touch()
        newer.touch()

        with mock.patch.dict(os.environ, {"APPDATA": str(appdata), "OPENCODE_BIN": ""}):
            with mock.patch.object(elementary.shutil, "which", return_value="opencode.cmd"):
                self.assertEqual(elementary._resolve_opencode_cli(), str(newer))

    def test_imagegen_respects_explicit_cli_override(self):
        with mock.patch.dict(os.environ, {"OPENCODE_BIN": "environment-opencode"}):
            self.assertEqual(
                elementary._resolve_opencode_cli("explicit-opencode"),
                "explicit-opencode",
            )
            self.assertEqual(
                elementary._resolve_opencode_cli(),
                "environment-opencode",
            )

    def test_imagegen_attaches_only_the_user_supplied_reference(self):
        brief = self.root / "brief.json"
        brief.write_text("{}", encoding="utf-8")
        reference = self.root / "reference.png"
        Image.new("RGB", (128, 192), "teal").save(reference)
        output = self.root / "raw.png"

        def fake_run(command, **_kwargs):
            Image.new("RGB", (128, 192), "violet").save(output)
            return subprocess.CompletedProcess(command, 0, stdout="generated", stderr="")

        with mock.patch.object(elementary.opencode_client, "run_agent_command", side_effect=fake_run) as run:
            elementary.run_imagegen(brief_path=brief, output_path=output, reference_path=reference, executable="opencode")
        command = run.call_args.args[0]
        file_arguments = [command[index + 1] for index, item in enumerate(command[:-1]) if item == "--file"]
        self.assertEqual(file_arguments, [str(brief.resolve()), str(reference.resolve())])

    def test_overlay_composes_portrait_with_text_layer(self):
        source = self.root / "source.png"
        output = self.root / "final.jpg"
        Image.new("RGB", (300, 400), (30, 90, 150)).save(source)
        elementary.overlay_exact_text(source, "Точная фраза для изображения", output)
        with Image.open(output) as composed:
            self.assertEqual(composed.size, (1080, 1920))
            self.assertNotEqual(composed.getpixel((540, 1400)), (30, 90, 150))

    def test_wrapping_preserves_every_non_newline_character(self):
        image = Image.new("RGB", (1000, 1000), "white")
        draw = elementary.ImageDraw.Draw(image)
        font = elementary._font(40)
        text = "Точная  фраза 123!"
        lines = elementary._wrap_lines(text, font, draw, 220)
        self.assertEqual("".join(lines), text)

    def test_memory_card_groups_financial_levels_and_keeps_original_copy(self):
        text = (
            "База финансовой грамотности\n"
            "Если ты тратишь больше чем получаешь — уровень финансовых проблем\n"
            "Если тратишь столько же сколько получаешь — финансовое равновесие. Он плох тем, что любое неверное движение возвращает тебя к проблемам\n"
            "Если тратишь меньше чем получаешь — финансовое изобилие и только тогда инвестиции\n"
            "Про инвестиции расскажу в следующем рилсе, подписывайся"
        )
        title, items, cta = elementary._memory_card_content(text)
        self.assertEqual(title, "База финансовой грамотности")
        self.assertEqual(len(items), 3)
        self.assertIn("любое неверное движение", items[1])
        self.assertEqual(cta, "Про инвестиции расскажу в следующем рилсе, подписывайся")
        self.assertEqual([elementary._memory_label(item, i)[1] for i, item in enumerate(items)], ["more", "equal", "less"])
        visual_aid = elementary._visual_aid_guidance(text)
        self.assertIn("balanced scale", visual_aid)
        self.assertIn("bars", visual_aid)

    def test_ten_foreground_layouts_are_visually_distinct(self):
        source = self.root / "background.png"
        background = Image.new("RGB", (1024, 1792), (20, 40, 80))
        draw = ImageDraw.Draw(background)
        draw.ellipse((180, 160, 900, 880), fill=(193, 121, 58))
        draw.rectangle((0, 1050, 1024, 1792), fill=(30, 122, 110))
        background.save(source)
        text = (
            "База финансовой грамотности\n"
            "Если за тратишь больше чем получаешь – ты на уровне финансовых проблем\n"
            "Если ты тратишь столько же сколько получаешь, то ты на уровне финансового равновесия. Он плох тем что любое неверное движение возвращает тебя на уровень финансовых проблем\n"
            "Если ты тратишь меньше чем получаешь, то ты находишься на уровне финансового изобилия и только тогда тебе нужно думать про инвестиции\n"
            "Про инвестиции я буду говорить следующим рилсе, подписывайся"
        )
        previews = []
        for index in range(10):
            output = self.root / f"variant_{index}.jpg"
            elementary.overlay_exact_text(source, text, output, variant_index=index, style_seed="layout-random-job")
            with Image.open(output) as image:
                previews.append(image.convert("RGB").resize((54, 96)))
        pairwise_means = [
            sum(ImageStat.Stat(ImageChops.difference(previews[i], previews[j])).mean) / 3
            for i in range(10)
            for j in range(i + 1, 10)
        ]
        self.assertGreater(min(pairwise_means), 12.0)

    def test_long_exact_copy_fits_all_ten_layouts(self):
        source = self.root / "background.png"
        Image.new("RGB", (300, 400), (35, 60, 90)).save(source)
        text = (
            "КАК ЧИТАТЬ ЛЮДЕЙ: \r\n"
            "1. Статус – по обуви.\r\n"
            "2. Дисциплина – по состоянию ногтей\r\n"
            "3. Воспитание и среда – по тому, как человек сидит\r\n"
            "4. Намерения – по взгляду\r\n"
            "5. Характер – потому как человек смеётся\r\n"
            "6. Уверенность – по походке\r\n"
            "7. Верность – по тому, куда направлен взгляд\r\n"
            "8. Интеллект – по тому, как человек слушает\r\n"
            "9. Зрелость – по тому, как он спорит\r\n"
            "10. Уважение – по отношению к тем, кто ничем не может ему помочь\r\n"
            "\r\nПодробности в описании. Подписывайся."
        )
        for index in range(elementary.VARIANT_COUNT):
            with self.subTest(variant=index + 1):
                output = self.root / f"long_variant_{index + 1:02d}.jpg"
                elementary.overlay_exact_text(
                    source, text, output, variant_index=index,
                    style_seed="c04699e8109b4cff9cdf7254d5fbaad0",
                )
                self.assertTrue(output.is_file())

    def test_short_ten_point_list_fits_all_ten_layouts(self):
        source = self.root / "background.png"
        Image.new("RGB", (300, 400), (35, 60, 90)).save(source)
        text = (
            "10 ПРИЗНАКОВ, ЧТО ТЫ БЕДНЕЕ, ЧЕМ КАЖЕШЬСЯ\n\n"
            "1. Доход растёт, денег нет.\n"
            "2. Покупаешь ради статуса.\n"
            "3. Не считаешь расходы.\n"
            "4. Живёшь на кредитку.\n"
            "5. Больше доход — больше траты.\n"
            "6. Нет финансовой подушки.\n"
            "7. Путаешь «хочу» и «могу».\n"
            "8. Копишь по остаточному принципу.\n"
            "9. Боишься потерять работу.\n"
            "10. Ждёшь спасения от новой зарплаты.\n\n"
            "БОЛЬШОЙ ДОХОД ≠ БОГАТСТВО\n\n"
            "Подпишись, если хочешь научиться управлять деньгами."
        )
        self.assertLessEqual(len(text), 800)
        for index in range(elementary.VARIANT_COUNT):
            with self.subTest(variant=index + 1):
                output = self.root / f"financial_list_{index + 1:02d}.jpg"
                elementary.overlay_exact_text(
                    source, text, output, variant_index=index,
                    style_seed="candidate",
                )
                self.assertTrue(output.is_file())

    def test_render_video_clamps_duration_and_creates_output(self):
        source = self.root / "source.jpg"
        output = self.root / "video.mp4"
        Image.new("RGB", (1080, 1920), "black").save(source)

        def fake_run(command, **_kwargs):
            Path(command[-1]).write_bytes(b"fake mp4")
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

        with mock.patch.object(elementary.subprocess, "run", side_effect=fake_run) as run:
            elementary.render_video(source, output, duration=9)
        command = run.call_args.args[0]
        self.assertEqual(command[command.index("-t") + 1], "7")
        self.assertIn("1080:1920", command[command.index("-vf") + 1])
        self.assertTrue(output.is_file())

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "FFmpeg tools unavailable")
    def test_real_video_is_six_seconds_vertical_h264(self):
        source = self.root / "source.jpg"
        output = self.root / "video.mp4"
        Image.new("RGB", (360, 640), (30, 90, 150)).save(source)
        elementary.render_video(source, output)
        result = subprocess.run(
            [shutil.which("ffprobe"), "-v", "error", "-show_entries",
             "stream=codec_name,width,height:format=duration", "-of", "json", str(output)],
            capture_output=True, text=True, check=True, timeout=30,
        )
        probe = json.loads(result.stdout)
        video = next(item for item in probe["streams"] if item["codec_name"] == "h264")
        self.assertEqual((video["width"], video["height"]), (1080, 1920))
        self.assertAlmostEqual(float(probe["format"]["duration"]), 6.0, delta=0.1)

    def test_bad_reference_is_rejected(self):
        bad = self.root / "not-an-image.png"
        bad.write_bytes(b"not an image")
        with self.assertRaises(ValueError):
            elementary.validate_reference(bad)


@unittest.skipIf(app_module is None, f"app runtime dependencies unavailable: {APP_IMPORT_ERROR}")
class ElementaryApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.elementary_root = self.root / "elementary"
        self.montage_root = self.root / "montage"
        self.elementary_root.mkdir()
        self.montage_root.mkdir()

    def tearDown(self):
        self.temp.cleanup()

    @staticmethod
    def request(client_host="127.0.0.1"):
        return Request({
            "type": "http", "method": "POST", "path": "/", "headers": [],
            "client": (client_host, 43120), "server": ("127.0.0.1", 8000),
            "scheme": "http", "query_string": b"", "http_version": "1.1",
        })

    def test_multiline_form_text_is_counted_after_newline_normalization(self):
        logical_text = "а" * 773 + "\n" * 20
        submitted_text = logical_text.replace("\n", "\r\n")

        self.assertEqual(len(logical_text), 793)
        self.assertGreater(len(submitted_text), 800)
        self.assertEqual(
            app_module._normalize_elementary_form_text(
                submitted_text, field_label="Текст на изображении", max_length=800,
            ),
            logical_text,
        )
        with self.assertRaises(app_module.HTTPException) as raised:
            app_module._normalize_elementary_form_text(
                "а" * 801, field_label="Текст на изображении", max_length=800,
            )
        self.assertEqual(raised.exception.status_code, 422)
        self.assertIn("максимум 800 символов", raised.exception.detail)

    def test_generation_api_runs_mocked_agent_and_persists_exact_copy(self):
        generated_briefs = []
        with (
            mock.patch.object(app_module, "ELEMENTARY_ROOT", self.elementary_root),
            mock.patch.object(app_module, "ELEMENTARY_JOBS", {}),
            mock.patch.object(app_module, "ELEMENTARY_TASKS", {}),
            mock.patch.object(app_module.elementary_tools, "VARIANT_COUNT", 1),
        ):
            def fake_imagegen(*, brief_path, output_path, **_kwargs):
                generated_briefs.append(json.loads(Path(brief_path).read_text(encoding="utf-8")))
                Image.new("RGB", (128, 192), "navy").save(output_path)
                return output_path

            async def send_and_wait():
                response = await app_module.start_elementary_generation(
                    self.request(), exact_text="Точная фраза", caption="Подпись",
                    youtube_title="Заголовок", reference=None,
                )
                job_id = response["id"]
                await app_module.ELEMENTARY_TASKS[job_id]
                return job_id, app_module._elementary_public_state(app_module.ELEMENTARY_JOBS[job_id])

            with mock.patch.object(app_module.elementary_tools, "run_imagegen", side_effect=fake_imagegen) as agent:
                job_id, response = asyncio.run(send_and_wait())
            state = response
            self.assertEqual(state["status"], "done")
            self.assertEqual(state["exact_text"], "Точная фраза")
            self.assertEqual(state["caption"], "Подпись")
            self.assertEqual(state["youtube_title"], "Заголовок")
            self.assertEqual(len(state["images"]), 1)
            self.assertTrue((self.elementary_root / job_id / "image_01.jpg").is_file())
            agent.assert_called_once()
            self.assertEqual(generated_briefs[0]["style_source"], "random_no_reference")
            self.assertEqual(generated_briefs[0]["style_seed"], job_id)

    def test_generation_rejects_non_loopback_before_creating_job(self):
        with mock.patch.object(app_module, "ELEMENTARY_ROOT", self.elementary_root):
            with self.assertRaises(app_module.HTTPException) as raised:
                asyncio.run(app_module.start_elementary_generation(
                    self.request("10.0.0.2"), exact_text="Текст", caption="",
                    youtube_title="", reference=None,
                ))
        self.assertEqual(raised.exception.status_code, 403)
        self.assertEqual(list(self.elementary_root.iterdir()), [])

    def test_job_and_image_endpoints_read_latest_state_from_disk(self):
        job_id = "c" * 32
        job_dir = self.elementary_root / job_id
        job_dir.mkdir()
        persisted_images = []
        for index in range(9):
            filename = f"image_{index + 1:02d}.jpg"
            (job_dir / filename).write_bytes(b"image")
            persisted_images.append({"index": index, "filename": filename})
        disk_state = {
            "id": job_id, "status": "partial", "progress": 90,
            "current_index": 10, "detail": "Генерация остановилась; готовые варианты сохранены",
            "error": "Текст слишком длинный для одной карточки.",
            "images": persisted_images, "exact_text": "Точный текст", "created_at": "2026-11-02T14:09:26",
        }
        (job_dir / "state.json").write_text(json.dumps(disk_state), encoding="utf-8")
        stale_state = {
            **disk_state, "status": "partial", "progress": 60, "current_index": 7,
            "detail": "Генерация прервана перезапуском сервера", "error": "",
            "images": persisted_images[:6],
        }
        with (
            mock.patch.object(app_module, "ELEMENTARY_ROOT", self.elementary_root),
            mock.patch.object(app_module, "ELEMENTARY_JOBS", {job_id: stale_state}),
            mock.patch.object(app_module, "ELEMENTARY_TASKS", {}),
        ):
            listed = asyncio.run(app_module.list_elementary_jobs(self.request()))
            self.assertEqual((listed["jobs"][0]["progress"], len(listed["jobs"][0]["images"])), (90, 9))
            response = asyncio.run(app_module.get_elementary_job(job_id, self.request()))
            self.assertEqual((response["progress"], len(response["images"])), (90, 9))
            self.assertEqual(response["error"], disk_state["error"])
            image_response = asyncio.run(app_module.get_elementary_image(job_id, 8, self.request()))
            self.assertEqual(Path(image_response.path), job_dir / "image_09.jpg")

    def test_resume_keeps_finished_cards_and_reuses_saved_background(self):
        job_id = "e" * 32
        job_dir = self.elementary_root / job_id
        job_dir.mkdir()
        existing = job_dir / "image_01.jpg"
        Image.new("RGB", (32, 48), "green").save(existing)
        original_bytes = existing.read_bytes()
        Image.new("RGB", (32, 48), "navy").save(job_dir / "raw_02.png")
        state = {
            "id": job_id, "status": "partial", "progress": 50,
            "current_index": 2, "detail": "Stopped", "error": "old layout error",
            "exact_text": "Exact copy", "caption": "Caption", "youtube_title": "",
            "reference_filename": "", "images": [{"index": 0, "filename": existing.name}],
            "created_at": "2026-11-09T10:00:00",
        }
        calls = []
        with (
            mock.patch.object(app_module, "ELEMENTARY_ROOT", self.elementary_root),
            mock.patch.object(app_module, "ELEMENTARY_JOBS", {job_id: state}),
            mock.patch.object(app_module, "ELEMENTARY_TASKS", {}),
            mock.patch.object(app_module, "ELEMENTARY_CANCEL_EVENTS", {}),
            mock.patch.object(app_module, "ELEMENTARY_GENERATION_LOCK_FDS", {}),
            mock.patch.object(app_module.elementary_tools, "VARIANT_COUNT", 2),
        ):
            def fake_overlay(_source, _text, output, **kwargs):
                calls.append(kwargs["variant_index"])
                Image.new("RGB", (32, 48), "white").save(output)
                return output

            async def send_and_wait():
                response = await app_module.resume_elementary_generation(job_id, self.request())
                await app_module.ELEMENTARY_TASKS[job_id]
                return response, app_module.ELEMENTARY_JOBS[job_id]

            with (
                mock.patch.object(app_module.elementary_tools, "run_imagegen") as imagegen,
                mock.patch.object(app_module.elementary_tools, "overlay_exact_text", side_effect=fake_overlay),
            ):
                queued, finished = asyncio.run(send_and_wait())

        self.assertEqual(queued["id"], job_id)
        self.assertEqual(finished["status"], "done")
        self.assertEqual(calls, [1])
        imagegen.assert_not_called()
        self.assertEqual(existing.read_bytes(), original_bytes)
        self.assertEqual({item["index"] for item in finished["images"]}, {0, 1})

    def test_recovery_preserves_job_while_another_process_holds_generation_lock(self):
        job_id = "d" * 32
        job_dir = self.elementary_root / job_id
        job_dir.mkdir()
        image_path = job_dir / "image_01.jpg"
        image_path.write_bytes(b"image")
        state = {
            "id": job_id, "status": "generating", "progress": 10,
            "current_index": 2, "detail": "Генерируем вариант 2 из 10",
            "error": "", "images": [{"index": 0, "filename": image_path.name}],
        }
        (job_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
        with (
            mock.patch.object(app_module, "ELEMENTARY_ROOT", self.elementary_root),
            mock.patch.object(app_module, "ELEMENTARY_JOBS", {}),
        ):
            lock_fd = app_module._acquire_elementary_generation_lock()
            try:
                self.assertIsNotNone(lock_fd)
                self.assertIsNone(app_module._acquire_elementary_generation_lock())
                app_module._recover_elementary_jobs()
                self.assertEqual(app_module.ELEMENTARY_JOBS[job_id]["status"], "generating")
            finally:
                if lock_fd is not None:
                    app_module._release_elementary_generation_lock(lock_fd)

    def test_generation_rejects_when_another_process_holds_generation_lock(self):
        with (
            mock.patch.object(app_module, "ELEMENTARY_ROOT", self.elementary_root),
            mock.patch.object(app_module, "ELEMENTARY_JOBS", {}),
            mock.patch.object(app_module, "ELEMENTARY_TASKS", {}),
            mock.patch.object(app_module, "ELEMENTARY_CANCEL_EVENTS", {}),
            mock.patch.object(app_module, "ELEMENTARY_GENERATION_LOCK_FDS", {}),
        ):
            lock_fd = app_module._acquire_elementary_generation_lock()
            try:
                with self.assertRaises(app_module.HTTPException) as raised:
                    asyncio.run(app_module.start_elementary_generation(
                        self.request(), exact_text="Текст", caption="",
                        youtube_title="", reference=None,
                    ))
            finally:
                if lock_fd is not None:
                    app_module._release_elementary_generation_lock(lock_fd)
        self.assertEqual(raised.exception.status_code, 409)
        self.assertFalse(any(path.is_dir() for path in self.elementary_root.iterdir()))

    def test_cancel_endpoint_signals_running_generator(self):
        job_id = "b" * 32
        state = {"id": job_id, "status": "generating", "images": []}
        cancel_event = threading.Event()
        with (
            mock.patch.object(app_module, "ELEMENTARY_JOBS", {job_id: state}),
            mock.patch.object(app_module, "ELEMENTARY_CANCEL_EVENTS", {job_id: cancel_event}),
            mock.patch.object(app_module, "_save_elementary_job"),
        ):
            result = asyncio.run(app_module.cancel_elementary_job(job_id, self.request()))
        self.assertEqual(result["status"], "cancelling")
        self.assertTrue(cancel_event.is_set())

    def test_selected_images_render_six_second_videos_and_enqueue_targets(self):
        job_id = "a" * 32
        job_dir = self.elementary_root / job_id
        job_dir.mkdir()
        Image.new("RGB", (100, 180), "purple").save(job_dir / "image_01.jpg")
        state = {
            "id": job_id, "status": "done", "exact_text": "Text",
            "caption": "IG caption", "youtube_title": "YT title",
            "images": [{"index": 0, "filename": "image_01.jpg"}],
        }

        def fake_render(_image, output):
            Path(output).write_bytes(b"video")
            return Path(output)

        def fake_enqueue(**kwargs):
            return {
                "id": f"queue-{kwargs['platform']}",
                "job_id": kwargs["job_id"],
                "platform": kwargs["platform"],
                "target_ids": kwargs["target_ids"],
                "display_title": kwargs["display_title"],
                "status": "queued",
            }

        with (
            mock.patch.object(app_module, "ELEMENTARY_ROOT", self.elementary_root),
            mock.patch.object(app_module, "MONTAGE_WORK", self.montage_root),
            mock.patch.object(app_module, "ELEMENTARY_JOBS", {job_id: state}),
            mock.patch.object(app_module, "jobs", {}),
            mock.patch.object(app_module, "_publication_queue_item_view", side_effect=lambda item: item),
            mock.patch.object(app_module, "_wake_publication_queue"),
            mock.patch.object(app_module.elementary_tools, "render_video", side_effect=fake_render) as render,
            mock.patch.object(app_module.publication_queue, "enqueue", side_effect=fake_enqueue) as enqueue,
        ):
            body = asyncio.run(app_module.create_elementary_videos(
                job_id,
                app_module.ElementaryVideosInput(selected_indices=[0], targets=["instagram_feed", "youtube"]),
                self.request(),
            ))
        self.assertEqual(len(body["videos"]), 1)
        self.assertEqual(len(body["items"]), 2)
        self.assertEqual(render.call_count, 1)
        self.assertEqual(enqueue.call_count, 2)
        calls = {call.kwargs["platform"]: call.kwargs for call in enqueue.call_args_list}
        self.assertEqual(calls["instagram"]["instagram_caption"], "IG caption")
        self.assertEqual(calls["youtube"]["youtube_title"], "YT title")
        self.assertTrue((self.montage_root / body["videos"][0]["video_job_id"] / "job_state.json").is_file())


if __name__ == "__main__":
    unittest.main()
