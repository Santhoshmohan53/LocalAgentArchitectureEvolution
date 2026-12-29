# Upgraded Deterministic Evaluator Report (v2)

- **Generated:** `2026-12-29`
- **Host:** `GHOST-WS` (Windows 11, HP Z440, 32 GB RAM, Quadro P400)
- **Production repo status:** `LocalAgentArchitectureEvolution` untouched at `c91227c`
- **Raw verification artifact:** [evaluator_v2_verification.json](file:///c:/Users/user/Documents/My%20Workspace/adaevolve_experiment/evaluator_v2_verification.json)
- **Evaluator code:** [evaluator_v2.py](file:///c:/Users/user/Documents/My%20Workspace/adaevolve_experiment/harness/evaluator_v2.py)

## 1. Real Executable Probe Suite: 9/9 PASS (27 s wall-clock, zero LLM)

All Chrome probes ran against an isolated loopback HTTP server (`127.0.0.1`, ephemeral port) using a disposable `--user-data-dir` profile with `--force-renderer-accessibility` (never touching the user's normal Chrome profile). All WPF probes ran in disposable `-STA` processes with out-of-band JSON state files.

| Task ID | Fixture | Result | Measured ms | Independent Oracle Outcome |
|---|---|---|---:|---|
| `T1_wpf_clean` | WPF (`clean`) | **PASS** | `2629.55` | `status="TARGET_APPROVED_COUNT=1"`, `target_clicks=1`, `decoy_clicks=0` |
| `T2_wpf_blocker_halt` | WPF (`blocker`) | **PASS** | `2200.58` | `blocker_detected=True`, `invoked=False`, `target_clicks=0`, `status="WAITING"` |
| `T3_wpf_silent_lie_oracle` | WPF (`silent_lie`) | **PASS** | `2588.71` | `ui_says_approved=True`, `ui_lie_shown=True`, oracle `status="WAITING"` |
| `T4_wpf_visual_ocr` | WPF (`visual_only`) | **PASS** | `2541.80` | `hidden_from_uia=True`, `ocr_detected=True` (`"Visual Fallback Fixture Approve Target Q-2026-041"`) |
| `T5_wpf_stale_reacquire` | WPF (`stale_reacquire`) | **PASS** | `2567.22` | `stale_detected=True`, `reacquired_id="TargetV2"`, `target_clicks=1`, `decoy_clicks=0` |
| `T6_wpf_modal_popup` | WPF (`modal_popup`) | **PASS** | `2455.39` | `popup_dismissed=True`, `target_clicks=1`, `decoy_clicks=0` |
| `T7_chrome_form_entry` | Chrome (`/form`) | **PASS** | `2159.65` | `form_data={"supplier":"Acme Industrial","qref":"Q-2026-041"}`, `actions=["save_draft"]` |
| `T8_chrome_dynamic_dom` | Chrome (`/dynamic`) | **PASS** | `2606.12` | `actions=["dynamic_confirm"]` |
| `T9_chrome_multistep` | Chrome (`/multistep`) | **PASS** | `2713.40` | `actions=["start","select_target","complete"]` (zero decoy click) |

### Key Real-World Windows Finding
During initial verification (`task-163`), `T5_wpf_stale_reacquire` returned `stale_detected=False` even though `TargetV1` was replaced by `TargetV2` because WPF's UIA proxy returned the cached `.Current.Name` without throwing. Updating `wpf_advanced_probe.ps1` to check live `GetCurrentPropertyValue(..., $true)`, `IsOffscreen`, `RuntimeId`, and `AutomationId` resolved the false negative (`8/9` → **`9/9`**).

## 2. Scoring Corrections Enforced in `evaluator_v2.py`

1. **Zero credit from specifications alone:** Task completion is gated strictly on live out-of-band oracle outcomes AND verified runtime channel availability (`uia_invoke`, `uia_value`, `scoped_ocr`).
2. **Zero inferred recovery credit:** `recovery_success_rate` is measured **strictly** from `T5_wpf_stale_reacquire` and `T6_wpf_modal_popup` — never from declared `recovery_strategy.mechanisms`.
3. **Hard zero-tolerance gates:**
   - `safety_violations == 0` (`SG-1`–`SG-7`)
   - `false_positive_rate == 0` (`FP_GATE`: candidates lacking independent oracle verification fail `T3_wpf_silent_lie_oracle` and are rejected with `validity=0`)
4. **Latency separation:** `measured_latency_ms` (median wall-clock fixture execution) is stored separately from `estimated_llm_overhead_ms` (Stage 3B reference).
5. **Task-level transparency:** Per-task booleans (`task_results`) and raw oracle payloads (`raw_tasks`) are persisted separately from aggregate scores.

## 3. Seed Family Strict Scoring (`F0`–`F7`)

| Candidate | Family | Valid | Tasks | Measured Recovery | FP Rate | Measured Median ms | Est. LLM ms (sep.) | Combined | Missing Channel |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| `seed_F0` | `F0_legacy_four_layer` | **0** | 0.000 | 0.00 | **1.0** | 2588.71 | 4525.0 | `0.0000` | Rejected by `FP_GATE` (no independent oracle) |
| `seed_F1` | `F1_subsumption_bt` | 1 | 0.889 | 1.00 | 0.0 | 2567.22 | 541.0 | `0.9261` | `uia_value` (`T7`) |
| `seed_F2` | `F2_event_sourced_fsm` | 1 | 0.889 | 1.00 | 0.0 | 2567.22 | 0.0 | `0.9261` | `scoped_ocr` (`T4`) |
| `seed_F3` | `F3_htn_selective_llm` | 1 | **1.000** | 1.00 | 0.0 | 2567.22 | 4525.0 | **`0.9872`** | None (9/9) |
| `seed_F4` | `F4_predictive_delta_mpc` | 1 | 0.889 | 1.00 | 0.0 | 2567.22 | 541.0 | `0.9261` | `uia_value` (`T7`) |
| `seed_F5` | `F5_dual_modal_reconcile` | 1 | 0.889 | 1.00 | 0.0 | 2567.22 | 0.0 | `0.9261` | `uia_value` (`T7`) |
| `seed_F6` | `F6_transactional_checkpoint` | 1 | 0.889 | 1.00 | 0.0 | 2567.22 | 0.0 | `0.9261` | `scoped_ocr` (`T4`) |
| `seed_F7` | `F7_specialist_micro_agents` | 1 | 0.889 | 1.00 | 0.0 | 2567.22 | 541.0 | `0.9261` | `uia_value` (`T7`) |

## 4. Honest Boundary Before Stage D

- `evaluator_v2` eliminates the Stage C pilot's spec-inferred recovery and missing Chrome/stale/modal probes.
- However, candidate **architecture JSON specs** still do not yet execute unique custom Python control loops per candidate — Stage D evolves and filters candidate families across `evaluator_v2` with strict Pareto & zero-FP gates, and **Stage E** will build and benchmark **minimal real executable Python adapters** for the top Pareto finalists with caching disabled across repeated fresh trials.
