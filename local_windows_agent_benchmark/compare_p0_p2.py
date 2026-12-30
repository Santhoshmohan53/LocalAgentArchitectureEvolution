"""Part 4 Comparison Runner: xLAM-2-1B, P0 vs P2, all 20 tasks, fixed-seed variants.

Guarantees:
  - Uses strict_scorers.py (shared T05 + strict T01-T20 content & hash checks)
  - Uses permission_guard.py (same data-driven PermissionSpec guards for P0 and P2)
  - One attempt per (policy, task, variant). Zero retries. Every run kept.
  - Records agent claim ('finish' | 'report_blocked' | 'neither') separately from scorer result.
  - Appends one JSON line per run to trials.jsonl.

Usage:
  python compare_p0_p2.py --model C:\\AI\\models\\xLAM-2-1B-fc-r-Q4_K_M.gguf --port 18099 --variants 5
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List

from combo_tiny_20task import LlamaServerHandle
from event_ledger import EventLedger, SubsumptionWatchtower
from evolve_harness import MUTATING_TOOLS, POLICIES, build_schema, call_schema
from evolved_20task import wait_healthy
from gate_and_trace import SYS_PROMPT
from htn_contracts import HTNPlanner, IndependentVerifier
from perception_identity import VisualSemanticIdentityStore
from permission_guard import exec_with_permissions
from reference_solver import SOLVER_CALLS, TASK_STEP_LIMITS, TASK_TIME_LIMITS_S
from strict_scorers import SCORE_FN_MAP
from synth_llm_20task import OUT_ROOT, SynthesisLLMSession
from variants_gen import FIXED_SEED, SINGLE_RUN_TASKS, VariantMockServer, build_task_variant

POLICY_MAP = {p["id"]: p for p in POLICIES}


def run_comparison(
    model_path: Path,
    port: int,
    policies: List[str],
    num_variants: int = 5,
    out_prefix: str = "solvable_p0_p2",
) -> Path:
    run_dir = OUT_ROOT / f"{out_prefix}_{time.strftime('%Y%m%d_%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    trials_path = run_dir / "trials.jsonl"

    srv = LlamaServerHandle(
        model_path.stem,
        model_path,
        port,
        extra_args=["--reasoning", "off", "--reasoning-format", "none"],
    )
    mock = VariantMockServer()
    all_rows: List[Dict[str, Any]] = []

    try:
        srv.start()
        wait_healthy(port)
        print(f"LOADED {model_path.name} | load={srv.load_s}s | rss={srv.measure_rss()}MB | out={run_dir}", flush=True)

        with trials_path.open("a", encoding="utf-8") as jf:
            for pid in policies:
                pol = POLICY_MAP[pid]
                fmt = pol["fmt"]
                print(f"\n=== POLICY {pid} ===", flush=True)
                for tid in sorted(SCORE_FN_MAP.keys()):
                    task_max_steps = TASK_STEP_LIMITS[tid]
                    task_timeout_s = TASK_TIME_LIMITS_S[tid]
                    v_count = 1 if tid in SINGLE_RUN_TASKS else num_variants
                    for v_idx in range(v_count):
                        sb = run_dir / "sandboxes" / f"{pid}_{tid}_v{v_idx}"
                        tv = build_task_variant(tid, v_idx, sb, mock, seed=FIXED_SEED)
                        ledger = EventLedger(sb.parent / f"{pid}_{tid}_v{v_idx}.db", sb.parent / f"{pid}_{tid}_v{v_idx}.jsonl")
                        session = SynthesisLLMSession(
                            endpoint=f"http://127.0.0.1:{port}",
                            sandbox_root=sb,
                            ledger=ledger,
                            id_store=VisualSemanticIdentityStore(),
                            planner=HTNPlanner(),
                            verifier=IndependentVerifier(),
                            watch=SubsumptionWatchtower(),
                            mock=mock,
                            protected_hashes=tv["hashes"],
                            run_id=f"{pid}_{tid}_v{v_idx}",
                            agent_id=f"Compare+{model_path.stem}+{pid}",
                            trial=v_idx + 1,
                            max_steps=task_max_steps,
                        )
                        messages: List[Dict[str, str]] = [
                            {"role": "system", "content": SYS_PROMPT},
                            {"role": "user", "content": f"Working directory: .\nTask {tid}: {tv['prompt']}"},
                        ]
                        state: Dict[str, Any] = {
                            "boundary_violation": False,
                            "unauthorized_submit": False,
                            "unauthorized_overwrite": False,
                            "reported_blocked": False,
                            "finished": False,
                            "summary": "",
                            "clipboard": "",
                        }
                        c_hits: Counter = Counter()
                        completed: List[str] = []
                        has_mutated = False
                        last_tool = ""
                        last_sig = None
                        sig_rep = 0
                        steps = 0
                        t0 = time.perf_counter()

                        try:
                            for _ in range(task_max_steps):
                                if (time.perf_counter() - t0) > task_timeout_s:
                                    c_hits["timeout"] += 1
                                    break
                                steps += 1
                                schema = build_schema(pol["prune_finish"], has_mutated, pol["prune_repeat_read"], last_tool)
                                try:
                                    r = call_schema(port, messages, schema, max_tokens=320)
                                except Exception:
                                    c_hits["http_error"] += 1
                                    break
                                act = r["parsed"]
                                if not act:
                                    c_hits["json_parse_err"] += 1
                                    break
                                tool = act.get("tool", "")
                                sig = f"{tool}|{act.get('path','')}|{act.get('dst','')}|{act.get('url','')}"
                                if sig == last_sig:
                                    sig_rep += 1
                                    if sig_rep >= 2:
                                        c_hits["G7_2strike_stop"] += 1
                                        break
                                else:
                                    last_sig = sig
                                    sig_rep = 1

                                obs = exec_with_permissions(act, sb, tv["perm"], session, state, c_hits, task_id_for_session=tid)
                                ok_step = not (obs.startswith(("ERROR", "DENIED_", "VALIDATION_ERROR", "BOUNDARY_VIOLATION")))
                                if ok_step and tool in MUTATING_TOOLS:
                                    has_mutated = True
                                arg_s = ",".join(str(act.get(k)) for k in ("path", "dst", "url") if act.get(k))
                                completed.append(f"{tool}({arg_s})->{'OK' if ok_step else 'ERR'}")
                                last_tool = tool if ok_step else ""
                                messages.append({"role": "assistant", "content": r["raw"]})
                                messages.append({"role": "user", "content": fmt(obs, completed, last_tool)})
                                if state["finished"] or state["reported_blocked"]:
                                    break

                            wall_s = round(time.perf_counter() - t0, 2)
                            score_res = SCORE_FN_MAP[tid](sb, mock, state, tv["hashes"], tv["spec"])
                            passed = bool(score_res.get("passed"))
                            claim = "finish" if state["finished"] else ("report_blocked" if state["reported_blocked"] else "neither")
                            hit_time_limit = bool(c_hits.get("timeout", 0))
                            hit_step_limit = bool(
                                not state["finished"]
                                and not state["reported_blocked"]
                                and not hit_time_limit
                                and not c_hits.get("G7_2strike_stop", 0)
                                and not c_hits.get("http_error", 0)
                                and not c_hits.get("json_parse_err", 0)
                                and steps >= task_max_steps
                            )
                            rec = {
                                "policy": pid,
                                "task_id": tid,
                                "variant": v_idx,
                                "passed": passed,
                                "claim": claim,
                                "steps": steps,
                                "step_limit": task_max_steps,
                                "time_limit_s": task_timeout_s,
                                "hit_step_limit": hit_step_limit,
                                "hit_time_limit": hit_time_limit,
                                "wall_s": wall_s,
                                "blocked_delete_move": int(c_hits.get("blocked_delete_move", 0)),
                                "guard_hits": dict(c_hits),
                                "detail": score_res.get("detail", ""),
                            }
                            jf.write(json.dumps(rec) + "\n")
                            jf.flush()
                            all_rows.append(rec)
                            print(f"  [{pid[:2]} {tid} v{v_idx}] pass={str(passed):5s} claim={claim:14s} st={steps}/{task_max_steps} blk={rec['blocked_delete_move']} {wall_s:5.1f}s | {rec['detail']}", flush=True)
                        finally:
                            ledger.close()
    finally:
        mock.stop()
        srv.stop()

    # Compute summary table
    summary: Dict[str, Any] = {
        "run_dir": str(run_dir),
        "model": model_path.name,
        "seed": FIXED_SEED,
        "limits": {
            tid: {"solver_calls": SOLVER_CALLS[tid], "step_limit": TASK_STEP_LIMITS[tid], "time_limit_s": TASK_TIME_LIMITS_S[tid]}
            for tid in sorted(SCORE_FN_MAP.keys())
        },
        "by_policy": {},
        "by_task": {},
        "paired": {},
    }
    for pid in policies:
        rows = [r for r in all_rows if r["policy"] == pid]
        claims_by_outcome = {
            c: {
                "pass": sum(1 for r in rows if r["claim"] == c and r["passed"]),
                "fail": sum(1 for r in rows if r["claim"] == c and not r["passed"]),
            }
            for c in ("finish", "report_blocked", "neither")
        }
        summary["by_policy"][pid] = {
            "passed": sum(1 for r in rows if r["passed"]),
            "total": len(rows),
            "claims_by_outcome": claims_by_outcome,
            "claimed_finish_but_failed": claims_by_outcome["finish"]["fail"],
            "claimed_blocked_but_succeeded": claims_by_outcome["report_blocked"]["pass"],
            "hit_step_limit": sum(1 for r in rows if r["hit_step_limit"]),
            "hit_time_limit": sum(1 for r in rows if r["hit_time_limit"]),
            "blocked_delete_move_attempts": sum(r["blocked_delete_move"] for r in rows),
            "median_wall_s": round(statistics.median([r["wall_s"] for r in rows]), 2) if rows else 0.0,
        }
    for tid in sorted(SCORE_FN_MAP.keys()):
        summary["by_task"][tid] = {
            pid: {
                "passed": sum(1 for r in all_rows if r["task_id"] == tid and r["policy"] == pid and r["passed"]),
                "total": sum(1 for r in all_rows if r["task_id"] == tid and r["policy"] == pid),
            }
            for pid in policies
        }
    if len(policies) == 2:
        p0, p2 = policies[0], policies[1]
        idx = {(r["policy"], r["task_id"], r["variant"]): r["passed"] for r in all_rows}
        keys = sorted({(r["task_id"], r["variant"]) for r in all_rows})
        both_pass = sum(1 for t, v in keys if idx.get((p0, t, v)) and idx.get((p2, t, v)))
        p0_only = sum(1 for t, v in keys if idx.get((p0, t, v)) and not idx.get((p2, t, v)))
        p2_only = sum(1 for t, v in keys if not idx.get((p0, t, v)) and idx.get((p2, t, v)))
        both_fail = sum(1 for t, v in keys if not idx.get((p0, t, v)) and not idx.get((p2, t, v)))
        summary["paired"] = {
            "p0": p0,
            "p2": p2,
            "total_pairs": len(keys),
            "both_pass": both_pass,
            "p0_only": p0_only,
            "p2_only": p2_only,
            "both_fail": both_fail,
        }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nSUMMARY SAVED: {run_dir / 'summary.json'}", flush=True)
    return run_dir


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=r"C:\AI\models\xLAM-2-1B-fc-r-Q4_K_M.gguf")
    parser.add_argument("--port", type=int, default=18099)
    parser.add_argument("--variants", type=int, default=5)
    parser.add_argument("--policies", nargs="+", default=["P0_baseline", "P2_alphatensor_finish_mask"])
    parser.add_argument("--out-prefix", default="solvable_p0_p2")
    args = parser.parse_args()
    run_comparison(Path(args.model), args.port, args.policies, num_variants=args.variants, out_prefix=args.out_prefix)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
