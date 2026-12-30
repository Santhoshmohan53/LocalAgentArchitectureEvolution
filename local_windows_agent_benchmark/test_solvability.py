"""Solvability test for T01-T20 reference solver.

Fails if:
  - Any task/variant calls a tool missing from evolve_harness.ALL_TOOL_SPECS
  - Any task/variant exceeds its step limit
  - Any task/variant fails its strict scorer or triggers a permission denial
  - SOLVER_CALLS / TASK_STEP_LIMITS drift from 2x actual solver calls
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

from reference_solver import (
    SOLVER_CALLS,
    TASK_STEP_LIMITS,
    TASK_TIME_LIMITS_S,
    SolvabilityError,
    run_reference_solver_all,
    validate_tool_call,
)


def test_reference_solver_all_variants() -> None:
    """Exercise all 20 task contracts across five deterministic variants."""
    with tempfile.TemporaryDirectory(prefix="solv_pytest_") as tmp:
        res = run_reference_solver_all(Path(tmp), num_variants=5)
    failures = [r for r in res["rows"] if not r["passed"] or r["guard_hits"]]
    assert not failures, f"reference solver failures or permission guard hits: {failures[:10]}"
    assert res["passed"] == 88 and res["total"] == 88


def main() -> int:
    # 1. Negative self-check: missing tool must fail validate_tool_call
    try:
        validate_tool_call({"thought": "probe missing", "tool": "nonexistent_tool"})
    except SolvabilityError:
        pass
    else:
        print("FAIL: validate_tool_call did not reject missing tool", file=sys.stderr)
        return 1

    # 2. Negative self-check: step limit smaller than required must fail
    tight_limits = dict(TASK_STEP_LIMITS)
    tight_limits["T01"] = 2
    with tempfile.TemporaryDirectory(prefix="solv_neg_") as tmp:
        try:
            run_reference_solver_all(Path(tmp), num_variants=1, step_limits=tight_limits)
        except SolvabilityError:
            pass
        else:
            print("FAIL: tight step limit on T01 did not fail solvability test", file=sys.stderr)
            return 1

    # 3. Full positive check across all 20 tasks and all variants
    with tempfile.TemporaryDirectory(prefix="solv_pos_") as tmp:
        res = run_reference_solver_all(Path(tmp), num_variants=5)

    failures = [r for r in res["rows"] if not r["passed"] or r["guard_hits"]]
    if failures:
        print(f"FAIL: {len(failures)} task/variant failures or guard hits:", file=sys.stderr)
        for f in failures[:10]:
            print(f"  {f}", file=sys.stderr)
        return 1

    max_calls = {}
    for r in res["rows"]:
        max_calls[r["task_id"]] = max(max_calls.get(r["task_id"], 0), r["calls"])

    drift = []
    for tid, actual in sorted(max_calls.items()):
        if SOLVER_CALLS.get(tid) != actual or TASK_STEP_LIMITS.get(tid) != 2 * actual:
            drift.append((tid, actual, SOLVER_CALLS.get(tid), TASK_STEP_LIMITS.get(tid)))
    if drift:
        print(f"FAIL: step limit drift detected (tid, actual, recorded, limit): {drift}", file=sys.stderr)
        return 1

    print(
        f"PASS: {res['passed']}/{res['total']} task/variants solved with offered tools only, "
        f"0 guard hits, all step limits == 2x solver calls."
    )
    for tid in sorted(max_calls):
        print(
            f"  {tid}: solver_calls={max_calls[tid]:2d} | step_limit={TASK_STEP_LIMITS[tid]:2d} | "
            f"time_limit={TASK_TIME_LIMITS_S[tid]:5.1f}s"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
