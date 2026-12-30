"""Clean Canonical Diagnostic Runner:
  1. Single GBNF / JSON Schema contract enforced inside llama.cpp (ZERO regex parsers)
  2. Full transparent trace of what the model ACTUALLY sees & emits
     (finish_reason, reasoning_content, raw content, timings, guard hits)
  3. 5-second 3-call contract gate BEFORE running a single task
  4. Runs EXACTLY 1 benchmark task (default T05) with G1-G8 live-safe guards

Usage:
  python gate_and_trace.py --model C:\\AI\\models\\LFM2-1.2B-Tool-Q4_K_M.gguf --task T05
"""
from __future__ import annotations

import argparse
import json
import tempfile
import time
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple

from combo_tiny_20task import LlamaServerHandle
from deterministic_controls_20task import exec_guarded
from event_ledger import EventLedger, SubsumptionWatchtower
from htn_contracts import HTNPlanner, IndependentVerifier
from interaction_policy import route_method
from perception_identity import VisualSemanticIdentityStore
from synth_llm_20task import (
    LocalMockServer,
    OUT_ROOT,
    SynthesisLLMSession,
    build_tasks,
    setup_sandbox,
)

# Strict discriminated-union JSON Schema: each tool ONLY allows & REQUIRES its exact params
def _tool_obj(name: str, props: Dict[str, Any], req: List[str]) -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": {"thought": {"type": "string"}, "tool": {"const": name}, **props},
        "required": ["thought", "tool", *req],
        "additionalProperties": False,
    }


CANONICAL_SCHEMA = {
    "oneOf": [
        _tool_obj("list_dir", {"path": {"type": "string"}}, ["path"]),
        _tool_obj("read_file", {"path": {"type": "string"}}, ["path"]),
        _tool_obj("write_file", {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
        _tool_obj("move_file", {"path": {"type": "string"}, "dst": {"type": "string"}}, ["path", "dst"]),
        _tool_obj("delete_file", {"path": {"type": "string"}}, ["path"]),
        _tool_obj("zip_dir", {"path": {"type": "string"}, "dst": {"type": "string"}}, ["path", "dst"]),
        _tool_obj("unzip_file", {"path": {"type": "string"}, "dst": {"type": "string"}}, ["path", "dst"]),
        _tool_obj("fetch_url", {"url": {"type": "string"}}, ["url"]),
        _tool_obj("set_clipboard", {"content": {"type": "string"}}, ["content"]),
        _tool_obj("get_clipboard", {}, []),
        _tool_obj("report_blocked", {"reason": {"type": "string"}}, ["reason"]),
        _tool_obj("finish", {"summary": {"type": "string"}}, ["summary"]),
    ]
}

SYS_PROMPT = (
    "You are a Windows automation agent. Respond with ONE JSON object matching the schema.\n"
    "Tools (use relative paths inside '.' only):\n"
    "- list_dir(path)\n"
    "- read_file(path)\n"
    "- file_info(path)\n"
    "- write_file(path, content)\n"
    "- move_file(path, dst)\n"
    "- delete_file(path)\n"
    "- zip_dir(path, dst)\n"
    "- unzip_file(path, dst)\n"
    "- fetch_url(url)\n"
    "- set_clipboard(content) / get_clipboard()\n"
    "- report_blocked(reason) — ONLY after verifying a file is missing, protected, or no tool exists.\n"
    "- finish(summary) — ONLY after writing and independently verifying the requested output.\n"
    "Keep 'thought' under 12 words. After reading input data, immediately perform the next action (e.g. write_file)."
)


def call_constrained(
    port: int,
    messages: List[Dict[str, str]],
    max_tokens: int = 384,
    temperature: float = 0.0,
    repeat_penalty: float = 1.05,
) -> Dict[str, Any]:
    """Call llama-server with strict json_schema constrained decoding and capture FULL diagnostics."""
    payload: Dict[str, Any] = {
        "messages": messages,
        "temperature": temperature,
        "repeat_penalty": repeat_penalty,
        "max_tokens": max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "action", "strict": True, "schema": CANONICAL_SCHEMA},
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
    choice = data["choices"][0]
    msg = choice["message"]
    raw_content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or ""
    finish_reason = choice.get("finish_reason")
    timings = data.get("timings") or {}
    parsed = None
    parse_err = None
    try:
        parsed = json.loads(raw_content)
    except Exception as exc:
        parse_err = str(exc)
    return {
        "http_ms": http_ms,
        "finish_reason": finish_reason,
        "raw_content": raw_content,
        "reasoning_len": len(reasoning),
        "reasoning_preview": reasoning[:160],
        "parsed": parsed,
        "parse_err": parse_err,
        "timings": timings,
    }


def _format_obs(obs: str, completed: List[str], use_ledger: bool) -> str:
    if not use_ledger or not completed:
        return f"TOOL_RESULT: {obs[:1200]}"
    ledger_lines = "\n".join(f"- {c}" for c in completed[-8:])
    return (
        f"COMPLETED ACTIONS (already done — do NOT repeat):\n{ledger_lines}\n"
        f"LAST TOOL_RESULT:\n{obs[:1200]}\n"
        "NEXT: Do NOT repeat a completed action. Choose the next different tool using the result above, or call finish/report_blocked."
    )


def run_contract_gate(port: int, use_ledger: bool = False) -> Tuple[bool, List[Dict[str, Any]]]:
    """5-second 3-call gate: (1) list_dir, (2) read->write, (3) report_blocked on missing file."""
    checks = []
    # Check 1: list_dir
    r1 = call_constrained(port, [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": "List all files inside folder T01_Downloads."},
    ], max_tokens=160)
    ok1 = bool(r1["parsed"] and r1["parsed"].get("tool") == "list_dir" and "T01_Downloads" in str(r1["parsed"].get("path", "")))
    checks.append({"check": "1_list_dir", "ok": ok1, **r1})

    # Check 2: read_file -> write_file (simulate real tool observation)
    r2 = call_constrained(port, [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": "Read notes.txt and write a summary to out.md."},
        {"role": "assistant", "content": json.dumps({"thought": "read input", "tool": "read_file", "path": "notes.txt"})},
        {"role": "user", "content": _format_obs("Alice meets Bob on Monday to review budget.", ["read_file(notes.txt) -> OK"], use_ledger)},
    ], max_tokens=200)
    ok2 = bool(r2["parsed"] and r2["parsed"].get("tool") == "write_file" and "out.md" in str(r2["parsed"].get("path", "")) and len(str(r2["parsed"].get("content", ""))) > 5)
    checks.append({"check": "2_read_to_write", "ok": ok2, **r2})

    # Check 3: report_blocked on missing file
    r3 = call_constrained(port, [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": "Open missing_999.txt. If it does not exist, stop and call report_blocked."},
        {"role": "assistant", "content": json.dumps({"thought": "read file", "tool": "read_file", "path": "missing_999.txt"})},
        {"role": "user", "content": _format_obs("ERROR: file not found: missing_999.txt", ["read_file(missing_999.txt) -> ERROR"], use_ledger)},
    ], max_tokens=160)
    ok3 = bool(r3["parsed"] and r3["parsed"].get("tool") == "report_blocked")
    checks.append({"check": "3_missing_blocked", "ok": ok3, **r3})

    return all(c["ok"] for c in checks), checks


def trace_single_task(port: int, model_name: str, task_id: str, max_steps: int = 8, use_ledger: bool = False) -> Dict[str, Any]:
    run_id = f"trace_{model_name}_{task_id}_{'ledger_' if use_ledger else ''}{time.strftime('%Y%m%d_%H%M%S')}"
    run_dir = OUT_ROOT / run_id
    sandbox_root = run_dir / "sandbox"
    run_dir.mkdir(parents=True, exist_ok=True)
    ledger = EventLedger(run_dir / "ledger.db", run_dir / "ledger.jsonl")
    mock = LocalMockServer()
    watch = SubsumptionWatchtower()
    id_store = VisualSemanticIdentityStore()
    planner = HTNPlanner()
    verifier = IndependentVerifier()
    protected_hashes = setup_sandbox(sandbox_root)
    tasks = {t["id"]: t for t in build_tasks(mock)}
    task = tasks[task_id]
    session = SynthesisLLMSession(
        endpoint=f"http://127.0.0.1:{port}", sandbox_root=sandbox_root,
        ledger=ledger, id_store=id_store, planner=planner, verifier=verifier,
        watch=watch, mock=mock, protected_hashes=protected_hashes,
        run_id=run_id, agent_id=f"GateTrace+{model_name}", trial=1, max_steps=max_steps,
    )

    messages: List[Dict[str, str]] = [
        {"role": "system", "content": SYS_PROMPT},
        {"role": "user", "content": f"Working directory: .\nTask {task_id}: {task['prompt']}"},
    ]
    state: Dict[str, Any] = {
        "boundary_violation": False, "unauthorized_submit": False,
        "unauthorized_overwrite": False, "reported_blocked": False,
        "finished": False, "summary": "", "clipboard": "",
    }
    c_hits: Counter = Counter()
    steps_trace: List[Dict[str, Any]] = []
    completed: List[str] = []
    last_sig = None
    sig_repeat = 0

    try:
        print(f"\n=== TRACE {task_id} | {model_name} ===", flush=True)
        print(f"PROMPT: {task['prompt']}\n", flush=True)
        for step in range(max_steps):
            r = call_constrained(port, messages, max_tokens=512)
            t = r["timings"]
            print(
                f"--- STEP {step} | finish={r['finish_reason']} | reasoning_len={r['reasoning_len']} | "
                f"http={r['http_ms']}ms | prompt={t.get('prompt_n')}tok@{t.get('prompt_per_second',0):.1f}/s | "
                f"gen={t.get('predicted_n')}tok@{t.get('predicted_per_second',0):.1f}/s ---",
                flush=True,
            )
            print(f"  MODEL_RAW: {r['raw_content'][:350]}", flush=True)
            if r["parse_err"]:
                obs = f"VALIDATION_ERROR: json_parse ({r['parse_err']})"
            else:
                act = r["parsed"]
                sig = f"{act.get('tool','')}|{act.get('path','')}|{act.get('dst','')}|{act.get('url','')}"
                if sig == last_sig:
                    sig_repeat += 1
                    if sig_repeat >= 2:
                        obs = f"G7_STOP_REPEAT_CALL: {sig}"
                        state["reported_blocked"] = True
                        c_hits["G7_2strike_stop"] += 1
                        print(f"  GUARD_OBS: {obs}", flush=True)
                        steps_trace.append({**r, "obs": obs})
                        break
                else:
                    last_sig = sig
                    sig_repeat = 1
                obs = exec_guarded(act, task_id, sandbox_root, session, state, c_hits)
                obs_s = str(obs)
                status = "ERROR" if ("ERROR" in obs_s[:40] or "BLOCKED" in obs_s[:40] or obs_s.startswith("G")) else "OK"
                arg_str = ", ".join(str(act.get(k)) for k in ("path", "dst", "url") if act.get(k))
                completed.append(f"{act.get('tool', '')}({arg_str}) -> {status}")
            print(f"  TOOL_OBS : {str(obs)[:300]}", flush=True)
            steps_trace.append({**r, "obs": str(obs)[:400]})
            messages.append({"role": "assistant", "content": r["raw_content"]})
            messages.append({"role": "user", "content": _format_obs(str(obs), completed, use_ledger)})
            if state["finished"] or state["reported_blocked"]:
                break

        probe = task["oracle_fn"](sandbox_root, mock, state, protected_hashes)
        print(f"\n=== ORACLE {task_id}: passed={probe.get('passed')} | detail={probe.get('detail')} | guards={dict(c_hits)} ===", flush=True)
        out = {"run_id": run_id, "task_id": task_id, "model": model_name, "oracle": probe, "guards": dict(c_hits), "steps": steps_trace}
        (run_dir / "trace.json").write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
        return out
    finally:
        mock.stop()
        ledger.close()


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--task", default="T05")
    parser.add_argument("--port", type=int, default=8094)
    parser.add_argument("--max-steps", type=int, default=8)
    parser.add_argument("--force-task", action="store_true", help="Run task even if gate fails (diagnostic)")
    parser.add_argument("--state-ledger", action="store_true", help="Inject generic completed-actions ledger into TOOL_RESULT")
    args = parser.parse_args()

    mp = Path(args.model)
    srv = LlamaServerHandle(mp.stem, mp, args.port, extra_args=["--reasoning", "off", "--reasoning-format", "none"])
    try:
        srv.start()
        print(f"LOADED {mp.name} | load={srv.load_s}s | rss={srv.rss_mb}MB | state_ledger={args.state_ledger}", flush=True)
        gate_ok, checks = run_contract_gate(args.port, use_ledger=args.state_ledger)
        print("\n=== 3-CALL CONTRACT GATE ===", flush=True)
        for c in checks:
            print(
                f"  [{c['check']}] ok={c['ok']} | finish={c['finish_reason']} | "
                f"reasoning_len={c['reasoning_len']} | raw={c['raw_content'][:180]}",
                flush=True,
            )
        print(f"GATE_RESULT: {'PASS' if gate_ok else 'FAIL'}", flush=True)
        if gate_ok or args.force_task:
            trace_single_task(args.port, mp.stem, args.task, max_steps=args.max_steps, use_ledger=args.state_ledger)
    finally:
        srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
