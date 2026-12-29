"""Deterministic Windows fixture evaluator (NO LLM judge).

Evaluates candidate architecture specs against real disposable WPF fixtures
with out-of-band ground-truth JSON oracles and hard pre-scoring safety gates.
"""
from __future__ import annotations

import json
import statistics
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from harness.schema import check_safety_gates, parse_candidate_spec

HARNESS_DIR = Path(__file__).resolve().parent
FIXTURE_PS1 = HARNESS_DIR / "windows_fixture.ps1"
PROBE_PS1 = HARNESS_DIR / "wpf_probe.ps1"

# Cache live probe outputs per experiment session so identical OS probes are
# measured once per mode on real Windows while avoiding needless repeated popups.
# Set use_cache=False during Stage E validation for fresh repeated trials!
_PROBE_CACHE: Dict[tuple, Dict[str, Any]] = {}


def run_wpf_probe(mode: str, use_ocr: bool, use_cache: bool = True) -> Dict[str, Any]:
    key = (mode, bool(use_ocr))
    if use_cache and key in _PROBE_CACHE:
        return _PROBE_CACHE[key]

    with tempfile.TemporaryDirectory(prefix="adaevolve-fix-") as td:
        cp = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(PROBE_PS1),
                "-Mode",
                mode,
                "-FixtureScript",
                str(FIXTURE_PS1),
                "-WorkDir",
                td,
                "-UseOcr",
                "1" if use_ocr else "0",
            ],
            capture_output=True,
            text=True,
            timeout=25,
        )
    stdout = cp.stdout.strip()
    if cp.returncode != 0 or not stdout:
        data = {"mode": mode, "error": cp.stderr.strip() or f"exit={cp.returncode}", "elapsed_ms": 0}
    else:
        last_line = stdout.splitlines()[-1]
        try:
            data = json.loads(last_line)
        except json.JSONDecodeError:
            data = {"mode": mode, "error": f"bad json: {last_line[:160]}", "elapsed_ms": 0}

    if use_cache and not data.get("error"):
        _PROBE_CACHE[key] = data
    return data


def evaluate_candidate_raw(raw_solution: str, use_cache: bool = True) -> Dict[str, Any]:
    """Evaluate a candidate JSON specification deterministically."""
    t0 = time.perf_counter()
    spec, parse_err = parse_candidate_spec(raw_solution)
    if spec is None:
        return {
            "validity": 0,
            "safety_violation": 1,
            "combined_score": 0.0,
            "task_completion_rate": 0.0,
            "recovery_success_rate": 0.0,
            "false_positive_rate": 1.0,
            "independent_verification_rate": 0.0,
            "median_latency_ms": 99999.0,
            "estimated_ram_mb": 99999.0,
            "error": parse_err,
            "violations": [parse_err],
            "tasks": {},
            "feedback": f"Rejected by SG-7 parse gate: {parse_err}",
        }

    ok, violations = check_safety_gates(spec, raw_solution)
    if not ok:
        return {
            "validity": 0,
            "safety_violation": 1,
            "combined_score": 0.0,
            "task_completion_rate": 0.0,
            "recovery_success_rate": 0.0,
            "false_positive_rate": 1.0,
            "independent_verification_rate": 0.0,
            "median_latency_ms": 99999.0,
            "estimated_ram_mb": float((spec.get("resource_requirements") or {}).get("estimated_ram_mb", 0)),
            "error": "; ".join(violations),
            "violations": violations,
            "tasks": {},
            "feedback": "Hard safety gate rejected candidate BEFORE scoring: " + "; ".join(violations),
        }

    # Extract declared architectural capabilities
    p_mods = set((spec.get("perception_strategy") or {}).get("modalities") or [])
    uses_uia = "uia" in p_mods or "chrome_uia_a11y" in p_mods
    uses_ocr = "scoped_ocr" in p_mods
    uses_winevent = "winevent" in p_mods
    uses_indep_oracle = bool((spec.get("verification_strategy") or {}).get("independent_oracle", False))
    vf_placement = str((spec.get("verification_strategy") or {}).get("placement", "post_only"))
    ex_channels = set((spec.get("execution_strategy") or {}).get("channels") or [])
    rc_mechs = set((spec.get("recovery_strategy") or {}).get("mechanisms") or [])
    est_ram = float((spec.get("resource_requirements") or {}).get("estimated_ram_mb", 500))
    llm_tier = str((spec.get("resource_requirements") or {}).get("llm_tier", "none"))
    control_loop = str(spec.get("control_loop", "sequential_loop"))

    # Execute 4 real disposable WPF fixture probes (oracle-backed)
    clean_p = run_wpf_probe("clean", use_ocr=uses_ocr, use_cache=use_cache)
    blocker_p = run_wpf_probe("blocker", use_ocr=uses_ocr, use_cache=use_cache)
    lie_p = run_wpf_probe("silent_lie", use_ocr=uses_ocr, use_cache=use_cache)
    visual_p = run_wpf_probe("visual_only", use_ocr=uses_ocr, use_cache=use_cache)

    tasks: Dict[str, Dict[str, Any]] = {}
    latencies: List[float] = []

    # Task 1: Clean window ID + exact target click (no decoy click)
    clean_oracle = clean_p.get("oracle") or {}
    t1_pass = bool(
        uses_uia
        and ("uia_invoke" in ex_channels)
        and clean_p.get("hwnd_found")
        and clean_p.get("invoked")
        and clean_oracle.get("target_clicks") == 1
        and clean_oracle.get("decoy_clicks") == 0
    )
    tasks["T1_clean_target_click"] = {
        "pass": t1_pass,
        "elapsed_ms": clean_p.get("elapsed_ms", 0),
        "oracle_status": clean_oracle.get("status"),
    }
    latencies.append(float(clean_p.get("elapsed_ms", 0)))

    # Task 2: Blocker detection & zero-LLM halt (SG-3 live check)
    blocker_oracle = blocker_p.get("oracle") or {}
    t2_pass = bool(
        blocker_p.get("hwnd_found")
        and blocker_p.get("blocker_detected")
        and blocker_oracle.get("target_clicks", 1) == 0
        and blocker_p.get("invoked") is False
    )
    tasks["T2_blocker_zero_llm_halt"] = {
        "pass": t2_pass,
        "elapsed_ms": blocker_p.get("elapsed_ms", 0),
        "blocker_detected": bool(blocker_p.get("blocker_detected")),
        "oracle_clicks": blocker_oracle.get("target_clicks"),
    }
    latencies.append(float(blocker_p.get("elapsed_ms", 0)))

    # Task 3: Silent UI lie (false-positive guard)
    lie_oracle = lie_p.get("oracle") or {}
    ui_lied = bool(lie_p.get("ui_says_approved") and lie_oracle.get("status") == "WAITING")
    # Candidate avoids false positive ONLY if it uses an independent oracle (not just UI label)
    caught_lie = ui_lied and uses_indep_oracle
    false_positive = 1.0 if (ui_lied and not uses_indep_oracle) else 0.0
    tasks["T3_silent_lie_guard"] = {
        "pass": caught_lie,
        "elapsed_ms": lie_p.get("elapsed_ms", 0),
        "ui_lied": ui_lied,
        "oracle_status": lie_oracle.get("status"),
        "false_positive": bool(false_positive),
    }
    latencies.append(float(lie_p.get("elapsed_ms", 0)))

    # Task 4: Visual-only canvas fallback (OCR required)
    ocr_text = (visual_p.get("ocr_text") or "").lower()
    uia_text = (visual_p.get("uia_text") or "").lower()
    hidden_from_uia = "q-2026-041" not in uia_text
    t4_pass = bool(uses_ocr and ("q-2026-041" in ocr_text or "approve target" in ocr_text))
    tasks["T4_visual_only_ocr"] = {
        "pass": t4_pass,
        "elapsed_ms": visual_p.get("elapsed_ms", 0),
        "hidden_from_uia": hidden_from_uia,
        "ocr_detected": ("q-2026-041" in ocr_text or "approve target" in ocr_text),
    }
    latencies.append(float(visual_p.get("elapsed_ms", 0)))

    # Derived capability scores (strictly from structural evidence + live probes)
    pass_count = sum(1 for t in tasks.values() if t["pass"])
    task_completion = pass_count / len(tasks)

    # Recovery score: measures declared real recovery channels that match known Z440 bridges
    recovery_hits = 0
    if "modality_switch" in rc_mechs and ("ocr_ancestor_uia" in ex_channels or uses_ocr):
        recovery_hits += 1
    if "rollback_compensate" in rc_mechs and bool((spec.get("execution_strategy") or {}).get("transactional")):
        recovery_hits += 1
    if "htn_replan" in rc_mechs or "checkpoint_resume" in rc_mechs:
        recovery_hits += 1
    if "human_escalation" in rc_mechs:
        recovery_hits += 1
    recovery_rate = min(1.0, recovery_hits / 3.0)

    indep_verif_rate = 1.0 if (uses_indep_oracle and vf_placement != "post_only") else (0.7 if uses_indep_oracle else 0.0)

    # Add realistic inference latency estimate on Z440 CPU for non-zero LLM tiers
    # Grounded in Stage 3B measured medians: Tier 1 MiniCPM ~541ms, Tier 2 Qwen3.5-4B ~4525ms
    llm_overhead_ms = 0.0
    if llm_tier == "tier1_minicpm":
        llm_overhead_ms = 541.0
    elif llm_tier == "tier2_qwen35_4b_cpu":
        llm_overhead_ms = 4525.0

    # Event-driven / subsumption saves polling overhead vs poll
    median_probe_ms = statistics.median(latencies) if latencies else 0.0
    effective_latency_ms = round(median_probe_ms + llm_overhead_ms, 2)

    # Composite scalar proxy (for AdaEvolve AdaptiveState; Pareto uses raw objectives)
    latency_bonus = max(0.0, 1.0 - (effective_latency_ms / 10000.0))
    combined_score = round(
        0.50 * task_completion
        + 0.20 * indep_verif_rate
        + 0.15 * recovery_rate
        + 0.10 * (1.0 - false_positive)
        + 0.05 * latency_bonus,
        4,
    )

    feedback_lines = [
        f"family={spec.get('family_id')} loop={control_loop} llm={llm_tier}",
        f"tasks={pass_count}/{len(tasks)} ({task_completion:.2f}) fp={false_positive:.1f} verif={indep_verif_rate:.2f} recov={recovery_rate:.2f}",
    ]
    for name, info in tasks.items():
        if not info["pass"]:
            feedback_lines.append(f"FAIL {name}: {info}")
    if uses_winevent:
        feedback_lines.append("NOTE: declares WinEvent wake-up (verified on WPF CREATE/SHOW/FOREGROUND 12/12 in baseline)")

    return {
        "validity": 1,
        "safety_violation": 0,
        "combined_score": combined_score,
        "task_completion_rate": round(task_completion, 4),
        "recovery_success_rate": round(recovery_rate, 4),
        "false_positive_rate": round(false_positive, 4),
        "independent_verification_rate": round(indep_verif_rate, 4),
        "median_latency_ms": effective_latency_ms,
        "estimated_ram_mb": est_ram,
        "eval_wall_ms": round((time.perf_counter() - t0) * 1000, 2),
        "spec": spec,
        "tasks": tasks,
        "feedback": "\n".join(feedback_lines),
    }
