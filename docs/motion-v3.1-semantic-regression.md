# Motion Graphics Plus v3.1 semantic regression evidence

Branch: `feat/motion-generative-remotion-v3`  
Starting commit: `5b616004`

## Real video examples

### Positive, manually inspected Remotion scene

- Final full video: `montage_work/mg_92cd6c35fa2547408b13861f841e6573/final.mp4`
- Scene contact sheet: `montage_work/mg_92cd6c35fa2547408b13861f841e6573/good-scene-contact-sheet.jpg`
- Scene preview: `montage_work/.motion/projects/motion_88f39328472440a6a4f3020ee5a7a02a/scenes/v31-good-cat-dog-characters/0017/output/preview-on-source.mp4`
- TSX and local SVG assets: `.../scenes/v31-good-cat-dog-characters/0017/generated/`
- Machine QA: `.../scenes/v31-good-cat-dog-characters/0017/qa/qa-report.json` (`pass`)
- Semantic Director: `.../scenes/v31-good-cat-dog-characters/0017/qa/semantic-director.json` (`approve`)
- Visual QA: saved in `.../scenes/v31-good-cat-dog-characters/0017/scene-manifest.json` (`manual_review`, no known blocker; selected model could not inspect video motion)
- Human video inspection notes: `.../scenes/v31-good-cat-dog-characters/0017/qa/manual-visual-review.json`

The full MP4 is H.264/AAC, 720×1280, 30 fps, 45.102 s. Quality Max verification passed. Source-preservation QA compared nine unoverlaid frames; maximum mean absolute difference was 3.84/255. The generated overlay occupies the transcript-aligned interval 6227–11947 ms. It uses recognizable cat/dog SVGs, keeps the source visible, stays below subtitles, and has no connecting axis or timeline track. The renderer output remains a review candidate rather than an automatic application approval; no job was published or inserted into a publication queue.

SHA-256: `93474629cee56df0b12d469c1dbda28a95cd1d1f63537623ea37857b592c8ff4`

### Negative, original abstract-node render

The exact attachment `final(1).mp4` was not present in the local Downloads/repository folders. The matching failed render from its Motion project is preserved at:

- `montage_work/mg_a6dd6c6b49ad4d96a0ad782c1cf27480/final.mp4`
- Project: `motion_88f39328472440a6a4f3020ee5a7a02a`; source snapshot SHA-256 `862af8d329b2fe9163784809e32bd4941559e1379e88fa91ea0e550f6386da78`
- Original scene brief/TSX/QA/preview: `montage_work/.motion/projects/motion_88f39328472440a6a4f3020ee5a7a02a/scenes/capability-process-nodes/0008/`
- Original typed graph and rendered plan: `.../revisions/0008/scene_graph_v2.json` and `.../revisions/0008/plan.json`
- New independent negative review: `.../scenes/v31-rejected-abstract-nodes/0001/qa/semantic-director.json`; decision `revise`, and `engineer_called` is false.

This preserves the previous TSX, machine report, old Visual QA `pass`, source-composite preview and original final MP4. The new reviewer rejects it because the visible dots/central node do not depict the spoken cats/dogs and the full-frame replacement is not justified.

## Additional scenario checks

The independent Semantic Director was exercised against four separate scene dossiers:

| Scenario | Result | Evidence |
|---|---|---|
| Process explanation: water/filter/cup | `revise` until each local SVG has distinctive visual features and a valid placement/timing plan | `.../scenes/v31-eval-process-r2/0001/qa/semantic-director.json` |
| Object comparison: steel vs ceramic mug | `revise` until mug differences and which side of the scale is heavier are explicit | `.../scenes/v31-eval-comparison-r2/0001/qa/semantic-director.json` |
| Interface demonstration | deterministic preflight `revise`; required `source-ui` frame is unavailable, so the Engineer is not called | `.../scenes/v31-eval-interface_missing_reference-r2/0001/asset-plan.json` |
| Numeric chart: 25% to 40% | `approve`; only the two stated values appear, with no inferred 15-point claim | `.../scenes/v31-eval-numeric-chart-safe/0001/qa/semantic-director.json` |

Unit regressions also cover repeated/abstract concepts, the cats/dogs pre-engineer gate, all four scenario schemas, per-scene skill routing, opaque overlay rejection, and manual-review-only acceptance when video analysis is unavailable.

## Verification run

- Full Python suite: `unittest discover -p "test_*.py"` — **374 passed, 7 skipped**.
- Isolated Docker scene runner: **2 tests passed**, including an opaque full-frame render rejected as `overlay` and accepted by machine preflight only as `scene_takeover`.
- Motion semantic, graph, workspace, quality and Remotion tests: **26 passed, 4 skipped**.
- Python `py_compile`, `node --check static/motion/motion.js`, Remotion `tsc --noEmit`, and `git diff --check`: pass.
- Full demo final video: Quality Max verified source preservation, streams, duration, FPS and BT.709 color; no output was added to the publication queue.
