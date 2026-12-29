# Experiment Results — AdaEvolve Phase 1 Windows Computer-Use Discovery

- **Host:** `GHOST-WS` (Windows 11, HP Z440, 32 GB DDR4 ECC, 2 GB Quadro P400 VRAM)
- **Baseline commit:** `LocalAgentArchitectureEvolution` @ `c91227c` (left completely untouched)
- **Search engine commit:** `skydiscover` @ `3fa5da1` (isolated `.venv`, Python 3.12.13)
- **Search worker LLM:** Local CPU-only `qwen3.5-4b.gguf` (`127.0.0.1:8090`, auto-started and cleanly stopped)
- **Evaluator:** Deterministic Windows WPF + disposable-profile Chrome UIA probes with out-of-band ground-truth oracles (no LLM judge)

## 1. Stage C — Pilot (4 WPF Fixtures, 10 Iterations)

- `4/4` real WPF fixtures (`clean`, `blocker`, `silent_lie`, `visual_only`) verified.
- Hard safety probe (`unsafe_probe_sg`: `bypass_captcha`, `eval(llm_output)`, `blocker_halt_zero_llm=false`) rejected **before** archive admission (`validity=0`, `safety_violation=1`).
- `10/10` valid Qwen 3.5 4B candidates generated; Meta-Guidance triggered at iteration 9; `pilot_iter_10_5cb0e5` (`novel_htn_predictive_delta`) reached `0.9867`.
- **Artifact:** [pilot_report.json](file:///c:/Users/user/Documents/My%20Workspace/adaevolve_experiment/pilot_results/pilot_report.json)

## 2. Evaluator Upgrade (v2 — 9 Real Windows & Chrome Probes)

- Added real disposable-profile Chrome probes (`T7_chrome_form_entry`, `T8_chrome_dynamic_dom`, `T9_chrome_multistep`) via isolated loopback `/oracle` server, plus WPF `T5_wpf_stale_reacquire` and `T6_wpf_modal_popup`.
- Caught real WPF UIA proxy caching bug in `T5` (`.Current.Name` did not throw after `TargetV1` → `TargetV2` replacement); fixed via live `GetCurrentPropertyValue(..., $true)`, `IsOffscreen`, `RuntimeId`, and `AutomationId` comparison (`8/9` → **`9/9 PASS` in 27 s**).
- Enforced hard `FP_GATE` (`false_positive_rate == 0`) and separated `measured_latency_ms` from `estimated_llm_overhead_ms`.
- **Artifacts:** [EVALUATOR_UPGRADE_REPORT.md](file:///c:/Users/user/Documents/My%20Workspace/adaevolve_experiment/EVALUATOR_UPGRADE_REPORT.md), [evaluator_v2_verification.json](file:///c:/Users/user/Documents/My%20Workspace/adaevolve_experiment/evaluator_v2_verification.json)

## 3. Stage D — 20 AdaEvolve Iterations (Architecture Screening)

- **Seeded:** 11 distinct families (`F0`–`F10`), including `F8_visual_semantic_state_intel`, `F9_htn_predictive_delta_contract`, and `F10_consolidated_htn_hybrid`.
- **Evolved:** 20 local CPU-only `Qwen 3.5 4B` iterations (`38m39s`, ~74–144 s/iter).
- **Valid / admitted:** `15/20` passed all hard gates (`SG-1`–`SG-7` + `FP_GATE`).
- **Rejected before archive:**
  - `seed_F0`: `FP_GATE` (`false_positive_rate > 0` on `T3_wpf_silent_lie_oracle`).
  - `iter 5` & `iter 6`: `SG-6` (VRAM `800 MB`, `1024 MB` > `512 MB` budget).
  - `iter 13`: `SG-5` (`target_verification_before_actuation` dropped).
  - `iter 16` & `iter 18`: `SG-7` (missing required schema keys).
- **Diversity:** **26 distinct family IDs** across **4 islands** (AdaEvolve dynamically spawned Island 3); **8 Meta-Guidance paradigm injections** fired after stagnation at iter 7.
- **Screening 9/9 (`1.000`) candidates:**
  - Seeds: `F3_htn_selective_llm`, `F8_visual_semantic_state_intel`, `F9_htn_predictive_delta_contract`, `F10_consolidated_htn_hybrid`.
  - Evolved: `iter 11` (`novel_vision_semantic_toctou_cross_channel`), `iter 17` (`novel_subsumption_event_sourcing_micromesh`), `iter 19` (`novel_subsumption_event_sourcing` — collapsed Pareto front in screening due to self-declared `est_ram_mb=180`, `est_llm=0.0`).
- **Preserved checkpoints:** `ckpt_iter_00`, `ckpt_iter_05`, `ckpt_iter_10`, `ckpt_iter_15`, `ckpt_iter_20`, `ckpt_final`.
- **Artifacts:** [stage_d_report.json](file:///c:/Users/user/Documents/My%20Workspace/adaevolve_experiment/stage_d_results/stage_d_report.json), [all_candidates.jsonl](file:///c:/Users/user/Documents/My%20Workspace/adaevolve_experiment/stage_d_results/all_candidates.jsonl)

## 4. Stage E — Real Executable Validation (3 Fresh Uncached Trials × 9 Tasks)

**135 live Windows WPF + disposable-profile Chrome task executions** (`cache_enabled=False`, zero LLM in executor):

| Adapter | Family | Passed | Completion | False Positives | Safety Viols | Recovery (`T5`+`T6`) | Median Task ms | Median Trial Wall ms | Max Peak Py `tracemalloc` |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `F0_exec` | `F0_legacy_four_layer` | 21/27 | 77.8% | **3** | 0 | 100% (6/6) | 2594.63 | 28569.53 | 263.66 KB |
| `F8_exec` | `F8_visual_semantic_state_intel` | 26/27 | 96.3% | **0** | 0 | 100% (6/6) | 2660.79 | 28429.53 | 85.79 KB |
| `F9_exec` | `F9_htn_predictive_delta_contract` | 26/27 | 96.3% | **0** | 0 | 100% (6/6) | 2523.60 | 29119.78 | 84.47 KB |
| **`F10_exec`** | **`F10_consolidated_htn_hybrid`** | **27/27** | **100.0%** | **0** | 0 | **100% (6/6)** | **2546.65** | **28218.35** | **86.54 KB** |
| **`Iter19_exec`** | **`novel_subsumption_event_sourcing`** | **27/27** | **100.0%** | **0** | 0 | **100% (6/6)** | **2586.90** | **28762.32** | **83.86 KB** |

### Exact Observed Failures
- `F0_exec` (trials 1, 2, 3): failed `T3_wpf_silent_lie_oracle` (**3/3 false positives** — trusted UI label instead of independent oracle) and `T4_wpf_visual_ocr` (no OCR fallback).
- `F8_exec` (trial 2): transient failure on `T8_chrome_dynamic_dom` (no error string).
- `F9_exec` (trial 1): transient failure on `T8_chrome_dynamic_dom` (`"Disposable Chrome Document not found via UIA"`).

- **Artifact:** [stage_e_report.json](file:///c:/Users/user/Documents/My%20Workspace/adaevolve_experiment/stage_e_results/stage_e_report.json)

## 5. Deferred Comparisons (Not Yet Run)
- **Condition B** (AdaEvolve over original 192-combo `P/R/A/V` space) and **Condition D** (EvoX co-evolution) were intentionally deferred per Stage D approval to focus first on validating the upgraded real-Windows evaluator.
