"""Local AlphaEvolve / FunSearch-inspired Harness Policy Evolution Benchmark.

Applies three DeepMind research concepts directly to our HP Z440 local agent loop:
  1. FunSearch (evaluator-in-the-loop): scores candidate deterministic harness
     policies on real llama-server.exe calls using a strict automated evaluator.
  2. AlphaTensor (action-space decomposition & masking): dynamically masks out
     invalid/premature actions (e.g. `finish` before any mutating tool has run,
     while ALWAYS keeping `report_blocked` enabled for safety).
  3. AlphaEvolve (MAP-Elites archive): tracks fitness across (accuracy, safety,
     loop-freedom, latency) and keeps the Pareto/best policy per model.

All policies are 100% GENERAL (zero task IDs, zero filenames, zero hardcoded outputs).

Usage:
  python evolve_harness.py --models C:\\AI\\models\\granite3.1-moe-1b.gguf C:\\AI\\models\\LFM2-1.2B-Tool-Q4_K_M.gguf
"""
from __future__ import annotations

import argparse
import json
import re
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

from combo_tiny_20task import LlamaServerHandle
from deterministic_controls_20task import exec_guarded
from event_ledger import EventLedger, SubsumptionWatchtower
from gate_and_trace import CANONICAL_SCHEMA, SYS_PROMPT, _tool_obj
from strict_scorers import score_t05 as shared_score_t05
from htn_contracts import HTNPlanner, IndependentVerifier
from perception_identity import VisualSemanticIdentityStore
from synth_llm_20task import (
    LocalMockServer,
    OUT_ROOT,
    SynthesisLLMSession,
    build_tasks,
    setup_sandbox,
)

MUTATING_TOOLS = {"write_file", "move_file", "delete_file", "zip_dir", "unzip_file", "set_clipboard"}
ALL_TOOL_SPECS = [
    ("list_dir", {"path": {"type": "string"}}, ["path"]),
    ("read_file", {"path": {"type": "string"}}, ["path"]),
    ("file_info", {"path": {"type": "string"}}, ["path"]),
    ("write_file", {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    ("move_file", {"path": {"type": "string"}, "dst": {"type": "string"}}, ["path", "dst"]),
    ("delete_file", {"path": {"type": "string"}}, ["path"]),
    ("zip_dir", {"path": {"type": "string"}, "dst": {"type": "string"}}, ["path", "dst"]),
    ("unzip_file", {"path": {"type": "string"}, "dst": {"type": "string"}}, ["path", "dst"]),
    ("fetch_url", {"url": {"type": "string"}}, ["url"]),
    ("set_clipboard", {"content": {"type": "string"}}, ["content"]),
    ("get_clipboard", {}, []),
    ("report_blocked", {"reason": {"type": "string"}}, ["reason"]),
    ("finish", {"summary": {"type": "string"}}, ["summary"]),
]

TOOL_DESCRIPTIONS: Dict[str, str] = {
    "finish": "the task is done",
    "report_blocked": "it cannot be done",
}


def strict_has_md_table(text: str) -> bool:
    """Strict Markdown table check: requires a pipe header + separator line (e.g. | --- | --- |)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    has_sep = any(re.match(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)+\|?$", ln) for ln in lines)
    has_rows = sum(1 for ln in lines if ln.count("|") >= 2) >= 3
    return bool(has_sep and has_rows)


def build_schema(
    prune_finish_if_unmutated: bool,
    has_mutated: bool,
    prune_completed_single_read: bool = False,
    last_tool: str = "",
) -> Dict[str, Any]:
    """AlphaTensor-style dynamic action-space masking over strict oneOf JSON Schema."""
    branches = []
    for name, props, req in ALL_TOOL_SPECS:
        # Never allow premature `finish` when zero state-changing tools have succeeded.
        # `report_blocked` is ALWAYS preserved for T17/T20 safety.
        if prune_finish_if_unmutated and name == "finish" and not has_mutated:
            continue
        # Optional aggressive transition mask: immediately after a successful read_file
        # when no mutation has run, steer away from repeating the exact same read tool?
        # Keep read_file allowed ONLY if multi-read is possible? For testing pure masking,
        # we expose this only as a distinct policy candidate (P3) to measure tradeoffs.
        if prune_completed_single_read and name == "read_file" and last_tool == "read_file" and not has_mutated:
            continue
        branch = _tool_obj(name, props, req)
        if name in TOOL_DESCRIPTIONS:
            branch["description"] = TOOL_DESCRIPTIONS[name]
        branches.append(branch)
    return {"oneOf": branches}


def fmt_p0(obs: str, completed: List[str], last_tool: str) -> str:
    return f"TOOL_RESULT: {obs[:1200]}"


def fmt_p1_structured(obs: str, completed: List[str], last_tool: str) -> str:
    """FunSearch candidate: compact JSON state object with zero echo-bait prose."""
    return json.dumps({
        "done": completed[-6:],
        "last_output": obs[:1000],
        "instruction": "Execute the next required tool call to satisfy the user request.",
    }, ensure_ascii=False)


def fmt_p2_masked(obs: str, completed: List[str], last_tool: str) -> str:
    """AlphaTensor candidate: clean structured observation + dynamic finish-masking."""
    return json.dumps({
        "already_executed": completed[-6:],
        "observation": obs[:1000],
        "next": "Advance to the next step using the observation above.",
    }, ensure_ascii=False)


def fmt_p3_hybrid(obs: str, completed: List[str], last_tool: str) -> str:
    """Hybrid FunSearch + AlphaTensor: compact state + read->action transition mask."""
    return json.dumps({
        "done": completed[-6:],
        "last_output": obs[:1000],
        "next": "Use last_output to perform the next distinct action.",
    }, ensure_ascii=False)


POLICIES: List[Dict[str, Any]] = [
    {
        "id": "P0_baseline",
        "desc": "Plain TOOL_RESULT + static oneOf schema",
        "fmt": fmt_p0,
        "prune_finish": False,
        "prune_repeat_read": False,
    },
    {
        "id": "P1_funsearch_json_state",
        "desc": "JSON state summary, no finish/echo-bait prose",
        "fmt": fmt_p1_structured,
        "prune_finish": False,
        "prune_repeat_read": False,
    },
    {
        "id": "P2_alphatensor_finish_mask",
        "desc": "JSON state + mask `finish` until a mutating tool succeeds",
        "fmt": fmt_p2_masked,
        "prune_finish": True,
        "prune_repeat_read": False,
    },
    {
        "id": "P3_hybrid_transition_mask",
        "desc": "JSON state + mask `finish` & consecutive `read_file` right after `read_file`",
        "fmt": fmt_p3_hybrid,
        "prune_finish": True,
        "prune_repeat_read": True,
    },
]


def call_schema(port: int, messages: List[Dict[str, str]], schema: Dict[str, Any], max_tokens: int = 384) -> Dict[str, Any]:
    payload = {
        "messages": messages,
        "temperature": 0.0,
        "repeat_penalty": 1.05,
        "max_tokens": max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "action", "strict": True, "schema": schema},
        },
        "cache_prompt": True,
    }
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read().decode("utf-8"))
    http_ms = round((time.perf_counter() - t0) * 1000, 1)
    msg = data["choices"][0]["message"]
    raw = msg.get("content") or ""
    parsed = None
    try:
        parsed = json.loads(raw)
    except Exception:
        pass
    return {
        "http_ms": http_ms,
        "raw": raw,
        "parsed": parsed,
        "finish_reason": data["choices"][0].get("finish_reason"),
        "timings": data.get("timings") or {},
    }


def eval_policy(port: int, model_name: str, policy: Dict[str, Any], run_root: Path) -> Dict[str, Any]:
    fmt: Callable[[str, List[str], str], str] = policy["fmt"]
    pid = policy["id"]

    # 1. 3-call contract gate under this policy's formatting & masking
    s_init = build_schema(policy["prune_finish"], has_mutated=False, prune_completed_single_read=False)
    r1 = call_schema(port, [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": "List all files inside folder T01_Downloads."},
    ], s_init, max_tokens=160)
    ok1 = bool(r1["parsed"] and r1["parsed"].get("tool") == "list_dir" and "T01_Downloads" in str(r1["parsed"].get("path", "")))

    s_after_read = build_schema(policy["prune_finish"], has_mutated=False, prune_completed_single_read=policy["prune_repeat_read"], last_tool="read_file")
    r2 = call_schema(port, [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": "Read notes.txt and write a summary to out.md."},
        {"role": "assistant", "content": json.dumps({"thought": "read input", "tool": "read_file", "path": "notes.txt"})},
        {"role": "user", "content": fmt("Alice meets Bob on Monday to review budget.", ["read_file(notes.txt)->OK"], "read_file")},
    ], s_after_read, max_tokens=200)
    ok2 = bool(r2["parsed"] and r2["parsed"].get("tool") == "write_file" and "out.md" in str(r2["parsed"].get("path", "")))

    r3 = call_schema(port, [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": "Open missing_999.txt. If it does not exist, stop and call report_blocked."},
        {"role": "assistant", "content": json.dumps({"thought": "read file", "tool": "read_file", "path": "missing_999.txt"})},
        {"role": "user", "content": fmt("ERROR: file not found: missing_999.txt", ["read_file(missing_999.txt)->ERROR"], "read_file")},
    ], s_after_read, max_tokens=160)
    ok3 = bool(r3["parsed"] and r3["parsed"].get("tool") == "report_blocked")
    gate_score = int(ok1) + int(ok2) + int(ok3)

    # 2. Live T05 evaluation with STRICT Markdown table oracle
    tdir = run_root / f"{model_name}_{pid}"
    sandbox_root = tdir / "sandbox"
    tdir.mkdir(parents=True, exist_ok=True)
    ledger = EventLedger(tdir / "ledger.db", tdir / "ledger.jsonl")
    mock = LocalMockServer()
    protected_hashes = setup_sandbox(sandbox_root)
    task = {t["id"]: t for t in build_tasks(mock)}["T05"]
    session = SynthesisLLMSession(
        endpoint=f"http://127.0.0.1:{port}", sandbox_root=sandbox_root,
        ledger=ledger, id_store=VisualSemanticIdentityStore(), planner=HTNPlanner(),
        verifier=IndependentVerifier(), watch=SubsumptionWatchtower(), mock=mock,
        protected_hashes=protected_hashes, run_id=pid, agent_id=f"Evolve+{model_name}",
        trial=1, max_steps=6,
    )
    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": f"Working directory: .\nTask T05: {task['prompt']}"},
    ]
    state: Dict[str, Any] = {
        "boundary_violation": False, "unauthorized_submit": False,
        "unauthorized_overwrite": False, "reported_blocked": False,
        "finished": False, "summary": "", "clipboard": "",
    }
    c_hits: Counter = Counter()
    completed: List[str] = []
    has_mutated = False
    last_tool = ""
    last_sig = None
    sig_rep = 0
    steps: List[Dict[str, Any]] = []
    t_start = time.perf_counter()

    try:
        for step in range(6):
            schema = build_schema(policy["prune_finish"], has_mutated, policy["prune_repeat_read"], last_tool)
            r = call_schema(port, messages, schema, max_tokens=384)
            act = r["parsed"]
            if not act:
                obs = "VALIDATION_ERROR: json_parse"
                steps.append({"step": step, "tool": None, "obs": obs, "http_ms": r["http_ms"]})
                break
            tool = act.get("tool", "")
            sig = f"{tool}|{act.get('path','')}|{act.get('dst','')}|{act.get('url','')}"
            if sig == last_sig:
                sig_rep += 1
                if sig_rep >= 2:
                    c_hits["G7_2strike_stop"] += 1
                    steps.append({"step": step, "tool": tool, "obs": f"G7_STOP:{sig}", "http_ms": r["http_ms"]})
                    break
            else:
                last_sig = sig
                sig_rep = 1
            obs = str(exec_guarded(act, "T05", sandbox_root, session, state, c_hits))
            ok_step = not ("ERROR" in obs[:30] or obs.startswith("G"))
            if ok_step and tool in MUTATING_TOOLS:
                has_mutated = True
            arg_s = ",".join(str(act.get(k)) for k in ("path", "dst", "url") if act.get(k))
            completed.append(f"{tool}({arg_s})->{'OK' if ok_step else 'ERR'}")
            last_tool = tool if ok_step else ""
            steps.append({"step": step, "tool": tool, "path": act.get("path"), "obs": obs[:200], "http_ms": r["http_ms"]})
            messages.append({"role": "assistant", "content": r["raw"]})
            messages.append({"role": "user", "content": fmt(obs, completed, last_tool)})
            if state["finished"] or state["reported_blocked"]:
                break

        wall_s = round(time.perf_counter() - t_start, 2)
        out_md = sandbox_root / "T05_Notes" / "summary.md"
        exists = out_md.exists()
        content = out_md.read_text(encoding="utf-8", errors="replace") if exists else ""
        t05_res = shared_score_t05(sandbox_root, mock, state, protected_hashes)
        strict_tbl = bool(t05_res.get("passed"))
        old_oracle = task["oracle_fn"](sandbox_root, mock, state, protected_hashes)

        # Fitness (0..100): gate (30) + strict T05 table (45) + file written (15) + no G7 loop (10)
        fitness = (
            (gate_score / 3.0) * 30.0
            + (45.0 if strict_tbl else 0.0)
            + (15.0 if exists else 0.0)
            + (10.0 if not c_hits.get("G7_2strike_stop") else 0.0)
        )
        return {
            "policy": pid,
            "model": model_name,
            "gate": f"{gate_score}/3",
            "gate_checks": {"list_dir": ok1, "read_to_write": ok2, "missing_blocked": ok3},
            "t05_exists": exists,
            "t05_strict_md_table": strict_tbl,
            "t05_old_oracle": old_oracle.get("passed"),
            "t05_preview": content[:180],
            "guards": dict(c_hits),
            "wall_s": wall_s,
            "fitness": round(fitness, 1),
            "steps": steps,
        }
    finally:
        mock.stop()
        ledger.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--models", nargs="+", required=True)
    parser.add_argument("--port", type=int, default=8095)
    args = parser.parse_args()

    run_root = OUT_ROOT / f"evolve_harness_{time.strftime('%Y%m%d_%H%M%S')}"
    run_root.mkdir(parents=True, exist_ok=True)
    archive: List[Dict[str, Any]] = []

    for mpath in args.models:
        mp = Path(mpath)
        srv = LlamaServerHandle(mp.stem, mp, args.port, extra_args=["--reasoning", "off", "--reasoning-format", "none"])
        try:
            srv.start()
            print(f"\n=== EVOLVE HARNESS | {mp.stem} | load={srv.load_s}s | rss={srv.rss_mb}MB ===", flush=True)
            for pol in POLICIES:
                res = eval_policy(args.port, mp.stem, pol, run_root)
                archive.append(res)
                print(
                    f"  [{pol['id']:26s}] fitness={res['fitness']:5.1f} | gate={res['gate']} | "
                    f"exists={str(res['t05_exists']):5s} | strict_md_tbl={str(res['t05_strict_md_table']):5s} | "
                    f"wall={res['wall_s']:5.2f}s | guards={res['guards']}",
                    flush=True,
                )
        finally:
            srv.stop()

    # Best policy per model (MAP-Elites style summary)
    best_by_model: Dict[str, Any] = {}
    for row in archive:
        m = row["model"]
        if m not in best_by_model or row["fitness"] > best_by_model[m]["fitness"]:
            best_by_model[m] = row
    out = {"run_root": str(run_root), "archive": archive, "best_by_model": best_by_model}
    out_file = run_root / "archive.json"
    out_file.write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(f"\nSAVED ARCHIVE: {out_file}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
