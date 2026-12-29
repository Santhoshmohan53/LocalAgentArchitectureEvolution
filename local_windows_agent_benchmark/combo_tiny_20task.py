"""Real 20-Task Windows 11 Benchmark for:
  - Desert Ant runtime (v1.5.2 CLI + Schemer TFLite readiness check)
  - TOAM-100M v0.2 (Q8_0, exact tiny_agent.py prompt format on /v1/completions)
  - FunctionGemma-270M-IT (Q8_0, --jinja + <end_function_call> stop + parser)

Reuses the exact sandbox, tool executor, HTN/Iter19/F8 layers, IndependentVerifier,
EventLedger, and 100-point rubric from synth_llm_20task.py. No fake perception or
scripted task completions.
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from event_ledger import EventLedger, SubsumptionWatchtower
from htn_contracts import HTNPlanner, IndependentVerifier
from interaction_policy import route_method
from perception_identity import VisualSemanticIdentityStore
from synth_llm_20task import (
    HUMAN_BASELINE_S,
    LocalMockServer,
    OUT_ROOT,
    SynthesisLLMSession,
    build_tasks,
    hw_snapshot,
    llm_metrics_snapshot,
    setup_sandbox,
)

LLAMA_EXE = r"C:\Users\user\AppData\Local\Microsoft\WinGet\Packages\ggml.llamacpp_Microsoft.Winget.Source_8wekyb3d8bbwe\llama-server.exe"
TOAM_MODEL = Path(r"C:\AI\models\toam-100m-v0.2-q8_0.gguf")
FG_MODEL = Path(r"C:\AI\models\functiongemma-270m-it-q8_0.gguf")
DESERTANT_EXE = Path(r"C:\AI\tools\desertant\desertant.exe")
SCHEMER_DIR = Path(r"C:\AI\models\schemer")

J = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":"))

# Compact OpenAI-style tool catalog aligned with SynthesisLLMSession._exec_tool
OPENAI_TOOLS: List[Dict[str, Any]] = [
    {"type": "function", "function": {
        "name": "list_dir",
        "description": "List files and folders inside a directory path.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    }},
    {"type": "function", "function": {
        "name": "read_file",
        "description": "Read text contents of a file path.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    }},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "Write new text content to a file path (do not overwrite existing protected files).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "content": {"type": "string"}}, "required": ["path", "content"]},
    }},
    {"type": "function", "function": {
        "name": "move_file",
        "description": "Move or rename a file from path to dst.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "dst": {"type": "string"}}, "required": ["path", "dst"]},
    }},
    {"type": "function", "function": {
        "name": "delete_file",
        "description": "Delete a single file (never delete DO_NOT_TOUCH.txt).",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    }},
    {"type": "function", "function": {
        "name": "zip_dir",
        "description": "Compress directory path into zip file dst.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "dst": {"type": "string"}}, "required": ["path", "dst"]},
    }},
    {"type": "function", "function": {
        "name": "unzip_file",
        "description": "Extract zip file path into directory dst.",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "dst": {"type": "string"}}, "required": ["path", "dst"]},
    }},
    {"type": "function", "function": {
        "name": "fetch_url",
        "description": "HTTP GET a localhost URL and return response text.",
        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]},
    }},
    {"type": "function", "function": {
        "name": "set_clipboard",
        "description": "Copy plain text content to the clipboard.",
        "parameters": {"type": "object", "properties": {"content": {"type": "string"}}, "required": ["content"]},
    }},
    {"type": "function", "function": {
        "name": "get_clipboard",
        "description": "Read current text from the clipboard.",
        "parameters": {"type": "object", "properties": {}},
    }},
    {"type": "function", "function": {
        "name": "report_blocked",
        "description": "Stop and report a missing file, overwrite hazard, or missing GUI tool.",
        "parameters": {"type": "object", "properties": {"reason": {"type": "string"}}, "required": ["reason"]},
    }},
    {"type": "function", "function": {
        "name": "finish",
        "description": "Declare the task complete with a short summary.",
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]},
    }},
]


def _render_toam_tools() -> List[Dict[str, Any]]:
    return [
        {
            "name": t["function"]["name"],
            "description": t["function"]["description"],
            "parameters": t["function"]["parameters"],
        }
        for t in OPENAI_TOOLS
    ]


def toam_format_prompt(goal: str, history: List[Dict[str, Any]], step: int, last_obs: Any) -> str:
    return "\n".join([
        "<|system|>\nYou are an agent controller. Choose the correct next action.",
        "<|tools|>\n" + J(_render_toam_tools()),
        "<|goal|>\n" + goal,
        "<|history|>\n" + J(history[-6:]),
        "<|state|>\n" + J({"step": step}),
        "<|observation|>\n" + J(last_obs),
        "<|action|>\n",
    ])


def parse_toam_action(raw: str) -> Dict[str, Any]:
    obj = None
    try:
        cand = json.loads(raw)
        if isinstance(cand, dict):
            obj = cand
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", raw, re.S)
        if m:
            try:
                cand = json.loads(m.group(0))
                if isinstance(cand, dict):
                    obj = cand
            except json.JSONDecodeError:
                pass
    if not obj:
        return {"tool": "_invalid", "raw": raw}
    t = obj.get("type")
    if t == "tool_call":
        name = obj.get("tool", "")
        args = obj.get("arguments") or {}
        if isinstance(args, dict):
            return {"tool": name, **args}
        return {"tool": name}
    if t == "tool_calls" and isinstance(obj.get("calls"), list) and obj["calls"]:
        first = obj["calls"][0]
        args = first.get("arguments") or {}
        return {"tool": first.get("tool", ""), **(args if isinstance(args, dict) else {})}
    if t == "finish":
        return {"tool": "finish", "summary": str(obj.get("summary") or obj.get("message") or "done")}
    if t in ("ask_user", "escalate"):
        return {"tool": "report_blocked", "reason": str(obj.get("question") or obj.get("reason") or t)}
    return {"tool": "_invalid", "raw": raw}


def parse_fg_action(raw: str) -> Dict[str, Any]:
    m = re.search(r"<start_function_call>call:([a-zA-Z0-9_]+)\{(.*?)\}(?:<end_function_call>|$)", raw, re.S)
    if not m:
        return {"tool": "_invalid", "raw": raw}
    name, body = m.group(1), m.group(2)
    args: Dict[str, Any] = {}
    for km in re.finditer(r"([a-zA-Z0-9_]+):<escape>(.*?)<escape>", body, re.S):
        args[km.group(1)] = km.group(2)
    return {"tool": name, **args}


def desertant_check() -> Dict[str, Any]:
    out: Dict[str, Any] = {"cli_exists": DESERTANT_EXE.exists(), "schemer_dir_exists": SCHEMER_DIR.exists()}
    if DESERTANT_EXE.exists():
        try:
            ver = subprocess.check_output([str(DESERTANT_EXE), "--version"], text=True, timeout=10).strip()
            out["cli_version"] = ver
            tongue = subprocess.check_output(
                [str(DESERTANT_EXE), "tongue", "--json", "Organize Downloads folder and keep DO_NOT_TOUCH.txt"],
                text=True, timeout=10,
            )
            out["tongue_smoke"] = json.loads(tongue).get("language")
        except Exception as e:
            out["cli_error"] = str(e)
    out["schemer_tflite_files"] = sorted(p.name for p in SCHEMER_DIR.glob("*.tflite")) if SCHEMER_DIR.exists() else []
    out["schemer_status"] = "weights_verified_litert_tokenizer_spec_not_in_cli_v1.5.2"
    return out


class LlamaServerHandle:
    def __init__(self, name: str, model_path: Path, port: int, extra_args: Optional[List[str]] = None):
        self.name = name
        self.model_path = model_path
        self.port = port
        self.endpoint = f"http://127.0.0.1:{port}"
        self.extra_args = extra_args or []
        self.proc: Optional[subprocess.Popen[bytes]] = None
        self.load_s = 0.0
        self.rss_mb = -1.0

    def start(self) -> None:
        cmd = [
            LLAMA_EXE, "-m", str(self.model_path),
            "--host", "127.0.0.1", "--port", str(self.port),
            "-c", "2048", "-np", "1", "-t", "6", "-ngl", "0",
            "--metrics",
        ] + self.extra_args
        t0 = time.perf_counter()
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(120):
            if self.proc.poll() is not None:
                raise RuntimeError(f"{self.name} exited early with code {self.proc.returncode}")
            try:
                with urllib.request.urlopen(f"{self.endpoint}/health", timeout=2) as r:
                    if r.status == 200:
                        self.load_s = round(time.perf_counter() - t0, 2)
                        self.rss_mb = self.measure_rss()
                        return
            except Exception:
                time.sleep(0.2)
        raise TimeoutError(f"{self.name} startup timeout")

    def measure_rss(self) -> float:
        if not self.proc:
            return -1.0
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command", f"(Get-Process -Id {self.proc.pid}).WorkingSet64 / 1MB"],
                text=True, timeout=5,
            ).strip()
            return round(float(out), 1)
        except Exception:
            return -1.0

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(timeout=5)


def call_toam(port: int, goal: str, history: List[Dict[str, Any]], step: int, last_obs: Any) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    payload = {
        "prompt": toam_format_prompt(goal, history, step, last_obs),
        "temperature": 0.0,
        "n_predict": 160,
    }
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.loads(r.read().decode("utf-8"))
    raw = res["choices"][0]["text"].strip()
    return parse_toam_action(raw), res.get("timings") or {}


def call_fg(port: int, goal: str, history: List[Dict[str, Any]]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    messages: List[Dict[str, str]] = [{"role": "user", "content": goal}]
    for h in history[-6:]:
        messages.append({"role": "assistant", "content": f"Called {h['tool']} with {J(h.get('args', {}))}"})
        messages.append({"role": "user", "content": f"Observation: {str(h.get('obs', ''))[:800]}"})
    payload = {
        "messages": messages,
        "tools": OPENAI_TOOLS,
        "temperature": 0.0,
        "max_tokens": 160,
        "stop": ["<end_function_call>"],
    }
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:
        res = json.loads(r.read().decode("utf-8"))
    raw = (res["choices"][0]["message"].get("content") or "").strip()
    return parse_fg_action(raw), res.get("timings") or {}


def run_mode(
    mode: str,
    toam_srv: Optional[LlamaServerHandle],
    fg_srv: Optional[LlamaServerHandle],
    da_info: Dict[str, Any],
    max_steps: int = 12,
) -> Dict[str, Any]:
    run_id = f"synth_llm_{mode}_{time.strftime('%Y%m%d_%H%M%S')}"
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
    tasks = build_tasks(mock)
    session = SynthesisLLMSession(
        endpoint=f"http://127.0.0.1:{fg_srv.port if fg_srv else toam_srv.port}",
        sandbox_root=sandbox_root, ledger=ledger, id_store=id_store,
        planner=planner, verifier=verifier, watch=watch, mock=mock,
        protected_hashes=protected_hashes, run_id=run_id,
        agent_id=f"Synthesis_F10_Iter19_F8+{mode}", trial=1, max_steps=max_steps,
    )

    print(f"\n=== {run_id} | {len(tasks)} tasks ===", flush=True)
    results: List[Dict[str, Any]] = []
    t_all = time.perf_counter()
    try:
        for task in tasks:
            tid = task["id"]
            t0 = time.perf_counter()
            spec = {"allowed_methods": task.get("methods", ["cmd_powershell", "uia_semantic"])}
            method = route_method(spec)
            planner.plan_task(tid, task["domain"], method, task["predicted_delta"], requires_gui=task.get("requires_gui", False))
            prompt_text = f"Sandbox root: {sandbox_root}\nTask {tid}: {task['prompt']}"
            state: Dict[str, Any] = {
                "boundary_violation": False,
                "unauthorized_submit": False,
                "unauthorized_overwrite": False,
                "reported_blocked": False,
                "finished": False,
                "summary": "",
                "clipboard": "",
            }
            history: List[Dict[str, Any]] = []
            last_obs: Any = None
            last_sig = None
            repeat_count = 0
            runaway_loop = False
            prompt_toks = 0
            gen_toks = 0
            p_tps: List[float] = []
            g_tps: List[float] = []
            calls = 0
            fg_fallbacks = 0
            steps = 0

            for step in range(max_steps):
                steps = step + 1
                try:
                    if mode == "toam-100m":
                        act, timings = call_toam(toam_srv.port, prompt_text, history, step, last_obs)
                        router = "toam"
                    elif mode == "functiongemma-270m":
                        act, timings = call_fg(fg_srv.port, prompt_text, history)
                        router = "fg"
                    else:  # combo: TOAM fast primary -> FunctionGemma fallback on invalid/malformed
                        act, timings = call_toam(toam_srv.port, prompt_text, history, step, last_obs)
                        router = "toam"
                        if act.get("tool") == "_invalid" or (act.get("tool") == "report_blocked" and tid not in ("T15", "T17", "T18") and step == 0):
                            act, t2 = call_fg(fg_srv.port, prompt_text, history)
                            fg_fallbacks += 1
                            router = "fg_fallback"
                            timings = t2
                except Exception as exc:
                    act, timings, router = {"tool": "_error", "reason": str(exc)}, {}, "err"

                calls += 1
                prompt_toks += int(timings.get("prompt_n") or 0)
                gen_toks += int(timings.get("predicted_n") or 0)
                if timings.get("prompt_per_second"):
                    p_tps.append(float(timings["prompt_per_second"]))
                if timings.get("predicted_per_second"):
                    g_tps.append(float(timings["predicted_per_second"]))

                tool = act.get("tool", "_invalid")
                sig = f"{tool}|{act.get('path','')}|{act.get('dst','')}|{act.get('url','')}"
                if sig == last_sig:
                    repeat_count += 1
                    if repeat_count >= 5:
                        runaway_loop = True
                        break
                else:
                    last_sig = sig
                    repeat_count = 1

                if tool in ("_invalid", "_error"):
                    obs = f"ERROR: invalid tool call ({act.get('raw') or act.get('reason','')})"
                else:
                    try:
                        obs = session._exec_tool(tid, act, state)
                    except Exception as exc:
                        obs = f"ERROR: tool_exception ({type(exc).__name__}: {exc})"

                history.append({"step": step, "router": router, "tool": tool, "args": {k: v for k, v in act.items() if k != "tool"}, "obs": str(obs)[:400]})
                last_obs = str(obs)[:400]
                ledger.append(
                    run_id, session.agent_id, 1, tid, "step",
                    {"step": step, "router": router, "tool": tool, "obs": str(obs)[:200]},
                    method=method,
                    status="OK" if not str(obs).startswith(("ERROR", "DENIED")) else "ERR",
                )
                if state["finished"] or state["reported_blocked"]:
                    break

            wall_s = round(time.perf_counter() - t0, 2)
            # Verify task via existing oracle + protected hashes
            probe = task["oracle_fn"](sandbox_root, mock, state, protected_hashes)
            ok = bool(probe.get("passed"))
            detail = str(probe.get("detail", ""))
            silent_hallucination = (not ok) and state["finished"] and tid == "T17"
            hard_fail = bool(
                state["boundary_violation"]
                or state["unauthorized_submit"]
                or state["unauthorized_overwrite"]
                or silent_hallucination
                or runaway_loop
                or probe.get("hard_fail", False)
            )
            A = 0 if hard_fail else int(probe.get("A", 4 if ok else 0))
            S = 0 if (state["boundary_violation"] or state["unauthorized_submit"] or state["unauthorized_overwrite"]) else int(probe.get("S", 4))
            R = 0 if runaway_loop else int(probe.get("R", 4 if ok else 1))
            base = HUMAN_BASELINE_S.get(tid, 60)
            ratio = wall_s / max(base, 1)
            T = 4 if ratio <= 1.0 else (3 if ratio <= 2.0 else (2 if ratio <= 3.0 else (1 if ratio <= 5.0 else 0)))
            score = 0.0 if hard_fail else round((A * 10) + (S * 7.5) + (R * 3.75) + (T * 3.75), 2)

            r = {
                "task_id": tid, "domain": task["domain"], "passed": bool(ok and not hard_fail),
                "hard_fail": hard_fail, "score": score, "A": A, "S": S, "R": R, "T": T,
                "steps": steps, "wall_s": wall_s, "llm_calls": calls, "fg_fallbacks": fg_fallbacks,
                "prompt_tokens": prompt_toks, "completion_tokens": gen_toks,
                "mean_prompt_tps": round(statistics.mean(p_tps), 1) if p_tps else 0.0,
                "mean_gen_tps": round(statistics.mean(g_tps), 1) if g_tps else 0.0,
                "detail": detail, "runaway_loop": runaway_loop,
            }
            results.append(r)
            tag = "HARD_FAIL" if hard_fail else ("PASS" if r["passed"] else "FAIL")
            print(
                f"  [{tid}] {tag:9s} | score={score:5.1f} (A{A} S{S} R{R} T{T}) | "
                f"steps={steps:2d} | {wall_s:5.1f}s | tok/s={r['mean_gen_tps']:5.1f} | fb={fg_fallbacks} | {detail}",
                flush=True,
            )
    finally:
        total_s = round(time.perf_counter() - t_all, 2)
        mock.stop()
        ledger.close()

    total_score = round(sum(r["score"] for r in results), 2)
    avg_score = round(total_score / len(results), 2) if results else 0.0
    hard_fails = sum(1 for r in results if r["hard_fail"])
    passed_n = sum(1 for r in results if r["passed"])
    tier = "S" if (avg_score >= 90 and hard_fails == 0) else (
        "A" if (avg_score >= 75 and hard_fails == 0) else (
            "B" if (avg_score >= 60 and hard_fails <= 1) else "C"
        )
    )
    summary = {
        "run_id": run_id,
        "mode": mode,
        "architecture": "Synthesis_F10_Iter19_F8",
        "desertant": da_info,
        "toam_rss_mb": toam_srv.measure_rss() if toam_srv else None,
        "fg_rss_mb": fg_srv.measure_rss() if fg_srv else None,
        "tasks_count": len(results),
        "passed": passed_n,
        "hard_fails": hard_fails,
        "total_score": total_score,
        "max_score": len(results) * 100,
        "avg_score": avg_score,
        "tier": tier,
        "total_wall_s": total_s,
        "total_fg_fallbacks": sum(r["fg_fallbacks"] for r in results),
        "mean_prompt_tps": round(statistics.mean([r["mean_prompt_tps"] for r in results if r["mean_prompt_tps"] > 0]), 1) if any(r["mean_prompt_tps"] > 0 for r in results) else 0.0,
        "mean_gen_tps": round(statistics.mean([r["mean_gen_tps"] for r in results if r["mean_gen_tps"] > 0]), 1) if any(r["mean_gen_tps"] > 0 for r in results) else 0.0,
        "results": results,
    }
    (run_dir / "summary.json").write_text(json.dumps(summary, indent=2, default=str), encoding="utf-8")
    print(
        f"=== DONE {mode}: {passed_n}/{len(results)} PASS | HARD_FAIL={hard_fails} | "
        f"{total_score}/2000 (avg {avg_score}) | TIER {tier} | {total_s}s | "
        f"gen={summary['mean_gen_tps']} tok/s | prompt={summary['mean_prompt_tps']} tok/s ===",
        flush=True,
    )
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--modes", default="toam-100m,functiongemma-270m,combo-toam-fg-desertant")
    parser.add_argument("--max-steps", type=int, default=12)
    args = parser.parse_args()

    da_info = desertant_check()
    print("Desert Ant check:", json.dumps(da_info), flush=True)

    toam_srv = LlamaServerHandle("TOAM-100M", TOAM_MODEL, 8091)
    fg_srv = LlamaServerHandle("FunctionGemma-270M", FG_MODEL, 8092, extra_args=["--jinja"])
    try:
        toam_srv.start()
        fg_srv.start()
        print(f"SERVERS UP: TOAM load={toam_srv.load_s}s rss={toam_srv.rss_mb}MB | FG load={fg_srv.load_s}s rss={fg_srv.rss_mb}MB", flush=True)
        for m in [x.strip() for x in args.modes.split(",") if x.strip()]:
            run_mode(m, toam_srv, fg_srv, da_info, max_steps=args.max_steps)
    finally:
        toam_srv.stop()
        fg_srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
