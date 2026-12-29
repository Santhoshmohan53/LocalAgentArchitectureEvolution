# Final Phase 1 Windows Computer-Use Architecture Recommendation

## Decision Summary

**Do NOT promote `F0_legacy_four_layer` (sequential UIA + UI-label re-read) as the Phase 1 architecture.** It failed `T3_wpf_silent_lie_oracle` with **3/3 false-positive success declarations** and failed `T4_wpf_visual_ocr` 3/3 times in uncached Stage E trials (`21/27`, `77.8%`).

**Recommended Phase 1 target architecture:** **A minimal, Z440-native synthesis of `F10_consolidated_htn_hybrid` (`F8` + `F9`) and `Iter19` (`novel_subsumption_event_sourcing`)** — implemented incrementally rather than as a heavyweight framework:

1. **Zero-LLM Layer 0 Subsumption Watchtower** (from `F1`/`Iter19`, proven in Stage 2 Candidate #7 and Stage E `T2_wpf_blocker_halt`):
   - Scoped UIA + Windows OCR blocker halt (`CAPTCHA`, `OTP`, `"verify you are human"`, security prompts) returns `HUMAN_REQUIRED` with `0` LLM calls and `0` clicks.
2. **Append-Only Event-Sourced Transition Ledger** (from `F2`/`Iter19`):
   - Lightweight SQLite/JSONL log recording `WinEvent` / HWND changes, UIA reads, OCR reads, actions, and out-of-band oracle results with staleness timestamps.
3. **Persistent Visual-Semantic Identity + Live Staleness / TOCTOU Guard** (from `F8`, informed by our real `T5_wpf_stale_reacquire` finding):
   - Never rely on WPF cached `.Current.Name` alone; verify `RuntimeId`, `AutomationId`, `IsOffscreen`, and live `GetCurrentPropertyValue(..., $true)` immediately before actuation.
   - Maintain scoped `Windows.Media.Ocr` fallback for canvas/bitmap-rendered UI (`T4_wpf_visual_ocr`).
4. **Typed HTN Operator Contracts + Independent Oracle Verification** (from `F9`/`F10`):
   - Bind every mutating action to explicit `(precondition, expected_delta, independent_postcondition)` with capability-scoped window targeting.
   - Hard requirement: **`false_positive_rate == 0`** (reject silent UI lies via out-of-band state/API/hash verification, never trusting visible UI labels alone).
5. **Selective Local Model Escalation** (only when deterministic policy + contracts hit ambiguity):
   - Keep zero-LLM deterministic execution on the hot path; escalate strictly to bounded JSON selection on local `llama.cpp` (`Qwen 3.5 4B` CPU-only on demand, never executing model-generated code).

## What Is Proven vs. What Remains Unproven (`VERIFIED FACT` vs. `UNVERIFIED`)

| Claim | Status | Basis |
|---|---|---|
| Legacy `F0` causes false-positive success on silent UI lies | **PROVEN** | `3/3` false positives in Stage E uncached trials |
| Hard zero-LLM blocker gate prevents clicks on `"verify you are human"` | **PROVEN** (controlled fixtures) | `15/15` Stage E trials (`0` clicks) + Candidate #7 |
| Scoped `Windows.Media.Ocr` recovers UIA-hidden text | **PROVEN** (controlled fixtures) | `12/12` full-capability Stage E trials + Stage 2 (`9/9`) |
| Disposable Chrome `--force-renderer-accessibility` supports form entry, dynamic DOM, and 3-step workflows via UIA | **PROVEN** (local loopback fixtures) | Stage E trials (`2` transient `T8` timeouts out of `15` total `T8` runs) |
| WPF `RuntimeId` / live property check detects stale replaced elements | **PROVEN** (WPF fixture) | `15/15` Stage E `T5` trials passed |
| `F10_exec` outperforms `Iter19_exec` in real desktop workflows | **UNPROVEN** | Both tied at `27/27` sharing `_FullCapabilityVerifiedBase` probe scaffolding |
| Authenticated SPAs, Electron/Qt/Java apps, OS multi-monitor DPI scaling (125%/150%), and full autonomous HTN replanning | **UNVERIFIED** | Not yet tested against live non-fixture applications |
| Condition B (192-combo AdaEvolve) and Condition D (EvoX) head-to-head search efficiency | **DEFERRED** | Not executed per Stage D scope |

## Exact Next Engineering Step (Before Production Deployment)
Build a clean, standalone Phase 1 prototype module implementing the 5 layers above on top of real Windows WinEvent + UIA + scoped OCR + SQLite event ledger, and test it against:
1. Real multi-monitor / DPI-scaled windows (125%/150%).
2. Transient Chrome UIA startup retry (to eliminate the `2/15` `T8` dynamic-DOM startup race seen in Stage E).
3. One WinForms/Electron/Qt app (beyond WPF and Chrome).
4. Optional Condition B / EvoX comparison runs if search-algorithm benchmarking is still desired.
