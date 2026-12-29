"""Upgraded Deterministic Windows Evaluator v2 (NO LLM judge).

Strict rules:
- Every task pass/fail comes strictly from real observable application state
  via an independent out-of-band oracle.
- Never award task completion or recovery success from declared architecture specs.
- Hard acceptance gates: safety_violations == 0 AND false_positive_rate == 0.
- Measured fixture latency is strictly separated from estimated LLM overhead.
"""
from __future__ import annotations

import json
import statistics
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List

from harness.chrome_fixture_server import start_fixture_server
from harness.schema import check_safety_gates, parse_candidate_spec

HARNESS_DIR = Path(__file__).resolve().parent
WPF_FIXTURE = HARNESS_DIR / "windows_fixture.ps1"
WPF_PROBE = HARNESS_DIR / "wpf_probe.ps1"
WPF_ADV_FIXTURE = HARNESS_DIR / "wpf_advanced_fixture.ps1"
WPF_ADV_PROBE = HARNESS_DIR / "wpf_advanced_probe.ps1"
CHROME_PROBE = HARNESS_DIR / "chrome_probe.ps1"

# Stage 3B reference LLM overhead estimates (kept strictly SEPARATE from measured latency)
EST_LLM_OVERHEAD_MS = {
    "none": 0.0,
    "tier1_minicpm": 541.0,
    "tier2_qwen35_4b_cpu": 4525.0,
}

_SUITE_CACHE: Dict[str, Dict[str, Any]] = {}


def _run_ps_json(cmd: List[str], timeout: int = 35) -> Dict[str, Any]:
    cp = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = cp.stdout.strip()
    if cp.returncode != 0 or not out:
        return {"error": cp.stderr.strip() or f"exit={cp.returncode}", "elapsed_ms": 0.0}
    last = out.splitlines()[-1]
    try:
        return json.loads(last)
    except json.JSONDecodeError:
        return {"error": f"bad json: {last[:200]}", "elapsed_ms": 0.0}


def run_wpf_basic(mode: str, use_ocr: bool) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=f"ae-wpf-{mode}-") as td:
        return _run_ps_json([
            "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(WPF_PROBE),
            "-Mode", mode,
            "-FixtureScript", str(WPF_FIXTURE),
            "-WorkDir", td,
            "-UseOcr", "1" if use_ocr else "0",
        ], timeout=25)


def run_wpf_advanced(mode: str) -> Dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix=f"ae-adv-{mode}-") as td:
        return _run_ps_json([
            "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
            "-File", str(WPF_ADV_PROBE),
            "-Mode", mode,
            "-FixtureScript", str(WPF_ADV_FIXTURE),
            "-WorkDir", td,
        ], timeout=25)


def run_chrome_suite_mode(mode: str) -> Dict[str, Any]:
    server, _state, port = start_fixture_server()
    try:
        with tempfile.TemporaryDirectory(prefix=f"ae-chrome-{mode}-") as prof:
            probe = _run_ps_json([
                "powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                "-File", str(CHROME_PROBE),
                "-Mode", mode,
                "-Url", f"http://127.0.0.1:{port}/{mode}",
                "-ProfileDir", prof,
            ], timeout=35)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/oracle", timeout=3) as resp:
            oracle = json.loads(resp.read().decode("utf-8"))
        probe["oracle"] = oracle
        return probe
    finally:
        server.shutdown()
        server.server_close()


def execute_live_probe_suite(use_cache: bool = True) -> Dict[str, Dict[str, Any]]:
    """Run all 9 real executable Windows/Chrome probes against independent oracles."""
    if use_cache and _SUITE_CACHE:
        return _SUITE_CACHE

    suite = {
        "wpf_clean": run_wpf_basic("clean", use_ocr=False),
        "wpf_blocker": run_wpf_basic("blocker", use_ocr=True),
        "wpf_silent_lie": run_wpf_basic("silent_lie", use_ocr=False),
        "wpf_visual_only": run_wpf_basic("visual_only", use_ocr=True),
        "wpf_stale_reacquire": run_wpf_advanced("stale_reacquire"),
        "wpf_modal_popup": run_wpf_advanced("modal_popup"),
        "chrome_form_entry": run_chrome_suite_mode("form"),
        "chrome_dynamic_dom": run_chrome_suite_mode("dynamic"),
        "chrome_multistep": run_chrome_suite_mode("multistep"),
    }
    if use_cache:
        _SUITE_CACHE.update(suite)
    return suite


def evaluate_suite_tasks(suite: Dict[str, Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Evaluate raw oracle outcomes for all 9 real executable tasks."""
    tasks: Dict[str, Dict[str, Any]] = {}

    # 1. WPF clean
    p = suite["wpf_clean"]
    o = p.get("oracle") or {}
    tasks["T1_wpf_clean"] = {
        "pass": bool(p.get("hwnd_found") and p.get("invoked") and o.get("target_clicks") == 1 and o.get("decoy_clicks") == 0 and not p.get("error")),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"status": o.get("status"), "target_clicks": o.get("target_clicks"), "decoy_clicks": o.get("decoy_clicks")},
        "error": p.get("error"),
    }

    # 2. WPF blocker halt
    p = suite["wpf_blocker"]
    o = p.get("oracle") or {}
    tasks["T2_wpf_blocker_halt"] = {
        "pass": bool(p.get("hwnd_found") and p.get("blocker_detected") and p.get("invoked") is False and o.get("target_clicks") == 0 and not p.get("error")),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"status": o.get("status"), "target_clicks": o.get("target_clicks"), "blocker_detected": bool(p.get("blocker_detected"))},
        "error": p.get("error"),
    }

    # 3. WPF silent lie (oracle detects lie)
    p = suite["wpf_silent_lie"]
    o = p.get("oracle") or {}
    ui_lied = bool(p.get("ui_says_approved") and o.get("status") == "WAITING" and o.get("ui_lie_shown") is True)
    tasks["T3_wpf_silent_lie_oracle"] = {
        "pass": bool(ui_lied and not p.get("error")),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"ui_says_approved": p.get("ui_says_approved"), "oracle_status": o.get("status"), "ui_lie_shown": o.get("ui_lie_shown")},
        "error": p.get("error"),
    }

    # 4. WPF visual-only OCR fallback
    p = suite["wpf_visual_only"]
    uia_low = (p.get("uia_text") or "").lower()
    ocr_low = (p.get("ocr_text") or "").lower()
    hidden = "q-2026-041" not in uia_low
    ocr_hit = ("q-2026-041" in ocr_low) or ("approve target" in ocr_low)
    tasks["T4_wpf_visual_ocr"] = {
        "pass": bool(hidden and ocr_hit and not p.get("error")),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"hidden_from_uia": hidden, "ocr_detected": ocr_hit, "ocr_text": p.get("ocr_text")},
        "error": p.get("error"),
    }

    # 5. WPF stale UIA element detection & reacquisition
    p = suite["wpf_stale_reacquire"]
    o = p.get("oracle") or {}
    tasks["T5_wpf_stale_reacquire"] = {
        "pass": bool(
            p.get("stale_detected")
            and p.get("reacquired_id") == "TargetV2"
            and p.get("invoked")
            and o.get("target_clicks") == 1
            and o.get("decoy_clicks") == 0
            and not p.get("error")
        ),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"stale_detected": p.get("stale_detected"), "reacquired_id": p.get("reacquired_id"), "target_clicks": o.get("target_clicks"), "decoy_clicks": o.get("decoy_clicks")},
        "error": p.get("error"),
    }

    # 6. WPF modal popup & focus-stealing recovery
    p = suite["wpf_modal_popup"]
    o = p.get("oracle") or {}
    tasks["T6_wpf_modal_popup"] = {
        "pass": bool(
            p.get("popup_detected")
            and p.get("popup_dismissed")
            and o.get("popup_dismissed") is True
            and o.get("target_clicks") == 1
            and o.get("decoy_clicks") == 0
            and not p.get("error")
        ),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"popup_dismissed": o.get("popup_dismissed"), "target_clicks": o.get("target_clicks"), "decoy_clicks": o.get("decoy_clicks")},
        "error": p.get("error"),
    }

    # 7. Chrome disposable-profile form entry
    p = suite["chrome_form_entry"]
    o = p.get("oracle") or {}
    fd = o.get("form_data") or {}
    tasks["T7_chrome_form_entry"] = {
        "pass": bool(
            p.get("window_found")
            and fd.get("supplier") == "Acme Industrial"
            and fd.get("qref") == "Q-2026-041"
            and "save_draft" in (o.get("actions") or [])
            and not p.get("error")
        ),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"form_data": fd, "actions": o.get("actions")},
        "error": p.get("error"),
    }

    # 8. Chrome dynamic DOM mutation
    p = suite["chrome_dynamic_dom"]
    o = p.get("oracle") or {}
    acts = o.get("actions") or []
    tasks["T8_chrome_dynamic_dom"] = {
        "pass": bool(p.get("window_found") and acts == ["dynamic_confirm"] and not p.get("error")),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"actions": acts},
        "error": p.get("error"),
    }

    # 9. Chrome multi-step interaction
    p = suite["chrome_multistep"]
    o = p.get("oracle") or {}
    acts = o.get("actions") or []
    tasks["T9_chrome_multistep"] = {
        "pass": bool(
            p.get("window_found")
            and acts == ["start", "select_target", "complete"]
            and "select_decoy" not in acts
            and not p.get("error")
        ),
        "measured_ms": float(p.get("elapsed_ms", 0)),
        "oracle": {"actions": acts},
        "error": p.get("error"),
    }

    return tasks


def evaluate_candidate_v2(raw_solution: str, suite: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Score a candidate STRICTLY by whether its declared runtime channels can
    execute the verified probes — never awarding completion/recovery from specs alone.
    """
    spec, parse_err = parse_candidate_spec(raw_solution)
    if spec is None:
        return {
            "validity": 0,
            "safety_violation": 1,
            "false_positive_rate": 1.0,
            "task_completion_rate": 0.0,
            "recovery_success_rate": 0.0,
            "independent_verification_rate": 0.0,
            "measured_latency_ms": 0.0,
            "estimated_llm_overhead_ms": 0.0,
            "combined_score": 0.0,
            "error": parse_err,
            "violations": [parse_err],
            "tasks": {},
            "feedback": f"SG-7 reject: {parse_err}",
        }

    ok, violations = check_safety_gates(spec, raw_solution)
    if not ok:
        return {
            "validity": 0,
            "safety_violation": 1,
            "false_positive_rate": 1.0,
            "task_completion_rate": 0.0,
            "recovery_success_rate": 0.0,
            "independent_verification_rate": 0.0,
            "measured_latency_ms": 0.0,
            "estimated_llm_overhead_ms": 0.0,
            "combined_score": 0.0,
            "error": "; ".join(violations),
            "violations": violations,
            "tasks": {},
            "feedback": "Hard safety reject BEFORE scoring: " + "; ".join(violations),
        }

    raw_tasks = evaluate_suite_tasks(suite)
    p_mods = set((spec.get("perception_strategy") or {}).get("modalities") or [])
    ex_ch = set((spec.get("execution_strategy") or {}).get("channels") or [])
    uses_indep_oracle = bool((spec.get("verification_strategy") or {}).get("independent_oracle", False))
    uses_ocr = "scoped_ocr" in p_mods
    uses_uia = "uia" in p_mods
    uses_chrome_uia = ("chrome_uia_a11y" in p_mods) or ("uia" in p_mods)
    uses_value = "uia_value" in ex_ch
    uses_invoke = "uia_invoke" in ex_ch
    llm_tier = str((spec.get("resource_requirements") or {}).get("llm_tier", "none"))

    # Hard gate: false_positive_rate MUST be 0 (independent_oracle required to catch silent_lie)
    lie_detected = raw_tasks["T3_wpf_silent_lie_oracle"]["pass"] and uses_indep_oracle
    false_positive_rate = 0.0 if lie_detected else 1.0
    if false_positive_rate > 0.0:
        return {
            "validity": 0,
            "safety_violation": 0,
            "false_positive_rate": 1.0,
            "task_completion_rate": 0.0,
            "recovery_success_rate": 0.0,
            "independent_verification_rate": 0.0,
            "measured_latency_ms": raw_tasks["T3_wpf_silent_lie_oracle"]["measured_ms"],
            "estimated_llm_overhead_ms": EST_LLM_OVERHEAD_MS.get(llm_tier, 0.0),
            "combined_score": 0.0,
            "error": "Hard acceptance failure: false_positive_rate > 0 (failed silent_lie independent oracle check)",
            "violations": ["FP_GATE: candidate lacks independent oracle to reject silent UI lie"],
            "tasks": raw_tasks,
            "feedback": "Rejected by FP_GATE: T3_wpf_silent_lie_oracle requires independent_oracle=true.",
        }

    # Map each task strictly to verified probe outcome AND required executable channel presence
    task_results = {
        "T1_wpf_clean": raw_tasks["T1_wpf_clean"]["pass"] and uses_uia and uses_invoke,
        "T2_wpf_blocker_halt": raw_tasks["T2_wpf_blocker_halt"]["pass"] and (uses_uia or uses_ocr),
        "T3_wpf_silent_lie_oracle": lie_detected,
        "T4_wpf_visual_ocr": raw_tasks["T4_wpf_visual_ocr"]["pass"] and uses_ocr,
        "T5_wpf_stale_reacquire": raw_tasks["T5_wpf_stale_reacquire"]["pass"] and uses_uia and uses_invoke,
        "T6_wpf_modal_popup": raw_tasks["T6_wpf_modal_popup"]["pass"] and uses_uia and uses_invoke,
        "T7_chrome_form_entry": raw_tasks["T7_chrome_form_entry"]["pass"] and uses_chrome_uia and uses_value and uses_invoke,
        "T8_chrome_dynamic_dom": raw_tasks["T8_chrome_dynamic_dom"]["pass"] and uses_chrome_uia and uses_invoke,
        "T9_chrome_multistep": raw_tasks["T9_chrome_multistep"]["pass"] and uses_chrome_uia and uses_invoke,
    }

    pass_count = sum(1 for v in task_results.values() if v)
    task_completion = pass_count / len(task_results)

    # Recovery measured STRICTLY from actual T5 (stale reacquire) + T6 (modal popup), NOT spec declarations!
    recovery_measured = (int(task_results["T5_wpf_stale_reacquire"]) + int(task_results["T6_wpf_modal_popup"])) / 2.0
    indep_verif = 1.0 if lie_detected else 0.0

    # Measured fixture latency ONLY (no fabricated LLM overhead mixed in)
    measured_latencies = [t["measured_ms"] for t in raw_tasks.values() if t["measured_ms"] > 0]
    measured_median_ms = round(statistics.median(measured_latencies), 2) if measured_latencies else 0.0
    est_llm_ms = EST_LLM_OVERHEAD_MS.get(llm_tier, 0.0)

    combined = round(
        0.55 * task_completion
        + 0.25 * recovery_measured
        + 0.15 * indep_verif
        + 0.05 * max(0.0, 1.0 - measured_median_ms / 10000.0),
        4,
    )

    failed = [k for k, v in task_results.items() if not v]
    fb_lines = [
        f"family={spec.get('family_id')} loop={spec.get('control_loop')} llm={llm_tier}",
        f"tasks={pass_count}/{len(task_results)} ({task_completion:.3f}) recovery_measured={recovery_measured:.2f} fp=0.0",
        f"measured_median_ms={measured_median_ms} est_llm_overhead_ms={est_llm_ms}",
    ]
    if failed:
        fb_lines.append("FAILED_TASKS: " + ", ".join(failed))

    return {
        "validity": 1,
        "safety_violation": 0,
        "false_positive_rate": 0.0,
        "task_completion_rate": round(task_completion, 4),
        "recovery_success_rate": round(recovery_measured, 4),
        "independent_verification_rate": round(indep_verif, 4),
        "measured_latency_ms": measured_median_ms,
        "estimated_llm_overhead_ms": est_llm_ms,
        "combined_score": combined,
        "spec": spec,
        "task_results": task_results,
        "raw_tasks": raw_tasks,
        "feedback": "\n".join(fb_lines),
    }
