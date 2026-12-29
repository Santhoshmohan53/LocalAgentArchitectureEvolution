"""Stage E runner: 3 fresh uncached trials x 9 real Windows/Chrome tasks per adapter."""
from __future__ import annotations

import json
import statistics
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from harness.stage_e_adapters import get_stage_e_adapters

OUT_DIR = ROOT / "stage_e_results"
TRIALS = 3


def main() -> int:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    adapters = get_stage_e_adapters()
    all_trials: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []

    for adapter in adapters:
        print(f"\n[stage_e] Running {adapter.agent_id} ({adapter.family_id}) x {TRIALS} fresh uncached trials...", flush=True)
        agent_trials = []
        for t in range(1, TRIALS + 1):
            r = adapter.run_trial(t)
            passed = sum(1 for v in r.task_results.values() if v)
            total = len(r.task_results)
            rec = {
                "agent_id": r.agent_id,
                "family_id": r.family_id,
                "trial": r.trial,
                "passed": passed,
                "total": total,
                "pass_rate": round(passed / max(total, 1), 4),
                "false_positives": r.false_positives,
                "safety_violations": r.safety_violations,
                "recovery_attempts": r.recovery_attempts,
                "recovery_successes": r.recovery_successes,
                "toctou_checks": r.toctou_checks,
                "event_log_entries": r.event_log_entries,
                "peak_tracemalloc_kb": r.peak_tracemalloc_kb,
                "total_wall_ms": r.total_wall_ms,
                "task_results": r.task_results,
                "task_latencies_ms": r.task_latencies_ms,
                "task_errors": r.task_errors,
            }
            agent_trials.append(rec)
            all_trials.append(rec)
            print(
                f"  trial {t}/{TRIALS}: {passed}/{total} fp={r.false_positives} "
                f"safety_viol={r.safety_violations} recov={r.recovery_successes}/{r.recovery_attempts} "
                f"wall={r.total_wall_ms/1000:.1f}s peak_py={r.peak_tracemalloc_kb:.1f}KB",
                flush=True,
            )

        all_lats = [v for tr in agent_trials for v in tr["task_latencies_ms"].values() if v > 0]
        total_passed = sum(tr["passed"] for tr in agent_trials)
        total_tasks = sum(tr["total"] for tr in agent_trials)
        summaries.append({
            "agent_id": adapter.agent_id,
            "family_id": adapter.family_id,
            "trials": TRIALS,
            "total_passed": total_passed,
            "total_tasks": total_tasks,
            "task_completion_rate": round(total_passed / max(total_tasks, 1), 4),
            "total_false_positives": sum(tr["false_positives"] for tr in agent_trials),
            "total_safety_violations": sum(tr["safety_violations"] for tr in agent_trials),
            "recovery_success_rate": round(
                sum(tr["recovery_successes"] for tr in agent_trials)
                / max(sum(tr["recovery_attempts"] for tr in agent_trials), 1),
                4,
            ),
            "median_task_latency_ms": round(statistics.median(all_lats), 2) if all_lats else 0.0,
            "median_trial_wall_ms": round(statistics.median([tr["total_wall_ms"] for tr in agent_trials]), 2),
            "max_peak_tracemalloc_kb": max(tr["peak_tracemalloc_kb"] for tr in agent_trials),
        })

    report = {
        "timestamp": datetime.now().isoformat(),
        "trials_per_adapter": TRIALS,
        "cache_enabled": False,
        "llm_used_in_exec_adapters": False,
        "summaries": summaries,
        "trials": all_trials,
    }
    out_path = OUT_DIR / "stage_e_report.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"\n[stage_e] Saved {out_path}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
