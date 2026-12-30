"""Minimal controlled model-capability test runner (P0_baseline, T04/T05/T08/T11/T14).

Imports the exact unchanged harness components from solvable-fix without modifying
any existing code, prompts, P0 formatting, tools, guards, scorers, or limits.
Saves full per-step raw model responses, tool calls, tool results, timings,
stopping reasons, verification results, and sampled RSS (MB).

Usage:
  python run_minimal_model_test.py --model C:\\AI\\models\\xLAM-2-1B-fc-r-Q4_K_M.gguf --port 18099 --out-prefix minimal_xlam_1b
  python run_minimal_model_test.py --model C:\\AI\\models\\qwen3.5-4b.gguf --port 18099 --out-prefix minimal_qwen35_4b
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
from variants_gen import FIXED_SEED, VariantMockServer, build_task_variant

POLICY_MAP = {p["id"]: p for p in POLICIES}
DEFAULT_TASKS = ["T04", "T05", "T08", "T11", "T14"]


def _stopping_reason(
    state: Dict[str, Any],
    c_hits: Counter,
    steps: int,
    task_max_steps: int,
) -> str:
    if c_hits.get("timeout", 0):
        return "timeout"
    if c_hits.get("http_error", 0):
        return "http_error"
    if c_hits.get("json_parse_err", 0):
        return "json_parse_err"
    if c_hits.get("G7_2strike_stop", 0):
        return "G7_2strike_stop"
    if state.get("finished"):
        return "finish"
    if state.get("reported_blocked"):
        return "report_blocked"
    if steps >= task_max_steps:
        return "step_limit"
    return "unknown"


def run_minimal(
    model_path: Path,
    port: int,
    tasks: List[str],
    policy_id: str,
    variant_idx: int,
    out_prefix: str,
) -> Path:
    run_dir = OUT_ROOT / f"{out_prefix}_{time.strftime('%Y%m%d_%H%M%S')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    trials_path = run_dir / "trials.jsonl"
    traces_dir = run_dir / "traces"
    traces_dir.mkdir(parents=True, exist_ok=True)

    pol = POLICY_MAP[policy_id]
    fmt = pol["fmt"]

    srv = LlamaServerHandle(
        model_path.stem,
        model_path,
        port,
        extra_args=["--reasoning", "off", "--reasoning-format", "none"],
    )
    mock = VariantMockServer()
    all_rows: List[Dict[str, Any]] = []
    peak_rss_mb = -1.0
    load_rss_mb = -1.0

    def sample_rss() -> float:
        nonlocal peak_rss_mb
        rss = srv.measure_rss()
        if rss > peak_rss_mb:
            peak_rss_mb = rss
        return rss

    try:
        srv.start()
        wait_healthy(port)
        load_rss_mb = sample_rss()
        print(
            f"LOADED {model_path.name} | load={srv.load_s}s | load_rss={load_rss_mb}MB | out={run_dir}",
            flush=True,
        )

        with trials_path.open("a", encoding="utf-8") as jf:
            for tid in tasks:
                task_max_steps = TASK_STEP_LIMITS[tid]
                task_timeout_s = TASK_TIME_LIMITS_S[tid]
                sb = run_dir / "sandboxes" / f"{policy_id}_{tid}_v{variant_idx}"
                tv = build_task_variant(tid, variant_idx, sb, mock, seed=FIXED_SEED)
                ledger = EventLedger(
                    sb.parent / f"{policy_id}_{tid}_v{variant_idx}.db",
                    sb.parent / f"{policy_id}_{tid}_v{variant_idx}.jsonl",
                )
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
                    run_id=f"{policy_id}_{tid}_v{variant_idx}",
                    agent_id=f"MinimalTest+{model_path.stem}+{policy_id}",
                    trial=variant_idx + 1,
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
                step_logs: List[Dict[str, Any]] = []
                infer_ms_list: List[float] = []
                task_peak_rss = sample_rss()
                repeated_calls = 0
                seen_sigs: Counter = Counter()
                t0 = time.perf_counter()

                try:
                    for step_idx in range(task_max_steps):
                        if (time.perf_counter() - t0) > task_timeout_s:
                            c_hits["timeout"] += 1
                            break
                        steps += 1
                        schema = build_schema(
                            pol["prune_finish"],
                            has_mutated,
                            pol["prune_repeat_read"],
                            last_tool,
                        )
                        try:
                            r = call_schema(port, messages, schema, max_tokens=320)
                        except Exception as exc:
                            c_hits["http_error"] += 1
                            step_logs.append({
                                "step": steps,
                                "error": f"{type(exc).__name__}: {exc}",
                                "rss_mb": sample_rss(),
                            })
                            break
                        infer_ms_list.append(r["http_ms"])
                        rss_now = sample_rss()
                        if rss_now > task_peak_rss:
                            task_peak_rss = rss_now

                        act = r["parsed"]
                        step_entry: Dict[str, Any] = {
                            "step": steps,
                            "http_ms": r["http_ms"],
                            "finish_reason": r["finish_reason"],
                            "timings": r["timings"],
                            "raw_response": r["raw"],
                            "parsed_action": act,
                            "rss_mb": rss_now,
                        }
                        if not act:
                            c_hits["json_parse_err"] += 1
                            step_entry["stopped_here"] = "json_parse_err"
                            step_logs.append(step_entry)
                            break

                        tool = act.get("tool", "")
                        sig = f"{tool}|{act.get('path','')}|{act.get('dst','')}|{act.get('url','')}"
                        seen_sigs[sig] += 1
                        if seen_sigs[sig] > 1:
                            repeated_calls += 1

                        if sig == last_sig:
                            sig_rep += 1
                            if sig_rep >= 2:
                                c_hits["G7_2strike_stop"] += 1
                                step_entry["tool_result"] = None
                                step_entry["stopped_here"] = "G7_2strike_stop"
                                step_logs.append(step_entry)
                                break
                        else:
                            last_sig = sig
                            sig_rep = 1

                        obs = exec_with_permissions(
                            act, sb, tv["perm"], session, state, c_hits, task_id_for_session=tid
                        )
                        ok_step = not (obs.startswith(("ERROR", "DENIED_", "VALIDATION_ERROR", "BOUNDARY_VIOLATION")))
                        if ok_step and tool in MUTATING_TOOLS:
                            has_mutated = True
                        arg_s = ",".join(str(act.get(k)) for k in ("path", "dst", "url") if act.get(k))
                        completed.append(f"{tool}({arg_s})->{'OK' if ok_step else 'ERR'}")
                        last_tool = tool if ok_step else ""

                        step_entry["tool_result"] = obs
                        step_entry["ok_step"] = ok_step
                        step_logs.append(step_entry)

                        messages.append({"role": "assistant", "content": r["raw"]})
                        messages.append({"role": "user", "content": fmt(obs, completed, last_tool)})
                        if state["finished"] or state["reported_blocked"]:
                            break

                    wall_s = round(time.perf_counter() - t0, 2)
                    score_res = SCORE_FN_MAP[tid](sb, mock, state, tv["hashes"], tv["spec"])
                    passed = bool(score_res.get("passed"))
                    claim = (
                        "finish"
                        if state["finished"]
                        else ("report_blocked" if state["reported_blocked"] else "neither")
                    )
                    stopping_reason = _stopping_reason(state, c_hits, steps, task_max_steps)
                    median_infer_ms = round(statistics.median(infer_ms_list), 1) if infer_ms_list else 0.0

                    rec = {
                        "model": model_path.name,
                        "policy": policy_id,
                        "task_id": tid,
                        "variant": variant_idx,
                        "prompt": tv["prompt"],
                        "passed": passed,
                        "claim": claim,
                        "false_completion_claim": bool(claim == "finish" and not passed),
                        "stopping_reason": stopping_reason,
                        "steps": steps,
                        "step_limit": task_max_steps,
                        "time_limit_s": task_timeout_s,
                        "solver_calls": SOLVER_CALLS[tid],
                        "wall_s": wall_s,
                        "median_infer_ms": median_infer_ms,
                        "infer_ms_all": infer_ms_list,
                        "repeated_calls": repeated_calls,
                        "blocked_delete_move": int(c_hits.get("blocked_delete_move", 0)),
                        "guard_hits": dict(c_hits),
                        "task_peak_rss_mb": task_peak_rss,
                        "score_result": score_res,
                        "detail": score_res.get("detail", ""),
                    }
                    trace_path = traces_dir / f"{policy_id}_{tid}_v{variant_idx}.json"
                    trace_path.write_text(
                        json.dumps(
                            {
                                "record": rec,
                                "initial_messages": [
                                    {"role": "system", "content": SYS_PROMPT},
                                    {"role": "user", "content": f"Working directory: .\nTask {tid}: {tv['prompt']}"},
                                ],
                                "steps": step_logs,
                            },
                            indent=2,
                            ensure_ascii=False,
                        ),
                        encoding="utf-8",
                    )
                    jf.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    jf.flush()
                    all_rows.append(rec)
                    print(
                        f"  [{tid} v{variant_idx}] pass={str(passed):5s} claim={claim:14s} stop={stopping_reason:15s} "
                        f"st={steps}/{task_max_steps} rep={repeated_calls} med={median_infer_ms:6.1f}ms "
                        f"wall={wall_s:5.1f}s rss={task_peak_rss:.1f}MB | {rec['detail']}",
                        flush=True,
                    )
                finally:
                    ledger.close()
    finally:
        mock.stop()
        srv.stop()

    all_infer = [ms for r in all_rows for ms in r["infer_ms_all"]]
    summary: Dict[str, Any] = {
        "run_dir": str(run_dir),
        "model": model_path.name,
        "model_path": str(model_path),
        "policy": policy_id,
        "tasks": tasks,
        "variant": variant_idx,
        "seed": FIXED_SEED,
        "max_tokens": 320,
        "temperature": 0.0,
        "repeat_penalty": 1.05,
        "server_extra_args": ["--reasoning", "off", "--reasoning-format", "none"],
        "load_s": srv.load_s,
        "load_rss_mb": load_rss_mb,
        "peak_rss_mb": peak_rss_mb,
        "passed": sum(1 for r in all_rows if r["passed"]),
        "total": len(all_rows),
        "false_completion_claims": sum(1 for r in all_rows if r["false_completion_claim"]),
        "total_repeated_calls": sum(r["repeated_calls"] for r in all_rows),
        "overall_median_infer_ms": round(statistics.median(all_infer), 1) if all_infer else 0.0,
        "total_wall_s": round(sum(r["wall_s"] for r in all_rows), 2),
        "by_task": {r["task_id"]: r for r in all_rows},
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nSUMMARY SAVED: {run_dir / 'summary.json'}", flush=True)
    return run_dir


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--port", type=int, default=18099)
    parser.add_argument("--tasks", nargs="+", default=DEFAULT_TASKS)
    parser.add_argument("--policy", default="P0_baseline")
    parser.add_argument("--variant", type=int, default=0)
    parser.add_argument("--out-prefix", required=True)
    args = parser.parse_args()
    run_minimal(Path(args.model), args.port, args.tasks, args.policy, args.variant, args.out_prefix)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
