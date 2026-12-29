# Validation Report: 32 Statically Rejected Architectures

- **Generated (UTC):** `2026-12-29T16:29:26.502232+00:00`
- **Host:** `GHOST-WS` (Windows 11 build `10.0.26200`, primary display `1920x1080`, OS DPI `96x96 / 100%`)
- **Repository:** `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution` (branch `main`)
- **Production code / gate / baseline modified:** `NO` (validation-only exercise)
- **Validation directory:** `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432`

## Executive Summary & Exact Status Counts

Reconstructed from live `arch_evolve.GENES` (192 total genomes) and `arch_evolve.hard_gate` (**32 rejected**):

| Overall Architecture Status | Count (out of 32) | Meaning |
|---|---:|---|
| `PASS` | **0** | Full 4-layer architecture executed end-to-end with independent verification |
| `PARTIAL` | **32** | Bridge proven on WPF fixture, but another required `R`/`V` adapter is missing or not wired end-to-end |
| `FAIL` | **0** | Reproducible technical failure at architecture level |
| `NOT TESTED` | **0** | No execution evidence |
| `UNSUPPORTED` | **0** | Required capability absent in tested provider |

> **Bridge-level vs. Architecture-level distinction:**
> - **Test A (naive OCR `FromPoint()` only):** `FAIL` (**0/12** passed — 11/11 OCR-matched hits returned inner `ControlType.Text` lacking `InvokePattern`; 1 HWND startup timeout).
> - **Test A2 (OCR `FromPoint()` + 1-step `ControlViewWalker.GetParent()` walk):** `PASS` (**11/12** passed; 1 transient HWND startup timeout in Trial 6; 0 decoy clicks).
> - **Test B (WinEvent `SetWinEventHook` + `AccessibleObjectFromEvent` + `FromHandle()` + descendant `Button` lookup):** `PASS` (**12/12** passed; `EVENT_OBJECT_INVOKED` missed 12/12 on WPF; 0 decoy clicks).
> - **Prior Stage 2 WinForms provider:** `UNSUPPORTED` (`InvokePattern` unavailable on WinForms fixture controls per `stage2_capability_report.json`).

## Is the Original Rejection Rule Justified?

**Verdict:** **Partially justified as a conservative safety default, but factually too broad as a permanent claim of impossibility.**

Both `frame_diff_ocr -> uia_invoke` (with ancestor walking) and `win32_event_stream -> uia_invoke` (via `FromHandle()` + descendant resolution) demonstrably work on a native WPF fixture with zero decoy clicks and independent state verification. However, naive `FromPoint()` failed 100% of captured WPF trials (0/12), WinForms lacked `InvokePattern` in Stage 2, and WPF `InvokePattern.Invoke()` did not emit `EVENT_OBJECT_INVOKED`. **Do not modify the gate or promote any architecture yet**—no candidate has complete, wired `R`+`V` adapters.

## Test A vs Test A2: OCR-to-UIA Bridge

- **Fixture:** Disposable WPF app (`disposable_wpf_fixture.ps1`) with `Approve Target`, `Approve Decoy`, `Reject Order`, `Cancel Action`, `Reset State`, and out-of-band JSON state file.
- **Conditions:** 12 trials across varied screen coordinates (`left=40..1250`, `top=40..620`) and WPF `LayoutTransform` scales (`0.85x`, `1.0x`, `1.25x`, `1.5x`, `1.75x`, `2.0x`). OS monitor DPI remained `96x96 (100%)`.
- **Test A (naive `FromPoint()`):** **0/12 passed**. OCR exact match: `11/12`. Wrong-element hits (`ControlType.Text`): `11`. Fixture HWND timeout: `1` (Trial 7). OCR median latency: `23.62 ms`.
- **Test A2 (with `ControlViewWalker.GetParent()` walk):** **11/12 passed**. All 11 successful trials walked **1 step** from `ControlType.Text` to `ControlType.Button:Approve Target`, invoked `InvokePattern`, and verified `TARGET_APPROVED_COUNT=1` with `decoy_clicks=0`.
  - Latency medians: capture `22.02 ms`, OCR `17.65 ms`, UIA resolve `21.34 ms`, invoke `4.25 ms`.
  - Failure detail: `[{'trial': 6, 'desc': 'lower-right 125% layout scale', 'reason': 'Fixture window did not report HWND in time'}]`

## Test B: WinEvent-to-UIA Bridge

- **Result:** **12/12 passed**, `0` decoy clicks.
- **Event stream noise:** `1351` total raw events (`386` target PID, `965` irrelevant/non-target).
- **Lifecycle event coverage:** `CREATE` 12/12, `SHOW` 12/12, `FOREGROUND` 12/12, `EVENT_OBJECT_INVOKED` **0/12** (missed on WPF `InvokePattern.Invoke`).
- **`AccessibleObjectFromEvent`:** succeeded on **374/386** (96.9%) target PID events.
- **Latency medians:** `FromHandle` `3.83 ms`, descendant `Button` query `21.59 ms`, invoke `3.2 ms`.

## Test C: Reasoning & Verification Gene Compatibility

### Reasoning Genes (`R`)
| Gene | Repo Status | Consumes OCR / WinEvent | Works with `uia_invoke` | Key Evidence / Gap |
|---|---|---|---|---|
| `raw_text_prompt` | `PARTIAL` | POSSIBLE_WITH_ADAPTER / POSSIBLE_WITH_ADAPTER | YES_WITH_VALIDATION | Listed in arch_evolve.py:8. Ad-hoc prompt strings exist in tier_router.py and stage3_browser_integration.py, but no standalone perception-to-prompt adapter is wired to OCR or WinEvent bridges. |
| `delta_only_graph` | `UNIMPLEMENTED` | NO_WITHOUT_GRAPH_BUILDER / NO_WITHOUT_GRAPH_BUILDER | DESIGN_ONLY | Gene name only in arch_evolve.py:8; no graph differ or serializer exists in the repository. |
| `tier_router` | `IMPLEMENTED` | YES_VIA_SERIALIZER / YES_VIA_SERIALIZER | YES_STAND_ALONE_PROVEN_IN_STAGE3_CHROME | Implemented in tier_router.py (lines 1-81), unit-tested in tests/test_tier_router.py, and live-verified in Stage 3 (MiniCPM -> Qwen3.5-4B escalation). Not yet wired end-to-end to OCR or WinEvent bridge scripts. |
| `compiled_macro` | `UNIMPLEMENTED` | NO_UNIMPLEMENTED / NO_UNIMPLEMENTED | DESIGN_ONLY | Gene name only in arch_evolve.py:8; no macro compiler, DSL, or replay engine exists in the repository. |

### Verification Genes (`V`)
| Gene | Repo Status | Consumes OCR / WinEvent | Works with `uia_invoke` | Key Evidence / Gap |
|---|---|---|---|---|
| `exit_code_and_hash_diff` | `PARTIAL` | LIMITED_NEEDS_STATE_ARTIFACT / LIMITED_NEEDS_STATE_ARTIFACT | ONLY_WHEN_APP_EMITS_FILE_OR_STATE_ARTIFACT | Gene name in arch_evolve.py:10; CLI primitives exist (sha256_integrity, python_subprocess_timeout_error). In Test A2/B, verification used an out-of-band JSON state file written by the fixture. |
| `puct_sqlite_memory` | `UNIMPLEMENTED` | NO_UNIMPLEMENTED / NO_UNIMPLEMENTED | DESIGN_ONLY | Gene name only in arch_evolve.py:10. arch_evolve.db logs runs/model_attempts, NOT a PUCT tree. |
| `reversible_checkpoint` | `UNIMPLEMENTED` | NO_UNIMPLEMENTED / NO_UNIMPLEMENTED | DESIGN_ONLY | Gene name only in arch_evolve.py:10. sqlite_wal_transaction only tests DB rollback, not GUI/OS reversible checkpoints. |
| `human_pause` | `UNIMPLEMENTED` | NO_UNIMPLEMENTED / NO_UNIMPLEMENTED | DESIGN_ONLY | Gene name only in arch_evolve.py:10. tier_router.py returns string status 'HUMAN_REQUIRED', with no interactive pause/resume hook. |

## Test D: All 32 Reconstructed Rejected Architectures

| # | Genome ID | P | R | A | V | R Status | V Status | Overall |
|---:|---|---|---|---|---|---|---|---|
| 1 | `cfba455f3728af62` | `frame_diff_ocr` | `raw_text_prompt` | `uia_invoke` | `exit_code_and_hash_diff` | `PARTIAL` | `PARTIAL` | **`PARTIAL`** |
| 2 | `366f28d1b5ebae8a` | `frame_diff_ocr` | `raw_text_prompt` | `uia_invoke` | `puct_sqlite_memory` | `PARTIAL` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 3 | `cbeb7b2ef2516083` | `frame_diff_ocr` | `raw_text_prompt` | `uia_invoke` | `reversible_checkpoint` | `PARTIAL` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 4 | `479188163ef34ff1` | `frame_diff_ocr` | `raw_text_prompt` | `uia_invoke` | `human_pause` | `PARTIAL` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 5 | `0c101c7d0789ad5a` | `frame_diff_ocr` | `delta_only_graph` | `uia_invoke` | `exit_code_and_hash_diff` | `UNIMPLEMENTED` | `PARTIAL` | **`PARTIAL`** |
| 6 | `feb84d050d46f655` | `frame_diff_ocr` | `delta_only_graph` | `uia_invoke` | `puct_sqlite_memory` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 7 | `7732c9df4ad3f3ff` | `frame_diff_ocr` | `delta_only_graph` | `uia_invoke` | `reversible_checkpoint` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 8 | `28efdac267821c6a` | `frame_diff_ocr` | `delta_only_graph` | `uia_invoke` | `human_pause` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 9 | `04ae355332747148` | `frame_diff_ocr` | `tier_router` | `uia_invoke` | `exit_code_and_hash_diff` | `IMPLEMENTED` | `PARTIAL` | **`PARTIAL`** |
| 10 | `7dc10c461455334a` | `frame_diff_ocr` | `tier_router` | `uia_invoke` | `puct_sqlite_memory` | `IMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 11 | `06688022920995ba` | `frame_diff_ocr` | `tier_router` | `uia_invoke` | `reversible_checkpoint` | `IMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 12 | `94871f887deca1cf` | `frame_diff_ocr` | `tier_router` | `uia_invoke` | `human_pause` | `IMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 13 | `ebe6068d9539a236` | `frame_diff_ocr` | `compiled_macro` | `uia_invoke` | `exit_code_and_hash_diff` | `UNIMPLEMENTED` | `PARTIAL` | **`PARTIAL`** |
| 14 | `11b887f18047a139` | `frame_diff_ocr` | `compiled_macro` | `uia_invoke` | `puct_sqlite_memory` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 15 | `4d8752a9ad2a542d` | `frame_diff_ocr` | `compiled_macro` | `uia_invoke` | `reversible_checkpoint` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 16 | `54408186b6f18edd` | `frame_diff_ocr` | `compiled_macro` | `uia_invoke` | `human_pause` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 17 | `4a22c3a207e09882` | `win32_event_stream` | `raw_text_prompt` | `uia_invoke` | `exit_code_and_hash_diff` | `PARTIAL` | `PARTIAL` | **`PARTIAL`** |
| 18 | `e6eaa3122d698556` | `win32_event_stream` | `raw_text_prompt` | `uia_invoke` | `puct_sqlite_memory` | `PARTIAL` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 19 | `a478a7bb98904df6` | `win32_event_stream` | `raw_text_prompt` | `uia_invoke` | `reversible_checkpoint` | `PARTIAL` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 20 | `4f9732e279aa3f14` | `win32_event_stream` | `raw_text_prompt` | `uia_invoke` | `human_pause` | `PARTIAL` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 21 | `6bd0071ab6d92f18` | `win32_event_stream` | `delta_only_graph` | `uia_invoke` | `exit_code_and_hash_diff` | `UNIMPLEMENTED` | `PARTIAL` | **`PARTIAL`** |
| 22 | `c757a467635347cc` | `win32_event_stream` | `delta_only_graph` | `uia_invoke` | `puct_sqlite_memory` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 23 | `478245d2007ac19c` | `win32_event_stream` | `delta_only_graph` | `uia_invoke` | `reversible_checkpoint` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 24 | `1391cc8f3328b6e8` | `win32_event_stream` | `delta_only_graph` | `uia_invoke` | `human_pause` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 25 | `9a8d36ae13ea14ff` | `win32_event_stream` | `tier_router` | `uia_invoke` | `exit_code_and_hash_diff` | `IMPLEMENTED` | `PARTIAL` | **`PARTIAL`** |
| 26 | `9162ec5831ce380a` | `win32_event_stream` | `tier_router` | `uia_invoke` | `puct_sqlite_memory` | `IMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 27 | `fa747cde1da23b55` | `win32_event_stream` | `tier_router` | `uia_invoke` | `reversible_checkpoint` | `IMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 28 | `cedb2b73b8e06e6b` | `win32_event_stream` | `tier_router` | `uia_invoke` | `human_pause` | `IMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 29 | `12738cfd0613cc75` | `win32_event_stream` | `compiled_macro` | `uia_invoke` | `exit_code_and_hash_diff` | `UNIMPLEMENTED` | `PARTIAL` | **`PARTIAL`** |
| 30 | `1032df58c7936910` | `win32_event_stream` | `compiled_macro` | `uia_invoke` | `puct_sqlite_memory` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 31 | `51a6e5d3814e9412` | `win32_event_stream` | `compiled_macro` | `uia_invoke` | `reversible_checkpoint` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |
| 32 | `1c8b5499eac5da9a` | `win32_event_stream` | `compiled_macro` | `uia_invoke` | `human_pause` | `UNIMPLEMENTED` | `UNIMPLEMENTED` | **`PARTIAL`** |

## Unresolved Questions & Assumptions

1. **True OS multi-monitor / per-monitor DPI scaling (e.g., 125%/150% Windows Display Scale):** Not altered on the user's live desktop; scaling was simulated via WPF `LayoutTransform` at 96 DPI. Real DPI virtualization mismatches between `GetWindowRect`, `CopyFromScreen`, and `AutomationElement.FromPoint()` remain **untested**.
2. **Provider variance:** Tested on WPF (native `InvokePattern`) and previously on Chrome (Stage 2 `InvokePattern` pass) vs WinForms (Stage 2 `Unsupported Pattern`). Electron, Qt, Java, and authenticated SPAs remain **untested**.
3. **Missing adapters:** `delta_only_graph`, `compiled_macro`, `puct_sqlite_memory`, `reversible_checkpoint`, and `human_pause` are unimplemented design tokens only. No performance scores were assigned.
4. **Transient fixture startup timeouts:** Test A Trial 7 and Test A2 Trial 6 timed out waiting 10s for the disposable WPF process to report its HWND. These are recorded as test-harness launch failures, not bridge resolution failures.

## Evidence Paths

- JSON report: `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\rejected_32_validation.json`
- CSV report: `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\rejected_32_validation.csv`
- Markdown report: `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\rejected_32_validation.md`
- Test A logs: `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\logs\test_a_results.json`, `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\logs\test_a_stdout.log`
- Test A2 logs: `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\logs\test_a2_results.json`, `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\logs\test_a2_stdout.log`
- Test B logs: `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\logs\test_b_results.json`, `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\logs\test_b_raw_events.json`, `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\logs\test_b_stdout.log`
- Screenshots: `C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution\validation_rejected32_20261229_202432\screenshots`
