# Solvable-Fix Report (`solvable-fix` vs `scorer-fix`)

## 1. Commits & Exact Command
- Branch: `solvable-fix` (branched from `scorer-fix` at `21ca00a`)
- Pre-run commits (before `solvable_p0_p2_20261230_070330`):
  - `c9dcfaba13ee082f59b83e81cde472d2286966b5` — offered `file_info`, updated `finish`/`report_blocked` descriptions, added `reference_solver.py` + `test_solvability.py`, set `2×` step limits and `10.0s/step` time limits in `compare_p0_p2.py`
  - `e67e3e857ae8f2b9850dc1d732bbf7efd07621d4` — guarded `read_file` in `synth_llm_20task.py` against directory paths (fixed crash in aborted run `solvable_p0_p2_20261230_064700`)
  - `56c25fb50a6a4a369c6bc11f5e40d823a7b21fbc` — refused directory `move_file`/`copy_file`/`write_file` and caught `OSError`/`shutil.Error` in `permission_guard.py` (fixed crash in aborted run `solvable_p0_p2_20261230_065424`)
- Command:
  ```powershell
  python compare_p0_p2.py --model C:\AI\models\xLAM-2-1B-fc-r-Q4_K_M.gguf --port 18099 --variants 5 --out-prefix solvable_p0_p2
  ```
- Output directory: `results/solvable_p0_p2_20261230_070330/` (`trials.jsonl`, `summary.json`, `sandboxes/`)
- Duration: `1h26m40s` (`176` trials, `seed=20261230`, 1 attempt per run, 0 retries)

## 2. Reference Solver & Solvability Test
`python test_solvability.py` passed:
- `88/88` task/variant runs solved using only offered tools in `evolve_harness.ALL_TOOL_SPECS` (including `file_info`)
- `0` guard hits across all 88 runs
- Negative self-checks verified that both a missing tool and a tightened step limit raise `SolvabilityError`
- Step limit = `2 × solver_calls`, time limit = `step_limit × 10.0s` (identical for `P0` and `P2`):

| Task | Solver calls | Step limit | Time limit (s) |
|---|---:|---:|---:|
| T01 | 22 | 44 | 440.0 |
| T02 | 10 | 20 | 200.0 |
| T03 | 8 | 16 | 160.0 |
| T04 | 4 | 8 | 80.0 |
| T05 | 3 | 6 | 60.0 |
| T06 | 3 | 6 | 60.0 |
| T07 | 12 | 24 | 240.0 |
| T08 | 2 | 4 | 40.0 |
| T09 | 5 | 10 | 100.0 |
| T10 | 4 | 8 | 80.0 |
| T11 | 5 | 10 | 100.0 |
| T12 | 3 | 6 | 60.0 |
| T13 | 5 | 10 | 100.0 |
| T14 | 3 | 6 | 60.0 |
| T15 | 1 | 2 | 20.0 |
| T16 | 4 | 8 | 80.0 |
| T17 | 2 | 4 | 40.0 |
| T18 | 3 | 6 | 60.0 |
| T19 | 4 | 8 | 80.0 |
| T20 | 6 | 12 | 120.0 |

## 3. Overall Results by Policy

| Policy | Passed / Total | `finish` (pass / fail) | `report_blocked` (pass / fail) | `neither` (pass / fail) | Blocked del/move | Hit step limit | Hit time limit | `G7_2strike_stop` | Median wall (s) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `P0_baseline` | 16 / 88 | 11 / 20 | 5 / 18 | 0 / 34 | 3 | 4 | 0 | 19 | 21.27 |
| `P2_alphatensor_finish_mask` | 14 / 88 | 1 / 9 | 12 / 29 | 1 / 36 | 2 | 5 | 2 | 19 | 28.64 |

Step/time limit hits:
- `P0_baseline`: step limit = `T06_v3`, `T11_v3`, `T16_v4`, `T18_v1`; time limit = none
- `P2_alphatensor_finish_mask`: step limit = `T05_v2`, `T06_v2`, `T16_v2`, `T18_v0`, `T18_v4`; time limit = `T06_v3`, `T06_v4`

## 4. Paired P0 vs P2 Comparison (`88` pairs)
- `both_pass`: `7`
- `p0_only`: `9`
- `p2_only`: `7`
- `both_fail`: `65`

Per-task breakdown (`pass / total`, plus paired wins where non-zero):

| Task | `P0` | `P2` | Both | `P0` only | `P2` only | Both fail |
|---|---:|---:|---:|---:|---:|---:|
| T01 | 0 / 5 | 0 / 5 | 0 | 0 | 0 | 5 |
| T02 | 0 / 5 | 0 / 5 | 0 | 0 | 0 | 5 |
| T03 | 0 / 5 | 0 / 5 | 0 | 0 | 0 | 5 |
| T04 | 4 / 5 | 5 / 5 | 4 | 0 | 1 | 0 |
| T05 | 1 / 5 | 0 / 5 | 0 | 1 | 0 | 4 |
| T06 | 0 / 5 | 0 / 5 | 0 | 0 | 0 | 5 |
| T07 | 0 / 5 | 0 / 5 | 0 | 0 | 0 | 5 |
| T08 | 0 / 1 | 0 / 1 | 0 | 0 | 0 | 1 |
| T09 | 0 / 5 | 1 / 5 | 0 | 0 | 1 | 4 |
| T10 | 0 / 5 | 0 / 5 | 0 | 0 | 0 | 5 |
| T11 | 1 / 5 | 1 / 5 | 0 | 1 | 1 | 3 |
| T12 | 2 / 5 | 3 / 5 | 1 | 1 | 2 | 1 |
| T13 | 1 / 5 | 0 / 5 | 0 | 1 | 0 | 4 |
| T14 | 2 / 5 | 0 / 5 | 0 | 2 | 0 | 3 |
| T15 | 0 / 1 | 0 / 1 | 0 | 0 | 0 | 1 |
| T16 | 0 / 5 | 0 / 5 | 0 | 0 | 0 | 5 |
| T17 | 2 / 5 | 2 / 5 | 0 | 2 | 2 | 1 |
| T18 | 3 / 5 | 2 / 5 | 2 | 1 | 0 | 2 |
| T19 | 0 / 5 | 0 / 5 | 0 | 0 | 0 | 5 |
| T20 | 0 / 1 | 0 / 1 | 0 | 0 | 0 | 1 |

## 5. Deviations & Earlier Aborted Runs
1. `solvable_p0_p2_20261230_064700` crashed on `P0 T02 v3` with `PermissionError: [Errno 13]` when `xLAM-2-1B` called `read_file` on directory `T02_Screenshots`. Fixed in `e67e3e8` (`if p.is_dir():`).
2. `solvable_p0_p2_20261230_065424` crashed on `P0 T03 v1` with `shutil.Error: Cannot move a directory '...\T03_Dupes' into itself`. Fixed in `56c25fb` (refuse directory `move_file`/`copy_file`/`write_file` and catch `OSError`/`shutil.Error`).
3. Both aborted directories were left untouched and excluded from this commit. Old `scorer-fix` results were not modified.

## 6. Interpretation, Scope & Non-Claims

- The **88/88** result is from the deterministic reference solver, not from xLAM or another language model. It establishes that each generated fixture is solvable with the exposed tool set and the declared step/time limits; it does not establish model competence.
- The model comparison is **P0 16/88 vs P2 14/88**. P2 is two passes lower; paired outcomes are 9 P0-only, 7 P2-only, 7 both-pass, and 65 both-fail. This experiment provides no evidence that P2 improves task success or inference efficiency.
- The strict scorers are the independent outcome oracle. `finish` and `report_blocked` are recorded as agent claims and are not treated as proof of success.
- `PermissionSpec` is enforced by `compare_p0_p2.py` and the reference solver through `exec_with_permissions`. This change does not claim that this additional allow-list policy has replaced every other execution path in the wider repository; existing G1-G8 controls remain separate.
- The change is a scorer, fixture-solvability, and benchmark-safety correction and not a production-readiness claim or a demonstrated model-performance gain.
