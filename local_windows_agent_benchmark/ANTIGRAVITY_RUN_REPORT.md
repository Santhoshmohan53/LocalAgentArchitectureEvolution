# Antigravity Harness Run Disclosure (`antigravity-run`)

> **NO ANTIGRAVITY-DRIVEN HARNESS RUN EXISTS OR WAS LOGGED.**
> No rerun was performed and no existing code, scorers, variants, or results were edited to produce this file.

- **Branch:** `antigravity-run` (branched from `solvable-fix` at `3a120e4b7f1fea643b56375ac66ca71d371ff4f6`)
- **Antigravity Session Model:** `gemini-helium-medium` (human-readable: Gemini Helium (Medium))
- **Status of per-task Antigravity tool-call log against `strict_scorers.py`:** **NOT FOUND / NO LOG KEPT** — Antigravity never executed the 20-task benchmark harness (`local_windows_agent_benchmark/`) as a live agent choosing tool calls against `strict_scorers.py` and `variants_gen.py`.

---

## 1. Did Antigravity Choose Each Call or Run a Script?

| Run / Artifact | Model / Actor | Method | Uses `strict_scorers.py`? | Per-Tool-Call Log Kept? | Where Stored |
|---|---|---|---|---|---|
| `cua_20task_separate_test/` (`C:\CUA_Sandbox`, 2026-12-30 ~01:09–01:18) | Antigravity (`gemini-helium-medium`) | **Ran scripts directly** (`setup_cua_sandbox.ps1`, inline PowerShell for T01–T08, `run_t09_t20.py` for T09–T20; `0` LLM calls) | **No** (separate ad-hoc rubric in `VERIFIED_REPORT.md`) | **No** (summary table + scripts only) | Branch `preclick-guard` (`cua_20task_separate_test/`) |
| `test_solvability.py` / `reference_solver.py` (2026-12-30 06:46 & 07:03) | None (deterministic Python) | **Ran a script** (`reference_solver.py` written by Antigravity) | **Yes** (`strict_scorers.SCORE_FN_MAP` + `permission_guard.exec_with_permissions`) | **No** (stdout summary `PASS: 88/88` only; no per-call JSONL saved) | Branch `solvable-fix` (`c9dcfab`) |
| `results/compare_p0_p2_20261230_053204/` (`scorer-fix`) | Local model `xLAM-2-1B-fc-r-Q4_K_M.gguf` via `llama-server.exe` | Harness dispatched tool calls emitted by `xLAM-2-1B-fc-r` | **Yes** | **Yes** (`trials.jsonl`, `summary.json`, `sandboxes/`) | Branch `scorer-fix` (`21ca00a`) |
| `results/solvable_p0_p2_20261230_070330/` (`solvable-fix`) | Local model `xLAM-2-1B-fc-r-Q4_K_M.gguf` via `llama-server.exe` | Harness dispatched tool calls emitted by `xLAM-2-1B-fc-r` | **Yes** | **Yes** (`trials.jsonl`, `summary.json`, `sandboxes/`) | Branch `solvable-fix` (`3a120e4`) |

---

## 2. Exact Commands Run (Verbatim from Conversation Transcript)

### `test_solvability.py` (steps 849, 851, 880)
```powershell
Set-Location 'c:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\local_windows_agent_benchmark'; python test_solvability.py
```
- **Step 850 output (exit 1):** `FAIL: step limit drift detected (tid, actual, recorded, limit): [('T03', 8, 7, 14)]`
- **Step 853 output (exit 0, after updating `SOLVER_CALLS["T03"] = 8`):** `PASS: 88/88 task/variants solved with offered tools only, 0 guard hits, all step limits == 2x solver calls.`
- **Step 880 output (exit 0, post `permission_guard.py` fix):** `PASS: 88/88 task/variants solved with offered tools only, 0 guard hits, all step limits == 2x solver calls.`

### `compare_p0_p2.py` — `scorer-fix` (step 780, `xLAM-2-1B-fc-r-Q4_K_M.gguf`)
```powershell
Set-Location "C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\local_windows_agent_benchmark"
python compare_p0_p2.py --model "C:\AI\models\xLAM-2-1B-fc-r-Q4_K_M.gguf" --port 18099 --variants 5 --policies P0_baseline P2_alphatensor_finish_mask
```

### `compare_p0_p2.py` — `solvable-fix` (steps 864, 874 [aborted], 881 [completed], `xLAM-2-1B-fc-r-Q4_K_M.gguf`)
```powershell
Set-Location 'c:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\local_windows_agent_benchmark'; python compare_p0_p2.py --model C:\AI\models\xLAM-2-1B-fc-r-Q4_K_M.gguf --port 18099 --variants 5 --out-prefix solvable_p0_p2
```

### Separate ad-hoc sandbox test (steps 51, 53, 56, 58, 64 — **not** using `strict_scorers.py`)
- Step 51: `setup_cua_sandbox.ps1 -Root "C:\CUA_Sandbox" -Reset` + baseline telemetry
- Steps 53 & 56: Inline PowerShell executing Tasks 1–8 + telemetry
- Step 58: Inline Python HTTP loopback + Tasks 9–12
- Step 64: `python -u "...\scratch\run_t09_t20.py"` (Tasks 9–20 + PC/LLM telemetry)

---

## 3. Pass/Fail from the Unchanged Scorers (`strict_scorers.py`)

- **Antigravity (`gemini-helium-medium`) as live agent:** **N/A — not run / no log kept.**
- **`reference_solver.py` (deterministic Python script, not a model):** `88/88` PASS, `0` guard hits, per-task call breakdown not saved to disk (only `PASS: 88/88` stdout in `transcript.jsonl` steps 853 and 880).
- **`xLAM-2-1B-fc-r-Q4_K_M.gguf` (local model, already committed on `solvable-fix` `3a120e4`):**
  - Result dir: `local_windows_agent_benchmark/results/solvable_p0_p2_20261230_070330/`
  - `P0_baseline`: `16/88` passed (`18.2%`)
  - `P2_alphatensor_finish_mask`: `14/88` passed (`15.9%`)
  - See `SOLVABLE_FIX_REPORT.md` and `trials.jsonl` on `solvable-fix` for full per-task pass/fail and tool-call ledgers (`sandboxes/`).

---

## 4. Repo Files Read / Written / Edited Beforehand (from `transcript.jsonl`)

Antigravity (`gemini-helium-medium`) authored and/or read all benchmark files during this session before any of the runs above. **This session was NOT blind to the scorers, reference solver, or variant generator.**

### Key Benchmark Files (`local_windows_agent_benchmark/`)
- `strict_scorers.py` — **read** (step 828) and **edited** (steps 759, 765)
- `reference_solver.py` — **written** (step 845) and **edited** (step 851)
- `variants_gen.py` — **written** (step 771) and **read** (step 823)
- `test_strict_scorers.py` — **written** (step 754)
- `permission_guard.py` — **read** (step 828) and **edited** (step 878)
- `compare_p0_p2.py` — **written** (step 771), **read** (step 823), and **edited** (step 854)
- `evolve_harness.py` — **read** (step 828) and **edited** (steps 748, 840)
- `gate_and_trace.py` — **read** (steps 549, 833) and **edited** (step 840)
- `synth_llm_20task.py` — **read** (steps 223, 828, 833, 836, 838, 869) and **edited** (steps 748, 754, 871)
- `tasks.py` — **read** (step 235)
- `perception_identity.py` — **read** (steps 117, 223)
- `interaction_policy.py` — **read** (steps 100, 227)
- `deterministic_controls_20task.py` — **read** (step 657)
- `scorer_audit_summary.json` — **read** (step 803)
- `SYNTH_LLM_REPORT.md` — **read** (step 219)
- `results/evolve_harness_20261230_044603/archive.json` — **read** (step 651)
- `results/compare_p0_p2_20261230_053204/summary.json` — **read** (step 803)
- `results/solvable_p0_p2_20261230_070330/summary.json` — **read** (step 889)

### Other Repo Files Read Earlier in the Session
- `LocalAgentArchitectureEvolution-preclick-guard/README.md` (step 11)
- `LocalAgentArchitectureEvolution-preclick-guard/preclick_guard/guard_executor.py`, `REPORT.md`, `adversarial_tests.py` (step 21)
- `LocalAgentArchitectureEvolution-preclick-guard/preclick_guard/harness.py`, `sanity_tests.py` (step 26)
- `LocalAgentArchitectureEvolution-preclick-guard/cua_20task_separate_test/VERIFIED_REPORT.md` (step 921)
- `local_windows_agent_benchmark/FINAL_REPORT.md`, `FROZEN_ARCHITECTURE_SPEC.md` (steps 11, 88)
- `local_windows_agent_benchmark/architectures.py` (steps 93, 106)
- `local_windows_agent_benchmark/htn_contracts.py` (step 100)
- `local_windows_agent_benchmark/run_benchmark.py` (step 106)
- `local_windows_agent_benchmark/event_ledger.py` (step 117)
- `local_windows_agent_benchmark/.gitignore` (step 182)
