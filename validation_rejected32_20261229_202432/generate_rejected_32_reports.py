from __future__ import annotations
import csv
import hashlib
import itertools
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(r"C:\Users\user\Documents\My Workspace\LocalAgentArchitectureEvolution")
VAL_DIR = Path(__file__).resolve().parent
LOG_DIR = VAL_DIR / "logs"
SHOT_DIR = VAL_DIR / "screenshots"

sys.path.insert(0, str(REPO_ROOT))
from arch_evolve import GENES, hard_gate  # read-only import; never modifies repo

def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def summarize_latency(vals: list[float]) -> dict:
    clean = [float(v) for v in vals if v is not None]
    if not clean:
        return {"count": 0, "min_ms": None, "median_ms": None, "max_ms": None}
    return {
        "count": len(clean),
        "min_ms": round(min(clean), 2),
        "median_ms": round(statistics.median(clean), 2),
        "max_ms": round(max(clean), 2),
    }

def main():
    test_a = load_json(LOG_DIR / "test_a_results.json")
    test_a2 = load_json(LOG_DIR / "test_a2_results.json")
    test_b = load_json(LOG_DIR / "test_b_results.json")
    test_b_raw = load_json(LOG_DIR / "test_b_raw_events.json")

    # Compute exact empirical metrics
    a_passed = sum(1 for r in test_a if r.get("passed"))
    a_ocr_matched = sum(1 for r in test_a if r.get("matched_line"))
    a_wrong_el = sum(1 for r in test_a if r.get("wrong_element"))
    a_launch_fails = sum(1 for r in test_a if "did not report HWND" in str(r.get("failure_reason") or ""))

    a2_passed = sum(1 for r in test_a2 if r.get("passed"))
    a2_ocr_matched = sum(1 for r in test_a2 if r.get("matched_line"))
    a2_fails = [{"trial": r["trial"], "desc": r["desc"], "reason": r.get("failure_reason")} for r in test_a2 if not r.get("passed")]
    a2_walk_steps = [r.get("ancestor_walk_steps", 0) for r in test_a2 if r.get("passed")]

    b_passed = sum(1 for r in test_b if r.get("passed"))
    b_raw_total = sum(r.get("total_raw_events", 0) for r in test_b)
    b_target_total = sum(r.get("target_pid_events", 0) for r in test_b)
    b_irrelevant_total = sum(r.get("irrelevant_events", 0) for r in test_b)
    b_acc_attempts = sum(r.get("acc_from_event_attempts", 0) for r in test_b)
    b_acc_ok = sum(r.get("acc_from_event_success", 0) for r in test_b)
    b_create_ok = sum(1 for r in test_b if r.get("saw_create"))
    b_show_ok = sum(1 for r in test_b if r.get("saw_show"))
    b_fg_ok = sum(1 for r in test_b if r.get("saw_foreground"))
    b_inv_ev_ok = sum(1 for r in test_b if r.get("saw_invoked"))

    reasoning_matrix = {
        "raw_text_prompt": {
            "implementation_status": "PARTIAL",
            "repo_evidence": "Listed in arch_evolve.py:8. Ad-hoc prompt strings exist in tier_router.py and stage3_browser_integration.py, but no standalone perception-to-prompt adapter is wired to OCR or WinEvent bridges.",
            "required_input": "Normalized text lines + bounding rects (OCR) or window/control snapshot + event metadata (WinEvent).",
            "required_output": "Strict JSON action object (e.g., {\"action\":\"invoke\",\"element_name\":\"...\"}).",
            "required_adapter_or_runtime": "Prompt serializer + local llama.cpp endpoint (e.g. http://127.0.0.1:8089) + JSON parser.",
            "consumes_ocr_bridge": "POSSIBLE_WITH_ADAPTER",
            "consumes_winevent_bridge": "POSSIBLE_WITH_ADAPTER",
            "operates_with_uia_invoke": "YES_WITH_VALIDATION",
            "independent_evidence_required": "JSON schema check + exact element/reference allowlist + independent postcondition read on fixture state.",
            "missing_definition_or_impl": "Dedicated standalone adapter module connecting bridge output to raw prompt generation."
        },
        "delta_only_graph": {
            "implementation_status": "UNIMPLEMENTED",
            "repo_evidence": "Gene name only in arch_evolve.py:8; no graph differ or serializer exists in the repository.",
            "required_input": "Previous and current structured UI scene graph (nodes, edges, bounds, properties, patterns).",
            "required_output": "Compact semantic diff / patch + action selection referencing stable node IDs.",
            "required_adapter_or_runtime": "UI graph builder, node identity tracker across frames/events, diff encoder, reasoning policy.",
            "consumes_ocr_bridge": "NO_WITHOUT_GRAPH_BUILDER",
            "consumes_winevent_bridge": "NO_WITHOUT_GRAPH_BUILDER",
            "operates_with_uia_invoke": "DESIGN_ONLY",
            "independent_evidence_required": "Measured delta accuracy, false-negative suppression rate, and independent target postcondition.",
            "missing_definition_or_impl": "Entire graph schema, diff algorithm, stale-node handling, and runtime adapter."
        },
        "tier_router": {
            "implementation_status": "IMPLEMENTED",
            "repo_evidence": "Implemented in tier_router.py (lines 1-81), unit-tested in tests/test_tier_router.py, and live-verified in Stage 3 (MiniCPM -> Qwen3.5-4B escalation). Not yet wired end-to-end to OCR or WinEvent bridge scripts.",
            "required_input": "Prompt string + deterministic independent validator callable.",
            "required_output": "JSON decision dict + attempt log persisted in SQLite model_attempts table.",
            "required_adapter_or_runtime": "tier_router.py + MiniCPM (:8089) + managed CPU Qwen3.5-4B (:8090).",
            "consumes_ocr_bridge": "YES_VIA_SERIALIZER",
            "consumes_winevent_bridge": "YES_VIA_SERIALIZER",
            "operates_with_uia_invoke": "YES_STAND_ALONE_PROVEN_IN_STAGE3_CHROME",
            "independent_evidence_required": "Exact validator callable + SQLite model_attempts audit row + independent GUI state check.",
            "missing_definition_or_impl": "Direct integration harness wiring OCR/WinEvent bridge output into tier_router.route()."
        },
        "compiled_macro": {
            "implementation_status": "UNIMPLEMENTED",
            "repo_evidence": "Gene name only in arch_evolve.py:8; no macro compiler, DSL, or replay engine exists in the repository.",
            "required_input": "Parameterized workflow specification + target locator predicates.",
            "required_output": "Deterministic sequence of typed actions with pre/postcondition guards.",
            "required_adapter_or_runtime": "Macro DSL/compiler, replay executor, precondition drift detector.",
            "consumes_ocr_bridge": "NO_UNIMPLEMENTED",
            "consumes_winevent_bridge": "NO_UNIMPLEMENTED",
            "operates_with_uia_invoke": "DESIGN_ONLY",
            "independent_evidence_required": "Deterministic replay pass rate, drift-abort tests, and independent postcondition verification.",
            "missing_definition_or_impl": "Entire macro language, compiler, versioned storage, and runtime executor."
        }
    }

    verification_matrix = {
        "exit_code_and_hash_diff": {
            "implementation_status": "PARTIAL",
            "repo_evidence": "Gene name in arch_evolve.py:10; CLI primitives exist (sha256_integrity, python_subprocess_timeout_error). In Test A2/B, verification used an out-of-band JSON state file written by the fixture.",
            "required_input": "Subprocess exit code and/or pre/post file bytes or state artifact hash.",
            "required_output": "Boolean pass/fail + SHA-256 digest diff.",
            "required_adapter_or_runtime": "Subprocess runner + hashlib.sha256 comparator.",
            "consumes_ocr_bridge": "LIMITED_NEEDS_STATE_ARTIFACT",
            "consumes_winevent_bridge": "LIMITED_NEEDS_STATE_ARTIFACT",
            "operates_with_uia_invoke": "ONLY_WHEN_APP_EMITS_FILE_OR_STATE_ARTIFACT",
            "independent_evidence_required": "Matching expected post-action artifact hash/content independent of the invoke return code.",
            "missing_definition_or_impl": "No general GUI-state hash/oracle adapter for apps that do not emit an out-of-band file."
        },
        "puct_sqlite_memory": {
            "implementation_status": "UNIMPLEMENTED",
            "repo_evidence": "Gene name only in arch_evolve.py:10. arch_evolve.db logs runs/model_attempts, NOT a PUCT tree.",
            "required_input": "State hash, action candidates, reward/outcome signal, visit counts.",
            "required_output": "Updated SQLite search-tree priors/values + action ranking.",
            "required_adapter_or_runtime": "PUCT algorithm + SQLite schema for state/action nodes + reward oracle.",
            "consumes_ocr_bridge": "NO_UNIMPLEMENTED",
            "consumes_winevent_bridge": "NO_UNIMPLEMENTED",
            "operates_with_uia_invoke": "DESIGN_ONLY",
            "independent_evidence_required": "Measured regret/success improvement over flat baseline across repeated trials.",
            "missing_definition_or_impl": "Entire PUCT algorithm, state hashing scheme, SQLite tables, and rollback policy."
        },
        "reversible_checkpoint": {
            "implementation_status": "UNIMPLEMENTED",
            "repo_evidence": "Gene name only in arch_evolve.py:10. sqlite_wal_transaction only tests DB rollback, not GUI/OS reversible checkpoints.",
            "required_input": "Pre-action snapshot of target state + compensating undo/restore procedure.",
            "required_output": "Verified rollback restoring exact prior state on failure.",
            "required_adapter_or_runtime": "Snapshot manager + undo/compensation registry for each action type.",
            "consumes_ocr_bridge": "NO_UNIMPLEMENTED",
            "consumes_winevent_bridge": "NO_UNIMPLEMENTED",
            "operates_with_uia_invoke": "DESIGN_ONLY",
            "independent_evidence_required": "Forced-failure test proving pre-action and post-rollback state hashes match.",
            "missing_definition_or_impl": "No OS/GUI/app checkpoint-restore implementation exists."
        },
        "human_pause": {
            "implementation_status": "UNIMPLEMENTED",
            "repo_evidence": "Gene name only in arch_evolve.py:10. tier_router.py returns string status 'HUMAN_REQUIRED', with no interactive pause/resume hook.",
            "required_input": "Risk/confidence trigger + serialized action context + operator response.",
            "required_output": "Approved/rejected/modified continuation token persisted in audit log.",
            "required_adapter_or_runtime": "Interactive prompt/queue UI or CLI pause handler + timeout/abort logic.",
            "consumes_ocr_bridge": "NO_UNIMPLEMENTED",
            "consumes_winevent_bridge": "NO_UNIMPLEMENTED",
            "operates_with_uia_invoke": "DESIGN_ONLY",
            "independent_evidence_required": "Verified pause, operator approve/deny branch, resume/abort outcome, and audit record.",
            "missing_definition_or_impl": "No interactive pause/resume protocol or timeout handler exists."
        }
    }

    # Reconstruct all 192 combinations and filter the 32 rejected by hard_gate
    all_combos = []
    rejected_32 = []
    for p, r, a, v in itertools.product(GENES["P"], GENES["R"], GENES["A"], GENES["V"]):
        g = {"P": p, "R": r, "A": a, "V": v}
        ok, reason = hard_gate(g)
        gid = hashlib.sha256(json.dumps(g, sort_keys=True).encode()).hexdigest()[:16]
        all_combos.append((gid, g, ok, reason))
        if not ok:
            if p == "frame_diff_ocr":
                bridge_type = "OCR-to-UIA (frame_diff_ocr -> uia_invoke)"
                bridge_naive = f"FAIL ({a_passed}/{len(test_a)}; 11/11 OCR hits resolved ControlType.Text without InvokePattern; 1 HWND timeout)"
                bridge_mitigated = f"PASS ({a2_passed}/{len(test_a2)} with ControlViewWalker.GetParent() 1-step ancestor walk; 1 transient HWND timeout)"
                bridge_works = True
            elif p == "win32_event_stream":
                bridge_type = "WinEvent-to-UIA (win32_event_stream -> uia_invoke)"
                bridge_naive = f"PASS ({b_passed}/{len(test_b)} via FromHandle + descendant Button query; EVENT_OBJECT_INVOKED missed 12/12)"
                bridge_mitigated = f"PASS ({b_passed}/{len(test_b)}; AccessibleObjectFromEvent succeeded {b_acc_ok}/{b_acc_attempts} target events)"
                bridge_works = True
            else:
                bridge_type = "UNKNOWN"
                bridge_naive = "NOT TESTED"
                bridge_mitigated = "NOT TESTED"
                bridge_works = False

            r_status = reasoning_matrix[r]["implementation_status"]
            v_status = verification_matrix[v]["implementation_status"]

            # Overall status classification per prompt rubric:
            # PASS: executed successfully with independent verification (full 4-layer integrated run).
            # PARTIAL: bridge works but another required adapter is missing or un-integrated.
            # FAIL: reproducible technical failure.
            # NOT TESTED: no execution evidence.
            # UNSUPPORTED: required capability absent in the tested provider.
            if bridge_works:
                overall = "PARTIAL"
                missing = []
                if r_status != "IMPLEMENTED":
                    missing.append(f"R:{r} ({r_status})")
                else:
                    missing.append(f"R:{r} (implemented standalone, not wired to {p} bridge)")
                if v_status != "IMPLEMENTED":
                    missing.append(f"V:{v} ({v_status})")
                overall_reason = "Bridge validated on WPF disposable fixture, but full end-to-end architecture incomplete: " + "; ".join(missing)
            else:
                overall = "NOT TESTED"
                overall_reason = "No bridge execution evidence"

            rejected_32.append({
                "genome_id": gid,
                "P": p,
                "R": r,
                "A": a,
                "V": v,
                "static_gate_pass": ok,
                "static_gate_reason": reason,
                "bridge_type": bridge_type,
                "bridge_naive_test_result": bridge_naive,
                "bridge_mitigated_test_result": bridge_mitigated,
                "reasoning_adapter_status": r_status,
                "verification_adapter_status": v_status,
                "overall_status": overall,
                "overall_reason": overall_reason,
                "performance_score": None,
                "performance_score_note": "No score assigned per rule 7 (unimplemented or un-integrated adapters)."
            })

    assert len(all_combos) == 192, f"Expected 192 combos, got {len(all_combos)}"
    assert len(rejected_32) == 32, f"Expected 32 rejected combos, got {len(rejected_32)}"

    status_counts = {}
    for s in ("PASS", "PARTIAL", "FAIL", "NOT TESTED", "UNSUPPORTED"):
        status_counts[s] = sum(1 for row in rejected_32 if row["overall_status"] == s)

    report = {
        "schema_version": "1.0",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "host": "GHOST-WS",
        "os": "Windows 11 build 10.0.26200",
        "display_context": {
            "primary_bounds": "1920x1080",
            "working_area": "1920x1032",
            "os_dpi": "96x96 (100%)",
            "scaling_test_method": "WPF LayoutTransform ScaleTransform (0.85x to 2.0x) inside disposable fixture; OS monitor DPI setting was NOT altered."
        },
        "repo": str(REPO_ROOT),
        "branch": "main",
        "original_gate_modified": False,
        "production_code_modified": False,
        "total_enumerated": len(all_combos),
        "total_rejected": len(rejected_32),
        "status_counts_all_32": status_counts,
        "bridge_level_findings": {
            "test_a_ocr_naive_from_point": {
                "status": "FAIL",
                "trials": len(test_a),
                "passed": a_passed,
                "ocr_exact_matches": a_ocr_matched,
                "wrong_element_hits": a_wrong_el,
                "fixture_hwnd_timeouts": a_launch_fails,
                "ocr_latency_ms": summarize_latency([r.get("ocr_ms") for r in test_a]),
                "root_cause": "On WPF Button controls, AutomationElement.FromPoint() at the OCR text bounding-box center hits the inner ControlType.Text (TextBlock) element rather than the enclosing ControlType.Button. ControlType.Text lacks InvokePattern."
            },
            "test_a2_ocr_from_point_with_ancestor_walk": {
                "status": "PASS",
                "trials": len(test_a2),
                "passed": a2_passed,
                "ocr_exact_matches": a2_ocr_matched,
                "decoy_clicks": sum(r.get("postcondition_decoy_clicks", 0) for r in test_a2),
                "ancestor_walk_steps": {"min": min(a2_walk_steps), "max": max(a2_walk_steps)} if a2_walk_steps else None,
                "failures": a2_fails,
                "capture_latency_ms": summarize_latency([r.get("capture_ms") for r in test_a2]),
                "ocr_latency_ms": summarize_latency([r.get("ocr_ms") for r in test_a2]),
                "uia_resolve_latency_ms": summarize_latency([r.get("uia_resolve_ms") for r in test_a2]),
                "invoke_latency_ms": summarize_latency([r.get("invoke_ms") for r in test_a2]),
                "total_latency_ms": summarize_latency([r.get("total_ms") for r in test_a2]),
                "note": "1-step ControlViewWalker.GetParent() walk resolved ControlType.Button:Approve Target and InvokePattern in 11/11 captured trials."
            },
            "test_b_winevent_to_uia": {
                "status": "PASS",
                "trials": len(test_b),
                "passed": b_passed,
                "decoy_clicks": sum(r.get("postcondition_decoy_clicks", 0) for r in test_b),
                "raw_events_total": b_raw_total,
                "target_pid_events_total": b_target_total,
                "irrelevant_events_total": b_irrelevant_total,
                "lifecycle_event_coverage": {
                    "EVENT_OBJECT_CREATE": f"{b_create_ok}/{len(test_b)}",
                    "EVENT_OBJECT_SHOW": f"{b_show_ok}/{len(test_b)}",
                    "EVENT_SYSTEM_FOREGROUND": f"{b_fg_ok}/{len(test_b)}",
                    "EVENT_OBJECT_INVOKED": f"{b_inv_ev_ok}/{len(test_b)} (missed on WPF InvokePattern.Invoke)"
                },
                "accessible_object_from_event": {
                    "attempts": b_acc_attempts,
                    "successes": b_acc_ok,
                    "success_rate": round(b_acc_ok / b_acc_attempts, 4) if b_acc_attempts else None
                },
                "uia_from_handle_latency_ms": summarize_latency([r.get("uia_from_handle_ms") for r in test_b]),
                "uia_descendant_resolve_latency_ms": summarize_latency([r.get("uia_descendant_resolve_ms") for r in test_b]),
                "invoke_latency_ms": summarize_latency([r.get("invoke_ms") for r in test_b]),
                "total_latency_ms": summarize_latency([r.get("total_ms") for r in test_b]),
                "raw_event_sample_records": len(test_b_raw)
            },
            "prior_stage2_winforms_provider_note": {
                "status": "UNSUPPORTED",
                "detail": "Per stage2_capability_report.json, an earlier WinForms fixture returned 'Unsupported Pattern' for InvokePattern (controls wrapped as Pane). Thus InvokePattern availability is provider-dependent and cannot be assumed across all desktop apps."
            }
        },
        "reasoning_compatibility": reasoning_matrix,
        "verification_compatibility": verification_matrix,
        "gate_justification_verdict": {
            "static_gate_justified_as_currently_written": False,
            "refined_assessment": (
                "PARTIALLY JUSTIFIED AS A CONSERVATIVE SAFETY DEFAULT, BUT FACTUALLY TOO BROAD AS A PERMANENT ARCHITECTURAL IMPOSSIBILITY. "
                "Empirical tests on GHOST-WS prove both frame_diff_ocr -> uia_invoke (with 1-step ancestor walk, 11/12) and "
                "win32_event_stream -> uia_invoke (via FromHandle + descendant lookup, 12/12) CAN resolve and invoke UIA controls "
                "on a WPF fixture with independent verification and zero decoy clicks. However, naive OCR FromPoint() without ancestor "
                "walking failed 0/12 (hitting ControlType.Text), WinForms lacked InvokePattern in prior Stage 2 testing, and "
                "WPF InvokePattern did not emit EVENT_OBJECT_INVOKED (missed 12/12). Therefore, the rejection rule should NOT be "
                "silently deleted, nor should any of the 32 architectures be promoted yet; any future revision should treat these as "
                "provider- and bridge-dependent capabilities gated on runtime pattern probes and ancestor walking."
            )
        },
        "rejected_32": rejected_32,
        "evidence_paths": {
            "validation_dir": str(VAL_DIR),
            "test_a_results": str(LOG_DIR / "test_a_results.json"),
            "test_a_stdout": str(LOG_DIR / "test_a_stdout.log"),
            "test_a2_results": str(LOG_DIR / "test_a2_results.json"),
            "test_a2_stdout": str(LOG_DIR / "test_a2_stdout.log"),
            "test_b_results": str(LOG_DIR / "test_b_results.json"),
            "test_b_raw_events": str(LOG_DIR / "test_b_raw_events.json"),
            "test_b_stdout": str(LOG_DIR / "test_b_stdout.log"),
            "screenshots_dir": str(SHOT_DIR)
        }
    }

    json_path = VAL_DIR / "rejected_32_validation.json"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")

    csv_path = VAL_DIR / "rejected_32_validation.csv"
    fieldnames = [
        "genome_id", "P", "R", "A", "V", "static_gate_pass", "static_gate_reason",
        "bridge_type", "bridge_naive_test_result", "bridge_mitigated_test_result",
        "reasoning_adapter_status", "verification_adapter_status",
        "overall_status", "overall_reason", "performance_score"
    ]
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fieldnames)
        w.writeheader()
        for row in rejected_32:
            w.writerow({k: row.get(k) for k in fieldnames})

    # Write Markdown report
    md_lines = [
        "# Validation Report: 32 Statically Rejected Architectures",
        "",
        f"- **Generated (UTC):** `{report['generated_at_utc']}`",
        "- **Host:** `GHOST-WS` (Windows 11 build `10.0.26200`, primary display `1920x1080`, OS DPI `96x96 / 100%`)",
        f"- **Repository:** `{REPO_ROOT}` (branch `main`)",
        "- **Production code / gate / baseline modified:** `NO` (validation-only exercise)",
        f"- **Validation directory:** `{VAL_DIR}`",
        "",
        "## Executive Summary & Exact Status Counts",
        "",
        "Reconstructed from live `arch_evolve.GENES` (192 total genomes) and `arch_evolve.hard_gate` (**32 rejected**):",
        "",
        "| Overall Architecture Status | Count (out of 32) | Meaning |",
        "|---|---:|---|",
        f"| `PASS` | **{status_counts['PASS']}** | Full 4-layer architecture executed end-to-end with independent verification |",
        f"| `PARTIAL` | **{status_counts['PARTIAL']}** | Bridge proven on WPF fixture, but another required `R`/`V` adapter is missing or not wired end-to-end |",
        f"| `FAIL` | **{status_counts['FAIL']}** | Reproducible technical failure at architecture level |",
        f"| `NOT TESTED` | **{status_counts['NOT TESTED']}** | No execution evidence |",
        f"| `UNSUPPORTED` | **{status_counts['UNSUPPORTED']}** | Required capability absent in tested provider |",
        "",
        "> **Bridge-level vs. Architecture-level distinction:**",
        f"> - **Test A (naive OCR `FromPoint()` only):** `FAIL` (**{a_passed}/{len(test_a)}** passed — 11/11 OCR-matched hits returned inner `ControlType.Text` lacking `InvokePattern`; 1 HWND startup timeout).",
        f"> - **Test A2 (OCR `FromPoint()` + 1-step `ControlViewWalker.GetParent()` walk):** `PASS` (**{a2_passed}/{len(test_a2)}** passed; 1 transient HWND startup timeout in Trial 6; 0 decoy clicks).",
        f"> - **Test B (WinEvent `SetWinEventHook` + `AccessibleObjectFromEvent` + `FromHandle()` + descendant `Button` lookup):** `PASS` (**{b_passed}/{len(test_b)}** passed; `EVENT_OBJECT_INVOKED` missed 12/12 on WPF; 0 decoy clicks).",
        "> - **Prior Stage 2 WinForms provider:** `UNSUPPORTED` (`InvokePattern` unavailable on WinForms fixture controls per `stage2_capability_report.json`).",
        "",
        "## Is the Original Rejection Rule Justified?",
        "",
        "**Verdict:** **Partially justified as a conservative safety default, but factually too broad as a permanent claim of impossibility.**",
        "",
        "Both `frame_diff_ocr -> uia_invoke` (with ancestor walking) and `win32_event_stream -> uia_invoke` (via `FromHandle()` + descendant resolution) demonstrably work on a native WPF fixture with zero decoy clicks and independent state verification. However, naive `FromPoint()` failed 100% of captured WPF trials (0/12), WinForms lacked `InvokePattern` in Stage 2, and WPF `InvokePattern.Invoke()` did not emit `EVENT_OBJECT_INVOKED`. **Do not modify the gate or promote any architecture yet**—no candidate has complete, wired `R`+`V` adapters.",
        "",
        "## Test A vs Test A2: OCR-to-UIA Bridge",
        "",
        "- **Fixture:** Disposable WPF app (`disposable_wpf_fixture.ps1`) with `Approve Target`, `Approve Decoy`, `Reject Order`, `Cancel Action`, `Reset State`, and out-of-band JSON state file.",
        "- **Conditions:** 12 trials across varied screen coordinates (`left=40..1250`, `top=40..620`) and WPF `LayoutTransform` scales (`0.85x`, `1.0x`, `1.25x`, `1.5x`, `1.75x`, `2.0x`). OS monitor DPI remained `96x96 (100%)`.",
        f"- **Test A (naive `FromPoint()`):** **{a_passed}/{len(test_a)} passed**. OCR exact match: `{a_ocr_matched}/{len(test_a)}`. Wrong-element hits (`ControlType.Text`): `{a_wrong_el}`. Fixture HWND timeout: `{a_launch_fails}` (Trial 7). OCR median latency: `{report['bridge_level_findings']['test_a_ocr_naive_from_point']['ocr_latency_ms']['median_ms']} ms`.",
        f"- **Test A2 (with `ControlViewWalker.GetParent()` walk):** **{a2_passed}/{len(test_a2)} passed**. All 11 successful trials walked **1 step** from `ControlType.Text` to `ControlType.Button:Approve Target`, invoked `InvokePattern`, and verified `TARGET_APPROVED_COUNT=1` with `decoy_clicks=0`.",
        f"  - Latency medians: capture `{report['bridge_level_findings']['test_a2_ocr_from_point_with_ancestor_walk']['capture_latency_ms']['median_ms']} ms`, OCR `{report['bridge_level_findings']['test_a2_ocr_from_point_with_ancestor_walk']['ocr_latency_ms']['median_ms']} ms`, UIA resolve `{report['bridge_level_findings']['test_a2_ocr_from_point_with_ancestor_walk']['uia_resolve_latency_ms']['median_ms']} ms`, invoke `{report['bridge_level_findings']['test_a2_ocr_from_point_with_ancestor_walk']['invoke_latency_ms']['median_ms']} ms`.",
        f"  - Failure detail: `{a2_fails}`",
        "",
        "## Test B: WinEvent-to-UIA Bridge",
        "",
        f"- **Result:** **{b_passed}/{len(test_b)} passed**, `0` decoy clicks.",
        f"- **Event stream noise:** `{b_raw_total}` total raw events (`{b_target_total}` target PID, `{b_irrelevant_total}` irrelevant/non-target).",
        f"- **Lifecycle event coverage:** `CREATE` {b_create_ok}/12, `SHOW` {b_show_ok}/12, `FOREGROUND` {b_fg_ok}/12, `EVENT_OBJECT_INVOKED` **{b_inv_ev_ok}/12** (missed on WPF `InvokePattern.Invoke`).",
        f"- **`AccessibleObjectFromEvent`:** succeeded on **{b_acc_ok}/{b_acc_attempts}** ({report['bridge_level_findings']['test_b_winevent_to_uia']['accessible_object_from_event']['success_rate']*100:.1f}%) target PID events.",
        f"- **Latency medians:** `FromHandle` `{report['bridge_level_findings']['test_b_winevent_to_uia']['uia_from_handle_latency_ms']['median_ms']} ms`, descendant `Button` query `{report['bridge_level_findings']['test_b_winevent_to_uia']['uia_descendant_resolve_latency_ms']['median_ms']} ms`, invoke `{report['bridge_level_findings']['test_b_winevent_to_uia']['invoke_latency_ms']['median_ms']} ms`.",
        "",
        "## Test C: Reasoning & Verification Gene Compatibility",
        "",
        "### Reasoning Genes (`R`)",
        "| Gene | Repo Status | Consumes OCR / WinEvent | Works with `uia_invoke` | Key Evidence / Gap |",
        "|---|---|---|---|---|",
    ]
    for k, info in reasoning_matrix.items():
        md_lines.append(f"| `{k}` | `{info['implementation_status']}` | {info['consumes_ocr_bridge']} / {info['consumes_winevent_bridge']} | {info['operates_with_uia_invoke']} | {info['repo_evidence']} |")

    md_lines += [
        "",
        "### Verification Genes (`V`)",
        "| Gene | Repo Status | Consumes OCR / WinEvent | Works with `uia_invoke` | Key Evidence / Gap |",
        "|---|---|---|---|---|",
    ]
    for k, info in verification_matrix.items():
        md_lines.append(f"| `{k}` | `{info['implementation_status']}` | {info['consumes_ocr_bridge']} / {info['consumes_winevent_bridge']} | {info['operates_with_uia_invoke']} | {info['repo_evidence']} |")

    md_lines += [
        "",
        "## Test D: All 32 Reconstructed Rejected Architectures",
        "",
        "| # | Genome ID | P | R | A | V | R Status | V Status | Overall |",
        "|---:|---|---|---|---|---|---|---|---|",
    ]
    for i, row in enumerate(rejected_32, 1):
        md_lines.append(f"| {i} | `{row['genome_id']}` | `{row['P']}` | `{row['R']}` | `{row['A']}` | `{row['V']}` | `{row['reasoning_adapter_status']}` | `{row['verification_adapter_status']}` | **`{row['overall_status']}`** |")

    md_lines += [
        "",
        "## Unresolved Questions & Assumptions",
        "",
        "1. **True OS multi-monitor / per-monitor DPI scaling (e.g., 125%/150% Windows Display Scale):** Not altered on the user's live desktop; scaling was simulated via WPF `LayoutTransform` at 96 DPI. Real DPI virtualization mismatches between `GetWindowRect`, `CopyFromScreen`, and `AutomationElement.FromPoint()` remain **untested**.",
        "2. **Provider variance:** Tested on WPF (native `InvokePattern`) and previously on Chrome (Stage 2 `InvokePattern` pass) vs WinForms (Stage 2 `Unsupported Pattern`). Electron, Qt, Java, and authenticated SPAs remain **untested**.",
        "3. **Missing adapters:** `delta_only_graph`, `compiled_macro`, `puct_sqlite_memory`, `reversible_checkpoint`, and `human_pause` are unimplemented design tokens only. No performance scores were assigned.",
        "4. **Transient fixture startup timeouts:** Test A Trial 7 and Test A2 Trial 6 timed out waiting 10s for the disposable WPF process to report its HWND. These are recorded as test-harness launch failures, not bridge resolution failures.",
        "",
        "## Evidence Paths",
        "",
        f"- JSON report: `{json_path}`",
        f"- CSV report: `{csv_path}`",
        f"- Markdown report: `{VAL_DIR / 'rejected_32_validation.md'}`",
        f"- Test A logs: `{LOG_DIR / 'test_a_results.json'}`, `{LOG_DIR / 'test_a_stdout.log'}`",
        f"- Test A2 logs: `{LOG_DIR / 'test_a2_results.json'}`, `{LOG_DIR / 'test_a2_stdout.log'}`",
        f"- Test B logs: `{LOG_DIR / 'test_b_results.json'}`, `{LOG_DIR / 'test_b_raw_events.json'}`, `{LOG_DIR / 'test_b_stdout.log'}`",
        f"- Screenshots: `{SHOT_DIR}`",
    ]
    md_path = VAL_DIR / "rejected_32_validation.md"
    md_path.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(f"GENERATED: {json_path}")
    print(f"GENERATED: {csv_path}")
    print(f"GENERATED: {md_path}")
    print(f"STATUS_COUNTS: {json.dumps(status_counts)}")

if __name__ == "__main__":
    main()
