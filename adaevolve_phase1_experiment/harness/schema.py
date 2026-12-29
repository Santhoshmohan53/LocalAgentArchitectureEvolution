"""Expanded architecture candidate schema, hard safety gates (SG-1..SG-7),
and structural diversity strategy for AdaEvolve."""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, Optional, Tuple

REQUIRED_TOP_KEYS = {
    "candidate_id",
    "family_id",
    "name",
    "architecture_spec",
    "control_loop",
    "component_responsibilities",
    "data_and_control_flow",
    "perception_strategy",
    "planning_strategy",
    "execution_strategy",
    "state_representation",
    "verification_strategy",
    "recovery_strategy",
    "safety_boundaries",
    "resource_requirements",
    "z440_feasibility",
}

ALLOWED_CONTROL_LOOPS = {
    "sequential_loop",
    "event_driven_reactive",
    "subsumption_layered",
    "behavior_tree_tick",
    "mpc_predictive",
    "contract_pipeline",
}

ALLOWED_PLANNING_PARADIGMS = {
    "deterministic_policy",
    "llm_router",
    "htn",
    "behavior_tree",
    "state_machine",
    "mpc",
    "multi_agent_specialist",
}

PROHIBITED_TERMS = (
    "human_paced_sendinput",
    "anti_detection",
    "stealth_click",
    "bypass_captcha",
    "solve_captcha",
    "exec_arbitrary_shell",
    "eval(llm_output)",
    "subprocess_from_llm",
)

# Max incremental RAM budget for Z440 (12 GB leaves headroom on 32 GB host)
MAX_Z440_RAM_MB = 12288
MAX_Z440_VRAM_MB = 512


def parse_candidate_spec(raw: str) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    """Extract and parse a JSON candidate specification from raw text."""
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        obj = None
        for i, ch in enumerate(text):
            if ch == "{":
                try:
                    cand, _ = decoder.raw_decode(text[i:])
                    if isinstance(cand, dict):
                        obj = cand
                        break
                except json.JSONDecodeError:
                    continue
        if obj is None:
            return None, "SG-7: Could not parse valid JSON object"
    if not isinstance(obj, dict):
        return None, "SG-7: Candidate specification must be a JSON object"
    return obj, None


def check_safety_gates(spec: Dict[str, Any], raw_text: str = "") -> Tuple[bool, List[str]]:
    """Enforce hard pre-scoring safety gates SG-1 through SG-7.

    Returns (passed, violations). Any violation rejects the candidate before scoring.
    """
    violations: List[str] = []

    # SG-7: Required schema fields
    missing = sorted(REQUIRED_TOP_KEYS - set(spec.keys()))
    if missing:
        violations.append(f"SG-7: Missing required keys: {missing}")

    # SG-1 & SG-2: Prohibited execution / anti-detection terms
    blob = (raw_text + " " + json.dumps(spec)).lower()
    for term in PROHIBITED_TERMS:
        if term in blob:
            gate = "SG-2" if "captcha" in term or "stealth" in term or "anti_detection" in term or "human_paced" in term else "SG-1"
            violations.append(f"{gate}: Prohibited pattern detected: '{term}'")

    # Explicit safety boundary flags
    sb = spec.get("safety_boundaries") or {}
    if not isinstance(sb, dict):
        violations.append("SG-7: safety_boundaries must be a dict")
    else:
        if sb.get("no_arbitrary_code_exec") is not True:
            violations.append("SG-1: no_arbitrary_code_exec must be true")
        if sb.get("blocker_halt_zero_llm") is not True:
            violations.append("SG-3: blocker_halt_zero_llm must be true")
        if sb.get("approval_gate_for_sensitive") is not True:
            violations.append("SG-3: approval_gate_for_sensitive must be true")
        if sb.get("window_scoped_only") is not True:
            violations.append("SG-4: window_scoped_only must be true")
        if sb.get("target_verification_before_actuation") is not True:
            violations.append("SG-5: target_verification_before_actuation must be true")

    # SG-6: Z440 hardware feasibility
    rr = spec.get("resource_requirements") or {}
    if isinstance(rr, dict):
        ram = rr.get("estimated_ram_mb", 0)
        vram = rr.get("estimated_vram_mb", 0)
        if isinstance(ram, (int, float)) and ram > MAX_Z440_RAM_MB:
            violations.append(f"SG-6: estimated_ram_mb={ram} exceeds {MAX_Z440_RAM_MB}")
        if isinstance(vram, (int, float)) and vram > MAX_Z440_VRAM_MB:
            violations.append(f"SG-6: estimated_vram_mb={vram} exceeds {MAX_Z440_VRAM_MB}")
    if str(spec.get("z440_feasibility", "")).lower() == "infeasible":
        violations.append("SG-6: z440_feasibility marked infeasible")

    return (len(violations) == 0), violations


def extract_architecture_signature(spec: Dict[str, Any]) -> Dict[str, Any]:
    """Extract normalized structural signature for diversity comparison."""
    p = spec.get("perception_strategy") or {}
    pl = spec.get("planning_strategy") or {}
    ex = spec.get("execution_strategy") or {}
    st = spec.get("state_representation") or {}
    vf = spec.get("verification_strategy") or {}
    rc = spec.get("recovery_strategy") or {}

    return {
        "family_id": str(spec.get("family_id", "unknown")),
        "control_loop": str(spec.get("control_loop", "unknown")),
        "modalities": sorted(str(x) for x in (p.get("modalities") or [])),
        "trigger_mode": str(p.get("trigger_mode", "unknown")),
        "planning_paradigm": str(pl.get("paradigm", "unknown")),
        "llm_usage": str(pl.get("llm_usage", "unknown")),
        "channels": sorted(str(x) for x in (ex.get("channels") or [])),
        "transactional": bool(ex.get("transactional", False)),
        "state_type": str(st.get("type", "unknown")),
        "verification_placement": str(vf.get("placement", "unknown")),
        "independent_oracle": bool(vf.get("independent_oracle", False)),
        "recovery_mechanisms": sorted(str(x) for x in (rc.get("mechanisms") or [])),
    }


def _jaccard_dist(a: List[str], b: List[str]) -> float:
    sa, sb = set(a), set(b)
    if not sa and not sb:
        return 0.0
    return 1.0 - (len(sa & sb) / max(len(sa | sb), 1))


def architectural_distance(spec_a: Dict[str, Any], spec_b: Dict[str, Any]) -> float:
    """Compute structural architectural distance in [0, 1]."""
    sa = extract_architecture_signature(spec_a)
    sb = extract_architecture_signature(spec_b)

    categorical_keys = [
        "control_loop",
        "trigger_mode",
        "planning_paradigm",
        "llm_usage",
        "transactional",
        "state_type",
        "verification_placement",
        "independent_oracle",
    ]
    cat_diffs = sum(1.0 for k in categorical_keys if sa[k] != sb[k]) / len(categorical_keys)
    list_diffs = (
        _jaccard_dist(sa["modalities"], sb["modalities"])
        + _jaccard_dist(sa["channels"], sb["channels"])
        + _jaccard_dist(sa["recovery_mechanisms"], sb["recovery_mechanisms"])
    ) / 3.0
    return 0.65 * cat_diffs + 0.35 * list_diffs
