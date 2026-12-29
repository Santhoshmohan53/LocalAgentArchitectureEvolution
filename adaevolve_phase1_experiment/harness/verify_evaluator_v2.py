"""End-to-end live verification of all 9 real Windows & Chrome probes in evaluator_v2."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness.evaluator_v2 import (
    evaluate_candidate_v2,
    evaluate_suite_tasks,
    execute_live_probe_suite,
)
from harness.seed_candidates import get_seed_families


def main() -> int:
    print("[eval_v2] Running all 9 real executable probes...", flush=True)
    suite = execute_live_probe_suite(use_cache=False)
    tasks = evaluate_suite_tasks(suite)
    passed = sum(1 for t in tasks.values() if t["pass"])
    print(f"[eval_v2] Raw suite: {passed}/{len(tasks)} passed", flush=True)
    for k, v in tasks.items():
        print(
            f"  {k}: pass={v['pass']} ms={v['measured_ms']} oracle={v['oracle']} err={v['error']}",
            flush=True,
        )

    seed_scores = []
    print("\n[eval_v2] Seed family strict scoring (F0..F7):", flush=True)
    for s in get_seed_families():
        ev = evaluate_candidate_v2(json.dumps(s), suite)
        rec = {
            "candidate_id": s["candidate_id"],
            "family_id": s["family_id"],
            "validity": ev["validity"],
            "safety_violation": ev["safety_violation"],
            "false_positive_rate": ev["false_positive_rate"],
            "task_completion_rate": ev["task_completion_rate"],
            "recovery_success_rate": ev["recovery_success_rate"],
            "measured_latency_ms": ev["measured_latency_ms"],
            "estimated_llm_overhead_ms": ev["estimated_llm_overhead_ms"],
            "combined_score": ev["combined_score"],
            "error": ev.get("error"),
            "task_results": ev.get("task_results", {}),
        }
        seed_scores.append(rec)
        print(
            f"  {s['candidate_id']} ({s['family_id']}): valid={ev['validity']} "
            f"tasks={ev['task_completion_rate']:.3f} recov={ev['recovery_success_rate']:.2f} "
            f"fp={ev['false_positive_rate']:.1f} meas_ms={ev['measured_latency_ms']} "
            f"est_llm_ms={ev['estimated_llm_overhead_ms']} score={ev['combined_score']:.4f}",
            flush=True,
        )

    out_path = ROOT / "evaluator_v2_verification.json"
    out_path.write_text(
        json.dumps({"raw_tasks": tasks, "raw_suite": suite, "seed_scores": seed_scores}, indent=2),
        encoding="utf-8",
    )
    print(f"\n[eval_v2] Saved {out_path}", flush=True)
    return 0 if passed == len(tasks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
