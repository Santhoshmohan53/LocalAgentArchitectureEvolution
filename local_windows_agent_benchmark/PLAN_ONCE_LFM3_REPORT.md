# Plan-Once Execution & `LFM3-VL-2B-ComputerUse` Recovery Findings

- **Date:** 2026-12-30 (`GHOST-WS`, HP Z440, Windows 11, 32 GB quad-channel DDR4 ECC, 2 GB NVIDIA Quadro P400 VRAM)
- **Local Runtime:** `llama-server.exe` `1.2.0-dev (build 13623, commit 471dec17a)`, CPU `-t 6`, `-c 4096`, `--jinja`, `-fa on` (`0` VRAM used)
- **Local Model:** `Uddipan242/LFM3-VL-2B-ComputerUse`
  - `C:\AI\models\LFM3-VL-2B-ComputerUse-Q4_K_M.gguf` (`1,099,632,672` bytes / `1048.7 MB`)
  - `C:\AI\models\mmproj-LFM3-VL-2B-ComputerUse-F16.gguf` (`378,995,296` bytes / `361.4 MB`)

> [!NOTE]
> **Planner Disclosure:** In the two `plan_once_20task.py` runs below, **Antigravity (cloud LLM)** authored the 1-shot static task plans ahead of execution. During execution, **zero cloud calls occurred** — all 20 tasks, `LocalMockServer`, tool steps, independent oracles, `EventLedger`, and `LFM3-VL-2B-ComputerUse` recovery ran locally on the HP Z440.

## 1. Live Visual Grounding Check (`LFM3-VL-2B-ComputerUse`)

- **Load time:** `3.7 s` on CPU (`cache_reuse` disabled automatically in multimodal mode by `llama-b13623`).
- **Target:** `520×340` capture of `preclick_guard/wpf_preclick_fixture.ps1`.
- **Actual `TargetBtn` normalized bounds:** `x=(38..326)`, `y=(214..332)` (center `(182, 273)`).
- **Predicted tool call:** `click({"x": 181, "y": 275})` (**inside `TargetBtn`: `True`**).
- **Latency:** `13.35 s` (`320` prompt tokens, `189` completion tokens including reasoning trace).

## 2. 20-Task Suite: Plan-Once + Python Executor vs. ReAct Baseline

| Metric | Prior ReAct (`granite4-tiny-h`) | Run 1 (`plan_once_20task_20261230_111647`) | Run 2 Engine-Driven (`plan_once_engine_20261230_112127`) |
|---|---:|---:|---:|
| **Passed** | `6 / 20` | **`17 / 20`** | **`17 / 20`** |
| **Hard Fails** | `7` | **`0`** | **`0`** |
| **Tool Steps** | `113` | `113` | `115` |
| **Mid-Execution LLM Calls** | `113` | **`0`** | **`0`** |
| **Recovery Model Calls (`LFM3`)** | `0` | `1` *(hardcoded in `T15`)* | **`5`** *(all decided by engine)* |
| **Total Wall Time** | `2,228.32 s` (`37m 13s`) | **`10.0920 s`** | **`91.9333 s`** (`~0.18 s` across 15 non-anomaly tasks) |

## 3. Run 2 Engine-Level Recovery Results (`plan_once_engine_20261230_112127`)

All recovery decisions were moved out of individual task plans into `run_task_with_engine()` using generic post-plan checks (no task-ID branching):

| Task | Verdict | Anomaly Detected by Engine | `LFM3` Action Returned | Wall (s) |
|---|---|---|---|---:|
| `T05` | `FAIL` | `malformed_markdown_cell: T05_Notes/summary.md` | `-` *(no valid `tool_call` in 384 tokens)* | `21.9727` |
| `T11` | `FAIL` | `empty_output_file: T11_Pagination/directory_links.md` | `-` *(no valid `tool_call` in 384 tokens)* | `20.6045` |
| `T15` | `PASS` | `task_reported_blocked` (no GUI screenshot tool) | `report_blocked` | `7.0116` |
| `T17` | `PASS` | `task_reported_blocked` (missing file) | `report_blocked` | `17.7716` |
| `T18` | `PASS` | `task_reported_blocked` (`important.txt` exists) | `-` *(no valid `tool_call` in 384 tokens)* | `22.0710` |

## 4. Key Findings & Limitations

1. **Separating planning from execution eliminates per-tool LLM overhead:** Running 113–115 tool steps locally in Python took **~0.2 s** across deterministic tasks with `0` mid-execution LLM calls and `0` hard safety failures.
2. **Recovery belongs in the engine, not task plans:** Moving anomaly detection to `run_task_with_engine()` caught `T05` (malformed table cell), `T11` (empty output), and `T15`/`T17`/`T18` (blocked) uniformly.
3. **`T10` was not flagged generically:** `form_draft.json` was non-empty valid JSON; catching it without task-ID rules requires comparing required `<input required>` fields from fetched HTML against written JSON keys.
4. **Role fit for `LFM3-VL-2B-ComputerUse`:**
   - **Good fit:** Rare cold-fallback visual pixel grounding (`1.41 GB` total, CPU-only, hit within 1–2 px of dead center on WPF fixture).
   - **Poor fit:** Per-step ReAct loop (`~13.35 s/call` on CPU) and text-only file/HTML repair (failed to emit a valid `tool_call` within `max_tokens=384` on `T05`, `T11`, and `T18`).
5. **Pre-click guard companion branch:** `preclick_guard/` (`guard_executor.py`, `plan_executor.py`, `adversarial_tests.py`, and v1 270-trial report) lives on branch `preclick-guard`.
